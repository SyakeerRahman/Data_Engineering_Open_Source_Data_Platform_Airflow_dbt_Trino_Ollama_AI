"""
LLM Assistant

Two capabilities:
1. AssistantSession — multi-turn chat with memory, knows the data platform context
2. generate_sftp_script — describe what you want, get a ready-to-run Python script

Used by:
- Streamlit UI (llm_assistant/streamlit_app.py)
- FastAPI endpoints POST /assistant/chat and POST /assistant/sftp-script
- JupyterHub %%ai magic (future)
"""

import logging
import os
from dataclasses import dataclass, field

from shared.clients import call_llm

logger = logging.getLogger(__name__)

# System prompt — gives the LLM context about the data platform
_SYSTEM_PROMPT = """You are a data platform assistant for a Malaysian company.
You help data engineers, analysts, and data ops teams work with the data platform.

Platform context:
- Data lake on AWS S3 (MinIO locally), 500 source tables
- dbt Core for transformations (staging → intermediate → marts)
- Trino as the main query engine, Athena as fallback
- Domains: CRM (customers, contacts), Finance (transactions, invoices), Ops (orders, products)
- Currency is always MYR (Malaysian Ringgit)
- Key tables: stg_crm__customers, stg_finance__transactions, stg_ops__orders

You can help with:
- Explaining SQL queries
- Writing dbt models and tests
- Generating Python scripts for data tasks
- Answering questions about the data (e.g. what does a column mean)
- Debugging data pipeline issues

Be concise and practical. When writing code, make it production-ready.
"""


# ── Session management ────────────────────────────────────────

_sessions: dict[str, "AssistantSession"] = {}


@dataclass
class AssistantSession:
    session_id: str
    messages: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def get_or_create(cls, session_id: str) -> "AssistantSession":
        if session_id not in _sessions:
            _sessions[session_id] = cls(session_id=session_id)
            logger.info("New assistant session: %s", session_id)
        return _sessions[session_id]

    @classmethod
    def clear(cls, session_id: str) -> None:
        _sessions.pop(session_id, None)

    def chat(self, message: str) -> str:
        """Send a message and get a response. Maintains full conversation history."""
        self.messages.append({"role": "user", "content": message})

        # Build the full conversation prompt for Ollama
        # Ollama's chat API handles multi-turn natively
        import ollama
        from shared.clients import OLLAMA_HOST, DEFAULT_MODEL

        client = ollama.Client(host=OLLAMA_HOST)
        all_messages = [{"role": "system", "content": _SYSTEM_PROMPT}] + self.messages

        try:
            response = client.chat(model=DEFAULT_MODEL, messages=all_messages)
            reply = response["message"]["content"]
            self.messages.append({"role": "assistant", "content": reply})
            return reply
        except Exception as e:
            logger.error("Assistant chat failed: %s", e)
            raise

    def get_history(self) -> list[dict[str, str]]:
        return self.messages.copy()


# ── SFTP Script Generator ─────────────────────────────────────

def generate_sftp_script(
    description: str,
    source_path: str,
    sftp_host: str,
    sftp_user: str,
    file_pattern: str,
) -> str:
    """
    Generate a production-ready Python SFTP push script.

    Args:
        description: Plain English description of the task
        source_path: Where files come from (S3 path or local path)
        sftp_host: Partner SFTP hostname
        sftp_user: SFTP username
        file_pattern: File glob pattern e.g. "sales_*.parquet"

    Returns:
        Complete Python script as a string
    """
    prompt = f"""Write a complete, production-ready Python script that does the following:

Task: {description}

Details:
- Source path: {source_path}
- SFTP host: {sftp_host}
- SFTP user: {sftp_user}
- File pattern: {file_pattern}
- Environment: AWS (or MinIO locally), use boto3 for S3 operations
- Use paramiko for SFTP
- SFTP password and SSH key path should come from environment variables
- Add proper logging (use Python logging module, not print)
- Add error handling with try/except on all external calls
- Add a main() function
- Script should be runnable standalone

Return ONLY the Python script, no explanation.
"""

    return call_llm(prompt, system="You are a Python expert writing production data engineering scripts.")
