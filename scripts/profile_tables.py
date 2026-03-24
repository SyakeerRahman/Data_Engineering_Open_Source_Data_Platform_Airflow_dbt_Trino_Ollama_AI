"""
profile_tables.py — Bootstrap dbt schema.yml from Glue/DuckDB + LLM

For each table in a domain:
  1. Read column names + types from DuckDB (local) or Glue Catalog (UAT/PROD)
  2. Sample 5 rows
  3. Ask the LLM to generate table + column descriptions as JSON
  4. Write a draft schema.yml to models/staging/<domain>/schema.yml

Usage:
    python scripts/profile_tables.py --domain crm
    python scripts/profile_tables.py --domain finance
    python scripts/profile_tables.py --domain ops
    python scripts/profile_tables.py --all

Cost: ~$2-5 in Claude API for all 500 tables (or free with Ollama locally).
Run once per domain. Review the output, fix wrong assumptions, then commit.
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

# Allow imports from ai-platform/shared
sys.path.insert(0, str(Path(__file__).parent.parent / "ai-platform"))

from shared.clients import call_llm, execute_query

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

ENV = os.getenv("ENV", "local")
IS_LOCAL = ENV == "local"

# ── Domain → source schema mapping ────────────────────────────

DOMAIN_CONFIG = {
    "crm": {
        "source_schema": "source_crm",
        "staging_prefix": "stg_crm",
        "tables": ["customers", "contacts"],
        "meta_owner": "data-engineering",
        "meta_domain": "crm",
        "meta_source_system": "salesforce",
        "meta_update_frequency": "daily",
    },
    "finance": {
        "source_schema": "source_finance",
        "staging_prefix": "stg_finance",
        "tables": ["transactions", "invoices"],
        "meta_owner": "data-engineering",
        "meta_domain": "finance",
        "meta_source_system": "erp",
        "meta_update_frequency": "daily",
    },
    "ops": {
        "source_schema": "source_ops",
        "staging_prefix": "stg_ops",
        "tables": ["orders", "products"],
        "meta_owner": "data-engineering",
        "meta_domain": "ops",
        "meta_source_system": "operations_db",
        "meta_update_frequency": "daily",
    },
}

OUTPUT_BASE = Path(__file__).parent.parent / "dbt_project" / "models" / "staging"


# ── Schema discovery ───────────────────────────────────────────

def _get_columns_local(schema: str, table: str) -> list[dict]:
    """Get column names + types from DuckDB."""
    rows = execute_query(f"DESCRIBE {schema}.{table}")
    return [{"name": r["column_name"], "type": r["column_type"]} for r in rows]


def _get_columns_glue(database: str, table: str) -> list[dict]:
    """Get column names + types from AWS Glue Data Catalog."""
    import boto3
    client = boto3.client("glue", region_name=os.getenv("AWS_REGION", "ap-southeast-1"))
    response = client.get_table(DatabaseName=database, Name=table)
    cols = response["Table"]["StorageDescriptor"]["Columns"]
    return [{"name": c["Name"], "type": c["Type"]} for c in cols]


def _get_columns(schema: str, table: str) -> list[dict]:
    if IS_LOCAL:
        return _get_columns_local(schema, table)
    return _get_columns_glue(schema, table)


def _sample_rows(schema: str, table: str, n: int = 5) -> list[dict]:
    """Sample rows from the table for LLM context."""
    try:
        return execute_query(f"SELECT * FROM {schema}.{table} LIMIT {n}")
    except Exception as e:
        logger.warning("Could not sample %s.%s: %s", schema, table, e)
        return []


# ── LLM description generation ────────────────────────────────

def _build_profiling_prompt(
    table_name: str,
    source_schema: str,
    columns: list[dict],
    sample_rows: list[dict],
) -> str:
    col_list = "\n".join(f"  - {c['name']} ({c['type']})" for c in columns)
    sample_str = json.dumps(sample_rows, indent=2, default=str) if sample_rows else "  (no sample available)"

    return f"""You are a data documentation expert for a Malaysian company's data platform.

Given the table "{source_schema}.{table_name}" with the following structure:

Columns:
{col_list}

Sample rows (5 rows):
{sample_str}

Generate descriptions for this table and each column.
Return ONLY valid JSON in this exact format — no explanation, no markdown:

{{
  "table_description": "One sentence describing what this table represents, its source system, and how it should be used.",
  "primary_key": "column_name that uniquely identifies each row",
  "pii": true or false (does this table contain personally identifiable information?),
  "tier": 1 (use 1 for core business tables, 2 for supporting tables, 3 for reference/lookup),
  "columns": {{
    "column_name": "Plain English description of what this column means. Include units (e.g. MYR) where relevant.",
    ...
  }}
}}"""


def _call_llm_for_descriptions(prompt: str) -> dict:
    """Call LLM and parse JSON response. Returns empty dict on failure."""
    raw = call_llm(prompt)

    # Strip markdown code fences if present
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try to find JSON block within the response
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end])
            except json.JSONDecodeError:
                pass
        logger.warning("Could not parse LLM response as JSON. Raw:\n%s", raw[:500])
        return {}


# ── schema.yml generation ──────────────────────────────────────

def _build_schema_yml(
    domain_cfg: dict,
    table: str,
    columns: list[dict],
    descriptions: dict,
) -> str:
    """Build a schema.yml entry for one staging model."""
    staging_prefix = domain_cfg["staging_prefix"]
    model_name = f"{staging_prefix}__{table}"

    table_desc = descriptions.get("table_description", f"Staging model for {table}.")
    primary_key = descriptions.get("primary_key", f"{table[:-1]}_id")  # guess: strip trailing 's'
    pii = descriptions.get("pii", False)
    tier = descriptions.get("tier", 2)
    col_descriptions = descriptions.get("columns", {})

    lines = [
        "version: 2",
        "",
        "models:",
        f"  - name: {model_name}",
        f"    description: >",
        f"      {table_desc}",
        f"    meta:",
        f"      owner: \"{domain_cfg['meta_owner']}\"",
        f"      domain: \"{domain_cfg['meta_domain']}\"",
        f"      tier: {tier}",
        f"      pii: {str(pii).lower()}",
        f"      source_system: \"{domain_cfg['meta_source_system']}\"",
        f"      update_frequency: \"{domain_cfg['meta_update_frequency']}\"",
        f"      primary_key: \"{primary_key}\"",
        f"    columns:",
    ]

    for col in columns:
        col_name = col["name"]
        col_desc = col_descriptions.get(col_name, f"Column {col_name}.")

        lines.append(f"      - name: {col_name}")
        lines.append(f"        description: \"{col_desc}\"")

        # Auto-add tests for primary key
        if col_name == primary_key:
            lines.append(f"        tests:")
            lines.append(f"          - unique")
            lines.append(f"          - not_null")

    lines.append("")
    return "\n".join(lines)


# ── Per-domain processing ──────────────────────────────────────

def profile_domain(domain: str) -> None:
    if domain not in DOMAIN_CONFIG:
        logger.error("Unknown domain: %s. Choose from: %s", domain, list(DOMAIN_CONFIG.keys()))
        return

    cfg = DOMAIN_CONFIG[domain]
    source_schema = cfg["source_schema"]
    output_dir = OUTPUT_BASE / domain
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "schema.yml"

    logger.info("Profiling domain: %s (%d tables)", domain, len(cfg["tables"]))

    all_entries: list[str] = ["version: 2", "", "models:"]

    for table in cfg["tables"]:
        logger.info("  Processing: %s.%s", source_schema, table)

        try:
            columns = _get_columns(source_schema, table)
        except Exception as e:
            logger.error("  Could not get columns for %s.%s: %s", source_schema, table, e)
            continue

        sample = _sample_rows(source_schema, table)
        prompt = _build_profiling_prompt(table, source_schema, columns, sample)

        logger.info("  Calling LLM for descriptions...")
        descriptions = _call_llm_for_descriptions(prompt)
        if not descriptions:
            logger.warning("  LLM returned no usable output for %s — using placeholder", table)

        yml = _build_schema_yml(cfg, table, columns, descriptions)
        # Skip the "version: 2\n\nmodels:" header — we'll combine all tables
        model_lines = yml.split("\n")
        # Find where the model entry starts (after "models:")
        try:
            models_idx = model_lines.index("models:") + 1
            all_entries.extend(model_lines[models_idx:])
            all_entries.append("")
        except ValueError:
            all_entries.extend(model_lines)
            all_entries.append("")

    final_yml = "\n".join(all_entries)

    with open(output_path, "w") as f:
        f.write(final_yml)

    logger.info("Written: %s", output_path)
    logger.info("Review this file, fix any wrong assumptions, then commit.")


# ── CLI ────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap dbt schema.yml from table structure + LLM descriptions"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--domain", choices=list(DOMAIN_CONFIG.keys()), help="Profile a single domain")
    group.add_argument("--all", action="store_true", help="Profile all domains")

    args = parser.parse_args()

    if args.all:
        for domain in DOMAIN_CONFIG:
            profile_domain(domain)
    else:
        profile_domain(args.domain)


if __name__ == "__main__":
    main()
