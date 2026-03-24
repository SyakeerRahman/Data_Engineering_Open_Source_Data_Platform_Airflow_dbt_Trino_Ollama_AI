# Getting Started

## Prerequisites

- WSL2 with Ubuntu (Windows)
- Docker Desktop with WSL2 backend
- Python 3.11+
- Git

## Step 1 — WSL2 Memory (do this first)

Copy `.wslconfig` to your Windows user folder:

```powershell
# In PowerShell (not WSL)
Copy-Item \\wsl$\Ubuntu\home\<you>\projects\dw_1\local\.wslconfig.example C:\Users\<you>\.wslconfig
wsl --shutdown
# Restart WSL
```

This gives WSL2 6GB RAM. Without it, the Docker stack will OOM.

## Step 2 — First Time Setup

```bash
cd ~/projects/dw_1
bash local/setup.sh
```

This installs Python packages, creates `local/.env`, starts the core stack, runs dbt.

## Step 3 — Download the LLM model (first time, ~5GB)

```bash
cd local
make pull-model
```

This pulls `llama3.1:8b` into the Ollama container. It's stored in a Docker volume so you only do this once. Takes a few minutes depending on your connection.

## Step 4 — Daily Workflow

```bash
cd local

make up             # start core stack (MinIO, Postgres, Qdrant, Airflow)
make urls           # see all service URLs

make dbt-build      # run dbt models (after changing SQL)
make api            # start FastAPI at :8000
make streamlit      # start Streamlit at :8501
make schema-index   # refresh Qdrant schema index

make down           # stop everything at end of day
```

## Step 5 — Testing

```bash
cd local
make test-unit      # run unit tests
make lint           # ruff + sqlfluff + yamllint
```

## Step 6 — When You're Ready for UAT

1. Create a feature branch: `git checkout -b feat/your-feature`
2. Make changes, run `make dbt-build` and `make test-unit` locally
3. Open a Merge Request to `develop`
4. CI runs automatically: lint → unit tests → dbt slim CI
5. After peer approval + CI green → merge
6. UAT pipeline triggers automatically and runs integration tests

## Step 7 — Promoting to PROD

1. After UAT integration tests pass, open a Merge Request to `main`
2. Senior engineer reviews Terraform plan (attached to MR as artifact)
3. After approval + CI green → merge
4. In GitLab UI: go to the pipeline → click **deploy:prod** manually
5. Post-deploy smoke tests run automatically
6. Slack `#data-platform-releases` receives a notification

---

## Useful Reference Links (local)

| Service           | URL                              | Credentials              |
|-------------------|----------------------------------|--------------------------|
| MinIO Console     | http://localhost:9001             | minioadmin / minioadmin  |
| Airflow           | http://localhost:8080             | admin / admin            |
| Qdrant Dashboard  | http://localhost:6333/dashboard  | none                     |
| Trino UI          | http://localhost:8081             | any username             |
| FastAPI docs      | http://localhost:8000/docs       | none                     |
| Streamlit         | http://localhost:8501             | none                     |
| dbt docs          | http://localhost:8082             | none                     |
| DataHub           | http://localhost:9002             | datahub / datahub        |

## Key Docs

- [Environment strategy](environment-strategy.md) — full LOCAL/UAT/PROD plan
- [SQL compatibility notes](sql-compat.md) — DuckDB vs Athena/Trino divergences
- [CLAUDE.md](../CLAUDE.md) — full project architecture reference
