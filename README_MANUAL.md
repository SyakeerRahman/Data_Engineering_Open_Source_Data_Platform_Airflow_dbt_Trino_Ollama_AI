# Build Manual — Complete Step by Step from Scratch

This document records exactly how this platform was built, why each decision was made,
and every error that was hit so you can rebuild it from zero without guessing.

Read this when:
- Onboarding a new engineer
- Rebuilding on a new machine
- Troubleshooting something broken
- You forgot why something is the way it is

---

## Table of Contents

1. [Architecture Overview — What We're Building and Why](#1-architecture-overview)
2. [Machine Prerequisites](#2-machine-prerequisites)
3. [Install Ollama (LLM) Natively on Windows](#3-install-ollama-natively-on-windows)
4. [Install Python 3.12 (Not 3.11, Not 3.14)](#4-install-python-312)
5. [Create the Python Virtual Environment](#5-create-the-python-virtual-environment)
6. [Install Python Dependencies](#6-install-python-dependencies)
7. [Clone the Repository](#7-clone-the-repository)
8. [Create the Local .env File](#8-create-the-local-env-file)
9. [Start the Docker Stack](#9-start-the-docker-stack)
10. [Download the LLM Model](#10-download-the-llm-model)
11. [Set Up dbt — First Run](#11-set-up-dbt--first-run)
12. [Run the AI Layer Locally](#12-run-the-ai-layer-locally)
13. [Daily Development Workflow](#13-daily-development-workflow)
14. [Adding New dbt Models](#14-adding-new-dbt-models)
15. [Bootstrapping 500 Table Documentation](#15-bootstrapping-500-table-documentation)
16. [GitLab CI/CD Setup](#16-gitlab-cicd-setup)
17. [AWS Setup (One Time)](#17-aws-setup-one-time)
18. [UAT Environment — First Time](#18-uat-environment--first-time)
19. [PROD Environment — First Time](#19-prod-environment--first-time)
20. [Promoting Code: LOCAL → UAT → PROD](#20-promoting-code-local--uat--prod)
21. [Known Errors and How to Fix Them](#21-known-errors-and-how-to-fix-them)

---

## 1. Architecture Overview

Before touching any code, understand what we are building and why each piece exists.

See [docs/architecture.md](docs/architecture.md) for all rendered diagrams:
- Full pipeline end-to-end
- Text-to-SQL query flow (sequence diagram)
- RAG document flow
- Anomaly detection flow
- CI/CD pipeline flow
- LOCAL vs UAT vs PROD environment comparison
- Why Qdrant schema routing works (and why naive full-context doesn't)

### The full pipeline

```
Source DBs (MySQL, PostgreSQL, MSSQL)
  ↓  Airbyte OSS syncs tables to S3
S3 raw/ (Parquet)
  ↓  dbt transforms and documents (500 models)
S3 curated/ (clean, typed, partitioned)
  ↓  Glue Data Catalog (schema registry)
  ↓  Trino queries across everything
Query Layer
  ↓  AI layer (FastAPI :8000)
    ├── Text-to-SQL  (Qdrant routing → LLM → SQL → Trino)
    ├── RAG          (Qdrant chunks → LLM → answer)
    ├── Anomaly      (Z-score post-dbt → Slack)
    └── Assistant    (multi-turn chat, SFTP scripts)
  ↓
Streamlit UI  ·  JupyterHub  ·  BI Tools  ·  SFTP partners
```

### Why each tool was chosen

**dbt Core** (not Glue Notebooks, not custom Python ETL)
: SQL-native transformations. Every model is version-controlled, testable, and auto-documented.
  500 tables can be generated with `dbt-codegen`, not written by hand.

**Trino** (not Athena as primary engine)
: Athena charges $5/TB scanned. Trino costs only the EC2 instances (~$150/month)
  and can federate queries across S3, RDS, and PostgreSQL in the same SQL statement.

**Qdrant** (vector database)
: We have 500 tables. We cannot put all 500 schemas into an LLM prompt — that is too many
  tokens and the LLM gets confused. Instead we embed each table's schema as a vector,
  embed the user's question, and retrieve only the top-5 most relevant tables.
  That is how text-to-SQL works accurately at scale.

**Ollama** (local LLM, not OpenAI or Anthropic API)
: Free, runs locally, no API key needed. Works on CPU. Slower than API but $0/month.
  For UAT/PROD, Ollama still runs on EC2 — same zero marginal cost per query.

**DuckDB** (local SQL engine for dbt)
: Athena does not run locally — it is an AWS service. DuckDB is a local file-based SQL
  engine that understands the same SQL dialect well enough for development.
  dbt-duckdb is the adapter. Same models run on DuckDB locally and Athena in UAT/PROD
  without any code changes.

**Seeds (CSV files)** (local source data, not live PostgreSQL)
: Source databases (MySQL, MSSQL) don't exist locally. We use dbt seeds — CSV files
  committed to the repo — as the local stand-in for raw source data.
  In UAT/PROD, Airbyte syncs the real tables to S3 and Glue picks them up.

**MinIO** (local S3 replacement)
: S3 operations need to work locally without an AWS account. MinIO is S3-compatible —
  same boto3 code works against both. Just point `MINIO_ENDPOINT` at localhost.

**Airflow** (not MWAA, not Prefect)
: MWAA costs $300/month. Self-hosted Airflow on a t3.small is $15/month.
  We co-host Airflow with other services using Docker Compose.

**OIDC** (not static IAM keys)
: GitLab → AWS authentication uses OpenID Connect. GitLab issues a short-lived JWT,
  AWS validates it. No static keys to rotate, no keys to leak, no IAM user accounts.

---

## 2. Machine Prerequisites

### What you need

- Windows 11 (this platform was built and tested on Windows 11 Pro)
- 16GB RAM (8GB will work but is tight — never run all services at once)
- Docker Desktop with WSL2 backend
- Git

### Configure WSL2 memory

WSL2 by default takes only 4GB of your RAM for Linux workloads.
Docker runs inside WSL2, so without this config, all your containers share 4GB total.

Create the file `C:\Users\<your-username>\.wslconfig`:

```ini
[wsl2]
memory=8GB
processors=4
swap=4GB
```

Replace `8GB` with half your physical RAM.
Then in PowerShell:

```powershell
wsl --shutdown
```

Restart Docker Desktop after WSL2 restarts.

**Why this matters:** Without it, containers hit OOM (out of memory) errors,
Airflow crashes, and Ollama refuses to load models.

### Configure Docker Desktop

1. Open Docker Desktop → Settings → Resources → WSL Integration
2. Enable integration with your WSL2 distro (Ubuntu or whatever you have)
3. Settings → Resources → Memory: set to 6–8 GB
4. Apply and restart

### Verify Docker is working

In PowerShell:

```powershell
docker info
docker compose version
```

Both should return output without errors.
`docker compose version` should show v2.x — we do not use the old `docker-compose` (v1).

---

## 3. Install Ollama Natively on Windows

**Do not run Ollama in Docker.** Here is why:

On corporate networks, Docker pulls go through a TLS-intercepting proxy.
The proxy replaces the TLS certificate. Ollama inside Docker does not trust
the corporate certificate authority, so `ollama pull` fails with a TLS error.

Ollama installed natively on Windows uses the Windows certificate store,
which already trusts the corporate CA. The pull works.

### Install Ollama

Go to [https://ollama.com/download](https://ollama.com/download) and download the Windows installer.
Run the installer. Ollama installs as a Windows service that starts automatically.

Verify it is running:

```powershell
ollama list
```

Should return an empty list (no models yet) without any error.

### How Docker containers reach native Ollama

Docker containers cannot access `localhost` — that refers to the container itself.
To reach a service on the Windows host, containers use the special hostname
`host.docker.internal`.

That is why in `.env`:

```
OLLAMA_HOST=http://host.docker.internal:11434
```

And why the `ai-platform/shared/clients.py` reads `OLLAMA_HOST` from the environment
instead of hardcoding `localhost`.

---

## 4. Install Python 3.12

**Do not use Python 3.14 (the default from python.org at the time of writing).**
Here is why: dbt-core uses `distutils`, which was removed in Python 3.14.
The install will appear to work but dbt commands will crash immediately.

We need Python 3.12 specifically.

### Install Python 3.12 via winget

In PowerShell:

```powershell
winget install Python.Python.3.12
```

This installs Python 3.12 alongside any other Python version.
It does NOT replace or remove Python 3.14.

Verify:

```powershell
py -3.12 --version
```

Should print `Python 3.12.x`.

**Note:** `winget` does not ask for confirmation. It installs immediately.
It does not remove any existing Python installations.

---

## 5. Create the Python Virtual Environment

We use a virtual environment to isolate all project dependencies from the system Python.
This means you can install old or pinned versions without breaking anything else.

From the project root in PowerShell:

```powershell
cd C:\Users\<you>\projects\dw_1
py -3.12 -m venv .venv
```

Activate it:

```powershell
.venv\Scripts\activate
```

Your terminal prompt should now show `(.venv)`.

**Always activate the venv before running any Python or dbt commands.**
If you open a new terminal, you need to activate again.

To deactivate when done:

```powershell
deactivate
```

---

## 6. Install Python Dependencies

With the venv activated:

```powershell
# AI platform dependencies
pip install -r ai-platform/requirements.txt

# dbt and its adapters
pip install dbt-core dbt-duckdb dbt-athena-community

# Fix for corporate SSL certificate issues
pip install python-certifi-win32

# Code quality tools
pip install sqlfluff ruff yamllint pytest
```

**Why `python-certifi-win32`?**
This package patches Python's SSL context to use the Windows certificate store.
Without it, `dbt deps` fails with an SSL error when it tries to reach
`hub.getdbt.com` through the corporate TLS proxy.
With it, Python trusts the corporate CA and the connection succeeds.

Verify dbt is installed:

```powershell
dbt --version
```

---

## 7. Clone the Repository

```powershell
git clone <your-gitlab-repo-url>
cd dw_1
```

If you are on a corporate network and `git clone` fails with a certificate error:

```powershell
git config --global http.sslBackend schannel
```

This tells Git to use the Windows certificate store instead of its bundled CA bundle.

---

## 8. Create the Local .env File

```powershell
cp local\.env.example local\.env
```

Open `local\.env` in a text editor. The defaults are pre-filled for a local Docker setup.
The only values you need to change are:

- `SLACK_WEBHOOK_URL` — leave blank locally, alerts are skipped when empty
- `OLLAMA_HOST` — must be `http://host.docker.internal:11434` (already set in the example)
- `LLM_MODEL` — set to `llama3.2:3b` (fast, 2GB) or a larger model if you have RAM

### Why POSTGRES_PORT is 5433, not 5432

The PostgreSQL Docker container maps `5433:5432`.
This is because Windows often has a native PostgreSQL installation that already
uses port 5432. Docker cannot bind to a port already in use.
Mapping to 5433 on the host avoids the conflict.

The `.env` has `POSTGRES_PORT=5433` to match.

### Why OLLAMA_HOST uses host.docker.internal

Ollama runs natively on Windows, not in Docker.
`host.docker.internal` is Docker's built-in DNS name that resolves to
the Windows host's IP address from inside any container.
This is the standard way for containers to call a service on the host.

---

## 9. Start the Docker Stack

The local stack has four Docker Compose files, used in different combinations
depending on what you are working on.

### What each file does

| File | Services | RAM | Use when |
|---|---|---|---|
| `docker-compose.core.yml` | MinIO, PostgreSQL, Qdrant, Airflow | ~3GB | Always — daily dev |
| `docker-compose.trino.yml` | Trino (add-on) | +1GB | Testing SQL queries against Trino |
| `docker-compose.ai.yml` | FastAPI, Streamlit (add-on) | +0.5GB | Testing the AI API |
| `docker-compose.datahub.yml` | DataHub | ~4GB standalone | Testing metadata catalog |

**Never run core + Trino + DataHub at the same time** on 16GB RAM.
DataHub alone needs ~4GB.

### Start for the first time

From the `local/` directory:

```powershell
cd local
docker compose -f docker-compose.core.yml up -d
```

Or use the Makefile (from the `local/` directory):

```bash
make up
```

Wait about 60 seconds for Airflow to finish its database migration on first start.

### Verify all containers are running

```powershell
docker ps
```

Expected output — all should show `Up` or `Up (healthy)`:

```
NAMES                    STATUS
airflow-webserver        Up (healthy)
airflow-scheduler        Up
airflow-init             Exited (0)   ← normal — init runs once then exits
postgres-airflow-init    Exited (0)   ← normal — init runs once then exits
postgres                 Up (healthy)
qdrant                   Up (healthy)
minio-init               Exited (0)   ← normal — creates buckets then exits
minio                    Up (healthy)
```

If `airflow-webserver` shows `health: starting` — wait 30 more seconds.
Airflow does a database migration on first start that takes about 90 seconds total.

### Service URLs once running

| Service | URL | Login |
|---|---|---|
| Airflow | http://localhost:8080 | admin / admin |
| MinIO Console | http://localhost:9001 | minioadmin / minioadmin |
| Qdrant Dashboard | http://localhost:6333/dashboard | — |
| Trino UI (if started) | http://localhost:8081 | any username |
| FastAPI docs (if started) | http://localhost:8000/docs | — |
| Streamlit (if started) | http://localhost:8501 | — |

### What the containers actually do

**MinIO** — S3-compatible object store. Same API as AWS S3.
The `minio-init` container creates the buckets (`raw/`, `staging/`, `curated/`) automatically
on first startup, then exits.

**PostgreSQL (port 5433)** — Serves two purposes:
1. Source database — `source_db` with `source_crm`, `source_finance`, `source_ops` schemas
   loaded from `local/postgres/init.sql`. This is real seed data (fake but realistic).
2. Airflow metadata database — Airflow stores its DAG runs, task logs here.

**Qdrant** — Vector database. Stores table schema embeddings for text-to-SQL routing
and document chunk embeddings for RAG (Chat with Docs).

**Airflow** — Three containers:
- `airflow-init` — runs `airflow db migrate` once, creates the admin user, then exits
- `airflow-webserver` — the web UI at :8080
- `airflow-scheduler` — watches for DAGs to run

---

## 10. Download the LLM Model

Ollama is running on Windows natively. To download a model, open a new PowerShell
(no need to be in the project directory):

```powershell
ollama pull llama3.2:3b
```

**Why `llama3.2:3b` and not `llama3.1:8b`?**

`llama3.1:8b` requires ~5GB of RAM to load. If you have other things running,
you may not have 5GB free even on a 16GB machine.
`llama3.2:3b` requires ~2GB and is faster.

If you have plenty of free RAM, you can try a larger model:

```powershell
ollama pull llama3.1:8b
```

Then update `LLM_MODEL=llama3.1:8b` in `local/.env` and restart the FastAPI server.

To see what models are available locally:

```powershell
ollama list
```

**How to check if Ollama is working from Python:**

```powershell
# With venv activated, from project root
cd ai-platform
python -c "import ollama; c = ollama.Client(host='http://localhost:11434'); print(c.list())"
```

Should print a list containing your downloaded model.

---

## 11. Set Up dbt — First Run

### Understand what dbt does locally

In production, dbt runs against Athena and writes results to S3/Glue.
Locally, we use DuckDB — a local file-based SQL engine.
DuckDB creates a single `.duckdb` file that acts as the entire database.

The DuckDB file is at:
```
C:\Users\<you>\projects\dw_1\data_platform_local.duckdb
```

This path is hardcoded in `local/dbt/profiles.yml` because DuckDB needs an absolute path.
**If you are rebuilding on a different machine, update this path.**

### Install dbt packages

From the `dbt_project/` directory:

```powershell
cd dbt_project
$env:DBT_PROFILES_DIR = "..\local\dbt"
dbt deps
```

**Why do we install packages from GitHub instead of the dbt Hub?**

`packages.yml` references:
```yaml
packages:
  - git: "https://github.com/dbt-labs/dbt-utils.git"
    revision: "1.3.0"
```

The normal way is:
```yaml
packages:
  - package: dbt-labs/dbt_utils
    version: 1.3.0
```

On corporate networks, `hub.getdbt.com` (dbt's package registry) goes through
the TLS-intercepting proxy. The dbt Hub uses its own certificate which the proxy
replaces. dbt's SSL validation then fails.

GitHub also goes through the proxy, but `python-certifi-win32` makes Python
trust the corporate CA, and dbt deps via GitHub works.

This is a corporate network workaround. If you're on a clean network without
TLS inspection, you can change back to the standard `package:` format.

### Run dbt for the first time

From `dbt_project/` with `DBT_PROFILES_DIR` set:

```powershell
dbt build --target local
```

Or set the environment variable inline (PowerShell):

```powershell
$env:DBT_PROFILES_DIR = "$pwd\..\local\dbt"; dbt build --target local
```

From Git Bash or WSL:

```bash
cd dbt_project
DBT_PROFILES_DIR=../local/dbt dbt build --target local
```

**What `dbt build` does:**
1. Loads CSV seeds from `dbt_project/seeds/` into DuckDB (source data)
2. Runs all staging models as views (SQL is executed, results stored in DuckDB)
3. Runs all tests (unique, not_null, accepted_values, etc.)

Expected output ends with something like:
```
Completed successfully
Done. PASS=12 WARN=0 ERROR=0 SKIP=0 TOTAL=12
```

### Why seeds and not real source databases?

In production, Airbyte syncs MySQL/MSSQL/PostgreSQL tables to S3.
Glue crawls S3 and exposes them in the Glue Data Catalog.
Athena queries them via the catalog.

Locally, none of that exists. We use dbt seeds — CSV files in `dbt_project/seeds/` —
as stand-ins for the raw source tables:

```
seeds/
  source_crm/
    customers.csv     → creates source_crm.customers in DuckDB
  source_finance/
    transactions.csv  → creates source_finance.transactions
  source_ops/
    orders.csv        → creates source_ops.orders
```

Seeds are only loaded on the `local` target. The `dbt_project.yml` has:

```yaml
seeds:
  data_platform:
    +enabled: "{{ target.name == 'local' }}"
```

This means seeds are disabled on `uat` and `prod` targets — they use real Glue tables instead.

### Why the generate_schema_name macro exists

By default, dbt creates schemas like `<target_schema>_<custom_schema>`.
For example, if the target schema is `main` and the model is in `source_crm`,
dbt would create `main_source_crm.customers`.

But our staging models reference `source_crm.customers` (without the prefix).
This mismatch would break the source definitions.

The macro in `dbt_project/macros/generate_schema_name.sql` overrides this:

```sql
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
```

This tells dbt: if a custom schema is specified (like `source_crm`), use it as-is —
do not prefix it with the target schema. This is a dbt standard pattern.

### Why `dbt_project.yml` sets column_types on seeds

```yaml
customers:
  +column_types:
    phone: varchar
    revenue_myr: double
```

DuckDB auto-detects CSV column types. For the `phone` column, it sees values like
`+601112345678` and infers the type as INTEGER.
That truncates the phone number. By setting `phone: varchar`, we force it to stay text.

Same issue with `revenue_myr` — numeric values with many decimal places may be
inferred as INTEGER. Setting `double` prevents precision loss.

### Verify dbt results in DuckDB

After `dbt build` succeeds, you can query the results directly:

```python
import duckdb
conn = duckdb.connect(r"C:\Users\<you>\projects\dw_1\data_platform_local.duckdb")
print(conn.execute("SHOW ALL TABLES").df())
conn.close()
```

You should see tables in schemas: `source_crm`, `source_finance`, `source_ops`, `staging`.

---

## 12. Run the AI Layer Locally

> See [docs/architecture.md — Text-to-SQL flow](docs/architecture.md#2-text-to-sql--how-one-query-works)
> for a sequence diagram of exactly what happens when a user submits a question.

### Index schemas into Qdrant (required before text-to-SQL works)

Qdrant needs to know about your table schemas so it can route user questions
to the right tables. The schema indexer reads the dbt manifest and embeds each table.

First, compile dbt to generate the manifest:

```powershell
cd dbt_project
$env:DBT_PROFILES_DIR = "..\local\dbt"
dbt compile --target local
```

This creates `dbt_project/target/manifest.json`.

Then run the indexer (from the `ai-platform/` directory):

```powershell
cd ..\ai-platform
python -c "from text_to_sql.engine import SchemaIndexer; SchemaIndexer().reindex_all()"
```

Verify it worked:

```powershell
# Check how many schemas were indexed
curl http://localhost:6333/collections/table_schemas
```

The response should show `"points_count": 3` (or however many models you have).

### Start FastAPI

The FastAPI server serves all AI endpoints. Run it as a local process (not Docker),
because it needs to access the local DuckDB file and the dbt manifest:

```powershell
cd ai-platform
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

The `--reload` flag auto-restarts the server when you change a `.py` file. Good for development.

Open http://localhost:8000/docs to see the Swagger UI with all endpoints:
- `POST /text-to-sql` — ask a question, get SQL + results
- `POST /rag` — ask about documents
- `POST /assistant/chat` — multi-turn chat
- `POST /assistant/sftp-script` — generate SFTP scripts
- `GET /health` — health check

### Test text-to-SQL

In PowerShell (leave FastAPI running in another terminal):

```powershell
curl -X POST http://localhost:8000/text-to-sql `
  -H "Content-Type: application/json" `
  -d '{"question": "show total revenue by customer segment"}'
```

Expected response:

```json
{
  "sql": "SELECT customer_segment, SUM(revenue_myr) AS total FROM staging.stg_crm__customers GROUP BY customer_segment;",
  "results": [
    {"customer_segment": "Enterprise", "total": 5234567.89},
    ...
  ],
  "error": null
}
```

**Why does text-to-SQL sometimes generate SQL without a FROM clause?**

Smaller LLMs (especially 3B parameter models) sometimes generate incomplete SQL.
The prompt in `text_to_sql/engine.py` includes an explicit example:

```
Example of correct output:
SELECT customer_segment, SUM(revenue_myr) AS total FROM staging.stg_crm__customers GROUP BY customer_segment;
```

This example tells the LLM what valid output looks like. Without it, the 3B model
would often omit the FROM clause or add markdown code fences.

### Start Streamlit UI

```powershell
cd ai-platform
streamlit run llm_assistant/streamlit_app.py --server.port 8501
```

Open http://localhost:8501 — you'll see four tabs:
1. **Text-to-SQL** — ask questions about the data
2. **LLM Assistant** — multi-turn chat with context about the data platform
3. **Chat with Docs** — RAG over internal documents in MinIO
4. **SFTP Script** — describe a file transfer, get a Python script

### Upload documents for RAG

The "Chat with Docs" tab queries documents ingested into Qdrant.
To ingest a document:

1. Upload a PDF, `.txt`, or `.md` file to MinIO:
   - Open http://localhost:9001 (minioadmin / minioadmin)
   - Navigate to `data-platform-local` bucket
   - Create a `docs/` folder and upload your file

2. Ingest it into Qdrant:

```python
from rag.engine import DocumentIngester
ingester = DocumentIngester()
ingester.ingest_from_s3(prefix="docs/")
```

---

## 13. Daily Development Workflow

### Morning — start the stack

From PowerShell, from the `local/` directory:

```powershell
docker compose -f docker-compose.core.yml up -d
```

Or from Git Bash:

```bash
cd local && make up
```

Ollama is already running as a Windows service — no action needed.

### Start FastAPI and Streamlit (in separate terminals)

Terminal 1:

```powershell
cd ai-platform
uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

Terminal 2:

```powershell
cd ai-platform
streamlit run llm_assistant/streamlit_app.py
```

### When you change a dbt model

```bash
# Only rebuild what changed (much faster than rebuilding everything)
cd dbt_project
DBT_PROFILES_DIR=../local/dbt dbt build --target local --select state:modified+
```

`state:modified+` means: run the modified models and all models downstream of them.
This is critical for 500-table projects — never run `dbt build` without a selector in CI.

### Before committing code

```powershell
# Lint Python
cd ai-platform && ruff check .

# Run unit tests
cd ai-platform && pytest tests/ -m unit -v

# Validate dbt
cd dbt_project
$env:DBT_PROFILES_DIR = "..\local\dbt"
dbt parse --target local
```

### End of day — stop everything

```bash
cd local && make down
```

Or:

```powershell
docker compose -f docker-compose.core.yml down
```

Ollama continues running as a Windows service — that's fine.

---

## 14. Adding New dbt Models

This is the step-by-step process for each new source table (used when onboarding
new tables from the 500-table backlog).

### Step 1 — Add the source definition

Edit `dbt_project/models/staging/<domain>/schema.yml`.
Under the `sources:` section, add the new table:

```yaml
sources:
  - name: crm
    schema: source_crm
    tables:
      - name: opportunities
        description: "Raw opportunity records from Salesforce."
```

### Step 2 — Create the staging model

Create `dbt_project/models/staging/crm/stg_crm__opportunities.sql`:

```sql
with source as (
    select * from {{ source('crm', 'opportunities') }}
),

renamed as (
    select
        opportunity_id,
        customer_id,
        opportunity_name,
        stage,
        cast(amount_myr as double) as amount_myr,
        cast(closed_date as date) as closed_date,
        current_timestamp as _loaded_at
    from source
    where opportunity_id is not null
)

select * from renamed
```

**Naming rule:** `stg_<source>__<entity>` (double underscore).
Always cast columns to correct types. Never trust source column types.

### Step 3 — Add the model to schema.yml with all required fields

Every model that goes to `develop` must have:

```yaml
models:
  - name: stg_crm__opportunities
    description: >
      One row per CRM opportunity from Salesforce.
      Source: Salesforce, synced daily via Airbyte.
      Use for pipeline analysis and revenue forecasting.
      Join to stg_crm__customers via customer_id.
    meta:
      owner: "data-engineering"
      domain: "crm"
      tier: 2
      pii: false
      source_system: "salesforce"
      update_frequency: "daily"
      primary_key: "opportunity_id"
    columns:
      - name: opportunity_id
        description: "Unique opportunity ID from Salesforce. Natural key."
        tests:
          - unique
          - not_null
      - name: amount_myr
        description: "Opportunity value in Malaysian Ringgit (MYR)."
```

**Why the meta block matters:**
- `owner` → DataHub ownership tag
- `domain` → DataHub domain grouping
- `pii: true` → DataHub PII tag, triggers data access review
- `primary_key` → the AI uses this to know how to join tables correctly
- `tier` → determines monitoring priority (Tier 1 = anomaly detection DAG watches it)

### Step 4 — Add seed data locally (if needed)

If you're adding a seed for local dev:

Create `dbt_project/seeds/source_crm/opportunities.csv`:

```csv
opportunity_id,customer_id,opportunity_name,stage,amount_myr,closed_date
OPP-001,CUST-001,Cloud Migration,Closed Won,150000.00,2024-03-15
...
```

Add to `dbt_project.yml` under `seeds:`:

```yaml
source_crm:
  +schema: source_crm
  opportunities:
    +column_types:
      amount_myr: double
```

### Step 5 — Run and test locally

```powershell
cd dbt_project
$env:DBT_PROFILES_DIR = "..\local\dbt"
dbt build --target local --select stg_crm__opportunities
```

### Step 6 — Open a merge request

```bash
git checkout -b feat/stg-crm-opportunities
git add dbt_project/models/staging/crm/
git commit -m "feat: add stg_crm__opportunities staging model"
git push origin feat/stg-crm-opportunities
```

Open MR to `develop`. CI runs: lint → dbt parse → unit tests.
Assign to a reviewer who knows the CRM domain for the description review.

---

## 15. Bootstrapping 500 Table Documentation

### The problem

500 tables × 30 minutes per table = 250 hours of manual documentation.
We use the LLM to generate first drafts and humans review them.

### How `scripts/profile_tables.py` works

For each table in a domain:
1. Reads column names + types from DuckDB (local) or Glue Catalog (UAT/PROD)
2. Samples 5 rows from the table
3. Sends column names + sample data to Ollama
4. LLM generates table description + per-column descriptions as JSON
5. Script writes a `schema.yml` draft with all required `meta` fields

### Run it

From the project root with the venv activated:

```powershell
python scripts/profile_tables.py --domain crm
python scripts/profile_tables.py --domain finance
python scripts/profile_tables.py --domain ops

# Or all at once:
python scripts/profile_tables.py --all
```

Output lands in `dbt_project/models/staging/<domain>/schema.yml`.

**Important:** The output is a DRAFT. Always review before merging.

### Review checklist

For every generated table, check:

1. **Business grain** — "one row per X" — is it correct?
2. **Primary key** — is the right column identified?
3. **Malaysian context** — does it mention MYR for monetary columns?
4. **Joins** — are foreign keys described and their join targets mentioned?
5. **PII** — is `pii: true` set for any table with name/email/phone/IC number?
6. **Status columns** — are all valid values listed? (LLMs often miss inactive values)
7. **Trap columns** — anything that would mislead a new analyst?

### Documentation rollout order

```
Week 1:  Run profile_tables.py on all 3 domains (takes a few hours)
         Human review + merge top 50 Tier 1 tables (the ones analysts use most)

Week 2:  Domain owners review their Tier 2 tables (next 150)

Week 3+: Merge remaining 300 — AI drafts are good enough for Tier 3 reference tables

Ongoing: New table = reviewed schema.yml before merging to develop
```

After each merge, the `dag_schema_index` Airflow DAG runs nightly and
refreshes the Qdrant index. Text-to-SQL gets smarter with each table added.

---

## 16. GitLab CI/CD Setup

### Repository configuration (one time)

**Protected branches:**

In GitLab → Settings → Repository → Protected Branches:
- `main` — Protect, require 1 approval, CI must pass, no direct push
- `develop` — Protect, allow merge via MR, CI must pass

**CI/CD Variables:**

In GitLab → Settings → CI/CD → Variables:

| Variable | Example value | Protected | Masked |
|---|---|---|---|
| `AWS_ROLE_ARN_UAT` | `arn:aws:iam::123456789:role/data-platform-uat` | Yes | No |
| `AWS_ROLE_ARN_PROD` | `arn:aws:iam::123456789:role/data-platform-prod` | Yes | No |
| `ECR_REGISTRY` | `123456789.dkr.ecr.ap-southeast-1.amazonaws.com` | No | No |
| `SLACK_WEBHOOK_URL` | `https://hooks.slack.com/...` | No | Yes |
| `AIRFLOW_ADMIN_PASSWORD` | your password | Yes | Yes |

### OIDC trust (GitLab → AWS)

**Why OIDC instead of IAM user access keys?**

IAM access keys are static credentials — they never expire on their own,
they can be leaked in code, and they require rotation.
OIDC tokens are short-lived (15 minutes), scoped to a specific GitLab project
and branch, and generated automatically by GitLab CI with no human involved.

**Setup in AWS IAM:**

1. Create OIDC identity provider:
   - Provider URL: `https://gitlab.com`
   - Audience: `https://gitlab.com`

2. Create IAM role `data-platform-uat`:
   - Trust policy: only GitLab CI from the `develop` branch of your project

```json
{
  "Effect": "Allow",
  "Principal": {
    "Federated": "arn:aws:iam::ACCOUNT:oidc-provider/gitlab.com"
  },
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {
    "StringEquals": {
      "gitlab.com:aud": "https://gitlab.com",
      "gitlab.com:ref": "develop",
      "gitlab.com:ref_type": "branch",
      "gitlab.com:project_path": "your-group/dw_1"
    }
  }
}
```

3. Create role `data-platform-prod` with the same policy but `"ref": "main"`.

### How the CI pipeline works

The `.gitlab-ci.yml` has 9 stages:

```
lint → test → build → deploy:uat → verify:uat → plan:prod → approve:prod → deploy:prod → notify
```

Key behaviors:
- **Slim CI**: MRs only run dbt on `state:modified+` models (not all 500)
- **Docker build**: only runs if `ai-platform/` files changed
- **deploy:prod**: manual gate — a human must click "Run" in GitLab
- **All PROD stages**: require senior engineer approval via CODEOWNERS

---

## 17. AWS Setup (One Time)

Done once before UAT or PROD can be used. Uses Terraform.

### S3 buckets

```bash
cd terraform
terraform init
terraform apply -var-file=envs/uat.tfvars -target=module.s3
```

Creates:
- `s3://data-platform-uat` with prefix structure: `raw/`, `staging/`, `curated/`, `athena-results/`
- `s3://data-platform-uat/dbt-artifacts/` — dbt stores `manifest.json` here after each run
  (slim CI uses this to compare state and know which models changed)

### Glue Data Catalog

- Create one database per domain: `uat_crm`, `uat_finance`, `uat_ops`
- Create one Glue crawler per domain, scheduled daily at 02:00 MYT
- **Do not use always-on crawlers** — they cost money even when idle

### Athena workgroup

Create workgroup `data-platform-uat`:
- Output location: `s3://data-platform-uat/athena-results/`
- Per-query data scan limit: 10GB (prevents runaway queries)
- Daily spend alarm: $5 → Slack alert

### ECR repository (for AI platform Docker image)

```bash
aws ecr create-repository \
  --repository-name data-platform-ai \
  --region ap-southeast-1
```

### Secrets Manager

Pre-create the secret paths (values filled in separately):

```bash
aws secretsmanager create-secret --name /data-platform/uat/slack
aws secretsmanager create-secret --name /data-platform/prod/slack
```

The `shared/clients.py` reads secrets with path `/data-platform/<ENV>/<secret_name>`.

---

## 18. UAT Environment — First Time

### What UAT is for

UAT (User Acceptance Testing) is where:
- GitLab CI deploys automatically on every merge to `develop`
- Integration tests run against real AWS services
- Domain owners and analysts validate new models before PROD
- DataHub lineage is tested

### Provision EC2 with Terraform

```bash
cd terraform
terraform init -backend-config="key=uat/terraform.tfstate"
terraform apply -var-file=envs/uat.tfvars
```

UAT sizing (cost-optimised):

| Service | Instance | Monthly cost |
|---|---|---|
| Airflow | t3.small | ~$15 |
| Trino coordinator | t3.medium | ~$35 |
| Trino worker × 1 | t3.large | ~$60 |
| Qdrant + FastAPI + Streamlit | t3.medium | ~$35 |
| Total | | ~$145 |

### Bootstrap Airflow on UAT

SSH into the Airflow EC2:

```bash
# On the UAT Airflow EC2
git clone <repo-url> /opt/data-platform
cd /opt/data-platform

# Create .env with UAT values
cp local/.env.example .env
# Edit .env: set ENV=uat, fill in AWS values

# Start Airflow only (no MinIO/Qdrant on this box)
docker compose -f local/docker-compose.core.yml up -d postgres airflow-webserver airflow-scheduler airflow-init
```

Subsequent DAG deployments happen automatically via GitLab CI — it SCP's the DAG files
to the Airflow EC2 on every merge to `develop`.

### Run dbt on UAT for the first time

GitLab CI runs this automatically. Manual trigger:

```bash
cd dbt_project
DBT_PROFILES_DIR=../local/dbt dbt build --target uat
```

UAT target connects to Athena (see `local/dbt/profiles.yml`). Requires AWS credentials
from the UAT IAM role.

### Index schemas into Qdrant (UAT)

The `dag_schema_index` Airflow DAG runs this nightly. Manual trigger:

On the Qdrant + FastAPI EC2:

```bash
cd /opt/data-platform/ai-platform
ENV=uat python -c "from text_to_sql.engine import SchemaIndexer; SchemaIndexer().reindex_all()"
```

In UAT/PROD, `reindex_all()` reads `manifest.json` from S3 (`dbt-artifacts/manifest.json`)
instead of the local file. This is controlled by `IS_LOCAL` in `dag_schema_index.py`.

---

## 19. PROD Environment — First Time

### PROD sizing (full capacity)

| Service | Instance | Monthly cost |
|---|---|---|
| Airflow | t3.small | ~$15 |
| Trino coordinator | t3.medium | ~$35 |
| Trino workers × 2 | r5.large × 2 | ~$200 |
| Airbyte + Qdrant + FastAPI | r5.xlarge | ~$185 |
| DataHub | t3.xlarge (8GB RAM) | ~$120 |
| JupyterHub | t3.medium | ~$35 |
| **Total compute** | | **~$590** |

### Provision with Terraform

```bash
cd terraform
terraform init -backend-config="key=prod/terraform.tfstate"
terraform apply -var-file=envs/prod.tfvars
```

### Connect Airbyte to source databases

SSH into the Airbyte EC2, open `http://<ec2-ip>:8000`:

1. Add source connectors for MySQL, PostgreSQL, MSSQL
2. Add S3 destination:
   - Bucket: `data-platform-prod`
   - Path format: `raw/{source_name}/{table_name}/`
   - File format: Parquet + Snappy compression
3. Create connections (one per table), set sync schedules:
   - Tier 1 (50 critical tables): daily at 00:00
   - Tier 2 (200 tables): weekly, Sunday 01:00
   - Tier 3 (200 tables): monthly, 1st of month 01:00

### Set up Airflow DAGs in PROD

DAGs are deployed by GitLab CI on merge to `main`. The DAGs that must be active:

| DAG | Schedule | Triggered by |
|---|---|---|
| `dag_schema_index` | Daily 01:00 MYT | Nightly cron |
| `dag_anomaly_detection` | Daily 06:00 MYT | After dbt completes |
| `dag_dbt_run` | After Airbyte sync | Airbyte webhook or Airflow sensor |

### Initial full dbt run (PROD only)

```bash
cd dbt_project
DBT_PROFILES_DIR=../local/dbt dbt build --target prod --full-refresh
```

Use `--full-refresh` only on the first run or when rebuilding from scratch.
All subsequent runs use `state:modified+`.

### Bootstrap DataHub

```bash
# On the DataHub EC2
git clone <repo-url> /opt/data-platform
cd /opt/data-platform/terraform/datahub
docker compose up -d

# Wait 3 minutes for DataHub to initialise
# Then run initial ingestion
datahub ingest -c datahub_ingestion.yml
```

DataHub ingests:
- Glue Data Catalog (all table schemas and column types)
- dbt manifest (model descriptions, test results, column lineage)
- Airflow (DAG lineage)

After ingestion, every model from `schema.yml` appears in DataHub
with its owner, domain, PII tag, and tier automatically applied.

---

## 20. Promoting Code: LOCAL → UAT → PROD

### The flow

```
feature branch → MR to develop → CI auto-deploys to UAT → integration tests pass
                                                          ↓
                              MR from develop to main → Senior review + Terraform plan review
                                                          ↓
                                               Merge to main → CI pauses at deploy gate
                                                          ↓
                                               Engineer clicks "deploy:prod" in GitLab
```

### LOCAL → UAT (via MR to develop)

1. `git checkout -b feat/your-feature`
2. Make changes, test locally (`dbt build --target local`, `pytest tests/ -m unit`)
3. Push and open MR to `develop`
4. CI runs: ruff lint → yamllint → dbt parse → pytest unit → dbt slim CI (state:modified+)
5. Fix any failures
6. Get 1 peer review
7. Merge → CI auto-deploys to UAT → integration tests run
8. If integration tests fail: Slack alert to `#data-platform-uat`, fix and re-push

### UAT → PROD (via MR to main)

1. Confirm UAT integration tests are passing for your commit
2. Open MR from `develop` to `main`
3. CI runs: lint + unit tests + `terraform plan` (saved as artifact)
4. Reviewer reads the Terraform plan artifact — no surprises
5. Senior engineer approves (enforced by CODEOWNERS)
6. Merge to `main`
7. CI runs through pre-deploy checks, then **pauses** at the deploy gate
8. Engineer goes to GitLab → CI/CD → Pipelines → finds the `main` pipeline
9. Clicks **deploy:prod** → Run
10. CI runs: `terraform apply` → dbt trigger → schema reindex → smoke tests → Slack notify

### Rollback

If a deploy causes problems:

```bash
# Immediate — run dbt with the previous manifest to restore models
cd dbt_project
git checkout <last-good-commit> -- models/
DBT_PROFILES_DIR=../local/dbt dbt build --target prod --full-refresh --select <affected_models>

# Or use GitLab: Deployments → find previous deploy → Re-deploy
```

---

## 21. Known Errors and How to Fix Them

These are real errors that happened during building this platform.
If you hit something new, document it here.

---

### Error: `minio/mc` image not found during `docker compose up`

**Symptom:**
```
Error response from daemon: manifest for minio/mc:RELEASE.2024-... not found
```

**Cause:** The MinIO client image was referenced with a specific release tag that had
been removed from the registry.

**Fix:** Use `latest` tag in `docker-compose.core.yml`:
```yaml
minio-init:
  image: minio/mc:latest
```

---

### Error: Port 5432 already allocated

**Symptom:**
```
Error starting userland proxy: listen tcp4 0.0.0.0:5432: bind: address already in use
```

**Cause:** Windows has a native PostgreSQL installation on port 5432.
Docker cannot bind to a port already in use on the host.

**Fix:** Map to port 5433 instead:
```yaml
postgres:
  ports:
    - "5433:5432"
```

Update `local/.env` to `POSTGRES_PORT=5433`.

---

### Error: dbt-utils not found during `pip install`

**Symptom:**
```
ERROR: Could not find a version that satisfies the requirement dbt-utils
```

**Cause:** `dbt-utils` is a dbt Hub package (installed via `dbt deps`),
not a PyPI package. It cannot be installed with `pip install`.

**Fix:** Do not pip install dbt packages. Use `dbt deps` instead.

---

### Error: dbt deps SSL certificate error

**Symptom:**
```
SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate
```

**Cause:** Corporate TLS proxy replaces the SSL certificate.
Python's bundled CA bundle does not trust the corporate CA.

**Fix:**
```powershell
pip install python-certifi-win32
```

This patches Python to use the Windows certificate store, which already trusts
the corporate CA.

Also change `packages.yml` to install from GitHub instead of the dbt Hub:
```yaml
packages:
  - git: "https://github.com/dbt-labs/dbt-utils.git"
    revision: "1.3.0"
```

---

### Error: DuckDB path not found

**Symptom:**
```
dbt.exceptions.DbtRuntimeError: could not open database file "/tmp/data_platform_local.duckdb"
```

**Cause:** `/tmp/` does not exist on Windows. The path must be an absolute Windows path.

**Fix:** Update `local/dbt/profiles.yml`:
```yaml
local:
  type: duckdb
  path: "C:/Users/<your-username>/projects/dw_1/data_platform_local.duckdb"
```

Use forward slashes even on Windows. DuckDB accepts both.

---

### Error: Seeds land in wrong schema (main_source_crm instead of source_crm)

**Symptom:** After `dbt build`, the tables are in `main_source_crm.customers`
instead of `source_crm.customers`. Source definitions can't find them.

**Cause:** dbt's default behaviour is to prefix custom schemas with the target schema.
Target schema is `main`, custom schema is `source_crm`, result is `main_source_crm`.

**Fix:** Add the `generate_schema_name` macro to `dbt_project/macros/`:

```sql
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
```

This is a standard dbt pattern. The macro returns the custom schema as-is
without prepending the target schema name.

---

### Error: Phone column becomes NULL after dbt seed

**Symptom:** `phone` column in `customers` seed has NULLs where values existed in the CSV.

**Cause:** DuckDB inferred `phone` as INTEGER. Values like `+601112345678` overflow
the integer range and become NULL.

**Fix:** Force the column type in `dbt_project.yml`:
```yaml
seeds:
  data_platform:
    source_crm:
      customers:
        +column_types:
          phone: varchar
```

---

### Error: Ollama pull fails with TLS error in Docker

**Symptom:**
```
Error: pull model manifest: Get "https://registry.ollama.ai/...": tls: failed to verify certificate
```

**Cause:** Corporate TLS proxy intercepts the connection. The Ollama Docker container
does not trust the corporate CA.

**Fix:** Do not run Ollama in Docker at all.
Install Ollama natively on Windows — it uses the Windows certificate store.
See [Section 3 — Install Ollama Natively on Windows](#3-install-ollama-natively-on-windows).

---

### Error: Old Docker Ollama container intercepting port 11434

**Symptom:** Native Ollama is installed, but API calls still go to an old Docker container.

**Cause:** You previously ran Ollama in Docker. That container is still mapped to port 11434.
Native Ollama also tries to use 11434 but the Docker container has it.

**Fix:**
```powershell
docker stop ollama
docker rm ollama
```

Verify native Ollama is responding:
```powershell
curl http://localhost:11434
```

---

### Error: dbt-codegen duplicate package with dbt-utils

**Symptom:**
```
dbt found 2 packages with the name "dbt_utils"
```

**Cause:** `dbt-codegen` declares `dbt-utils` as a dependency.
If you also have `dbt-utils` in your `packages.yml`, dbt sees two versions.

**Fix:** Do not add `dbt-utils` explicitly if you have `dbt-codegen`.
Or do not add `dbt-codegen` if you have `dbt-utils`.
We removed `dbt-codegen` from `packages.yml` — add it back only when needed for bootstrapping.

---

### Error: Python 3.14 — dbt crashes immediately

**Symptom:**
```
ModuleNotFoundError: No module named 'distutils'
```

**Cause:** Python 3.14 removed `distutils`. dbt-core uses `distutils` and crashes on import.

**Fix:** Install Python 3.12 and create the venv with it:
```powershell
winget install Python.Python.3.12
py -3.12 -m venv .venv
```

---

### Error: Qdrant `.search()` AttributeError

**Symptom:**
```
AttributeError: 'QdrantClient' object has no attribute 'search'
```

**Cause:** `qdrant-client` v1.17+ removed the `.search()` method.

**Fix:** Use `.query_points()` instead:
```python
results = self.qdrant.query_points(
    collection_name=COLLECTION_NAME,
    query=vector,
    limit=top_k,
    with_payload=True,
)
# Access results as:
for hit in results.points:
    payload = hit.payload
```

---

### Error: Trino config error on startup

**Symptom:**
```
Configuration property 'query.max-total-memory-per-node' was not used
```

**Cause:** This property was removed in newer Trino versions.

**Fix:** Remove it from `local/trino/config.properties`.

---

### Error: Streamlit session state KeyError

**Symptom:**
```
StreamlitAPIException: Values for the widget with key "sql_question" cannot be set using st.session_state
```

**Cause:** You cannot set a session state variable using the same key as a widget.
If a text_input has `key="sql_question"`, you cannot also do `st.session_state.sql_question = "..."`.

**Fix:** Use a separate state variable for the prefill value:
```python
# State variable (different name from the widget key)
if "sql_prefill" not in st.session_state:
    st.session_state.sql_prefill = ""

# Widget reads from the state variable, uses its own key
question = st.text_input("Question", value=st.session_state.sql_prefill, key="sql_question_input")
```

---

### Error: Text-to-SQL generates SQL without FROM clause

**Symptom:** Generated SQL is `SELECT customer_segment, SUM(revenue_myr)` with no FROM.

**Cause:** Small LLMs (3B parameters) sometimes generate partial SQL when given vague instructions.

**Fix:** Add an explicit example of correct output in the prompt:

```python
return (
    f"You are a SQL expert. Write a single valid {dialect} SQL query.\n"
    f"Rules:\n"
    f"- ALWAYS include FROM clause\n"
    f"- Return ONLY the SQL, no explanation\n\n"
    f"Example of correct output:\n"
    f"SELECT customer_segment, SUM(revenue_myr) AS total FROM {schema_prefix}.stg_crm__customers GROUP BY customer_segment;\n\n"
    f"Available tables:\n{schema_context}\n\n"
    f"Question: {question}\n\nSQL:"
)
```

The example acts as a pattern the LLM follows more reliably than instructions alone.

---

## Reference

| Document | Purpose |
|---|---|
| [docs/environment-strategy.md](docs/environment-strategy.md) | Full environment decision reference (LOCAL/UAT/PROD differences) |
| [docs/getting-started.md](docs/getting-started.md) | Short onboarding for new developers |
| [docs/sql-compat.md](docs/sql-compat.md) | DuckDB vs Athena/Trino SQL differences |
| [CLAUDE.md](CLAUDE.md) | Full architecture reference and AI context |
| [README.md](README.md) | Quick start and overview |
