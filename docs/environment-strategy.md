# Environment Strategy: LOCAL → UAT → PROD

This is the single reference for how the three environments work, how they differ,
and how code moves from a developer's machine to production.

---

## Guiding Principles

1. **One codebase, three configs** — same dbt models, same application code, same Terraform modules.
   Only variable files, sizing, and secrets differ.
2. **Parity where it matters** — a bug caught locally must reflect a real bug, not a Docker-vs-AWS gap.
3. **No static IAM keys, ever** — LOCAL uses Docker credentials. UAT and PROD use OIDC from GitLab.

---

## Quick Reference

| Dimension           | LOCAL                        | UAT                            | PROD                          |
|---------------------|------------------------------|--------------------------------|-------------------------------|
| Trigger             | `make up` (developer)        | Merge to `develop` (auto)      | Merge to `main` + manual click |
| AWS used            | None                         | ap-southeast-1                 | ap-southeast-1                |
| S3                  | MinIO (localhost:9000)        | s3://data-platform-uat         | s3://data-platform-prod       |
| SQL engine          | DuckDB (dbt-duckdb)          | Athena (workgroup-limited)     | Athena (full)                 |
| Trino               | Single-node, 1.5GB JVM       | 1 coord + 1 worker             | 1 coord + 2 workers           |
| Data                | Synthetic seed (~3k rows)    | Anonymised 10% subset (~100GB) | Full production (~1TB)        |
| dbt target          | `local`                      | `uat`                          | `prod`                        |
| Secrets             | `local/.env`                 | Secrets Manager `/uat/`        | Secrets Manager `/prod/`      |
| Auth                | Docker credentials           | OIDC (develop branch only)     | OIDC (main branch only)       |
| Terraform           | Not used                     | State: `tfstate/uat/`          | State: `tfstate/prod/`        |
| Tests               | Unit + lint + dbt local      | Unit + integration + dbt slim  | Smoke + dbt modified only     |
| Monthly cost        | ~$5–10 (Claude API only)     | ~$50                           | ~$480–520                     |

---

## Environment 1: LOCAL

### Purpose
Individual developer iteration. Zero AWS cost. Full stack on WSL2 (8GB RAM).

### Service Map

| AWS Production       | Local Replacement              | Port        |
|----------------------|-------------------------------|-------------|
| S3                   | MinIO                          | 9000 / 9001 |
| Athena               | DuckDB (dbt-duckdb)            | —           |
| Glue Data Catalog    | DuckDB catalog                 | —           |
| Trino cluster        | Trino single-node              | 8081        |
| Qdrant               | Qdrant Docker                  | 6333        |
| Airflow              | Airflow LocalExecutor          | 8080        |
| DataHub              | DataHub Docker                 | 9002        |
| Source databases     | PostgreSQL 15 + seed data      | 5432        |
| Claude API           | Real API key (no mock)         | —           |
| FastAPI              | Local process (`make api`)     | 8000        |
| Streamlit            | Local process (`make streamlit`)| 8501       |

### RAM Profiles

RAM is tight at 8GB WSL2. Never run everything at once.

| Profile         | RAM    | Command              | Use when                      |
|-----------------|--------|----------------------|-------------------------------|
| Core            | ~2.5GB | `make up`            | Daily dev, dbt, ingestion     |
| Core + Trino    | ~4GB   | `make up-trino`      | Testing queries               |
| Core + AI       | ~3GB   | `make up-ai`         | Testing AI layer              |
| DataHub only    | ~4GB   | `make up-datahub`    | Testing metadata (close core first) |

**Hard rule**: Never run Core + Trino + DataHub simultaneously (~7.5GB = OOM crash).

`make up-trino` automatically calls `make down` first.

### dbt Target: `local`

Uses DuckDB — instant startup, no AWS needed. Same models work on all targets.

**Known parity gaps** (Athena-specific syntax that doesn't work in DuckDB):
- `MSCK REPAIR TABLE` — use a DuckDB equivalent or guard with `{% if target.name != 'local' %}`
- Partition projection DDL — skip locally
- `UNLOAD` statement — skip locally

Track all divergences in [docs/sql-compat.md](sql-compat.md).

### Secrets: `local/.env`

Never committed. Copy from `local/.env.example` and fill in your Claude API key.
All other values are pre-filled with local Docker defaults.

### Tests Run Locally

```bash
pytest ai-platform/tests/ -m unit          # before every push
dbt build --target local --select state:modified+   # after model changes
ruff check ai-platform/                    # pre-commit hook
sqlfluff lint dbt_project/models/ --dialect trino   # after SQL changes
yamllint dbt_project/                      # after schema.yml changes
```

---

## Environment 2: UAT

### Purpose
Integration testing on real AWS. Catches IAM permission issues, S3 path behavior,
Athena limits, and Glue crawler quirks before they reach production.

### Infrastructure

| Service            | UAT Size                        | Notes                                      |
|--------------------|---------------------------------|--------------------------------------------|
| Trino coordinator  | t3.medium                       |                                            |
| Trino worker       | 1x t3.large                     | Half prod workers                          |
| Airflow            | t3.small                        | Same config as prod                        |
| DataHub            | Not always-on                   | `datahub ingest --dry-run` in CI only      |
| Qdrant + FastAPI   | t3.medium (co-hosted)           |                                            |

EC2 instances are **off outside business hours** (Mon–Fri only) via Instance Scheduler. ~60% cost saving.

### Data Strategy

UAT uses an **anonymised 10% subset** of production data (~50–100GB total).

```
Weekly Airflow DAG (Sunday night):
  1. Export 10% of each prod table
  2. Run PII scrubbing (hash/redact/synthetic per column rules in schema.yml)
  3. Post-scrub regex scan — DAG FAILS if PII patterns detected
  4. Write clean subset to s3://data-platform-uat/
```

Integration tests fail if `_metadata/uat_refresh_timestamp.json` is older than 10 days.

### Athena Workgroup Limits

`data-platform-uat` workgroup has:
- Per-query scan limit: 10GB
- Daily spend cap: $5 (CloudWatch alarm → Slack)

### GitLab CI Pipeline

Triggered by merge to `develop`:

```
1. lint          → ruff, sqlfluff, yamllint, dbt parse (validates meta fields present)
2. test-unit     → pytest -m unit, coverage >= 80%
3. dbt-ci        → dbt build --select state:modified+ --defer (against last UAT manifest)
4. build         → docker build + push to ECR with tag uat-<sha>
5. deploy-uat    → terraform apply (auto), Airflow DAG trigger
6. integration   → pytest -m integration against real UAT endpoints
```

If Stage 6 fails: Slack alert to `#data-platform-uat`, GitLab issue auto-created,
`develop` branch blocked from further merges until resolved.

### Integration Tests Cover

- Trino connectivity and basic SELECT
- Qdrant similarity search returns correct tables
- Text-to-SQL end-to-end (known question → expected table in generated SQL)
- RAG retrieval (known question → answer contains expected keyword)
- S3 bucket isolation (confirm UAT role is DENIED on prod bucket)
- Airflow DAG parse (`airflow dags list` — no import errors)
- DataHub config dry-run

### Secrets

AWS Secrets Manager under `/data-platform/uat/`. The UAT OIDC role has read access
to `/data-platform/uat/*` only — prod secrets are IAM-denied.

### Promotion Gate: LOCAL → UAT

MR to `develop` requires:
- CI passes (lint + unit + dbt parse — runs on MR before merge)
- 1 peer approval
- MR description: which models/tables changed + test results
- No missing `description` or `meta` fields in any changed schema.yml

### UAT Cost: ~$50/month

---

## Environment 3: PROD

### Purpose
Full production. Real data, full scale, real users (analysts, BI tools, Data Ops, AI API).

### Infrastructure

| Service            | Instance       | Notes                                       |
|--------------------|----------------|---------------------------------------------|
| Trino coordinator  | t3.medium      |                                             |
| Trino workers      | 2x r5.large    | Memory-optimised                            |
| Airflow            | t3.small       | **Isolated** — not co-hosted                |
| DataHub            | t3.xlarge      | 8GB RAM, dedicated box                      |
| Co-hosted r5.xlarge | —             | Airbyte + Qdrant + FastAPI + Streamlit      |
| JupyterHub         | t3.medium      | Data Ops team                               |

**Why Airflow is not co-hosted**: Airbyte sync jobs cause resource spikes that starve the Airflow scheduler.

**Co-host budget on r5.xlarge** (~32GB, ~$185/month):
- Airbyte OSS: ~4GB
- Qdrant: ~2GB
- FastAPI + Streamlit: ~1GB
- Buffer: remaining

### GitLab CI Pipeline

Triggered by merge to `main`, then **manual click** to deploy:

```
1–4. Same as UAT (lint, unit, dbt-ci, build) — runs automatically on MR to main
5. pre-deploy-check  → verify UAT integration tests passed for this commit
                     → terraform plan only (no apply) — output saved as MR artifact
6. deploy-prod       → MANUAL GATE — human must click in GitLab UI
                     → terraform apply
                     → Airflow DAG: dbt run (prod, state:modified+)
                     → Airflow DAG: schema reindex (Glue → Qdrant)
7. post-deploy       → dbt test on modified models
                     → DataHub ingestion trigger
                     → 5 smoke queries on Trino
                     → Slack alert to #data-platform-releases
```

### OIDC Branch Lock

The prod IAM role trust policy includes a branch condition.
No feature branch or `develop` pipeline can assume the prod role — ever.

```json
"Condition": {
  "StringEquals": {
    "gitlab.com:ref": "main",
    "gitlab.com:ref_type": "branch"
  }
}
```

### Change Window

Prod deployments only during agreed windows (e.g., Tue/Thu 10am–12pm MYT).
Enforced via GitLab Deployment Freeze under **Settings → CI/CD → Deployment Freeze**.

### Secrets

AWS Secrets Manager under `/data-platform/prod/`. Prod OIDC role reads `/data-platform/prod/*` only.

Additional prod-only secrets:
- SFTP partner credentials (per partner)
- Source DB credentials — MySQL, MSSQL, PostgreSQL
- Airbyte API credentials

Source DB credentials on 90-day rotation via Secrets Manager auto-rotation where supported.

### Tests in PROD

Only **smoke tests** post-deploy — full integration suite ran in UAT:
- 5 critical Trino queries (known results)
- `GET /health` on FastAPI
- dbt tests on modified models only

Elementary + Z-score anomaly detection run **nightly via Airflow** — not triggered by deploy.

### Promotion Gate: UAT → PROD

MR to `main` requires:
- Full UAT pipeline passed for this exact commit
- 1 senior engineer approval (CODEOWNERS on `main`)
- Terraform plan output reviewed and attached to MR
- Deployment within the agreed change window

### PROD Cost: ~$480–520/month

---

## Terraform State Strategy

Separate state files per environment — **not Terraform workspaces**.

```
s3://data-platform-tfstate/
  uat/terraform.tfstate
  prod/terraform.tfstate
```

The `data-platform-tfstate` bucket has:
- Versioning enabled
- MFA delete protection
- DynamoDB table for state locking

Nightly scheduled GitLab pipeline runs `terraform plan` against both UAT and PROD.
Alerts Slack if drift detected. Never auto-applies drift — human review required.

---

## Known Risks

| Risk | Mitigation |
|------|------------|
| DuckDB ≠ Athena SQL parity gaps | `docs/sql-compat.md` + CI check that mart models have no DuckDB-only syntax |
| Stale UAT data | Integration tests fail if UAT refresh timestamp > 10 days old |
| Terraform state drift | Nightly `terraform plan` in CI, Slack alert on drift |
| Claude API key shared across envs | Rate-limit middleware in UAT FastAPI: 5 req/min when `X-Environment: uat` header |
| WSL2 OOM | `make up-trino` calls `make down` first; pre-flight memory check in Makefile |
| PII leak into UAT | Post-scrub regex scan in refresh DAG; DAG fails if PII patterns detected |

---

## File Locations

| What | Where |
|------|-------|
| Local Docker Compose | `local/docker-compose.*.yml` |
| Local dev commands | `local/Makefile` |
| Local env template | `local/.env.example` |
| dbt profiles (all envs) | `local/dbt/profiles.yml` |
| Terraform per-env vars | `terraform/envs/uat.tfvars`, `terraform/envs/prod.tfvars` |
| Terraform modules | `terraform/modules/` |
| GitLab CI pipeline | `.gitlab-ci.yml` |
| AI platform code | `ai-platform/` |
| dbt models | `dbt_project/models/` |
| SQL compat notes | `docs/sql-compat.md` |
