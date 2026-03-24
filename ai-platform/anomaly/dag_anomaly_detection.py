"""
Anomaly Detection DAG

Runs after dbt completes. For each monitored table/metric:
  1. Pull the current metric value from DuckDB (local) or Trino (UAT/PROD)
  2. Compute Z-score vs 30-day rolling mean/std
  3. Alert to Slack + log to DataHub if |Z| > threshold

Triggered by Airflow after dbt build succeeds.
Schedule: daily at 06:00 MYT (UTC+8 → 22:00 UTC)

Phase 2 upgrade: replace per-run metric queries with a pre-built
metrics.daily_table_stats table so history is stable over time.
"""

import logging
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

logger = logging.getLogger(__name__)

# ── Config ─────────────────────────────────────────────────────

Z_SCORE_THRESHOLD = 3.0
LOOKBACK_DAYS = 30

# Each entry defines one metric to monitor.
# metric_sql must return a single numeric value.
MONITOR_CONFIG = [
    {
        "name": "stg_crm__customers_row_count",
        "table": "staging.stg_crm__customers",
        "metric_sql": "SELECT COUNT(*) FROM staging.stg_crm__customers",
        "description": "Daily row count for stg_crm__customers",
    },
    {
        "name": "stg_finance__transactions_row_count",
        "table": "staging.stg_finance__transactions",
        "metric_sql": "SELECT COUNT(*) FROM staging.stg_finance__transactions",
        "description": "Daily row count for stg_finance__transactions",
    },
    {
        "name": "stg_finance__transactions_total_amount",
        "table": "staging.stg_finance__transactions",
        "metric_sql": (
            "SELECT COALESCE(SUM(amount_myr), 0) "
            "FROM staging.stg_finance__transactions "
            "WHERE status = 'completed'"
        ),
        "description": "Total completed transaction amount (MYR)",
    },
    {
        "name": "stg_ops__orders_row_count",
        "table": "staging.stg_ops__orders",
        "metric_sql": "SELECT COUNT(*) FROM staging.stg_ops__orders",
        "description": "Daily row count for stg_ops__orders",
    },
]


# ── Helpers ────────────────────────────────────────────────────

def _fetch_current_value(metric_sql: str) -> float | None:
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from shared.clients import execute_query

    try:
        rows = execute_query(metric_sql)
        if not rows:
            return None
        return float(list(rows[0].values())[0])
    except Exception as e:
        logger.error("Metric query failed: %s — %s", metric_sql, e)
        return None


def _fetch_history(monitor_name: str) -> list[float]:
    """
    Fetch 30-day metric history.

    Phase 1 (now): query a simple audit table if it exists, else return empty.
    Phase 2: always populated — Airflow writes each day's value on success.

    Schema expected:
        metrics.anomaly_history(monitor_name TEXT, run_date DATE, value DOUBLE)
    """
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from shared.clients import execute_query

    sql = f"""
        SELECT value
        FROM metrics.anomaly_history
        WHERE monitor_name = '{monitor_name}'
          AND run_date >= CURRENT_DATE - INTERVAL '{LOOKBACK_DAYS}' DAY
        ORDER BY run_date ASC
    """
    try:
        rows = execute_query(sql)
        return [float(r["value"]) for r in rows]
    except Exception:
        # Table doesn't exist yet — expected in Phase 1
        return []


def _store_value(monitor_name: str, value: float) -> None:
    """Persist today's metric value for future anomaly history (best-effort)."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from shared.clients import execute_query

    sql = f"""
        INSERT INTO metrics.anomaly_history (monitor_name, run_date, value)
        VALUES ('{monitor_name}', CURRENT_DATE, {value})
    """
    try:
        execute_query(sql)
    except Exception as e:
        logger.debug("Could not store metric history (table may not exist yet): %s", e)


def _compute_z_score(history: list[float], current: float) -> float | None:
    if len(history) < 7:
        return None

    import statistics
    mean = statistics.mean(history)
    try:
        std = statistics.stdev(history)
    except statistics.StatisticsError:
        return None

    if std == 0:
        return None  # constant series — no anomaly possible

    return (current - mean) / std


def _alert_slack(monitor_name: str, z_score: float, current: float, description: str) -> None:
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from shared.clients import send_slack_alert

    direction = "spike" if z_score > 0 else "drop"
    message = (
        f":rotating_light: *Anomaly detected* — `{monitor_name}`\n"
        f"*Metric*: {description}\n"
        f"*Current value*: {current:,.2f}\n"
        f"*Z-score*: {z_score:.2f} ({direction})\n"
        f"*Threshold*: ±{Z_SCORE_THRESHOLD}"
    )
    send_slack_alert(message)


def _log_to_datahub(monitor_name: str, z_score: float, current: float) -> None:
    datahub_url = os.getenv("DATAHUB_GMS_URL", "")
    if not datahub_url:
        logger.debug("DATAHUB_GMS_URL not set — skipping DataHub anomaly log")
        return

    try:
        import requests
        payload = {
            "customProperties": {
                "anomaly_monitor": monitor_name,
                "z_score": str(round(z_score, 3)),
                "current_value": str(current),
                "detected_at": datetime.utcnow().isoformat(),
            }
        }
        requests.post(
            f"{datahub_url}/aspects?action=ingestProposal",
            json=payload,
            timeout=10,
        )
    except Exception as e:
        logger.warning("DataHub anomaly log failed: %s", e)


# ── Main task ──────────────────────────────────────────────────

def run_anomaly_checks(**context) -> None:
    """Iterate MONITOR_CONFIG, compute Z-scores, alert if needed."""
    anomalies_found = 0

    for config in MONITOR_CONFIG:
        name = config["name"]
        metric_sql = config["metric_sql"]
        description = config["description"]

        logger.info("Checking: %s", name)

        current = _fetch_current_value(metric_sql)
        if current is None:
            logger.warning("%s: could not fetch current value — skipping", name)
            continue

        # Persist for future history
        _store_value(name, current)

        history = _fetch_history(name)
        # Exclude today's value we just stored from the history window
        history_window = history[:-1] if history else []

        z = _compute_z_score(history_window, current)
        if z is None:
            logger.info("%s: current=%.2f — not enough history for Z-score yet", name, current)
            continue

        logger.info("%s: current=%.2f, Z=%.2f", name, current, z)

        if abs(z) > Z_SCORE_THRESHOLD:
            logger.warning("ANOMALY DETECTED: %s Z=%.2f (threshold=%.1f)", name, z, Z_SCORE_THRESHOLD)
            anomalies_found += 1
            _alert_slack(name, z, current, description)
            _log_to_datahub(name, z, current)

    logger.info(
        "Anomaly check complete — %d/%d monitors flagged",
        anomalies_found,
        len(MONITOR_CONFIG),
    )


# ── DAG ────────────────────────────────────────────────────────

default_args = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="dag_anomaly_detection",
    description="Post-dbt Z-score anomaly detection on key table metrics",
    schedule_interval="0 22 * * *",  # 06:00 MYT = 22:00 UTC
    start_date=datetime(2024, 1, 1),
    catchup=False,
    default_args=default_args,
    tags=["ai", "monitoring", "data-quality"],
) as dag:

    run_anomaly_checks_task = PythonOperator(
        task_id="run_anomaly_checks",
        python_callable=run_anomaly_checks,
        provide_context=True,
    )
