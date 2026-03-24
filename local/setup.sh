#!/bin/bash
# ============================================================
# FIRST-TIME LOCAL SETUP
# Run once from the repo root: bash local/setup.sh
# ============================================================

set -e
cd "$(dirname "$0")/.."  # always run from repo root

echo ""
echo "  DATA PLATFORM — FIRST TIME SETUP"
echo "  ──────────────────────────────────────"
echo ""

# ── 1. Check WSL2 memory config ──────────────────────────────
TOTAL_MEM=$(free -m | awk '/^Mem:/{print $2}')
if [ "$TOTAL_MEM" -lt 5500 ]; then
    echo "⚠  WSL2 memory is ${TOTAL_MEM}MB — recommended is 6GB."
    echo "   Copy local/.wslconfig.example to C:\\Users\\<you>\\.wslconfig"
    echo "   Then run: wsl --shutdown (in PowerShell) and restart WSL."
    echo ""
fi

# ── 2. Python environment ─────────────────────────────────────
echo "→ Installing Python packages..."
if ! command -v python3 &>/dev/null; then
    echo "ERROR: python3 not found. Install Python 3.11+."
    exit 1
fi

PYTHON_VERSION=$(python3 -c "import sys; print(sys.version_info.minor)")
if [ "$PYTHON_VERSION" -lt 11 ]; then
    echo "ERROR: Python 3.11+ required. Found 3.${PYTHON_VERSION}."
    exit 1
fi

pip install --quiet -r ai-platform/requirements.txt
pip install --quiet dbt-core dbt-duckdb dbt-athena-community dbt-utils dbt-codegen
pip install --quiet sqlfluff ruff yamllint pytest

echo "   Python packages installed."

# ── 3. Create .env ────────────────────────────────────────────
if [ ! -f local/.env ]; then
    cp local/.env.example local/.env
    echo ""
    echo "→ Created local/.env from template."
    echo ""
    echo "  !! ACTION REQUIRED: Edit local/.env and set ANTHROPIC_API_KEY !!"
    echo ""
else
    echo "→ local/.env already exists — skipping."
fi

# ── 4. Install pre-commit hooks ───────────────────────────────
echo "→ Installing pre-commit hooks..."
cat > .git/hooks/pre-commit << 'EOF'
#!/bin/bash
set -e
cd "$(git rev-parse --show-toplevel)"

echo "Running pre-commit checks..."

# Ruff
if command -v ruff &>/dev/null; then
    ruff check ai-platform/ --quiet && echo "  ruff: OK"
fi

# yamllint on changed schema.yml files
CHANGED_YAML=$(git diff --cached --name-only | grep "schema.yml" || true)
if [ -n "$CHANGED_YAML" ] && command -v yamllint &>/dev/null; then
    echo "$CHANGED_YAML" | xargs yamllint && echo "  yamllint: OK"
fi

echo "Pre-commit checks passed."
EOF
chmod +x .git/hooks/pre-commit
echo "   Pre-commit hooks installed."

# ── 5. Docker check ───────────────────────────────────────────
echo "→ Checking Docker..."
if ! command -v docker &>/dev/null; then
    echo "ERROR: Docker not found. Install Docker Desktop for Windows."
    exit 1
fi
if ! docker info &>/dev/null; then
    echo "ERROR: Docker daemon not running. Start Docker Desktop."
    exit 1
fi
echo "   Docker is running."

# ── 6. Start core stack ───────────────────────────────────────
echo ""
echo "→ Starting core stack..."
cd local && make up

# ── 7. Wait for services ──────────────────────────────────────
echo ""
echo "→ Waiting for services to be ready..."

wait_for() {
    local name=$1
    local url=$2
    local max=30
    local count=0
    printf "   Waiting for %s" "$name"
    while ! curl -sf "$url" &>/dev/null; do
        sleep 2
        count=$((count + 1))
        printf "."
        if [ $count -ge $max ]; then
            echo " TIMEOUT"
            echo "   Check: docker compose logs"
            return 1
        fi
    done
    echo " ready"
}

wait_for "MinIO"  "http://localhost:9001"
wait_for "Qdrant" "http://localhost:6333/healthz"
wait_for "Airflow" "http://localhost:8080/health"

# ── 8. dbt first run ─────────────────────────────────────────
echo ""
echo "→ Running dbt build (local target)..."
cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt deps --quiet
cd ../dbt_project && DBT_PROFILES_DIR=../local/dbt dbt build --target local --quiet && \
    echo "   dbt build: OK" || \
    echo "   dbt build: some models may need attention — run 'make dbt-build' manually"

# ── Done ──────────────────────────────────────────────────────
cd ..
echo ""
echo "  ──────────────────────────────────────"
echo "  SETUP COMPLETE"
echo "  ──────────────────────────────────────"
echo ""
echo "  Next steps:"
echo "  1. Edit local/.env — set ANTHROPIC_API_KEY"
echo "  2. cd local && make urls   — see all service URLs"
echo "  3. cd local && make api    — start FastAPI"
echo "  4. cd local && make schema-index — index schemas into Qdrant"
echo ""
echo "  Daily workflow: cd local && make up"
echo ""
