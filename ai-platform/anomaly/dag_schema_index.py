"""
Schema Index DAG

Nightly reindex of dbt manifest → Qdrant.

Flow:
  1. Read dbt manifest.json (from S3 in UAT/PROD, local file in LOCAL)
  2. Parse all model nodes
  3. Embed each table schema using sentence-transformers/all-MiniLM-L6-v2
  4. Upsert into Qdrant collection "table_schemas"

This keeps the Text-to-SQL schema router up to date whenever:
  - New dbt models are added
  - Column descriptions are updated
  - dbt compile/run regenerates the manifest

Schedule: nightly at 01:00 MYT (17:00 UTC previous day)
Triggered automatically after dbt build in production.
"""

import logging
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

logger = logging.getLogger(__name__)

ENV = os.getenv("ENV", "local")
IS_LOCAL = ENV == "local"

# S3 path for the dbt manifest in UAT/PROD
S3_MANIFEST_KEY = "dbt-artifacts/manifest.json"


# ── Helpers ────────────────────────────────────────────────────

def _load_manifest_local() -> dict:
    """Load manifest.json from the local dbt target directory."""
    manifest_path = os.path.join(
        os.path.dirname(__file__),
        "../../dbt_project/target/manifest.json",
    )
    if not os.path.exists(manifest_path):
        raise FileNotFoundError(
            f"dbt manifest not found at {manifest_path}. Run 'dbt compile' first."
        )
    import json
    with open(manifest_path) as f:
        return json.load(f)


def _load_manifest_s3() -> dict:
    """Download manifest.json from S3 and parse it."""
    import json
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from shared.clients import get_s3_client, get_s3_bucket

    s3 = get_s3_client()
    bucket = get_s3_bucket()
    logger.info("Downloading manifest from s3://%s/%s", bucket, S3_MANIFEST_KEY)

    response = s3.get_object(Bucket=bucket, Key=S3_MANIFEST_KEY)
    return json.loads(response["Body"].read())


def _load_manifest() -> dict:
    if IS_LOCAL:
        return _load_manifest_local()
    return _load_manifest_s3()


# ── Main task ──────────────────────────────────────────────────

def reindex_schemas(**context) -> None:
    """
    Parse the dbt manifest and upsert all model schemas into Qdrant.
    Uses SchemaIndexer from text_to_sql/engine.py.
    """
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from text_to_sql.engine import SchemaIndexer, TableSchema

    logger.info("Loading dbt manifest (env=%s)", ENV)
    try:
        manifest = _load_manifest()
    except FileNotFoundError as e:
        logger.error("%s", e)
        raise

    nodes = manifest.get("nodes", {})
    indexer = SchemaIndexer()
    indexed = 0
    skipped = 0

    for point_id, (node_id, node) in enumerate(nodes.items()):
        if node.get("resource_type") != "model":
            skipped += 1
            continue

        meta = node.get("config", {}).get("meta", {})
        columns = [
            {
                "name": col_name,
                "type": col_data.get("data_type", "unknown"),
                "description": col_data.get("description", ""),
            }
            for col_name, col_data in node.get("columns", {}).items()
        ]

        schema = TableSchema(
            table_id=f"{node.get('schema', '')}.{node.get('name', '')}",
            description=node.get("description", ""),
            domain=meta.get("domain", "unknown"),
            primary_key=meta.get("primary_key", ""),
            update_frequency=meta.get("update_frequency", "unknown"),
            columns=columns,
        )

        indexer.index_schema(schema, point_id)
        indexed += 1
        logger.debug("Indexed: %s", schema.table_id)

    logger.info(
        "Schema reindex complete — %d models indexed, %d non-model nodes skipped",
        indexed,
        skipped,
    )

    # Send Slack confirmation in non-local envs
    if not IS_LOCAL:
        try:
            from shared.clients import send_slack_alert
            send_slack_alert(
                f":white_check_mark: Schema index refreshed — {indexed} tables indexed into Qdrant."
            )
        except Exception as e:
            logger.warning("Slack alert failed: %s", e)


# ── DAG ────────────────────────────────────────────────────────

default_args = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=3),
}

with DAG(
    dag_id="dag_schema_index",
    description="Nightly dbt manifest → Qdrant schema reindex for Text-to-SQL routing",
    schedule_interval="0 17 * * *",  # 01:00 MYT = 17:00 UTC
    start_date=datetime(2024, 1, 1),
    catchup=False,
    default_args=default_args,
    tags=["ai", "schema", "qdrant"],
) as dag:

    reindex_task = PythonOperator(
        task_id="reindex_schemas",
        python_callable=reindex_schemas,
        provide_context=True,
    )
