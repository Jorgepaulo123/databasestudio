from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr


class ConnectionInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    engine: Literal["sqlite", "mysql", "mariadb", "postgres"]
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=255)
    username: str | None = None
    password: SecretStr | None = None


class QueryInput(BaseModel):
    sql: str = Field(min_length=1, max_length=100_000)
    parameters: dict[str, Any] = Field(default_factory=dict)


class TableInput(BaseModel):
    name: str = Field(min_length=1, max_length=63, pattern=r"^[A-Za-z_][A-Za-z0-9_$]*$")
    columns: list[dict[str, Any]] = Field(min_length=1, max_length=100)


class RowInput(BaseModel):
    values: dict[str, Any] = Field(min_length=1)


class UpdateInput(BaseModel):
    values: dict[str, Any] = Field(min_length=1)
    where: dict[str, Any] = Field(min_length=1)
