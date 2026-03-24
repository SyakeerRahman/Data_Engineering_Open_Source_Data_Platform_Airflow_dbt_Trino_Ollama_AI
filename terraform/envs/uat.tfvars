# ── UAT Environment ───────────────────────────────────────────
# Smaller sizing, business-hours-only EC2 schedule
# Cost target: ~$50/month

environment     = "uat"
region          = "ap-southeast-1"

# Trino
trino_coordinator_instance = "t3.medium"
trino_worker_instances     = ["t3.large"]
trino_worker_count         = 1

# Airflow
airflow_instance = "t3.small"

# DataHub — not deployed as EC2, use dry-run in CI only
deploy_datahub  = false

# Co-hosted services (Qdrant + FastAPI)
cohost_instance = "t3.medium"

# JupyterHub — not needed in UAT
deploy_jupyterhub = false

# S3
s3_bucket_name  = "data-platform-uat"
glue_db_prefix  = "uat"

# Cost controls
enable_instance_scheduler = true    # off on evenings/weekends
athena_workgroup_scan_limit_gb = 10
athena_daily_spend_limit_usd   = 5

# Tagging
tags = {
  Project     = "data-platform"
  Environment = "uat"
  ManagedBy   = "terraform"
}
