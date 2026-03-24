# SQL Compatibility: LOCAL (DuckDB) vs UAT/PROD (Athena/Trino)

DuckDB and Athena/Trino are not 100% SQL-compatible.
This file tracks every known divergence so developers know what to guard.

## How to Guard

```sql
{% if target.name == 'local' %}
    -- DuckDB-compatible syntax
{% else %}
    -- Athena / Trino syntax
{% endif %}
```

---

## Known Divergences

| Feature               | DuckDB (local)                          | Athena / Trino (uat/prod)              |
|-----------------------|-----------------------------------------|----------------------------------------|
| Repair partitions     | Not applicable (no partitions locally)  | `MSCK REPAIR TABLE schema.table`       |
| Unload to S3          | Not supported                           | `UNLOAD (SELECT ...) TO 's3://...'`    |
| Partition projection  | Not supported — skip locally            | Glue table properties + DDL            |
| Date trunc            | `date_trunc('month', col)`              | `date_trunc('month', col)` (same)      |
| Current timestamp     | `now()`                                 | `current_timestamp`                    |
| String concat         | `||` or `concat()`                      | `||` or `concat()` (same)             |
| Array functions       | `list_agg()`, `array_agg()`             | `array_agg()` (Trino), limited Athena  |
| Regex                 | `regexp_matches()`                      | `regexp_like()` (Trino/Athena)         |
| JSON extract          | `col->>'key'` or `json_extract_string`  | `json_extract_scalar(col, '$.key')`    |

## Rules

- Models in `models/staging/` and `models/intermediate/` must work on all targets.
- Models in `models/marts/` that use Athena-only syntax must use the `{% if target.name %}` guard.
- CI runs `dbt parse` on the `uat` target in Stage 1 — parse errors block merge.
- No DuckDB-specific functions (`read_parquet()`, `read_csv_auto()`, etc.) in model SQL.
  Those belong in `seeds/` or `scripts/` only.
