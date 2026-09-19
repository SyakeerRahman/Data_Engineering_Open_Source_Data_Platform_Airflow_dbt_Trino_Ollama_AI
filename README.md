# Data Platform

![Open source data platform: Airbyte to S3 to dbt to Trino to Qdrant, orchestrated by Airflow, answered by a local Ollama LLM](docs/assets/data-engineering-dbt-qdrant.png)

Production-grade AWS data lake with an AI layer on top.
Built for a small data engineering team in Malaysia (~1TB, 500 source tables, under $500/month).

---

## What This Does

Ingests data from MySQL, PostgreSQL, MSSQL, REST APIs, and flat files → cleans and transforms it → serves it through a query layer → puts AI on top so analysts can ask questions in plain English.

```mermaid
flowchart LR
    subgraph SRC["Sources"]
        mysql[MySQL]
        pg[PostgreSQL]
        mssql[MSSQL]
        apis[REST APIs]
    end

    subgraph INGEST["Ingest"]
        airbyte[Airbyte OSS]
        dms[AWS DMS]
    end

    subgraph STORE["S3 Storage"]
        raw["raw/\n(as-is)"]
        curated["curated/\n(clean, typed)"]
    end

    subgraph TRANSFORM["Transform"]
        dbt["dbt Core\n(500 models)"]
        glue["Glue Catalog\n(schema registry)"]
    end

    subgraph QUERY["Query"]
        trino["Trino\n(primary)"]
        athena["Athena\n(fallback)"]
    end

    subgraph AI["AI Layer  •  FastAPI :8000"]
        qdrant["Qdrant\n(vector store)"]
        ollama["Ollama LLM\n(llama3.2:3b)"]
        t2s["Text-to-SQL"]
        rag["RAG"]
        anomaly["Anomaly\nDetection"]
    end

    subgraph CONSUME["Consume"]
        streamlit["Streamlit UI"]
        bi["BI Tools\n(QuickSight)"]
        jupyter["JupyterHub"]
        sftp["SFTP partners"]
    end

    SRC --> INGEST --> raw --> dbt --> curated
    dbt --> glue
    curated --> trino
    curated --> athena
    glue --> qdrant
    trino --> t2s
    trino --> anomaly
    qdrant --> t2s
    qdrant --> rag
    ollama --> t2s
    ollama --> rag
    t2s --> streamlit
    rag --> streamlit
    anomaly --> streamlit
    streamlit --> CONSUME
    trino --> bi
    trino --> jupyter
```

> Full detailed diagrams (text-to-SQL flow, CI/CD pipeline, LOCAL vs PROD environment) → [docs/architecture.md](docs/architecture.md)

### Four AI Capabilities

| Capability | What it does |
|---|---|
| Text-to-SQL | Ask a question in English → SQL generated → run on DuckDB/Trino → results |
| RAG | Chat with internal documents and data dictionaries stored in MinIO/S3 |
| Anomaly Detection | Z-score checks after every dbt run, Slack alerts for spikes and drops |
| LLM Assistant | Code gen, SQL explain, SFTP script generation via Streamlit + JupyterHub |

---

## Tech Stack

| Layer | Tool |
|---|---|
| Storage | S3 + Glue Data Catalog (MinIO locally) |
| Ingestion | Airbyte OSS, AWS DMS, Python/boto3 |
| Transform | dbt Core + DuckDB (local) / Athena (UAT/PROD) |
| Query | Trino (primary), Athena (fallback), DuckDB (local dev) |
| Vector DB | Qdrant |
| Orchestration | Airflow |
| Metadata | DataHub |
| LLM | Ollama (llama3.2:3b locally, native Windows — no Docker, no API key) |
| Embeddings | sentence-transformers/all-MiniLM-L6-v2 |
| API | FastAPI |
| UI | Streamlit + JupyterHub |
| IaC | Terraform |
| CI/CD | GitLab CI + OIDC (no static IAM keys) |
| Cloud | AWS ap-southeast-1 (Malaysia) |
| Language | Python 3.12 |

---

## Environments

| | LOCAL | UAT | PROD |
|---|---|---|---|
| AWS | None | ap-southeast-1 | ap-southeast-1 |
| SQL engine | DuckDB | Athena | Athena |
| S3 | MinIO (Docker) | s3://data-platform-uat | s3://data-platform-prod |
| Source data | CSV seeds (dbt) | Airbyte → Glue | Airbyte → Glue |
| LLM | Ollama (native Windows) | Ollama (EC2) | Ollama (EC2) |
| Deploy trigger | `docker compose up` | Merge to `develop` | Merge to `main` + manual click |
| Cost | ~$0 | ~$145/month | ~$590/month |

---

## Quick Start (Local)

**Prerequisites:** Docker Desktop running, 16GB RAM, WSL2, Python 3.12, Git

**Step 1 — Install Ollama natively on Windows (not Docker)**

Download from https://ollama.com/download and install.
Verify: `ollama list` in PowerShell.

> Ollama runs natively because corporate TLS proxies block Docker pulls.
> Native Ollama uses the Windows certificate store and works on any network.

**Step 2 — Create Python 3.12 virtual environment**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
```

> Python 3.14 does not work — dbt uses `distutils` which was removed in 3.14.

**Step 3 — Install dependencies**

```powershell
pip install -r ai-platform/requirements.txt
pip install dbt-core dbt-duckdb dbt-athena-community python-certifi-win32
```

> `python-certifi-win32` fixes SSL errors on corporate networks.

**Step 4 — Create env file**

```powershell
cp local\.env.example local\.env
```

No API key needed. Defaults work as-is.

**Step 5 — Start Docker stack**

```powershell
cd local
docker compose -f docker-compose.core.yml up -d
```

Wait ~60 seconds for Airflow to initialise.

**Step 6 — Download the LLM model (one time)**

```powershell
ollama pull llama3.2:3b
```

> Uses ~2GB RAM. For better quality (needs ~5GB free RAM): `ollama pull llama3.1:8b`
> then set `LLM_MODEL=llama3.1:8b` in `local/.env`.

**Step 7 — Run dbt**

```powershell
cd dbt_project
$env:DBT_PROFILES_DIR = "..\local\dbt"
dbt deps
dbt build --target local
```

> `dbt deps` installs dbt-utils from GitHub (not the dbt Hub) due to corporate SSL.

**Step 8 — Index schemas and start the AI layer**

```powershell
# Generate manifest
dbt compile --target local

# Index into Qdrant
cd ..\ai-platform
python -c "from text_to_sql.engine import SchemaIndexer; SchemaIndexer().reindex_all()"

# Start FastAPI (in one terminal)
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

# Start Streamlit (in another terminal)
streamlit run llm_assistant/streamlit_app.py
```

---

## Service URLs

| Service | URL | Login |
|---|---|---|
| Airflow | http://localhost:8080 | admin / admin |
| MinIO Console | http://localhost:9001 | minioadmin / minioadmin |
| Qdrant | http://localhost:6333/dashboard | — |
| FastAPI docs | http://localhost:8000/docs | — |
| Streamlit | http://localhost:8501 | — |
| Trino UI (if started) | http://localhost:8081 | any |

---

## Repository Structure

```
dw_1/
├── dbt_project/              # dbt models (staging → intermediate → marts)
│   ├── models/
│   │   ├── staging/          # 1 model per source table (crm, finance, ops)
│   │   ├── intermediate/     # joins and business logic
│   │   └── marts/            # final serving layer
│   ├── seeds/                # CSV source data for local dev (replaces real DBs)
│   ├── macros/
│   │   └── generate_schema_name.sql  # prevents schema name prefixing in DuckDB
│   └── packages.yml          # dbt-utils from GitHub (not hub.getdbt.com)
│
├── ai-platform/
│   ├── shared/clients.py     # all service clients (S3, Qdrant, Ollama, DuckDB/Trino)
│   ├── text_to_sql/engine.py # schema routing + SQL generation
│   ├── rag/engine.py         # document ingestion + retrieval
│   ├── anomaly/
│   │   ├── dag_anomaly_detection.py  # Z-score checks, Slack alerts
│   │   └── dag_schema_index.py       # nightly dbt manifest → Qdrant reindex
│   ├── llm_assistant/
│   │   ├── assistant.py       # multi-turn chat session
│   │   └── streamlit_app.py  # 4-tab Streamlit UI
│   ├── api/main.py           # FastAPI entry point
│   ├── tests/                # pytest unit + integration tests
│   └── requirements.txt
│
├── local/                    # local dev environment
│   ├── docker-compose.core.yml    # MinIO, PostgreSQL (port 5433), Qdrant, Airflow
│   ├── docker-compose.trino.yml   # Trino (add-on, +1GB RAM)
│   ├── docker-compose.ai.yml      # FastAPI + Streamlit (add-on)
│   ├── docker-compose.datahub.yml # DataHub (standalone, needs 4GB alone)
│   ├── Makefile                   # all dev commands
│   ├── dbt/profiles.yml           # local=DuckDB, uat/prod=Athena
│   ├── postgres/init.sql          # seed data (CRM, Finance, Ops)
│   └── trino/                     # Trino config
│
├── scripts/
│   ├── profile_tables.py     # bootstrap schema.yml from Glue + Ollama (500-table tool)
│   └── check_undocumented.py # find tables missing schema.yml
│
├── terraform/
│   └── envs/
│       ├── uat.tfvars
│       └── prod.tfvars
│
├── docs/
│   ├── environment-strategy.md   # LOCAL/UAT/PROD full decision reference
│   ├── getting-started.md        # short developer onboarding
│   └── sql-compat.md             # DuckDB vs Athena SQL differences
│
├── .gitlab-ci.yml            # 9-stage CI/CD pipeline (OIDC auth, slim CI)
├── CLAUDE.md                 # full architecture reference (AI context)
└── README_MANUAL.md          # complete step-by-step build manual with all decisions explained
```

---

## Build Phases

| Phase | Scope | Target |
|---|---|---|
| 1 — Foundation | S3, Airflow, Airbyte, top 50 tables, GitLab CI | Month 1–2 |
| 2 — Scale | 200 tables, Trino, DataHub, Elementary | Month 3–4 |
| 3 — AI Layer | Qdrant, Text-to-SQL, RAG, Streamlit | Month 5–6 |
| 4 — Full 500 Tables | All tables, anomaly detection, hardening | Month 7–8 |

---

## Key Rules

- **No static IAM keys** — OIDC only (GitLab → AWS)
- **No full dbt build in CI** — always `state:modified+`
- **No undocumented models to `develop`** — description + meta fields required
- **No Spark/Glue Notebooks for SFTP jobs** — Lambda or Fargate
- **No dumping 500 schemas into LLM** — Qdrant schema routing only
- **One source of truth for docs** — `schema.yml` in dbt, flows to DataHub + Qdrant + dbt docs
- **No Ollama in Docker** — install natively on Windows (corporate TLS proxy issue)
- **Python 3.12 only** — 3.14 breaks dbt, 3.11 works but 3.12 is what is tested

> For the complete step-by-step build manual including all decisions explained, all errors encountered, and UAT/PROD setup: see [README_MANUAL.md](README_MANUAL.md)
