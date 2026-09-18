# CLAUDE.md — Data Platform Project Context

This file is the single source of truth for Claude Code when building this data platform.
Read this fully before writing any code, creating any file, or making any suggestion.

---

## Project Overview

Building a production-grade AWS data lake with an AI layer on top.
- **Scale**: ~1 TB of data, 500 source tables
- **Team**: Small data engineering team + data ops team
- **Cloud**: AWS (ap-southeast-1 — Malaysia)
- **Version control**: GitLab (CI/CD, OIDC auth to AWS — no static IAM keys)
- **Budget**: Under $10,000/year (~$450–580/month)

---

## Architecture — Full Stack

```
Sources → Ingest → S3 (raw/staging/curated) → Transform → Query → AI Layer → Consume
```

### Layer by Layer

#### Sources
- Source databases: MySQL, PostgreSQL, MSSQL
- REST APIs (3rd party SaaS)
- Flat files: CSV, Excel, JSON

#### Ingestion
- **Airbyte OSS** — self-hosted on EC2, 300+ connectors, tiered sync schedule
- **Python + boto3** — custom API ingestion, GitLab CI triggered, runs on Lambda or ECS Fargate
- **AWS DMS** — CDC for near-realtime DB replication to S3
- Tiered sync: Tier 1 (50–100 critical tables, daily), Tier 2 (200 tables, weekly), Tier 3 (200 tables, monthly/on-demand)

#### Storage
- **Amazon S3** — Parquet + Snappy compression, partitioned by domain/date
  - `s3://bucket/raw/` — landing zone, as-is from source
  - `s3://bucket/staging/` — cleaned, typed
  - `s3://bucket/curated/` — serving layer, what analysts and AI query
- **AWS Glue Data Catalog** — schema registry, domain-split crawlers on schedule (not continuous)
- S3 structure by domain: `raw/crm/`, `raw/finance/`, `raw/ops/` etc.

#### Transform
- **dbt Core** — 500 models in GitLab, SQL-native, Git-native
  - `models/staging/` — 1 model per source table, auto-generated with dbt-codegen
  - `models/intermediate/` — joins, business logic
  - `models/marts/` — final serving layer
- **Athena** — primary dbt target, serverless SQL, $5/TB scanned
- **Glue Jobs** — PySpark for heavy transforms only, scheduled batch, NO notebooks

#### Query
- **Trino** — primary query engine, federated SQL, no per-scan cost
  - 1 coordinator (t3.medium) + 2 workers (r5.large) on EC2
  - Connects to: S3 via Glue Catalog, RDS, other DBs
- **Athena** — serverless fallback for lightweight ad hoc
- **Qdrant** — vector store for AI layer (schema embeddings + document chunks)

#### Metadata / Catalog
- **DataHub** — spans all layers
  - Auto-ingests from Glue Catalog + dbt manifest + Airflow + Trino
  - Column-level lineage across all 500 tables
  - AI query lineage logged back to DataHub
  - Runs on EC2 t3.xlarge via Docker Compose (~8GB RAM needed)

#### Orchestration
- **Apache Airflow** — self-hosted on EC2 t3.small via Docker Compose
  - Triggers: Airbyte sync → dbt run → anomaly check → SFTP push jobs → AI schema reindex
  - GitLab CI/CD deploys DAGs via OIDC

#### AI Layer (on top of query layer)
Four capabilities, all served via FastAPI:

1. **Text-to-SQL** — natural language → SQL → Trino execution
   - Schema routing: embed user question → Qdrant similarity search → retrieve top-5 relevant table schemas → pass to LLM → generate SQL → execute on Trino
   - Handles 500 tables by never putting all schemas in context at once
   - LlamaIndex `NLSQLTableQueryEngine`, HuggingFace embeddings (`all-MiniLM-L6-v2`)

2. **RAG** — chat with internal documents, data dictionaries, reports
   - Chunk + embed PDFs/text from S3 → store in Qdrant → retrieve on query → LLM answers
   - LlamaIndex + Qdrant, HuggingFace embeddings

3. **Anomaly Detection** — post-dbt Z-score checks
   - Airflow DAG triggered after dbt run
   - Z-score vs 30-day rolling mean/std per table/metric
   - Alerts to Slack + DataHub incident

4. **LLM Assistant** — embedded in JupyterHub for Data Ops team
   - Code gen, SQL explain, SFTP script generation, dataset summaries
   - JupyterHub `%%ai` magic command
   - Streamlit UI with 4 tabs: Text-to-SQL, Chat with Docs, LLM Assistant, SFTP Script Gen

#### Consumption
- **BI/Dashboards** — QuickSight, Grafana, or Metabase on top of Trino/Athena
- **Data Ops Team** — JupyterHub on EC2 (replaces Glue Notebooks, saves $200–500/month)
  - Scheduled/recurring SFTP jobs → Airflow → Lambda or ECS Fargate
  - Heavy/long-running jobs → ECS Fargate tasks
- **External partners** — automated SFTP push via ECS Fargate, Paramiko + PyAthena

---

## Cost Breakdown (~$460–580/month)

| Component | Service | Cost/month |
|---|---|---|
| Storage | S3 | ~$23 |
| Ingestion | Airbyte on EC2 | ~$30–50 |
| Transform | dbt + Athena | ~$30–50 |
| Query | Trino on EC2 | ~$150–200 |
| Catalog | DataHub on EC2 t3.xlarge | ~$120 |
| Orchestration | Airflow on EC2 t3.small | ~$15 |
| Vector DB + API | Qdrant + FastAPI on EC2 | ~$45 |
| AI LLM | Ollama on EC2 (free, no per-query cost) | ~$0 (EC2 already paid) |
| JupyterHub | EC2 t3.medium | ~$30 |

**Cost tip**: Co-host Airbyte + Airflow + Qdrant + FastAPI on a single r5.xlarge (~$185/month) via Docker Compose. DataHub needs its own box (~8GB RAM).

---

## Tech Stack — Complete List

| Category | Tool |
|---|---|
| Cloud | AWS (ap-southeast-1) |
| Storage | S3, Glue Data Catalog |
| Ingestion | Airbyte OSS, Python/boto3, AWS DMS |
| Transform | dbt Core, Athena, Glue Jobs (Spark) |
| Query | Trino, Athena |
| Vector DB | Qdrant |
| Orchestration | Apache Airflow |
| Metadata | DataHub |
| AI/LLM | Ollama (llama3.1:8b default everywhere, llama3.2:3b if RAM is tight), LlamaIndex, HuggingFace |
| Embeddings | sentence-transformers/all-MiniLM-L6-v2 |
| API | FastAPI |
| UI | Streamlit, JupyterHub |
| IaC | Terraform |
| CI/CD | GitLab CI |
| Auth | OIDC (GitLab → AWS, no static IAM keys) |
| Containers | Docker, Docker Compose, ECS Fargate |
| Language | Python 3.12 (not 3.14 — dbt incompatible) |
| Data format | Parquet + Snappy |

---

## Code Structure

```
repo/
  dbt_project/
    models/
      staging/              # 1 model per source table, auto-generated
        crm/
        finance/
        ops/
      intermediate/         # joins, business logic
      marts/                # final serving layer
        finance/
        marketing/
    seeds/                  # CSV source data for LOCAL dev (replaces real source DBs)
      source_crm/customers.csv
      source_finance/transactions.csv
      source_ops/orders.csv
    tests/                  # custom singular tests
    macros/
      generate_schema_name.sql  # prevents DuckDB schema name prefixing (e.g. main_source_crm → source_crm)
    packages.yml            # dbt-utils installed from GitHub (not hub.getdbt.com — SSL issue)
    dbt_project.yml
    profiles/
      profiles.yml          # local=DuckDB, ci/uat/prod=Athena (in local/dbt/profiles.yml)

  ai-platform/
    shared/
      clients.py            # Trino, Athena, Qdrant, LLM clients
    text_to_sql/
      engine.py             # SchemaIndexer + TextToSQLEngine
    rag/
      engine.py             # DocumentIngester + RAGEngine
    anomaly/
      dag_anomaly_detection.py  # Airflow DAG, Z-score checks
      dag_schema_index.py       # Airflow DAG, nightly Glue → Qdrant reindex
    llm_assistant/
      assistant.py          # AssistantSession, JupyterHub magic
      streamlit_app.py      # 4-tab Streamlit UI
    api/
      main.py               # FastAPI unified entry point
    tests/                  # pytest unit tests
    requirements.txt

  scripts/
    profile_tables.py       # bootstrap schema.yml from Glue/DuckDB + Ollama LLM
                            # NOTE: check_undocumented.py is planned, not written yet

  .gitlab-ci.yml
  docker-compose.yml        # for co-hosted services
  terraform/                # EC2, IAM, S3, ECS
```

---

## Local Development — Critical Quirks

These are non-obvious decisions made during setup that affect all local development.
Understand these before writing any local dev code or config.

### Ollama runs natively on Windows (not in Docker)
Corporate TLS proxy blocks `docker pull` from `registry.ollama.ai`.
Native Windows Ollama uses the Windows cert store — no TLS issue.
Docker containers reach it via `host.docker.internal:11434`.
`OLLAMA_HOST=http://host.docker.internal:11434` in `.env`.

### Python 3.12 required
`py -3.12 -m venv .venv` — not 3.11, not 3.14.
Python 3.14 removed `distutils` which dbt-core uses. It crashes on import.

### PostgreSQL on port 5433 (not 5432)
Windows often has a native PostgreSQL on 5432. Docker maps `5433:5432`.
`POSTGRES_PORT=5433` in `.env`.

### DuckDB path comes from DUCKDB_PATH
The database file is `<repo root>/data_platform_local.duckdb`. Two places resolve it:
- `local/dbt/profiles.yml` — `env_var('DUCKDB_PATH', '<repo root>/...')`
- `ai-platform/shared/clients.py` — `_execute_duckdb_query()` computes the repo-root
  default from `__file__`, and `DUCKDB_PATH` overrides it

Set `DUCKDB_PATH` in `local/.env` when moving the file, and it applies to both dbt and the
AI platform. Do not reintroduce a hardcoded user directory — that was the original bug.

### dbt packages come from GitHub, not the dbt Hub
`packages.yml` uses `git: https://github.com/dbt-labs/dbt-utils.git` instead of
the normal `package: dbt-labs/dbt_utils` syntax.
Reason: corporate TLS proxy blocks `hub.getdbt.com`.
Fix: `pip install python-certifi-win32` patches Python to use the Windows cert store.

### Seeds (CSV) replace source databases locally
Real source DBs (MySQL, MSSQL) don't exist locally.
`dbt_project/seeds/` holds CSV files that land in DuckDB as source tables.
Seeds are disabled on `uat` and `prod` targets (`+enabled: "{{ target.name == 'local' }}"`)

### First `dbt build` on a clean DuckDB file always fails — run it twice
Seeds are declared as dbt `sources` in `schema.yml`, not referenced with `ref()`, so dbt
has no DAG edge from seed to staging model. On an empty database the models are scheduled
alongside the seeds and fail with `Catalog Error: Table with name customers does not exist`.
The second `dbt build` passes (PASS=30). Run `dbt seed` first to avoid the noise.

### generate_schema_name macro prevents schema prefixing
Without this macro, dbt creates `main_source_crm.customers` (target_schema + custom_schema).
The macro returns custom schema names as-is, giving `source_crm.customers`.
This is a standard dbt pattern — see dbt docs for details.

### qdrant-client v1.9+ uses query_points(), not search()
`search()` was removed in qdrant-client v1.17.
Always use `query_points()` and access results via `results.points`.

### execute_query() routes to DuckDB or Trino based on ENV
`shared/clients.py` has `execute_query()` which calls `_execute_duckdb_query()` locally
and `execute_trino_query()` in UAT/PROD. Never call `execute_trino_query()` directly
in AI platform code — use `execute_query()` so local dev works without Trino.

---

## AI Platform — Key Design Decisions

### Text-to-SQL Schema Routing
Never dump all 500 schemas into LLM context. Use Qdrant to route:
```
user question → embed (HuggingFace) → Qdrant search → top-5 tables → LLM context → SQL → Trino
```
Schema index refreshed nightly by Airflow DAG pulling from Glue Catalog.

### LLM Choice
- **Default**: Ollama — free, no API key, runs on CPU, zero marginal cost per query
  - Default model is `llama3.1:8b` (~5GB RAM) — set in `local/.env.example` and as the
    `LLM_MODEL` fallback in `ai-platform/shared/clients.py`. Override with `LLM_MODEL`.
  - Drop to `llama3.2:3b` (~2GB RAM) only if the machine cannot spare the memory
  - Local: installed natively on Windows (not Docker). UAT/PROD: same Ollama setup on EC2
- **Why not Claude API or OpenAI?** No per-query cost means predictable budgets. Ollama
  on EC2 is already paid for as part of compute cost.
- **Ollama must run natively on Windows locally** — not in Docker. Corporate TLS proxies
  block Docker image pulls from registry.ollama.ai. Native Windows Ollama uses the
  Windows cert store and works on any network. See README_MANUAL.md Section 3.
- Never use GPT or other providers without discussion

### Embeddings
- Model: `sentence-transformers/all-MiniLM-L6-v2`
- Runs on CPU, no GPU needed at this scale
- Vector size: 384

### FastAPI Endpoints
```
POST /text-to-sql         # question → SQL → result
POST /rag                 # question → document answer
POST /assistant/chat      # LLM chat with session history
POST /assistant/sftp-script  # generate SFTP push script
GET  /health
```

---

## Data Quality & Testing Strategy

### dbt Testing — Tiered Approach

**Tier 1 (all 500 staging models)** — auto-generated via dbt-codegen:
- `unique` + `not_null` on every primary key

**Tier 2 (top 30 mart tables)** — business logic tests:
- `dbt_utils.recency` — ensure data freshness
- `dbt_utils.accepted_range` — value range checks
- `relationships` — FK integrity

**Tier 3 (critical facts)** — custom singular tests in `tests/`:
- Business rules that generic tests can't express
- e.g. `assert_revenue_never_negative.sql`

### Monitoring — Elementary OSS
Install via `packages.yml`. Adds to every monitored model:
- `elementary.volume_anomalies` — row count spike/drop
- `elementary.freshness_anomalies` — data stopped arriving
- `elementary.null_count_anomalies` — sudden nulls

Alerts via Slack. Integrates with DataHub.

### Anomaly Detection (AI layer)
Separate from dbt tests — runs post-dbt via Airflow:
- Z-score vs 30-day rolling mean/std
- Configurable per table in `MONITOR_CONFIG`
- Alerts to Slack + DataHub

---

## GitLab CI/CD Pipeline

### Stages (9, as defined in `.gitlab-ci.yml`)
```
lint → test-unit → dbt-ci → build → deploy-uat → integration
     → pre-deploy-prod → deploy-prod → post-deploy
```

### Key behaviours
- **Slim CI**: on MR, only test `state:modified+` dbt models (not all 500)
- **OIDC auth**: GitLab → AWS via web identity token, no static keys ever
- **Lint**: SQLFluff (Trino dialect), yamllint, ruff (Python)
- **dbt test**: runs on MR against the `ci` target (Athena, `ci_staging` schema)
- **Python test**: pytest with coverage on `ai-platform/`
- **Docker build**: only on `develop` branch changes to `ai-platform/`
- **Production deploy**: manual gate — requires human approval

### Branch rules
- `main` — protected, MR only, 1 approval + CI green required
- `develop` — integration, auto-deploys to UAT
- Feature branches — `feat/`, `fix/`, `chore/` prefixes, short-lived

### dbt targets (`local/dbt/profiles.yml` — there is no `staging` target)
- `local` — DuckDB, the only target that works without AWS
- `ci` — Athena, MR pipelines (slim, defer to base state)
- `uat` — Athena, deploys on merge to `develop`
- `prod` — Athena, deploys on manual approval after merge to `main`

---

## Data Ops Team — SFTP Workflow

**Before (problem)**: Glue Notebooks — $200–500/month, idle billing, Spark overkill
**After (solution)**:
- **Ad hoc / exploration**: JupyterHub on EC2 t3.medium (~$30/month)
- **Scheduled recurring jobs**: Airflow → Lambda (15min max, simple jobs)
- **Heavy/long-running jobs**: Airflow → ECS Fargate task (Docker, no idle cost)

Standard libraries pre-installed in JupyterHub:
`boto3, pyathena, trino, pandas, polars, paramiko, pysftp, requests`

JupyterHub also has `%%ai` magic command wired to LLM assistant.

---

## Environment Variables

```bash
# AWS
AWS_REGION=ap-southeast-1
AWS_ROLE_ARN=arn:aws:iam::ACCOUNT:role/data-platform-role

# Athena
ATHENA_S3_STAGING=s3://your-bucket/athena-results/

# Trino
TRINO_HOST=trino.internal
TRINO_PORT=8080
TRINO_USER=data_platform
TRINO_CATALOG=hive

# Qdrant
QDRANT_HOST=localhost
QDRANT_PORT=6333

# AI — Ollama only, there is NO API key anywhere in this stack
OLLAMA_HOST=http://localhost:11434
LLM_MODEL=llama3.1:8b

# Alerts
SLACK_WEBHOOK_URL=https://hooks.slack.com/...
SLACK_BOT_TOKEN=xoxb-...

# DataHub
DATAHUB_GMS_URL=http://datahub.internal:8080

# AI API
AI_API_BASE=http://localhost:8000
```

---

## Local Development Environment

### Overview
Everything runs locally via Docker Compose before touching AWS.
Local replacements for AWS services:

| AWS (Production) | Local | Port |
|---|---|---|
| S3 | MinIO | 9000 (API), 9001 (UI) |
| Athena | DuckDB (via dbt-duckdb) | — |
| Glue Data Catalog | DuckDB catalog | — |
| Trino | Trino (single node) | 8081 |
| Qdrant | Qdrant | 6333 |
| Airflow | Airflow (LocalExecutor) | 8090 (host) -> 8080 (container) |
| DataHub | DataHub (Docker) | 9002 |
| RDS / source DBs | dbt seeds (CSV files in DuckDB) | — |
| Ollama LLM | Ollama (native Windows, NOT Docker) | 11434 |

### Machine Specs (Windows 11, 16GB RAM)
RAM allows most combinations but DataHub is heavy. Use profiles:

| Profile | RAM | Command | Use when |
|---|---|---|---|
| Core | ~3GB | `make up` | Daily dev, dbt, ingestion |
| Core + Trino | ~4GB | `make up-trino` | Testing queries against Trino |
| Core + AI | ~3.5GB | `make up-ai` | Testing AI API in Docker |
| DataHub only | ~4GB | `make up-datahub` (close core first) | Testing metadata catalog |

### WSL2 Memory Config
Create `C:\Users\<you>\.wslconfig`:
```ini
[wsl2]
memory=8GB
processors=4
swap=4GB
```
Then run `wsl --shutdown` in PowerShell and restart Docker Desktop.
Without this, WSL2 takes only 4GB and Docker containers run out of memory.

### First Time Setup

1. Install Ollama natively on Windows from https://ollama.com/download
2. Install Python 3.12: `winget install Python.Python.3.12`
3. Create venv: `py -3.12 -m venv .venv` then `.venv\Scripts\activate`
4. Install deps: `pip install -r ai-platform/requirements.txt dbt-core dbt-duckdb dbt-athena-community python-certifi-win32`
5. Create `.env`: `cp local\.env.example local\.env`
6. Start Docker: `cd local && docker compose -f docker-compose.core.yml up -d`
7. Pull model in PowerShell (NOT `make pull-model`): `ollama pull llama3.1:8b`
8. Run dbt: `cd dbt_project && DBT_PROFILES_DIR=../local/dbt dbt deps && dbt build --target local`

See README_MANUAL.md for the complete guide with all decisions explained.

### Daily Commands (from local/ directory)

`local/Makefile` is POSIX sh, so run it from Git Bash, not PowerShell.

```bash
make up             # start core stack (MinIO, Postgres, Qdrant, Airflow)
make down           # stop everything
make up-trino       # stops core, then starts core + Trino
make up-datahub     # DataHub only (stops core first)
make dbt-build      # dbt build, local DuckDB target
make dbt-test       # dbt test only
make dbt-docs       # serve dbt docs at :8082
make api            # start FastAPI at :8000
make streamlit      # start Streamlit at :8501
make schema-index   # index dbt manifest schemas into Qdrant
make status         # RAM usage per container
make urls           # service URLs (its Postgres line says 5432 — actually 5433)
make reset          # DESTRUCTIVE: stop + delete all volumes
```

### Tests and lint

Run pytest as a module from `ai-platform/` — there is no `conftest.py`, no `__init__.py`
and no `pytest.ini`, so plain `pytest tests/` cannot import `api.main` or `shared.clients`.

```bash
cd ai-platform
python -m pytest tests/ -m unit -v            # unit tests (no services needed)
python -m pytest tests/ -m integration -v     # needs the core stack up
python -m pytest tests/test_api.py::test_health -v   # single test

ruff check ai-platform/
sqlfluff lint dbt_project/models/ --dialect trino
yamllint dbt_project/
```

The `unit` and `integration` markers are not registered anywhere, so pytest emits
`PytestUnknownMarkWarning`. `pytest-cov`, `sqlfluff` and `yamllint` are used by
`.gitlab-ci.yml` and `make lint` but are missing from `ai-platform/requirements.txt`
— install them by hand.

### Known broken on a fresh clone (verified — fix before trusting)

These are real defects in the repo, not documentation gaps. Do not route around them
silently; fix the file named, or tell the user.

| Symptom | Cause |
|---|---|
| `make pull-model` fails | It runs `docker exec ollama ...`; there is no ollama container. Use `ollama pull llama3.1:8b` in PowerShell |
| Qdrant container shows `unhealthy` forever | Its healthcheck runs `curl` inside the image, which has no curl. The service is fine: `curl http://localhost:6333/readyz` from the host returns "all shards are ready". Nothing depends on that health state |
| `make up-ai` fails | `local/docker-compose.ai.yml` builds `ai-platform/Dockerfile`, which does not exist |
| `terraform plan` in CI fails | `terraform/` holds only `envs/*.tfvars` — no `.tf` files yet |
| `pytest tests/` cannot import `api.main` | No `conftest.py`, no `__init__.py`, no `pytest.ini` — see "Tests and lint" above |

Fixed on 2026-09-19, verified by running the stack:
- `local/Makefile` — removed the dead `ANTHROPIC_API_KEY` check (it only fired on a literal
  `sk-ant-...` in `.env`, so it never actually blocked anything)
- DuckDB path — `profiles.yml` + `clients.py` now use `DUCKDB_PATH` with a repo-root default
- `local/docker-compose.core.yml` — MinIO images repointed to `quay.io/minio/*`. The Docker
  Hub repos `minio/minio` and `minio/mc` return `pull access denied`, and one failed pull
  aborted every other image, so the whole stack came up empty
- `local/docker-compose.core.yml` — Airflow webserver published on host 8090, not 8080

### Host ports collide with other projects on this machine
This workspace runs other stacks. Seen on 2026-09-19: `basket-index-postgres` held 5433 and a
separate Airflow deployment (`04_orchestration-*`) held 8080. Check with
`docker ps -a --format "{{.Names}}|{{.Ports}}"` before blaming this project's config.

### Local Service URLs
| Service | URL | Credentials |
|---|---|---|
| MinIO Console | http://localhost:9001 | minioadmin / minioadmin |
| Airflow | http://localhost:8090 | admin / admin |
| Qdrant Dashboard | http://localhost:6333/dashboard | none |
| Trino UI | http://localhost:8081 | any username |
| FastAPI docs | http://localhost:8000/docs | none |
| Streamlit | http://localhost:8501 | none |
| dbt docs | http://localhost:8082 | none |
| DataHub | http://localhost:9002 | datahub / datahub |

### Local Folder Structure
```
local/
  docker-compose.core.yml       # MinIO, Postgres, Qdrant, Airflow
  docker-compose.trino.yml      # Trino (add-on)
  docker-compose.ai.yml         # FastAPI + Streamlit (add-on)
  docker-compose.datahub.yml    # DataHub (standalone)
  Makefile                      # all dev commands
  setup.sh                      # first-time setup script
  .env.example                  # copy to .env and fill in
  .wslconfig.example            # copy to C:\Users\<you>\.wslconfig
  postgres/
    init.sql                    # fake seed data (CRM, Finance, Ops)
  trino/
    config.properties           # single-node, memory-limited
    jvm.config                  # JVM tuned for 8GB
    catalog/
      minio.properties          # Trino -> MinIO connector
      postgresql.properties     # Trino -> Postgres connector
  dbt/
    profiles.yml                # local=DuckDB, ci/staging/prod=Athena
```

### Seed Data (dbt CSV seeds — not PostgreSQL)
Source data for local dev comes from CSV files in `dbt_project/seeds/`.
They land in DuckDB when you run `dbt build --target local`.
Seed data is disabled on uat/prod targets automatically.

- `source_crm/customers.csv` — CRM customers (SME/Enterprise/Consumer, MYR revenue)
- `source_finance/transactions.csv` — Finance transactions (payment/refund/adjustment)
- `source_ops/orders.csv` — Ops orders (5 Malaysian regions)

PostgreSQL in Docker also exists (port 5433) but is used for Airflow metadata DB,
not as a source database. Source data = seeds only in local env.

### dbt Local Target
Uses DuckDB for instant local iteration — no AWS needed.
Switch targets with `DBT_TARGET=local` in `.env`.
Same models work on all targets — only the connection changes.

### Key Difference: Local vs Production
| Behaviour | Local | Production |
|---|---|---|
| S3 operations | MinIO (localhost:9000) | AWS S3 |
| SQL engine | DuckDB (dbt) / Trino (optional) | Athena (dbt) / Trino |
| Source data | dbt CSV seeds | Airbyte → Glue Data Catalog |
| Auth | env vars | OIDC |
| Airflow executor | LocalExecutor | LocalExecutor (same) |
| LLM | Ollama native Windows (port 11434) | Ollama on EC2 (port 11434) |
| Python | 3.12, venv at .venv | 3.12 in Docker image |

---

## Conventions & Rules

### General
- Python 3.12 only (3.14 breaks dbt, 3.11 is untested here)
- All secrets via environment variables or AWS Secrets Manager — never hardcoded
- OIDC for GitLab → AWS auth — never use static IAM access keys
- All infrastructure on AWS ap-southeast-1 (Malaysia)
- Currency: MYR where relevant

### Python
- Use `ruff` for linting
- Type hints on all function signatures
- Dataclasses for structured data
- `logging` not `print` in production code
- Error handling with try/except on all external calls (S3, Trino, Athena, Qdrant, APIs)

### dbt
- Model naming: `stg_<source>__<entity>` for staging, `fct_` / `dim_` for marts
- Every model needs a description in `schema.yml`
- Incremental models preferred for large tables — avoid full refresh
- Use `dbt-codegen` for generating staging boilerplate
- Run `dbt build --select state:modified+` in CI, not `dbt build` (too slow at 500 models)

### SQL (Trino/Athena)
- Trino dialect — use `DATE()`, `date_trunc()`, `INTERVAL` syntax
- Fully qualify table names: `schema.table`
- Partition pruning: always filter on partition columns (usually `date` or `domain`)

### Docker / Infra
- Docker Compose for local dev and co-hosted services
- ECS Fargate for production containerised jobs
- Tag all AWS resources with: `Project=data-platform`, `Environment=prod/staging`

### Git
- Commit messages: `feat:`, `fix:`, `chore:`, `docs:` prefixes
- Never commit directly to `main` or `develop`
- MR descriptions must include: what changed, which tables/models affected, test results

---

## Phased Build Plan

### Phase 1 — Foundation (Month 1–2)
- [ ] S3 bucket structure + Glue crawlers
- [ ] Airflow on EC2 (Docker Compose)
- [ ] Airbyte on EC2, connect top 50 source tables
- [ ] dbt project scaffold, staging models for top 50 tables
- [ ] Run profile_tables.py on all domains — generate schema.yml drafts
- [ ] Review + merge documentation for top 50 Tier 1 tables
- [ ] GitLab CI lint + slim dbt test pipeline
- [ ] OIDC GitLab → AWS

### Phase 2 — Scale Ingestion + Transform (Month 3–4)
- [ ] Expand to 200 tables (Tier 1 + Tier 2)
- [ ] Trino cluster on EC2
- [ ] dbt marts for core business domains
- [ ] Elementary installed, Slack alerts wired
- [ ] DataHub deployed, Glue + dbt metadata ingested

### Phase 3 — AI Layer (Month 5–6)
- [ ] Qdrant on EC2
- [ ] Schema indexer Airflow DAG (Glue → Qdrant)
- [ ] Text-to-SQL FastAPI endpoint
- [ ] RAG pipeline (document ingestion + query)
- [ ] Streamlit UI deployed internally
- [ ] JupyterHub with `%%ai` magic

### Phase 4 — Full 500 Tables + Hardening (Month 7–8)
- [ ] Remaining 300 tables onboarded
- [ ] Anomaly detection DAG live
- [ ] LLM assistant SFTP script gen in production
- [ ] Full dbt test coverage (Tier 1 all 500, Tier 2 top 30)
- [ ] Production deploy gate in GitLab CI
- [ ] DataHub lineage complete

---

## Key Packages / Versions

```txt
# dbt
dbt-core>=1.8.0
dbt-athena-community>=1.8.0
dbt-utils>=1.0.0
dbt-codegen>=0.12.0
elementary-data>=0.13.0

# AI platform
llama-index==0.10.40
llama-index-vector-stores-qdrant
llama-index-llms-ollama
llama-index-embeddings-huggingface
ollama>=0.2.0
qdrant-client>=1.9.0
sentence-transformers>=2.7.0

# Data
trino>=0.328.0
pyathena>=3.0.0
boto3>=1.34.0
pandas>=2.0.0
polars>=0.20.0

# API / UI
fastapi>=0.111.0
uvicorn>=0.30.0
streamlit>=1.35.0

# Quality
pyod>=1.1.3
sqlfluff>=3.0.0
ruff>=0.4.0

# Ops
paramiko>=3.4.0
slack-sdk>=3.27.0
apache-airflow>=2.9.0
python-dotenv>=1.0.0
```

---

## Data Understanding & Documentation Strategy

### Why This Matters
This is institutional memory that the AI consumes. The better the context prepared in advance,
the faster and more accurately the AI can route to the right table, generate correct SQL,
answer analyst questions, and detect meaningful anomalies.

Without docs, the AI sees `tbl_trx_hdr_dtl` and guesses.
With docs, the AI knows it is a payment transaction header, PK is `trx_id`,
amounts are in MYR, links to customer via `cust_id`.

### Three Layers of Context

```
Layer 1 — Structural (what exists)
  Glue Catalog: table names, column names, data types
  Auto-captured. No manual work needed.

Layer 2 — Semantic (what it means)      ← the critical layer
  dbt schema.yml: descriptions, meta fields, business rules
  Bootstrapped by Claude API, reviewed by humans.
  Stored in GitLab, flows automatically everywhere else.

Layer 3 — Behavioural (how it behaves)
  dbt tests + Elementary: freshness, volume, nulls, ranges
  Tells the AI what "normal" looks like per table.
```

### Single Source of Truth — dbt schema.yml

All documentation lives in `dbt schema.yml` in GitLab. It flows automatically to:
- **DataHub** — human search, lineage, ownership tagging
- **Qdrant** — AI Text-to-SQL schema routing (richer context = better SQL)
- **dbt docs** — auto-generated HTML documentation site
- **Elementary** — test and monitoring context

Never document the same thing in two places. If it is in `schema.yml`, it flows everywhere.

### Bootstrap Process — AI-Assisted at Scale

Starting from zero with 500 tables. Use `scripts/profile_tables.py` to auto-generate
first-draft descriptions using Claude API + Glue schema + Athena sample rows.

Estimated cost: $2–5 in Claude API for all 500 tables. Run once per domain.

```
Run profile_tables.py on a domain
      ↓
Claude reads: table name + column names/types + 5 sample rows
      ↓
Claude outputs: table description + per-column descriptions as JSON
      ↓
Script writes: dbt schema.yml draft to models/staging/<domain>/
      ↓
Human reviews MR → edits any wrong assumptions → merges
      ↓
CI runs → DataHub updated → Qdrant reindexed
```

Script location: `scripts/profile_tables.py`

### Required meta Fields on Every Model

Every model in `schema.yml` must have these `meta` fields.
Used by DataHub for tagging and by the AI layer for context:

```yaml
meta:
  owner: "data-engineering"        # team responsible
  domain: "crm"                    # crm | finance | ops | marketing
  tier: 1                          # 1=critical, 2=important, 3=reference
  pii: false                       # contains personally identifiable info?
  source_system: "salesforce"      # original upstream system
  update_frequency: "daily"        # realtime | hourly | daily | weekly
  primary_key: "customer_id"       # explicit PK — critical for AI layer
```

### What a Complete schema.yml Entry Looks Like

```yaml
- name: stg_crm__customers
  description: >
    One row per customer registered in the CRM system.
    Source: Salesforce CRM, synced daily via Airbyte.
    Use as the master customer reference — join to transactions via customer_id.
    Do not use raw_crm.customers directly — this model handles type casting and deduplication.
  meta:
    owner: "data-engineering"
    domain: "crm"
    tier: 1
    pii: true
    source_system: "salesforce"
    update_frequency: "daily"
    primary_key: "customer_id"
  columns:
    - name: customer_id
      description: "Unique customer identifier. Natural key from Salesforce. Never null."
      tests:
        - unique
        - not_null
    - name: customer_segment
      description: "Business segment. Values: SME, Enterprise, Consumer. Assigned at onboarding."
      tests:
        - accepted_values:
            values: ["SME", "Enterprise", "Consumer"]
    - name: revenue_myr
      description: "Total lifetime revenue from this customer in Malaysian Ringgit (MYR)."
      tests:
        - dbt_utils.accepted_range:
            min_value: 0
```

### How Documentation Feeds the AI Layer

The Text-to-SQL schema router embeds full context per table — not just column names.
Better descriptions = more accurate table routing = better generated SQL.

What gets embedded into Qdrant per table:
```
Table: curated.crm.stg_crm__customers
Description: One row per customer... (full description)
Domain: crm
Primary key: customer_id
Update frequency: daily
Columns: customer_id (unique customer identifier), email (PII), 
         customer_segment (SME/Enterprise/Consumer), revenue_myr (MYR)
```

Without this context, Text-to-SQL might match "revenue" to 3 different tables.
With it, the AI routes precisely.

### Documentation Quality Rules (enforced in CI)

- No model merges to `develop` without a `description` field
- No column that is a PK or FK merges without a `description`
- No model merges without all required `meta` fields
- Enforced via `dbt parse` + yamllint check in `.gitlab-ci.yml`

### Review Checklist When Reviewing AI-Generated Drafts

When reviewing `profile_tables.py` output before merging, ask:
- What business question does this table answer?
- What would a new analyst get wrong about it?
- Are there trap columns? (e.g. `status` has 12 values but only 3 are active)
- Are there joins that always go together? Document them in the description.
- Are amounts in MYR or another currency? State explicitly.
- Is this table safe for BI dashboards or does it contain PII?

Put those answers directly into the `description` field.

### DataHub Ingestion Config

After every dbt run, Airflow triggers DataHub ingestion via `datahub_ingestion.yml`.
This syncs all descriptions, meta tags, and lineage automatically.

Key mappings from dbt meta → DataHub:
- `owner` → DataHub ownership (Group)
- `domain` → DataHub domain tag
- `pii: true` → DataHub "PII" tag
- `tier: 1` → DataHub "Tier1-Critical" tag

### Ongoing Governance — Keeping Docs Fresh

Documentation decays without a process. Two automated checks keep it alive:

1. **New table detection**: Airflow DAG checks nightly for Glue tables with no
   `schema.yml` entry → opens a GitLab issue automatically assigned to `owner`

2. **Staleness check**: If a table's `update_frequency` is `daily` but Elementary
   reports no new rows in 2+ days → Slack alert includes a reminder to check
   if the table description is still accurate

### Documentation Priority Order

```
Week 1:  Run profile_tables.py on all domains
         Review + merge top 50 critical (Tier 1) tables
Week 2:  Review next 150 Tier 2 tables by domain owners
Week 3:  Remaining 300 — AI-generated drafts are good enough to ship
Ongoing: New tables must have reviewed descriptions before merging to develop
```

### Compounding Value Over Time

```
Month 1:  50 tables documented
          → Text-to-SQL works for core queries
          → Analysts trust AI for known domains

Month 3:  200 tables documented
          → AI answers cross-domain questions correctly
          → Data Ops generates SFTP scripts without hand-holding

Month 6:  500 tables documented + tested
          → AI rarely generates wrong SQL
          → New engineers onboard in days not weeks
          → DataHub is the company-wide reference for all data
```

---

## What NOT to Do (Critical — Do Not Violate)

- **No Glue Notebooks** — too expensive for Data Ops team, use JupyterHub
- **No MWAA** — $300/month, self-hosted Airflow is $15/month
- **No always-on Glue crawlers** — schedule them, split by domain
- **No static IAM keys** — OIDC only
- **No full dbt build in CI** — use `state:modified+` slim CI
- **No dumping all 500 schemas into LLM** — use Qdrant schema routing
- **No Spark (EMR/Glue) for simple SFTP jobs** — Lambda or Fargate
- **No separate EC2 for every service** — co-host on r5.xlarge where possible
- **No undocumented models merging to develop** — description + meta fields are mandatory
- **No documenting outside dbt schema.yml** — not Confluence, not spreadsheets, not Notion
- **No manually writing 500 schema.yml files** — use profile_tables.py to bootstrap
- **No Ollama in Docker locally** — install natively on Windows (corporate TLS proxy blocks Docker registry)
- **No Python 3.14** — use 3.12 (3.14 removed distutils, breaks dbt)
- **No `qdrant_client.search()`** — it was removed in v1.17, use `query_points()` only
- **No hardcoding `localhost` for Ollama in container code** — use `OLLAMA_HOST` env var which is `host.docker.internal:11434`
