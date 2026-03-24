# ============================================================
# DATA PLATFORM — LOCAL DEV COMMANDS
# Run from the local/ directory: cd local && make <command>
# ============================================================

CORE_COMPOSE    := docker-compose.core.yml
TRINO_COMPOSE   := docker-compose.trino.yml
AI_COMPOSE      := docker-compose.ai.yml
DATAHUB_COMPOSE := docker-compose.datahub.yml

# Detect .env
ENV_FILE := .env
ifneq ("$(wildcard $(ENV_FILE))","")
    include $(ENV_FILE)
    export
endif

.DEFAULT_GOAL := help

# ── Help ──────────────────────────────────────────────────────
.PHONY: help
help:
	@echo ""
	@echo "  DATA PLATFORM — LOCAL DEV"
	@echo "  ─────────────────────────────────────────────────"
	@echo "  make pull-model      Download LLM model (first time only ~5GB)"
	@echo "  make up              Start core stack (~5GB RAM with Ollama)"
	@echo "  make up-trino        Core + Trino (~4GB RAM)"
	@echo "  make up-ai           Core + FastAPI + Streamlit (~3GB)"
	@echo "  make up-datahub      DataHub only (~4GB, closes core first)"
	@echo "  make down            Stop all containers"
	@echo "  make status          Show RAM usage per container"
	@echo "  make urls            Show all local service URLs"
	@echo ""
	@echo "  make dbt-build       Run dbt build (local DuckDB target)"
	@echo "  make dbt-test        Run dbt tests only"
	@echo "  make dbt-docs        Serve dbt docs at :8082"
	@echo ""
	@echo "  make api             Start FastAPI at :8000 (local process)"
	@echo "  make streamlit       Start Streamlit at :8501 (local process)"
	@echo "  make schema-index    Index schemas from DuckDB into Qdrant"
	@echo ""
	@echo "  make test-unit       Run pytest unit tests"
	@echo "  make lint            Run ruff + sqlfluff + yamllint"
	@echo ""
	@echo "  make logs            Tail logs from all core containers"
	@echo "  make reset           Stop + delete all volumes (DESTRUCTIVE)"
	@echo ""

# ── Pre-flight checks ─────────────────────────────────────────
.PHONY: check-env
check-env:
	@if [ ! -f .env ]; then \
		echo "ERROR: .env not found. Run: cp .env.example .env"; \
		echo "Then fill in ANTHROPIC_API_KEY."; \
		exit 1; \
	fi
	@if grep -q "sk-ant-\.\.\." .env 2>/dev/null; then \
		echo "ERROR: ANTHROPIC_API_KEY is still the placeholder value."; \
		echo "Edit .env and set your real key."; \
		exit 1; \
	fi

.PHONY: check-memory
check-memory:
	@AVAILABLE=$$(free -m 2>/dev/null | awk '/^Mem:/{print $$7}' || echo "unknown"); \
	if [ "$$AVAILABLE" != "unknown" ] && [ "$$AVAILABLE" -lt 1500 ]; then \
		echo "WARNING: Only $${AVAILABLE}MB free RAM. This may cause OOM."; \
		echo "Check docs/environment-strategy.md for RAM profile guidance."; \
	fi

# ── Pull Ollama model (first time only) ──────────────────────
.PHONY: pull-model
pull-model:
	@MODEL=$${LLM_MODEL:-llama3.1:8b}; \
	echo "Pulling Ollama model: $$MODEL (~5GB, this takes a few minutes)..."; \
	docker exec ollama ollama pull $$MODEL || \
		(echo "Ollama container not running. Starting core stack first..." && \
		 $(MAKE) up --no-print-directory && \
		 sleep 5 && \
		 docker exec ollama ollama pull $$MODEL)
	@echo "Model ready."

# ── Core profile ──────────────────────────────────────────────
.PHONY: up
up: check-env check-memory
	@echo "Starting core stack (MinIO, Postgres, Qdrant, Airflow)..."
	docker compose -f $(CORE_COMPOSE) up -d
	@echo ""
	@echo "Core stack ready. Run 'make urls' to see service URLs."

# ── Core + Trino profile ──────────────────────────────────────
.PHONY: up-trino
up-trino: check-env
	@echo "Stopping any running containers first..."
	@$(MAKE) down --no-print-directory
	@echo "Starting core + Trino (~4GB RAM)..."
	docker compose -f $(CORE_COMPOSE) -f $(TRINO_COMPOSE) up -d
	@echo ""
	@echo "Trino stack ready. Trino UI: http://localhost:8081"

# ── Core + AI profile ─────────────────────────────────────────
.PHONY: up-ai
up-ai: check-env
	@echo "Starting core + AI platform (~3GB RAM)..."
	docker compose -f $(CORE_COMPOSE) -f $(AI_COMPOSE) up -d
	@echo ""
	@echo "AI stack ready."
	@echo "  FastAPI docs:  http://localhost:8000/docs"
	@echo "  Streamlit UI:  http://localhost:8501"

# ── DataHub only (close core first) ──────────────────────────
.PHONY: up-datahub
up-datahub: check-env
	@echo "Stopping core stack (DataHub needs ~4GB alone)..."
	@$(MAKE) down --no-print-directory
	@echo "Starting DataHub..."
	docker compose -f $(DATAHUB_COMPOSE) up -d
	@echo ""
	@echo "DataHub ready: http://localhost:9002 (datahub / datahub)"
	@echo "NOTE: DataHub takes 2-3 minutes to fully initialise."

# ── Stop all ─────────────────────────────────────────────────
.PHONY: down
down:
	@echo "Stopping all containers..."
	-docker compose -f $(CORE_COMPOSE) -f $(TRINO_COMPOSE) -f $(AI_COMPOSE) down 2>/dev/null
	-docker compose -f $(DATAHUB_COMPOSE) down 2>/dev/null
	@echo "Done."

# ── dbt commands ─────────────────────────────────────────────
.PHONY: dbt-build
dbt-build:
	cd ../dbt_project && \
		DBT_PROFILES_DIR=../local/dbt \
		dbt build --target local --select state:modified+ 2>/dev/null || \
		dbt build --target local

.PHONY: dbt-build-full
dbt-build-full:
	@echo "Running full dbt build (all models, local target)..."
	cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt build --target local

.PHONY: dbt-test
dbt-test:
	cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt test --target local

.PHONY: dbt-docs
dbt-docs:
	@echo "Generating dbt docs..."
	cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt docs generate --target local
	@echo "Serving dbt docs at http://localhost:8082 ..."
	cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt docs serve --port 8082

# ── AI platform local processes ──────────────────────────────
.PHONY: api
api: check-env
	@echo "Starting FastAPI at http://localhost:8000 ..."
	cd ../ai-platform && uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

.PHONY: streamlit
streamlit: check-env
	@echo "Starting Streamlit at http://localhost:8501 ..."
	cd ../ai-platform && streamlit run llm_assistant/streamlit_app.py --server.port 8501

.PHONY: schema-index
schema-index: check-env
	@echo "Indexing schemas from DuckDB into Qdrant..."
	cd ../ai-platform && python -c "from text_to_sql.engine import SchemaIndexer; SchemaIndexer().reindex_all()"

# ── Tests & Lint ─────────────────────────────────────────────
.PHONY: test-unit
test-unit:
	cd ../ai-platform && pytest tests/ -m unit -v

.PHONY: test-integration
test-integration: check-env
	@echo "Running integration tests (requires core stack running)..."
	cd ../ai-platform && pytest tests/ -m integration -v

.PHONY: lint
lint:
	@echo "Running ruff..."
	cd ../ai-platform && ruff check .
	@echo "Running sqlfluff..."
	cd ../dbt_project && sqlfluff lint models/ --dialect trino
	@echo "Running yamllint..."
	cd ../dbt_project && yamllint .

# ── Utilities ─────────────────────────────────────────────────
.PHONY: status
status:
	@echo "Container RAM usage:"
	@docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}" 2>/dev/null || \
		echo "No containers running."

.PHONY: urls
urls:
	@echo ""
	@echo "  LOCAL SERVICE URLS"
	@echo "  ────────────────────────────────────────────────────"
	@echo "  MinIO Console   http://localhost:9001   minioadmin / minioadmin"
	@echo "  Airflow         http://localhost:8080   admin / admin"
	@echo "  Qdrant Dashboard http://localhost:6333/dashboard"
	@echo "  Trino UI        http://localhost:8081   (any username)"
	@echo "  FastAPI docs    http://localhost:8000/docs"
	@echo "  Streamlit       http://localhost:8501"
	@echo "  dbt docs        http://localhost:8082"
	@echo "  DataHub         http://localhost:9002   datahub / datahub"
	@echo "  PostgreSQL      localhost:5432          postgres / postgres"
	@echo ""

.PHONY: logs
logs:
	docker compose -f $(CORE_COMPOSE) logs -f --tail=50

.PHONY: reset
reset:
	@echo "WARNING: This will DELETE all local volumes (databases, MinIO data, Qdrant index)."
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ] || exit 1
	$(MAKE) down
	docker volume rm $$(docker volume ls -q | grep data-platform) 2>/dev/null || true
	@echo "All volumes deleted. Run 'make up' to start fresh."
