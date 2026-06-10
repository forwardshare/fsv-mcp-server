# fsv-mcp-server

FastAPI backend + **FSV Docs MCP server** for Claude Desktop. The MCP piece exposes a `search_fsv_docs` tool that retrieves relevant chunks from an embedded Google Drive corpus. Implementation follows [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) — currently at Phase 0 + Phase 1 slice (per-user OAuth, exact-match cache, OTel + Sentry, tool-permissions stub).

## Stack

- **FastAPI** + Pydantic v2 + pydantic-settings — HTTP layer (admin endpoints later)
- **SQLAlchemy 2.x** + psycopg2 + **Alembic** — Postgres for future audit log / users
- **JWT auth** (python-jose + passlib bcrypt) — for the HTTP surface
- **MCP** (`mcp[cli]`) + FastMCP — stdio MCP server for Claude Desktop
- **LangChain** + **SKLearnVectorStore** (parquet) + OpenAI embeddings — RAG retrieval
- **Google Drive API** via per-user OAuth (offline access; refresh token in OS keychain)
- **OpenTelemetry** + **Sentry** — tracing on every MCP tool call
- pytest + httpx + ruff

## Layout

```
app/
├── main.py                          # FastAPI app factory
├── config.py                        # Pydantic Settings (env-driven)
├── security.py                      # JWT helpers
├── routers/                         # FastAPI routers (auth, health)
├── db/                              # SQLAlchemy engine + session
├── models/                          # SQLAlchemy ORM (TimestampMixin, BaseModel)
├── repositories/                    # data access (empty scaffold)
├── agents/ crews/ tasks/ tools/     # empty scaffolds, mirror agentic-platform-backend
├── workflows/ utils/
└── mcp_servers/
    └── fsv_docs/                    # ★ FSV Docs MCP server ★
        ├── server.py                # FastMCP stdio entrypoint + search_fsv_docs tool
        ├── ingest.py                # Drive → chunks → embeddings → parquet
        ├── oauth.py                 # per-user Google OAuth (keychain-backed)
        ├── cache.py                 # CacheBackend interface + SQLite/Redis impls
        ├── permissions.py           # @requires_permission decorator stub
        └── observability.py         # OTel + Sentry init, stderr logging

alembic/                             # migrations
data/                                # vectorstore parquet + cache sqlite (gitignored)
tests/                               # pytest harness
```

---

## FSV Docs MCP server

The MCP server is what Claude Desktop connects to. End-to-end flow:

```
Claude Desktop  ──stdio──▶  app.mcp_servers.fsv_docs.server
                                    │
                                    ▼
                            CacheBackend (exact-match)
                                    │ miss
                                    ▼
                            SKLearnVectorStore  ◀── data/fsv_vectorstore.parquet
                                    │
                                    ▼
                            Returns top-K chunks to Claude
```

### One-time setup (per user)

> ⚠️ **Important — read the permission model:** the MCP server has no Drive ACL check at query time. The parquet contains the docs *you* could see when you ran `ingest`. Anyone with this folder's parquet can search every doc in it, regardless of whether they have Drive access. Each teammate must run their own `oauth` + `ingest` against their own Google account.

1. **Install dependencies**
   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```

2. **Drop your OAuth client secrets**
   - Google Cloud Console → APIs & Services → Credentials → **+ Create credentials → OAuth client ID**
   - Application type: **Desktop app** (not Web)
   - Enable the **Google Drive API** under APIs & Services → Library
   - Add your Google account as a Test user under the OAuth consent screen (if app is in Testing mode)
   - Download the JSON → save as `credentials.json` in the repo root

3. **Set required env vars in `.env`**
   ```bash
   OPENAI_API_KEY=sk-...
   FSV_DRIVE_FOLDER_ID=<the Drive folder ID you want indexed>
   GOOGLE_CLIENT_SECRETS_PATH=credentials.json
   ```

4. **Mint your refresh token** (opens browser, one-time)
   ```bash
   python -m app.mcp_servers.fsv_docs.oauth
   ```
   The refresh token persists in your macOS Keychain (`fsv-context.gdrive`). You won't be prompted again until it's revoked.

5. **Build the vectorstore**
   ```bash
   python -m app.mcp_servers.fsv_docs.ingest
   ```
   Writes `data/fsv_vectorstore.parquet`. Re-run whenever the Drive folder contents change meaningfully.

6. **(Optional) sanity-check the server runs**
   ```bash
   python -m app.mcp_servers.fsv_docs.server
   # Ctrl-C to exit — it's waiting on stdio
   ```

### Wire into Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fsv-context": {
      "command": "/ABSOLUTE/PATH/TO/fsv-mcp-server/.venv/bin/python",
      "args": ["-m", "app.mcp_servers.fsv_docs.server"],
      "cwd": "/ABSOLUTE/PATH/TO/fsv-mcp-server",
      "env": {
        "OPENAI_API_KEY": "sk-..."
      }
    }
  }
}
```

Fully quit Claude Desktop (⌘Q) and reopen. Click the 🔌 connectors icon — `fsv-context` should appear. Ask Claude something like *"search FSV docs for the Forward Network strategic canvas"* — it should call `search_fsv_docs`.

Logs land in `~/Library/Logs/Claude/mcp*.log`.

### Observability

- **Sentry** — set `SENTRY_DSN` in `.env`. Every `tools/call` becomes a transaction; errors auto-report. Uses the [Sentry MCP integration](https://docs.sentry.io/ai/monitoring/mcp/getting-started/).
- **OTel** — set `OTEL_EXPORTER_OTLP_ENDPOINT` (e.g., Sentry's OTLP ingest URL — see [docs](https://docs.sentry.io/concepts/otlp/sentry-with-otel/)) and `OTEL_EXPORTER_OTLP_HEADERS=x-sentry-auth=sentry_key=<key>`.
- All logs go to **stderr** (required for stdio MCP servers — stdout is the JSON-RPC channel).

### Cache

Exact-match only in v1. Same query from the same OS user → cache hit, no re-embedding. Key includes `principal_scope`, `policy_version`, `allowed_source_scopes` per [IMPLEMENTATION_PLAN §4.3](IMPLEMENTATION_PLAN.md). Backends:
- `FSV_CACHE_BACKEND=sqlite` (default, v1b power-user mode) → `data/fsv_cache.sqlite`
- `FSV_CACHE_BACKEND=redis` → requires a Redis instance at `FSV_CACHE_REDIS_URL`

Semantic cache (pgvector) is deferred to v2 — see plan §Phase 8.

---

## FastAPI app (separate from MCP)

The FastAPI side exposes `/auth/token` and `/health` today; it's the foundation for the v2 admin dashboard endpoints later.

### Run locally

```bash
source .venv/bin/activate
uvicorn app.main:app --reload
```

OpenAPI docs at <http://localhost:8000/docs> (development mode only).

### Database

Postgres only. Connection settings are split into `POSTGRES_*` env vars (URL is composed at runtime, with the password URL-encoded so special chars like `@` don't break parsing).

Run Postgres locally via Docker:
```bash
docker run -d --name fsv-pg \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=fsv_mcp_server \
  -p 5432:5432 \
  -v fsv-pgdata:/var/lib/postgresql/data \
  postgres:17
```

Migrations:
```bash
alembic upgrade head                                # apply migrations
alembic revision --autogenerate -m "init"           # generate from models
```

### Docker

```bash
docker compose up --build                           # if you add docker-compose.yml
# or just the API container:
docker build -t fsv-mcp-server .
docker run --env-file .env -p 8000:8000 fsv-mcp-server
```

The Dockerfile is a two-stage build (builder → runtime); `startup.sh` runs `alembic upgrade head` before launching uvicorn.

---

## Tests

```bash
pytest
```

---

## Env vars (summary)

See [.env.example](.env.example) for the full list. Required for the MCP server to function:

| Var | Purpose |
|---|---|
| `OPENAI_API_KEY` | OpenAI embeddings during ingest + at server startup |
| `FSV_DRIVE_FOLDER_ID` | Drive folder to index |
| `GOOGLE_CLIENT_SECRETS_PATH` | Path to OAuth Desktop client JSON (default: `credentials.json`) |
| `FSV_VECTORSTORE_PATH` | Where to read/write the parquet (default: `data/fsv_vectorstore.parquet`) |
| `FSV_CACHE_BACKEND` | `sqlite` or `redis` |
| `SENTRY_DSN` | Optional — enables Sentry tracing |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional — OTLP trace export |

For the FastAPI app: `POSTGRES_*`, `JWT_SECRET_KEY`, `AUTH_ADMIN_PASSWORD`.

---

## Roadmap

See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Currently shipped:
- ✅ Phase 0 — stdio MCP server, OTel + Sentry, permissions stub, CacheBackend interface
- ✅ Phase 1 slice — Drive ingest via per-user OAuth, `search_fsv_docs` tool

Next:
- Phase 1 finish — split `gdrive.search` + `gdrive.read_file` as separate tools, add Notion adapter, MCP-evals scenarios
- Phase 2 — YAML privacy filter + audit table (before full cache rollout)
- Phase 5 — v2: hosted Streamable HTTP transport so non-technical teammates don't run Python locally
