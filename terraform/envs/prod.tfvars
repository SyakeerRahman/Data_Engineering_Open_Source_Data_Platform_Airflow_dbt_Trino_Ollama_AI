# ── PROD Environment ──────────────────────────────────────────
# Full production sizing
# Cost target: ~$480–520/month

environment     = "prod"
region          = "ap-southeast-1"

# Trino
trino_coordinator_instance = "t3.medium"
trino_worker_instances     = ["r5.large", "r5.large"]
trino_worker_count         = 2

# Airflow — isolated, not co-hosted
airflow_instance = "t3.small"

# DataHub — dedicated box, 8GB RAM
datahub_instance = "t3.xlarge"
deploy_datahub   = true

# Co-hosted r5.xlarge (Airbyte + Qdrant + FastAPI + Streamlit)
cohost_instance  = "r5.xlarge"

# JupyterHub — Data Ops team
jupyterhub_instance = "t3.medium"
deploy_jupyterhub   = true

# S3
s3_bucket_name  = "data-platform-prod"
glue_db_prefix  = "prod"

# S3 lifecycle — reduce storage costs on older data
enable_s3_lifecycle           = true
raw_ia_transition_days        = 90     # move raw to Infrequent Access after 90 days
raw_glacier_transition_days   = 365    # move raw to Glacier after 1 year
athena_results_expiry_days    = 7
glue_temp_expiry_days         = 3

# Cost controls
enable_instance_scheduler     = false  # prod runs 24/7
athena_daily_spend_alert_usd  = 50     # CloudWatch alarm → Slack
enable_cloudwatch_alarms      = true

# Tagging
tags = {
  Project     = "data-platform"
  Environment = "prod"
  ManagedBy   = "terraform"
}
