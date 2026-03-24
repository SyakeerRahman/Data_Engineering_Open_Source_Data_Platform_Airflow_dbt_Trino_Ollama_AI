"""
Unit tests for FastAPI endpoints.
Uses httpx test client — no running services required.
External calls (Trino, Qdrant, Anthropic) are mocked.
"""

import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


@pytest.mark.unit
def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.unit
def test_health_returns_environment():
    response = client.get("/health")
    assert "environment" in response.json()


@pytest.mark.unit
def test_text_to_sql_success():
    mock_result = {
        "sql": "SELECT customer_id, revenue_myr FROM staging.stg_crm__customers LIMIT 10",
        "results": [{"customer_id": "CUST-001", "revenue_myr": 125000.0}],
        "error": None,
    }
    with patch("text_to_sql.engine.TextToSQLEngine") as MockEngine:
        MockEngine.return_value.query.return_value = mock_result
        response = client.post("/text-to-sql", json={"question": "show me top customers by revenue"})

    assert response.status_code == 200
    data = response.json()
    assert "sql" in data
    assert "results" in data
    assert data["error"] is None


@pytest.mark.unit
def test_text_to_sql_handles_engine_error():
    with patch("text_to_sql.engine.TextToSQLEngine") as MockEngine:
        MockEngine.return_value.query.side_effect = RuntimeError("Qdrant not available")
        response = client.post("/text-to-sql", json={"question": "show revenue by region"})

    assert response.status_code == 500


@pytest.mark.unit
def test_rag_success():
    mock_result = {
        "answer": "The CRM table stg_crm__customers contains customer segments.",
        "sources": ["s3://data-platform/docs/crm_overview.pdf"],
    }
    with patch("rag.engine.RAGEngine") as MockRAG:
        MockRAG.return_value.query.return_value = mock_result
        response = client.post("/rag", json={"question": "what is in the CRM table?"})

    assert response.status_code == 200
    assert "answer" in response.json()


@pytest.mark.unit
def test_sftp_script_success():
    mock_script = "import paramiko\n# Generated SFTP script\n..."
    with patch("llm_assistant.assistant.generate_sftp_script", return_value=mock_script):
        response = client.post("/assistant/sftp-script", json={
            "description": "push daily sales report",
            "source_path": "s3://data-platform-prod/curated/finance/",
            "sftp_host": "sftp.partner.com",
            "sftp_user": "dataops",
            "file_pattern": "sales_*.parquet",
        })

    assert response.status_code == 200
    assert "script" in response.json()
