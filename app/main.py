from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import URL, create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .schemas import ConnectionInput, QueryInput, RowInput, TableInput, UpdateInput

app = FastAPI(title="Data Console API", version="1.0.0", description="API local para administrar bancos SQL.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Connections and their credentials remain in process memory. Restarting the API clears them.
connections: dict[str, dict[str, Any]] = {}


def authorize(authorization: str | None = Header(default=None)) -> None:
    # Database credentials are supplied per connection; the API itself is public.
    # Deploy behind network access controls before exposing it to untrusted users.
    if not settings.api_key:
        return
    if authorization != f"Bearer {settings.api_key}":
        raise HTTPException(status_code=401, detail="Chave de API inválida.")


def get_connection(connection_id: str) -> dict[str, Any]:
    connection = connections.get(connection_id)
    if not connection:
        raise HTTPException(status_code=404, detail="Conexão não encontrada. Adicione e teste novamente.")
    return connection


def make_engine(data: ConnectionInput) -> Engine:
    if data.engine == "sqlite":
        return create_engine(URL.create("sqlite", database=data.database), pool_pre_ping=True)
    driver = "mysql+pymysql" if data.engine in ("mysql", "mariadb") else "postgresql+psycopg"
    default_port = 3306 if data.engine in ("mysql", "mariadb") else 5432
    return create_engine(
        URL.create(driver, username=data.username, password=data.password.get_secret_value() if data.password else None,
                   host=data.host or "127.0.0.1", port=data.port or default_port, database=data.database),
        pool_pre_ping=True, pool_recycle=1800,
    )


def serialize(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return value


def db_error(error: SQLAlchemyError) -> HTTPException:
    # Driver details can contain private network or account information; keep the API response generic.
    return HTTPException(status_code=400, detail=f"Operação no banco falhou: {error.__class__.__name__}.")


def quote(engine: Engine, identifier: str) -> str:
    if not identifier or "\x00" in identifier:
        raise HTTPException(status_code=422, detail="Identificador SQL inválido.")
    return engine.dialect.identifier_preparer.quote(identifier)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "data-console-api"}


@app.post("/api/connections/test", dependencies=[Depends(authorize)])
def test_connection(payload: ConnectionInput) -> dict[str, Any]:
    engine = make_engine(payload)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            inspector = inspect(conn)
            schemas = inspector.get_schema_names() if payload.engine == "postgres" else []
        return {"ok": True, "engine": payload.engine, "database": payload.database, "schemas": schemas}
    except SQLAlchemyError as error:
        raise db_error(error) from error
    finally:
        engine.dispose()


@app.post("/api/connections", status_code=status.HTTP_201_CREATED, dependencies=[Depends(authorize)])
def add_connection(payload: ConnectionInput) -> dict[str, str]:
    engine = make_engine(payload)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        engine.dispose()
        raise db_error(error) from error
    connection_id = str(uuid4())
    connections[connection_id] = {"id": connection_id, "name": payload.name, "engine_name": payload.engine,
                                  "database": payload.database, "engine": engine}
    return {"id": connection_id, "name": payload.name, "engine": payload.engine, "database": payload.database}


@app.get("/api/connections", dependencies=[Depends(authorize)])
def list_connections() -> list[dict[str, str]]:
    return [{key: value[key] for key in ("id", "name", "engine_name", "database")} |
            {"engine": value["engine_name"]} for value in connections.values()]


@app.delete("/api/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(authorize)])
def remove_connection(connection_id: str) -> None:
    connection = get_connection(connection_id)
    connection["engine"].dispose()
    del connections[connection_id]


@app.get("/api/connections/{connection_id}/tables", dependencies=[Depends(authorize)])
def list_tables(connection_id: str, schema: str | None = None) -> list[dict[str, Any]]:
    engine = get_connection(connection_id)["engine"]
    try:
        inspector = inspect(engine)
        return [{"name": name, "schema": schema, "columns": inspector.get_columns(name, schema=schema),
                 "primary_key": inspector.get_pk_constraint(name, schema=schema).get("constrained_columns", []) or []}
                for name in inspector.get_table_names(schema=schema)]
    except SQLAlchemyError as error:
        raise db_error(error) from error


@app.get("/api/connections/{connection_id}/tables/{table_name}/rows", dependencies=[Depends(authorize)])
def get_rows(connection_id: str, table_name: str, schema: str | None = None,
             limit: int = Query(default=100, ge=1, le=1000), offset: int = Query(default=0, ge=0)) -> dict[str, Any]:
    engine = get_connection(connection_id)["engine"]
    try:
        inspector = inspect(engine)
        if table_name not in inspector.get_table_names(schema=schema):
            raise HTTPException(status_code=404, detail="Tabela não encontrada.")
        table = f"{quote(engine, schema) }." if schema else ""
        table += quote(engine, table_name)
        with engine.connect() as conn:
            count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            rows = conn.execute(text(f"SELECT * FROM {table} LIMIT :limit OFFSET :offset"),
                                {"limit": limit, "offset": offset}).mappings().all()
        return {"rows": [{k: serialize(v) for k, v in row.items()} for row in rows], "total": count,
                "limit": limit, "offset": offset}
    except HTTPException:
        raise
    except SQLAlchemyError as error:
        raise db_error(error) from error


@app.post("/api/connections/{connection_id}/tables", status_code=status.HTTP_201_CREATED, dependencies=[Depends(authorize)])
def create_table(connection_id: str, payload: TableInput, schema: str | None = None) -> dict[str, str]:
    engine = get_connection(connection_id)["engine"]
    allowed_types = {"INT", "INTEGER", "BIGINT", "TEXT", "BOOLEAN", "TIMESTAMP", "DATE", "REAL",
                     "DECIMAL(10,2)", "VARCHAR(120)", "VARCHAR(255)"}
    definitions = []
    for column in payload.columns:
        name = column.get("name", "")
        kind = str(column.get("type", "TEXT")).upper()
        if not name or not name.replace("_", "a").replace("$", "a").isalnum() or not name[0].isalpha() and name[0] != "_":
            raise HTTPException(status_code=422, detail="Nome de coluna inválido.")
        if kind not in allowed_types:
            raise HTTPException(status_code=422, detail=f"Tipo não permitido: {kind}.")
        part = f"{quote(engine, name)} {kind}"
        if column.get("primary"):
            part += " PRIMARY KEY"
            if engine.dialect.name == "sqlite" and kind in ("INT", "INTEGER"):
                part = f"{quote(engine, name)} INTEGER PRIMARY KEY AUTOINCREMENT"
        if column.get("nullable") is False:
            part += " NOT NULL"
        definitions.append(part)
    target = (quote(engine, schema) + ".") if schema else ""
    try:
        with engine.begin() as conn:
            conn.execute(text(f"CREATE TABLE {target}{quote(engine, payload.name)} ({', '.join(definitions)})"))
        return {"name": payload.name, "schema": schema or ""}
    except SQLAlchemyError as error:
        raise db_error(error) from error


@app.post("/api/connections/{connection_id}/tables/{table_name}/rows", status_code=status.HTTP_201_CREATED, dependencies=[Depends(authorize)])
def insert_row(connection_id: str, table_name: str, payload: RowInput, schema: str | None = None) -> dict[str, Any]:
    engine = get_connection(connection_id)["engine"]
    table = ((quote(engine, schema) + ".") if schema else "") + quote(engine, table_name)
    cols = list(payload.values)
    names = ", ".join(quote(engine, col) for col in cols)
    binds = ", ".join(f":v{i}" for i in range(len(cols)))
    params = {f"v{i}": payload.values[col] for i, col in enumerate(cols)}
    try:
        with engine.begin() as conn:
            result = conn.execute(text(f"INSERT INTO {table} ({names}) VALUES ({binds}) RETURNING *"), params)
            row = result.mappings().first()
        return {"row": {k: serialize(v) for k, v in row.items()} if row else payload.values}
    except SQLAlchemyError as error:
        # MySQL before 8.0.19 has no INSERT RETURNING; perform compatible insertion.
        if "returning" not in str(error).lower():
            raise db_error(error) from error
        try:
            with engine.begin() as conn:
                conn.execute(text(f"INSERT INTO {table} ({names}) VALUES ({binds})"), params)
            return {"row": payload.values}
        except SQLAlchemyError as retry_error:
            raise db_error(retry_error) from retry_error


@app.patch("/api/connections/{connection_id}/tables/{table_name}/rows", dependencies=[Depends(authorize)])
def update_rows(connection_id: str, table_name: str, payload: UpdateInput, schema: str | None = None) -> dict[str, int]:
    engine = get_connection(connection_id)["engine"]
    table = ((quote(engine, schema) + ".") if schema else "") + quote(engine, table_name)
    params: dict[str, Any] = {}
    sets = []
    filters = []
    for index, (key, value) in enumerate(payload.values.items()):
        sets.append(f"{quote(engine, key)} = :set_{index}"); params[f"set_{index}"] = value
    for index, (key, value) in enumerate(payload.where.items()):
        filters.append(f"{quote(engine, key)} IS NULL" if value is None else f"{quote(engine, key)} = :where_{index}")
        if value is not None: params[f"where_{index}"] = value
    try:
        with engine.begin() as conn:
            result = conn.execute(text(f"UPDATE {table} SET {', '.join(sets)} WHERE {' AND '.join(filters)}"), params)
        return {"affected": result.rowcount}
    except SQLAlchemyError as error:
        raise db_error(error) from error


@app.delete("/api/connections/{connection_id}/tables/{table_name}/rows", dependencies=[Depends(authorize)])
def delete_rows(connection_id: str, table_name: str, where: dict[str, Any], schema: str | None = None) -> dict[str, int]:
    if not where:
        raise HTTPException(status_code=422, detail="Informe pelo menos uma condição para evitar excluir todos os registros.")
    engine = get_connection(connection_id)["engine"]
    table = ((quote(engine, schema) + ".") if schema else "") + quote(engine, table_name)
    clauses, params = [], {}
    for index, (key, value) in enumerate(where.items()):
        clauses.append(f"{quote(engine, key)} IS NULL" if value is None else f"{quote(engine, key)} = :w{index}")
        if value is not None: params[f"w{index}"] = value
    try:
        with engine.begin() as conn:
            result = conn.execute(text(f"DELETE FROM {table} WHERE {' AND '.join(clauses)}"), params)
        return {"affected": result.rowcount}
    except SQLAlchemyError as error:
        raise db_error(error) from error


@app.post("/api/connections/{connection_id}/query", dependencies=[Depends(authorize)])
def run_query(connection_id: str, payload: QueryInput) -> dict[str, Any]:
    engine = get_connection(connection_id)["engine"]
    try:
        with engine.begin() as conn:
            result = conn.execute(text(payload.sql), payload.parameters)
            if result.returns_rows:
                return {"columns": list(result.keys()),
                        "rows": [{k: serialize(v) for k, v in row.items()} for row in result.mappings().fetchmany(1000)],
                        "row_count": result.rowcount}
            return {"columns": [], "rows": [], "affected": result.rowcount}
    except SQLAlchemyError as error:
        raise db_error(error) from error
