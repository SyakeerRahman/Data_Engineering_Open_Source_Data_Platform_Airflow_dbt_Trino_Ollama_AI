"""
RAG Engine — Chat with internal documents

Two capabilities:
1. DocumentIngester — chunk + embed + store documents into Qdrant
2. RAGEngine — retrieve relevant chunks for a question, answer via LLM

Supported document types: PDF, plain text, Markdown
Documents stored in: S3/MinIO under docs/ prefix

Qdrant collection: "documents" (separate from "table_schemas")
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

from shared.clients import call_llm, get_qdrant_client, get_s3_client, get_s3_bucket

logger = logging.getLogger(__name__)

COLLECTION_NAME = "documents"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
VECTOR_SIZE = 384
CHUNK_SIZE = 500        # characters per chunk
CHUNK_OVERLAP = 50      # overlap between chunks
TOP_K_CHUNKS = 5


# ── Text chunking ─────────────────────────────────────────────

def _chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into overlapping chunks."""
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end].strip())
        start += chunk_size - overlap
    return [c for c in chunks if len(c) > 50]  # drop tiny trailing chunks


def _extract_text(file_path: str, content: bytes) -> str:
    """Extract plain text from a file. Supports .txt, .md, .pdf."""
    ext = Path(file_path).suffix.lower()

    if ext in (".txt", ".md"):
        return content.decode("utf-8", errors="ignore")

    if ext == ".pdf":
        try:
            import io
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(content))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except ImportError:
            logger.warning("pypdf not installed — cannot parse PDF. Install with: pip install pypdf")
            return ""

    logger.warning("Unsupported file type: %s — skipping", ext)
    return ""


# ── Document Ingester ─────────────────────────────────────────

class DocumentIngester:
    """
    Ingest documents from S3/MinIO into Qdrant.

    Usage:
        ingester = DocumentIngester()
        ingester.ingest_from_s3("docs/")          # ingest all docs under prefix
        ingester.ingest_file("path/to/doc.pdf")   # ingest a single local file
    """

    def __init__(self) -> None:
        self.qdrant = get_qdrant_client()
        self.s3 = get_s3_client()
        self.bucket = get_s3_bucket()
        self.model = SentenceTransformer(EMBEDDING_MODEL)
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        existing = [c.name for c in self.qdrant.get_collections().collections]
        if COLLECTION_NAME not in existing:
            self.qdrant.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
            )
            logger.info("Created Qdrant collection: %s", COLLECTION_NAME)

    def _ingest_chunks(self, chunks: list[str], source: str) -> int:
        """Embed and upsert chunks into Qdrant. Returns number of chunks ingested."""
        points = []
        for i, chunk in enumerate(chunks):
            vector = self.model.encode(chunk).tolist()
            # Use a stable ID based on source + chunk index
            point_id = abs(hash(f"{source}:{i}")) % (2 ** 31)
            points.append(PointStruct(
                id=point_id,
                vector=vector,
                payload={"text": chunk, "source": source, "chunk_index": i},
            ))

        if points:
            self.qdrant.upsert(collection_name=COLLECTION_NAME, points=points)

        return len(points)

    def ingest_file(self, file_path: str) -> int:
        """Ingest a local file. Returns number of chunks stored."""
        with open(file_path, "rb") as f:
            content = f.read()
        text = _extract_text(file_path, content)
        if not text.strip():
            logger.warning("No text extracted from %s", file_path)
            return 0
        chunks = _chunk_text(text)
        count = self._ingest_chunks(chunks, source=file_path)
        logger.info("Ingested %d chunks from %s", count, file_path)
        return count

    def ingest_from_s3(self, prefix: str = "docs/") -> int:
        """Ingest all supported documents from S3/MinIO under a prefix."""
        total = 0
        try:
            response = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=prefix)
            objects = response.get("Contents", [])
        except Exception as e:
            logger.error("Failed to list S3 objects: %s", e)
            return 0

        for obj in objects:
            key = obj["Key"]
            ext = Path(key).suffix.lower()
            if ext not in (".txt", ".md", ".pdf"):
                continue

            try:
                response = self.s3.get_object(Bucket=self.bucket, Key=key)
                content = response["Body"].read()
                text = _extract_text(key, content)
                if not text.strip():
                    continue
                chunks = _chunk_text(text)
                count = self._ingest_chunks(chunks, source=f"s3://{self.bucket}/{key}")
                total += count
                logger.info("Ingested %d chunks from s3://%s/%s", count, self.bucket, key)
            except Exception as e:
                logger.error("Failed to ingest %s: %s", key, e)

        logger.info("Total chunks ingested: %d", total)
        return total


# ── RAG Engine ────────────────────────────────────────────────

class RAGEngine:
    """
    Retrieval-Augmented Generation over ingested documents.

    Usage:
        engine = RAGEngine()
        result = engine.query("what is the definition of customer_segment?")
        print(result["answer"])
        print(result["sources"])
    """

    def __init__(self) -> None:
        self.qdrant = get_qdrant_client()
        self.model = SentenceTransformer(EMBEDDING_MODEL)

    def _retrieve(self, question: str, top_k: int = TOP_K_CHUNKS) -> list[dict]:
        """Embed question and retrieve top-K relevant chunks from Qdrant."""
        vector = self.model.encode(question).tolist()
        results = self.qdrant.query_points(
            collection_name=COLLECTION_NAME,
            query=vector,
            limit=top_k,
            with_payload=True,
        )
        return [
            {"text": hit.payload["text"], "source": hit.payload["source"]}
            for hit in results.points
        ]

    def _build_prompt(self, question: str, chunks: list[dict]) -> str:
        context = "\n\n---\n\n".join(
            f"Source: {c['source']}\n{c['text']}" for c in chunks
        )
        return (
            f"Answer the question using ONLY the context below. "
            f"If the answer is not in the context, say 'I could not find this in the available documents.'\n\n"
            f"Context:\n{context}\n\n"
            f"Question: {question}\n\n"
            f"Answer:"
        )

    def query(self, question: str, top_k: int = TOP_K_CHUNKS) -> dict:
        """Retrieve relevant chunks and generate an answer."""
        # Check collection exists
        existing = [c.name for c in self.qdrant.get_collections().collections]
        if COLLECTION_NAME not in existing:
            return {
                "answer": "No documents have been ingested yet. Upload documents to S3/MinIO under the 'docs/' prefix and run the ingestion.",
                "sources": [],
            }

        chunks = self._retrieve(question, top_k=top_k)
        if not chunks:
            return {
                "answer": "No relevant documents found. Try ingesting some documents first.",
                "sources": [],
            }

        prompt = self._build_prompt(question, chunks)
        answer = call_llm(prompt)
        sources = list({c["source"] for c in chunks})  # deduplicate

        return {"answer": answer, "sources": sources}
