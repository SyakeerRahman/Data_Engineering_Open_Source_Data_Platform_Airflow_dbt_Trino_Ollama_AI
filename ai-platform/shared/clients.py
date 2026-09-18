"""
Shared client factory for all external services.

Environment-aware: detects LOCAL vs UAT/PROD via the ENV variable.
LOCAL: uses MinIO (S3-compatible), local Trino, local Qdrant, local Ollama.
UAT/PROD: uses real AWS services, reads secrets from Secrets Manager.

LLM: Ollama (local, free, no API key).
     Default model: llama3.1:8b (5GB, CPU-only, good for SQL generation).
     Override with LLM_MODEL env var.

Usage:
    from shared.clients import get_s3_client, get_trino_conn, get_qdrant_client, call_llm
"""

import json
import logging
import os
from functools import lru_cache
from typing import Any

import boto3
import ollama
import trino
from qdrant_client import QdrantClient

logger = logging.getLogger(__name__)

ENV = os.getenv("ENV", "local")
IS_LOCAL = ENV == "local"


# ── Secrets ───────────────────────────────────────────────────

def _get_env_or_secret(env_key: str, secret_path: str | None = None) -> str:
    """
    In LOCAL: reads from environment variable.
    In UAT/PROD: reads from environment variable first (injected by EC2 user data),
                 falls back to Secrets Manager.
    """
    value = os.getenv(env_key)
    if value:
        return value

    if not IS_LOCAL and secret_path:
        try:
            client = boto3.client("secretsmanager", region_name=os.getenv("AWS_REGION", "ap-southeast-1"))
            response = client.get_secret_value(SecretId=f"/data-platform/{ENV}/{secret_path}")
            return json.loads(response["SecretString"]).get(env_key.lower(), "")
        except Exception as e:
            logger.warning("Could not fetch secret %s: %s", secret_path, e)

    raise ValueError(f"Required config not found: {env_key}")


# ── S3 / MinIO ────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_s3_client() -> boto3.client:
    """
    Returns a boto3 S3 client.
    LOCAL: points to MinIO with path-style access.
    UAT/PROD: standard AWS S3.
    """
    minio_endpoint = os.getenv("MINIO_ENDPOINT")

    if minio_endpoint:
        logger.debug("S3 client → MinIO at %s", minio_endpoint)
        return boto3.client(
            "s3",
            endpoint_url=minio_endpoint,
            aws_access_key_id=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
            aws_secret_access_key=os.getenv("MINIO_SECRET_KEY", "minioadmin"),
            region_name="us-east-1",  # MinIO requires a region, value doesn't matter
        )

    logger.debug("S3 client → AWS S3 (%s)", os.getenv("AWS_REGION"))
    return boto3.client("s3", region_name=os.getenv("AWS_REGION", "ap-southeast-1"))


def get_s3_bucket() -> str:
    """Returns the S3 bucket name for the current environment."""
    return {
        "local": "data-platform-local",
        "uat": "data-platform-uat",
        "prod": "data-platform-prod",
    }.get(ENV, "data-platform-local")


# ── Trino ─────────────────────────────────────────────────────

def get_trino_conn() -> trino.dbapi.Connection:
    """
    Returns a Trino DBAPI connection.
    LOCAL: single-node Trino on localhost:8081.
    UAT/PROD: Trino cluster on internal hostname.
    """
    host = os.getenv("TRINO_HOST", "localhost")
    port = int(os.getenv("TRINO_PORT", "8081"))
    user = os.getenv("TRINO_USER", "dev")
    catalog = os.getenv("TRINO_CATALOG", "minio")
    schema = os.getenv("TRINO_SCHEMA", "default")

    logger.debug("Trino connection → %s:%s (catalog=%s)", host, port, catalog)

    return trino.dbapi.connect(
        host=host,
        port=port,
        user=user,
        catalog=catalog,
        schema=schema,
        http_scheme="http" if IS_LOCAL else "https",
    )


def execute_trino_query(sql: str) -> list[dict[str, Any]]:
    """Execute a SQL query on Trino and return rows as list of dicts."""
    conn = get_trino_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        columns = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()
        return [dict(zip(columns, row)) for row in rows]
    except Exception as e:
        logger.error("Trino query failed: %s\nSQL: %s", e, sql)
        raise
    finally:
        conn.close()


def _execute_duckdb_query(sql: str) -> list[dict[str, Any]]:
    """Execute a SQL query on the local DuckDB database."""
    import duckdb
    # Default: <repo root>/data_platform_local.duckdb, where dbt writes it.
    # Override with DUCKDB_PATH when the file lives elsewhere.
    default_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "data_platform_local.duckdb")
    )
    db_path = os.getenv("DUCKDB_PATH", default_path)
    conn = duckdb.connect(db_path, read_only=True)
    try:
        result = conn.execute(sql).df()
        return result.to_dict(orient="records")
    except Exception as e:
        logger.error("DuckDB query failed: %s\nSQL: %s", e, sql)
        raise
    finally:
        conn.close()


def execute_query(sql: str) -> list[dict[str, Any]]:
    """
    Execute a query against the right engine for the current environment.
    LOCAL  → DuckDB (where dbt models actually live locally)
    UAT/PROD → Trino
    """
    if IS_LOCAL:
        return _execute_duckdb_query(sql)
    return execute_trino_query(sql)


# ── Qdrant ────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_qdrant_client() -> QdrantClient:
    """Returns a Qdrant client for the current environment."""
    host = os.getenv("QDRANT_HOST", "localhost")
    port = int(os.getenv("QDRANT_PORT", "6333"))
    logger.debug("Qdrant client → %s:%s", host, port)
    return QdrantClient(host=host, port=port)


# ── Ollama / LLM ──────────────────────────────────────────────

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
DEFAULT_MODEL = os.getenv("LLM_MODEL", "llama3.1:8b")


def _get_ollama_client() -> ollama.Client:
    return ollama.Client(host=OLLAMA_HOST)


def call_llm(prompt: str, system: str | None = None, model: str = DEFAULT_MODEL) -> str:
    """
    Single LLM call via Ollama. Free, local, no API key.
    For multi-turn conversations, use AssistantSession in llm_assistant/assistant.py.
    """
    client = _get_ollama_client()
    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    try:
        response = client.chat(model=model, messages=messages)
        return response["message"]["content"]
    except Exception as e:
        logger.error("Ollama call failed (model=%s, host=%s): %s", model, OLLAMA_HOST, e)
        raise


# ── Slack ─────────────────────────────────────────────────────

def send_slack_alert(message: str, channel: str = "#data-platform-alerts") -> None:
    """Send a Slack message. Silently skips if SLACK_WEBHOOK_URL is not set (local dev)."""
    from slack_sdk.webhook import WebhookClient

    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
    if not webhook_url:
        logger.debug("SLACK_WEBHOOK_URL not set — skipping Slack alert: %s", message)
        return

    try:
        client = WebhookClient(webhook_url)
        client.send(text=f"[{ENV.upper()}] {message}")
    except Exception as e:
        logger.error("Failed to send Slack alert: %s", e)
