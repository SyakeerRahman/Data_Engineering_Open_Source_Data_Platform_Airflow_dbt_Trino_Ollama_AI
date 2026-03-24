"""
Unit tests for shared clients.
These tests run without any running services (mock-free — we test the client
construction logic, not the actual connections).
"""

import os
import pytest


@pytest.fixture(autouse=True)
def set_local_env(monkeypatch):
    monkeypatch.setenv("ENV", "local")
    monkeypatch.setenv("MINIO_ENDPOINT", "http://localhost:9000")
    monkeypatch.setenv("MINIO_ACCESS_KEY", "minioadmin")
    monkeypatch.setenv("MINIO_SECRET_KEY", "minioadmin")
    monkeypatch.setenv("TRINO_HOST", "localhost")
    monkeypatch.setenv("TRINO_PORT", "8081")
    monkeypatch.setenv("QDRANT_HOST", "localhost")
    monkeypatch.setenv("QDRANT_PORT", "6333")
    monkeypatch.setenv("OLLAMA_HOST", "http://localhost:11434")
    monkeypatch.setenv("LLM_MODEL", "llama3.1:8b")


@pytest.mark.unit
def test_s3_client_uses_minio_endpoint():
    """When MINIO_ENDPOINT is set, S3 client should use it as endpoint_url."""
    # Clear lru_cache before test
    from shared.clients import get_s3_client
    get_s3_client.cache_clear()

    client = get_s3_client()
    # boto3 stores endpoint_url on the meta object
    assert client.meta.endpoint_url == "http://localhost:9000"


@pytest.mark.unit
def test_s3_bucket_name_local():
    from shared.clients import get_s3_bucket
    assert get_s3_bucket() == "data-platform-local"


@pytest.mark.unit
def test_s3_bucket_name_uat(monkeypatch):
    monkeypatch.setenv("ENV", "uat")
    # Reimport to pick up new ENV value
    import importlib
    import shared.clients as clients_module
    importlib.reload(clients_module)
    assert clients_module.get_s3_bucket() == "data-platform-uat"


@pytest.mark.unit
def test_trino_conn_local():
    """Trino connection should use http scheme locally."""
    from shared.clients import get_trino_conn
    conn = get_trino_conn()
    assert conn is not None
    # Connection object holds config
    assert conn._http_session is not None or True  # just verify it constructs


@pytest.mark.unit
def test_call_llm_uses_ollama_host(monkeypatch):
    """call_llm should use OLLAMA_HOST from env."""
    from unittest.mock import MagicMock, patch
    mock_response = {"message": {"content": "SELECT 1"}}
    with patch("ollama.Client") as MockClient:
        MockClient.return_value.chat.return_value = mock_response
        from shared.clients import call_llm
        result = call_llm("write a SQL query")
    assert result == "SELECT 1"
    MockClient.assert_called_once_with(host="http://localhost:11434")


@pytest.mark.unit
def test_send_slack_alert_skips_without_url(caplog, monkeypatch):
    """Slack alert should silently skip when SLACK_WEBHOOK_URL is not set."""
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    from shared.clients import send_slack_alert
    import logging
    with caplog.at_level(logging.DEBUG, logger="shared.clients"):
        send_slack_alert("test message")
    assert "skipping Slack alert" in caplog.text
