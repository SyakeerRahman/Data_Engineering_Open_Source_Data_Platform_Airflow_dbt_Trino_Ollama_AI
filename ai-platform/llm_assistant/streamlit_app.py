"""
Data Platform — Streamlit UI

4 tabs:
1. Text-to-SQL    — ask a question, get SQL + results
2. LLM Assistant  — multi-turn chat with context about the data platform
3. Chat with Docs — RAG over internal documents (PDFs, data dictionaries)
4. SFTP Script    — describe a file transfer task, get a Python script
"""

import os
import sys
import uuid

import requests
import streamlit as st

# ── Config ────────────────────────────────────────────────────
API_BASE = os.getenv("AI_API_BASE", "http://localhost:8000")

st.set_page_config(
    page_title="Data Platform AI",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Session state defaults ────────────────────────────────────
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "rag_history" not in st.session_state:
    st.session_state.rag_history = []
if "sql_prefill" not in st.session_state:
    st.session_state.sql_prefill = ""


# ── Helpers ───────────────────────────────────────────────────

def api_post(endpoint: str, payload: dict) -> dict:
    try:
        resp = requests.post(f"{API_BASE}{endpoint}", json=payload, timeout=120)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.ConnectionError:
        return {"error": f"Cannot connect to API at {API_BASE}. Is FastAPI running?"}
    except requests.exceptions.Timeout:
        return {"error": "Request timed out. The LLM may be slow on first run."}
    except Exception as e:
        return {"error": str(e)}


def render_sql_results(results: list[dict]) -> None:
    if not results:
        st.info("Query returned no rows.")
        return
    import pandas as pd
    df = pd.DataFrame(results)
    st.dataframe(df, use_container_width=True)
    st.caption(f"{len(results)} row(s) returned")


# ── Header ────────────────────────────────────────────────────
st.title("Data Platform AI")
st.caption(f"Connected to: {API_BASE}")

# Check API health
try:
    health = requests.get(f"{API_BASE}/health", timeout=3).json()
    env = health.get("environment", "unknown")
    st.success(f"API online — environment: **{env}**", icon="✅")
except Exception:
    st.error(f"API offline — start FastAPI: `uvicorn api.main:app --port 8000`", icon="❌")

st.divider()

# ── Tabs ──────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs([
    "Text-to-SQL",
    "LLM Assistant",
    "Chat with Docs",
    "SFTP Script",
])


# ══════════════════════════════════════════════════════════════
# TAB 1 — TEXT-TO-SQL
# ══════════════════════════════════════════════════════════════
with tab1:
    st.subheader("Ask a question about your data")
    st.caption("Powered by Qdrant schema routing + Ollama SQL generation")

    question = st.text_input(
        "Question",
        value=st.session_state.sql_prefill,
        placeholder="e.g. show total revenue by customer segment",
    )

    col1, col2 = st.columns([1, 5])
    with col1:
        run_btn = st.button("Run", type="primary", key="sql_run")
    with col2:
        max_rows = st.slider("Max rows", 10, 500, 100, key="sql_max_rows")

    if run_btn and question:
        with st.spinner("Routing schemas → generating SQL → executing..."):
            result = api_post("/text-to-sql", {"question": question, "max_results": max_rows})

        if "error" in result and result["error"] and not result.get("sql"):
            st.error(result["error"])
        else:
            st.subheader("Generated SQL")
            st.code(result.get("sql", ""), language="sql")

            if result.get("error"):
                st.warning(f"Execution error: {result['error']}")
            else:
                st.subheader("Results")
                render_sql_results(result.get("results", []))

    # Example questions
    with st.expander("Example questions"):
        examples = [
            "show total revenue by customer segment",
            "how many orders are pending?",
            "which customers have the highest lifetime revenue?",
            "show monthly transaction volume for 2024",
            "which products have the most orders?",
        ]
        for ex in examples:
            if st.button(ex, key=f"ex_{ex}"):
                st.session_state.sql_prefill = ex
                st.rerun()


# ══════════════════════════════════════════════════════════════
# TAB 2 — LLM ASSISTANT
# ══════════════════════════════════════════════════════════════
with tab2:
    st.subheader("Data Platform Assistant")
    st.caption("Multi-turn chat — knows your tables, domains, and SQL dialect")

    # Render chat history
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    # Input
    user_input = st.chat_input("Ask anything about the data platform...")

    if user_input:
        # Show user message immediately
        st.session_state.chat_history.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        # Get response
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                result = api_post("/assistant/chat", {
                    "session_id": st.session_state.session_id,
                    "message": user_input,
                })

            if "error" in result and "response" not in result:
                st.error(result["error"])
            else:
                reply = result.get("response", result.get("error", "No response"))
                st.markdown(reply)
                st.session_state.chat_history.append({"role": "assistant", "content": reply})

    # Clear button
    if st.session_state.chat_history:
        if st.button("Clear conversation", key="clear_chat"):
            st.session_state.chat_history = []
            st.session_state.session_id = str(uuid.uuid4())
            st.rerun()


# ══════════════════════════════════════════════════════════════
# TAB 3 — CHAT WITH DOCS (RAG)
# ══════════════════════════════════════════════════════════════
with tab3:
    st.subheader("Chat with Internal Documents")
    st.caption("Ask questions about data dictionaries, reports, and internal docs")

    # Render RAG history
    for msg in st.session_state.rag_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("sources"):
                with st.expander("Sources"):
                    for s in msg["sources"]:
                        st.caption(s)

    rag_input = st.chat_input("Ask about your documents...", key="rag_input")

    if rag_input:
        st.session_state.rag_history.append({"role": "user", "content": rag_input})
        with st.chat_message("user"):
            st.markdown(rag_input)

        with st.chat_message("assistant"):
            with st.spinner("Searching documents..."):
                result = api_post("/rag", {"question": rag_input})

            if "error" in result and "answer" not in result:
                st.error(result.get("error", "RAG engine error"))
                st.info("Make sure documents have been ingested first.")
            else:
                answer = result.get("answer", "No answer found.")
                sources = result.get("sources", [])
                st.markdown(answer)
                if sources:
                    with st.expander("Sources"):
                        for s in sources:
                            st.caption(s)
                st.session_state.rag_history.append({
                    "role": "assistant",
                    "content": answer,
                    "sources": sources,
                })

    if st.session_state.rag_history:
        if st.button("Clear conversation", key="clear_rag"):
            st.session_state.rag_history = []
            st.rerun()


# ══════════════════════════════════════════════════════════════
# TAB 4 — SFTP SCRIPT GENERATOR
# ══════════════════════════════════════════════════════════════
with tab4:
    st.subheader("SFTP Script Generator")
    st.caption("Describe a file transfer task — get a ready-to-run Python script")

    with st.form("sftp_form"):
        description = st.text_area(
            "Describe the task",
            placeholder="e.g. Push daily sales report from S3 curated folder to partner SFTP server, only files from today",
            height=100,
        )
        col1, col2 = st.columns(2)
        with col1:
            source_path = st.text_input(
                "Source path (S3 or local)",
                placeholder="s3://data-platform-prod/curated/finance/",
            )
            sftp_host = st.text_input("SFTP host", placeholder="sftp.partner.com")
        with col2:
            sftp_user = st.text_input("SFTP username", placeholder="dataops")
            file_pattern = st.text_input("File pattern", placeholder="sales_*.parquet")

        submitted = st.form_submit_button("Generate Script", type="primary")

    if submitted:
        if not all([description, source_path, sftp_host, sftp_user, file_pattern]):
            st.warning("Please fill in all fields.")
        else:
            with st.spinner("Generating script..."):
                result = api_post("/assistant/sftp-script", {
                    "description": description,
                    "source_path": source_path,
                    "sftp_host": sftp_host,
                    "sftp_user": sftp_user,
                    "file_pattern": file_pattern,
                })

            if "error" in result and "script" not in result:
                st.error(result["error"])
            else:
                script = result.get("script", "")
                st.subheader("Generated Script")
                st.code(script, language="python")

                # Download button
                st.download_button(
                    label="Download script.py",
                    data=script,
                    file_name="sftp_push.py",
                    mime="text/plain",
                )
