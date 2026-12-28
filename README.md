# Data Console API (FastAPI)

API local para explorar e administrar bancos SQLite, MySQL/MariaDB e PostgreSQL. As conexões ficam apenas na memória do processo e são removidas ao reiniciar a API. O servidor não grava senhas em arquivos ou banco local.

## Iniciar

Requer Python 3.10 ou superior.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Defina `API_KEY` no ambiente com uma chave aleatória longa. Inicie localmente com `uvicorn main:app --reload --host 127.0.0.1 --port 8000`. O `Procfile` define o comando usado por plataformas que reconhecem esse formato; o módulo `main.py` e `requirements.txt` estão na raiz do repositório. A documentação interativa fica em `http://127.0.0.1:8000/docs`; configure nela o cabeçalho `Authorization: Bearer SUA_API_KEY`.

O padrão escuta somente em `127.0.0.1`, e CORS permite as origens locais Vite. Para usar outro endereço de interface, inclua-o em `FRONTEND_ORIGINS`. Não exponha esta API publicamente sem autenticação de usuário, TLS e controles de rede apropriados.

## Endpoints

Todos os endpoints, exceto `/api/health`, exigem `Authorization: Bearer <API_KEY>`.

| Método | Caminho | Ação |
| --- | --- | --- |
| POST | `/api/connections/test` | Testa os dados de conexão sem mantê-los |
| POST / GET | `/api/connections` | Testa e registra em memória / lista conexões sem credenciais |
| DELETE | `/api/connections/{id}` | Fecha e remove uma conexão |
| GET | `/api/connections/{id}/tables` | Lista tabelas, colunas e chaves primárias (`?schema=` opcional) |
| GET | `/api/connections/{id}/tables/{table}/rows` | Lê registros (`limit` máximo 1000 e `offset`) |
| POST | `/api/connections/{id}/tables` | Cria tabela com colunas validadas |
| POST | `/api/connections/{id}/tables/{table}/rows` | Insere registro |
| PATCH | `/api/connections/{id}/tables/{table}/rows` | Atualiza registros com valores e condições |
| DELETE | `/api/connections/{id}/tables/{table}/rows` | Exclui registros com condição obrigatória |
| POST | `/api/connections/{id}/query` | Executa SQL com parâmetros nomeados; retorna até 1000 linhas |

### Exemplo de cadastro

```json
{
  "name": "Minha loja",
  "engine": "postgres",
  "host": "127.0.0.1",
  "port": 5432,
  "database": "loja",
  "username": "console_user",
  "password": "senha"
}
```

SQLite usa `"engine": "sqlite"` e `"database": "/caminho/para/arquivo.db"`. Para PostgreSQL, o parâmetro `schema` pode ser enviado nas rotas de tabela. MySQL/MariaDB e PostgreSQL usam os drivers instalados por `requirements.txt`.

SQL arbitrário é uma ferramenta administrativa: envie somente consultas confiáveis, com um usuário de banco que tenha as permissões mínimas necessárias. Para `SELECT` parametrizado, por exemplo: `{"sql":"SELECT * FROM clientes WHERE id = :id","parameters":{"id":1}}`.
