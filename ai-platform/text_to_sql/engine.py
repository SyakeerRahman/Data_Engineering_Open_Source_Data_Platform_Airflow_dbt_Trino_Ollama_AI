"""
Text-to-SQL Engine

Flow:
  user question
    → embed (HuggingFace all-MiniLM-L6-v2)
    → Qdrant search (top-5 relevant tables)
    → build prompt with table schemas
    → Claude API → SQL
    → execute on Trino
    → return results

Never dumps all 500 schemas into context.
"""

import logging
from dataclasses import dataclass
from typing import Any

from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

from shared.clients import call_llm, execute_query, get_qdrant_client

logger = logging.getLogger(__name__)

COLLECTION_NAME = "table_schemas"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
VECTOR_SIZE = 384
TOP_K_TABLES = 5


@dataclass
class TableSchema:
    table_id: str          # e.g. "crm.stg_crm__customers"
    description: str
    domain: str
    primary_key: str
    update_frequency: str
    columns: list[dict]    # [{name, description, type}]

    def to_embedding_text(self) -> str:
        """Build a rich text representation for embedding."""
        col_text = ", ".join(
            f"{c['name']} ({c.get('type', 'unknown')}): {c.get('description', '')}"
            for c in self.columns
        )
        return (
            f"Table: {self.table_id}\n"
            f"Description: {self.description}\n"
            f"Domain: {self.domain}\n"
            f"Primary key: {self.primary_key}\n"
            f"Update frequency: {self.update_frequency}\n"
            f"Columns: {col_text}"
        )

    def to_prompt_context(self) -> str:
        """Build the schema context string included in the LLM prompt."""
        col_lines = "\n".join(
            f"  - {c['name']} ({c.get('type', 'unknown')}): {c.get('description', '')}"
            for c in self.columns
        )
        return (
            f"Table: {self.table_id}\n"
            f"Description: {self.description}\n"
            f"Primary key: {self.primary_key}\n"
            f"Columns:\n{col_lines}"
        )


class SchemaIndexer:
    """Indexes table schemas from dbt manifest / Glue Catalog into Qdrant."""

    def __init__(self) -> None:
        self.qdrant = get_qdrant_client()
        self.model = SentenceTransformer(EMBEDDING_MODEL)

    def _ensure_collection(self) -> None:
        existing = [c.name for c in self.qdrant.get_collections().collections]
        if COLLECTION_NAME not in existing:
            self.qdrant.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
            )
            logger.info("Created Qdrant collection: %s", COLLECTION_NAME)

    def index_schema(self, schema: TableSchema, point_id: int) -> None:
        """Embed and upsert a single table schema."""
        self._ensure_collection()
        text = schema.to_embedding_text()
        vector = self.model.encode(text).tolist()
        self.qdrant.upsert(
            collection_name=COLLECTION_NAME,
            points=[
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload={
                        "table_id": schema.table_id,
                        "description": schema.description,
                        "domain": schema.domain,
                        "primary_key": schema.primary_key,
                        "update_frequency": schema.update_frequency,
                        "columns": schema.columns,
                        "prompt_context": schema.to_prompt_context(),
                    },
                )
            ],
        )

    def reindex_all(self) -> None:
        """
        Full reindex from dbt manifest.
        In LOCAL: reads from dbt target/manifest.json (generated after dbt compile).
        In UAT/PROD: reads from S3 dbt-artifacts/manifest.json.
        Called nightly by Airflow dag_schema_index.py.
        """
        import json
        import os

        manifest_path = os.path.join(
            os.path.dirname(__file__), "../../dbt_project/target/manifest.json"
        )

        if not os.path.exists(manifest_path):
            logger.warning(
                "dbt manifest not found at %s. Run 'dbt compile' first.", manifest_path
            )
            return

        with open(manifest_path) as f:
            manifest = json.load(f)

        nodes = manifest.get("nodes", {})
        indexed = 0
        for point_id, (node_id, node) in enumerate(nodes.items()):
            if node.get("resource_type") != "model":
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
            self.index_schema(schema, point_id)
            indexed += 1

        logger.info("Indexed %d table schemas into Qdrant.", indexed)


class TextToSQLEngine:
    """Converts a natural language question to SQL and executes it on Trino."""

    def __init__(self) -> None:
        self.qdrant = get_qdrant_client()
        self.model = SentenceTransformer(EMBEDDING_MODEL)

    def _retrieve_schemas(self, question: str) -> list[str]:
        """Embed the question and retrieve top-K relevant table schemas from Qdrant."""
        vector = self.model.encode(question).tolist()
        results = self.qdrant.query_points(
            collection_name=COLLECTION_NAME,
            query=vector,
            limit=TOP_K_TABLES,
            with_payload=True,
        )
        return [hit.payload["prompt_context"] for hit in results.points]

    def _build_prompt(self, question: str, schemas: list[str]) -> str:
        import os
        is_local = os.getenv("ENV", "local") == "local"
        dialect = "DuckDB" if is_local else "Trino"
        schema_prefix = "staging" if is_local else "curated"
        schema_context = "\n\n".join(schemas)
        return (
            f"You are a SQL expert. Write a single valid {dialect} SQL query.\n"
            f"Rules:\n"
            f"- ALWAYS include FROM clause\n"
            f"- Use fully qualified table names: {schema_prefix}.table_name\n"
            f"- Return ONLY the SQL, no explanation, no markdown, no code fences\n"
            f"- End query with semicolon\n\n"
            f"Example of correct output:\n"
            f"SELECT customer_segment, SUM(revenue_myr) AS total FROM {schema_prefix}.stg_crm__customers GROUP BY customer_segment;\n\n"
            f"Available tables:\n{schema_context}\n\n"
            f"Question: {question}\n\n"
            f"SQL:"
        )

    def generate_sql(self, question: str) -> str:
        """Generate SQL for a natural language question."""
        schemas = self._retrieve_schemas(question)
        if not schemas:
            raise ValueError("No relevant tables found in schema index. Run schema-index first.")

        prompt = self._build_prompt(question, schemas)
        sql = call_llm(prompt).strip()

        # Strip markdown code blocks if LLM adds them despite instructions
        if sql.startswith("```"):
            sql = sql.split("```")[1]
            if sql.startswith("sql"):
                sql = sql[3:]
        return sql.strip()

    def query(self, question: str) -> dict[str, Any]:
        """Generate SQL and execute it. Returns sql + results."""
        sql = self.generate_sql(question)
        logger.info("Generated SQL: %s", sql)
        try:
            results = execute_query(sql)
            return {"sql": sql, "results": results, "error": None}
        except Exception as e:
            logger.error("SQL execution failed: %s", e)
            return {"sql": sql, "results": [], "error": str(e)}
