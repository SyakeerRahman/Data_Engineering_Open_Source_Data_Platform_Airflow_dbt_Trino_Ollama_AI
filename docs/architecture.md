# Architecture Diagrams

All diagrams render natively in GitLab (Mermaid). In VS Code, install the
"Markdown Preview Mermaid Support" extension.

---

## 1. Full Pipeline — End to End

Everything from source databases to final consumption, including the AI layer.

```mermaid
flowchart TB
    subgraph SOURCES["Source Systems"]
        direction LR
        mysql["MySQL\n(CRM, Ops)"]
        mssql["MSSQL\n(Finance, ERP)"]
        pg["PostgreSQL\n(internal apps)"]
        apis["REST APIs\n(SaaS tools)"]
        files["Flat files\n(CSV, Excel, JSON)"]
    end

    subgraph INGEST["Ingestion Layer"]
        direction LR
        airbyte["Airbyte OSS\n300+ connectors\nTiered schedule"]
        dms["AWS DMS\n(CDC replication)"]
        custom["Python + boto3\n(custom API jobs)\nLambda / ECS Fargate"]
    end

    subgraph S3["S3 Storage (ap-southeast-1)"]
        direction LR
        raw["s3://bucket/raw/\nLanding zone, as-is\nParquet + Snappy"]
        staging_s3["s3://bucket/staging/\nCleaned, typed"]
        curated["s3://bucket/curated/\nServing layer"]
    end

    subgraph CATALOG["Metadata & Catalog"]
        glue["AWS Glue\nData Catalog\n(schema registry)"]
        datahub["DataHub\n(lineage, ownership,\nPII tags, search)"]
    end

    subgraph TRANSFORM["Transform — dbt Core"]
        staging_m["models/staging/\n1 model per source table\n(500 models)"]
        intermediate["models/intermediate/\nJoins, business logic"]
        marts["models/marts/\nFinal serving tables\n(fct_, dim_)"]
        athena_dbt["Athena\n(dbt target in UAT/PROD)\nDuckDB locally"]
    end

    subgraph ORCHESTRATION["Orchestration — Airflow"]
        dag_dbt["dag_dbt_run\nPost-Airbyte sync"]
        dag_schema["dag_schema_index\nNightly 01:00 MYT"]
        dag_anomaly["dag_anomaly_detection\nNightly 06:00 MYT"]
        dag_sftp["dag_sftp_jobs\nScheduled transfers"]
    end

    subgraph QUERY["Query Layer"]
        trino["Trino\n1 coordinator + 2 workers\nFederated SQL, no per-scan cost"]
        athena_q["Athena\n(serverless fallback)\n$5/TB scanned"]
    end

    subgraph VECTOR["Vector Store — Qdrant"]
        schemas_idx["table_schemas\ncollection\n(500 table embeddings)"]
        docs_idx["documents\ncollection\n(PDF/doc chunks)"]
    end

    subgraph AI["AI Layer — FastAPI :8000"]
        direction TB
        embed["Sentence Transformer\nall-MiniLM-L6-v2\n(384-dim vectors)"]
        ollama["Ollama LLM\nllama3.2:3b (local)\nlarger model (EC2)"]
        t2s["Text-to-SQL Engine\nQdrant → top-5 schemas\n→ LLM → SQL → Trino"]
        rag_e["RAG Engine\nQdrant → top-5 chunks\n→ LLM → answer"]
        anom_e["Anomaly Detection\nZ-score vs 30-day\n→ Slack + DataHub"]
        asst["LLM Assistant\nMulti-turn chat\nSFTP script gen"]
    end

    subgraph CONSUME["Consumption"]
        streamlit["Streamlit UI :8501\n4 tabs"]
        jupyter["JupyterHub\n%%ai magic\nData Ops team"]
        bi["BI Tools\nQuickSight / Metabase\non top of Trino"]
        sftp_out["SFTP push\nExternal partners\n(ECS Fargate)"]
        slack_out["Slack alerts\n#data-platform-alerts"]
    end

    SOURCES --> INGEST
    INGEST --> raw
    raw --> staging_s3
    staging_s3 --> staging_m
    staging_m --> intermediate --> marts
    marts --> curated
    curated --> glue
    glue --> datahub
    glue --> schemas_idx
    dag_dbt --> staging_m
    dag_schema --> schemas_idx
    dag_anomaly --> trino
    dag_anomaly --> slack_out
    curated --> trino
    curated --> athena_q
    trino --> t2s
    schemas_idx --> t2s
    docs_idx --> rag_e
    embed --> schemas_idx
    embed --> docs_idx
    embed --> t2s
    embed --> rag_e
    ollama --> t2s
    ollama --> rag_e
    ollama --> asst
    t2s --> streamlit
    rag_e --> streamlit
    anom_e --> streamlit
    asst --> streamlit
    asst --> jupyter
    trino --> bi
    trino --> jupyter
    dag_sftp --> sftp_out
    datahub --> anom_e
```

---

## 2. Text-to-SQL — How One Query Works

This shows what happens inside the platform when a user asks "show revenue by segment".

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit UI
    participant API as FastAPI
    participant ST as SentenceTransformer
    participant QD as Qdrant
    participant LLM as Ollama LLM
    participant DB as DuckDB / Trino

    User->>UI: "show total revenue by customer segment"
    UI->>API: POST /text-to-sql {"question": "..."}

    Note over API,ST: Step 1 — Embed the question
    API->>ST: encode("show total revenue by customer segment")
    ST-->>API: vector [0.12, -0.34, ...] (384 dimensions)

    Note over API,QD: Step 2 — Route to relevant tables
    API->>QD: query_points(vector, top_k=5, collection="table_schemas")
    QD-->>API: top 5 table schemas by cosine similarity
    Note right of QD: stg_crm__customers ✓ (score: 0.91)<br/>stg_finance__transactions ✓ (0.78)<br/>stg_ops__orders (0.43)<br/>...

    Note over API,LLM: Step 3 — Generate SQL with schema context
    API->>LLM: prompt with 5 table schemas + question
    LLM-->>API: SELECT customer_segment, SUM(revenue_myr) AS total<br/>FROM staging.stg_crm__customers<br/>GROUP BY customer_segment;

    Note over API,DB: Step 4 — Execute SQL
    API->>DB: execute(sql)
    DB-->>API: [{Enterprise: 5.2M}, {SME: 2.1M}, {Consumer: 0.8M}]

    API-->>UI: {sql: "...", results: [...], error: null}
    UI-->>User: SQL displayed + results table rendered
```

---

## 3. RAG — Chat with Documents Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit UI
    participant API as FastAPI
    participant S3 as MinIO / S3
    participant ST as SentenceTransformer
    participant QD as Qdrant
    participant LLM as Ollama LLM

    Note over S3,QD: One-time ingestion (DocumentIngester)
    S3->>API: PDF / .txt / .md from docs/ prefix
    API->>API: _extract_text() → chunk (500 chars, 50 overlap)
    API->>ST: encode each chunk
    ST-->>API: vectors
    API->>QD: upsert points to "documents" collection

    Note over User,LLM: Per query (RAGEngine)
    User->>UI: "what is the definition of customer_segment?"
    UI->>API: POST /rag {"question": "..."}
    API->>ST: encode(question)
    ST-->>API: question vector
    API->>QD: query_points(vector, top_k=5, collection="documents")
    QD-->>API: top 5 document chunks
    API->>LLM: prompt = context chunks + question
    LLM-->>API: "customer_segment classifies customers into..."
    API-->>UI: {answer: "...", sources: ["s3://...", ...]}
    UI-->>User: answer + expandable sources list
```

---

## 4. Anomaly Detection Flow

```mermaid
flowchart TD
    dbt_done["dbt build completes\n(daily after Airbyte sync)"]
    dag_trigger["Airflow triggers\ndag_anomaly_detection"]

    subgraph FOR_EACH["For each metric in MONITOR_CONFIG"]
        direction TB
        fetch_current["Fetch current value\nSELECT COUNT(*) FROM table"]
        store["Store to\nmetrics.anomaly_history"]
        fetch_history["Fetch 30-day history\nfrom anomaly_history"]
        enough["Enough history?\n≥ 7 days"]
        compute["Compute Z-score\nZ = (current - mean) / std"]
        threshold{"abs(Z) > 3.0?"}
        ok["Log: OK\nZ = X.XX"]
        alert_slack["Slack alert\n#data-platform-alerts\n:rotating_light: Anomaly detected"]
        alert_datahub["Log incident\nto DataHub"]
    end

    done["Log summary\nX/N monitors flagged"]

    dbt_done --> dag_trigger
    dag_trigger --> fetch_current
    fetch_current --> store
    store --> fetch_history
    fetch_history --> enough
    enough -->|No| ok
    enough -->|Yes| compute
    compute --> threshold
    threshold -->|No| ok
    threshold -->|Yes| alert_slack
    threshold -->|Yes| alert_datahub
    ok --> done
    alert_slack --> done
    alert_datahub --> done
```

---

## 5. CI/CD Pipeline — GitLab

```mermaid
flowchart LR
    subgraph DEV["Developer"]
        feat["feature/\nbranch"]
    end

    subgraph MR_DEV["MR → develop"]
        lint["lint\nruff + sqlfluff\nyamllint"]
        unit["test\npytest -m unit"]
        parse["dbt parse\nvalidate schema.yml"]
        review["peer review\n1 approval"]
    end

    subgraph AUTO_UAT["Auto on merge to develop"]
        slim_ci["dbt slim CI\nstate:modified+\non UAT Athena"]
        docker_build["Docker build\n(if ai-platform changed)"]
        deploy_uat["deploy:uat\nDAGs + Docker image"]
        integration["integration tests\nagainst UAT Trino"]
    end

    subgraph MR_MAIN["MR → main"]
        tf_plan["terraform plan\n(saved as artifact)"]
        senior["senior review\n+ Terraform plan review\nCODEOWNERS enforced"]
    end

    subgraph PROD_DEPLOY["Manual deploy to PROD"]
        pre_check["pre-deploy checks\nsmoke tests"]
        gate["⏸ MANUAL GATE\nengineer clicks\ndeploy:prod in GitLab"]
        tf_apply["terraform apply"]
        dbt_prod["dbt build\nstate:modified+"]
        schema_reindex["schema reindex\nQdrant refresh"]
        smoke["smoke tests"]
        notify["Slack notify\n#data-platform-releases\n✅ Deploy success"]
    end

    feat --> lint --> unit --> parse --> review
    review -->|approved| slim_ci
    slim_ci --> docker_build --> deploy_uat --> integration
    integration -->|pass| tf_plan --> senior
    senior -->|approved| pre_check --> gate
    gate -->|click Run| tf_apply --> dbt_prod --> schema_reindex --> smoke --> notify

    integration -->|fail| slack_fail["Slack alert\n#data-platform-uat\nBlocks MR to main"]
```

---

## 6. LOCAL vs UAT vs PROD — Environment Comparison

```mermaid
flowchart TB
    subgraph LOCAL["LOCAL — Windows Machine"]
        direction TB
        subgraph DOCKER_LOCAL["Docker Desktop"]
            minio["MinIO :9000\n(S3 replacement)"]
            pg_local["PostgreSQL :5433\n(Airflow metadata)"]
            qdrant_local["Qdrant :6333"]
            airflow_local["Airflow :8080"]
        end
        subgraph NATIVE_LOCAL["Native Windows processes"]
            ollama_win["Ollama :11434\n(native — not Docker)\nllama3.2:3b"]
            venv["Python 3.12 venv\n.venv/"]
            dbt_local["dbt → DuckDB\ndata_platform_local.duckdb"]
            fastapi_local["FastAPI :8000\n(uvicorn, local process)"]
            streamlit_local["Streamlit :8501\n(local process)"]
        end
        seeds["CSV seeds in dbt_project/seeds/\n(source data — no real DBs)"]
    end

    subgraph UAT["UAT — AWS ap-southeast-1"]
        direction TB
        subgraph UAT_EC2["EC2 instances"]
            airflow_uat["t3.small\nAirflow\n(Docker Compose)"]
            trino_uat["t3.medium + t3.large\nTrino coordinator + worker"]
            cohost_uat["t3.medium\nQdrant + FastAPI + Streamlit\n(Docker Compose)"]
        end
        subgraph UAT_AWS["AWS Managed Services"]
            s3_uat["S3: data-platform-uat\nraw/ staging/ curated/"]
            glue_uat["Glue Data Catalog\nuat_crm, uat_finance, uat_ops"]
            athena_uat["Athena workgroup\n(dbt target, $5/TB)"]
        end
        ollama_uat["Ollama on cohost EC2\n(native, larger model)"]
        airbyte_uat["Airbyte OSS\n(syncs from source DBs)"]
    end

    subgraph PROD["PROD — AWS ap-southeast-1"]
        direction TB
        subgraph PROD_EC2["EC2 instances"]
            airflow_prod["t3.small\nAirflow"]
            trino_prod["t3.medium + 2×r5.large\nTrino cluster"]
            cohost_prod["r5.xlarge\nAirbyte + Qdrant + FastAPI"]
            datahub_prod["t3.xlarge (8GB)\nDataHub"]
            jupyter_prod["t3.medium\nJupyterHub"]
        end
        subgraph PROD_AWS["AWS Managed Services"]
            s3_prod["S3: data-platform-prod"]
            glue_prod["Glue Data Catalog"]
            athena_prod["Athena\n(dbt target)"]
            secrets["Secrets Manager\n/data-platform/prod/..."]
        end
        ollama_prod["Ollama on cohost EC2\nllama3.1:8b or larger"]
    end

    LOCAL -->|"git push + MR to develop\nCI auto-deploys"| UAT
    UAT -->|"MR to main + manual gate\nsenior approval required"| PROD
```

---

## 7. Schema Routing — Why Qdrant (Not Full Context)

This diagram explains why we don't just dump all 500 schemas into the LLM prompt.

```mermaid
flowchart LR
    subgraph WRONG["❌ Naive approach (does not scale)"]
        direction TB
        q1["User question"]
        all["All 500 table schemas\n~200,000 tokens\n= too many tokens, LLM confused\n= slow, expensive"]
        llm1["LLM"]
        sql1["bad SQL"]
        q1 --> all --> llm1 --> sql1
    end

    subgraph RIGHT["✓ Our approach (Qdrant routing)"]
        direction TB
        q2["User question"]
        embed2["Embed question\n384-dim vector"]
        qdrant2["Qdrant\ncosineSimilarity search\nacross 500 schema vectors"]
        top5["Top 5 relevant schemas\n~2,000 tokens"]
        llm2["LLM\n(focused context)"]
        sql2["accurate SQL"]
        q2 --> embed2 --> qdrant2 --> top5 --> llm2 --> sql2
    end

    subgraph INDEX["Schema index (nightly)"]
        manifest["dbt manifest.json\n(table descriptions,\ncolumn names + types,\nprimary keys, domain)"]
        embed_schema["Embed each table\nas 384-dim vector"]
        upsert["Upsert into Qdrant\ntable_schemas collection"]
        manifest --> embed_schema --> upsert
    end
```
