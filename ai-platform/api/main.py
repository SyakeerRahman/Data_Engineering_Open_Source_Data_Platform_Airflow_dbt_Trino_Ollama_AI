"""
FastAPI — Unified AI Platform entry point

Endpoints:
  POST /text-to-sql         question → SQL → Trino result
  POST /rag                 question → document answer
  POST /assistant/chat      LLM chat with session history
  POST /assistant/sftp-script  generate SFTP push script
  GET  /health
"""

import logging
import os
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ENV = os.getenv("ENV", "local")

app = FastAPI(
    title="Data Platform AI API",
    description="Text-to-SQL, RAG, LLM Assistant endpoints",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)


# ── Request / Response models ─────────────────────────────────

class TextToSQLRequest(BaseModel):
    question: str
    max_results: int = 100


class TextToSQLResponse(BaseModel):
    question: str
    sql: str
    results: list[dict[str, Any]]
    error: str | None = None


class RAGRequest(BaseModel):
    question: str
    top_k: int = 5


class RAGResponse(BaseModel):
    question: str
    answer: str
    sources: list[str]


class ChatRequest(BaseModel):
    session_id: str
    message: str


class ChatResponse(BaseModel):
    session_id: str
    response: str


class SFTPScriptRequest(BaseModel):
    description: str      # e.g. "push daily sales report from S3 to partner SFTP"
    source_path: str      # e.g. "s3://data-platform-prod/curated/finance/"
    sftp_host: str
    sftp_user: str
    file_pattern: str     # e.g. "sales_*.parquet"


class SFTPScriptResponse(BaseModel):
    script: str


# ── Health ────────────────────────────────────────────────────

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "environment": ENV}


# ── Text-to-SQL ───────────────────────────────────────────────

@app.post("/text-to-sql", response_model=TextToSQLResponse)
def text_to_sql(req: TextToSQLRequest) -> TextToSQLResponse:
    try:
        from text_to_sql.engine import TextToSQLEngine
        engine = TextToSQLEngine()
        result = engine.query(req.question)
        return TextToSQLResponse(
            question=req.question,
            sql=result["sql"],
            results=result["results"][: req.max_results],
            error=result.get("error"),
        )
    except Exception as e:
        logger.exception("text-to-sql failed")
        raise HTTPException(status_code=500, detail=str(e))


# ── RAG ───────────────────────────────────────────────────────

@app.post("/rag", response_model=RAGResponse)
def rag_query(req: RAGRequest) -> RAGResponse:
    try:
        from rag.engine import RAGEngine
        engine = RAGEngine()
        result = engine.query(req.question, top_k=req.top_k)
        return RAGResponse(
            question=req.question,
            answer=result["answer"],
            sources=result["sources"],
        )
    except Exception as e:
        logger.exception("rag query failed")
        raise HTTPException(status_code=500, detail=str(e))


# ── LLM Assistant ─────────────────────────────────────────────

@app.post("/assistant/chat", response_model=ChatResponse)
def assistant_chat(req: ChatRequest) -> ChatResponse:
    try:
        from llm_assistant.assistant import AssistantSession
        session = AssistantSession.get_or_create(req.session_id)
        response = session.chat(req.message)
        return ChatResponse(session_id=req.session_id, response=response)
    except Exception as e:
        logger.exception("assistant chat failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/assistant/sftp-script", response_model=SFTPScriptResponse)
def sftp_script(req: SFTPScriptRequest) -> SFTPScriptResponse:
    try:
        from llm_assistant.assistant import generate_sftp_script
        script = generate_sftp_script(
            description=req.description,
            source_path=req.source_path,
            sftp_host=req.sftp_host,
            sftp_user=req.sftp_user,
            file_pattern=req.file_pattern,
        )
        return SFTPScriptResponse(script=script)
    except Exception as e:
        logger.exception("sftp script generation failed")
        raise HTTPException(status_code=500, detail=str(e))
