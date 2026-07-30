# Backend image: FastAPI service + Presidio/spaCy detector + Ollama/Gemini
# clients. Deliberately does NOT run Ollama itself -- see docker-compose.yml
# and README "Docker" section for why: this connects to Ollama running
# natively on the host machine (full GPU speed, no WSL2 GPU-passthrough
# complexity to configure) rather than containerizing a 9GB local model.
FROM python:3.11-slim

WORKDIR /app

# build-essential: some transitive deps (e.g. blis, a spaCy dependency) may
# need to compile from source depending on the platform's available wheels.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# Copy only what pip needs to resolve deps first, so this layer is cached
# across rebuilds that only change application source.
COPY pyproject.toml ./
COPY src/ ./src/

# Direct dependencies from pyproject.toml, not the full requirements.txt
# freeze -- that file intentionally includes dev-only tooling (pytest, ruff,
# mypy) that a runtime image doesn't need. `en_core_web_lg` is Presidio's NLP
# backend and is not a pip dependency; must be fetched via spaCy's own CLI.
RUN pip install --no-cache-dir . \
    && python -m spacy download en_core_web_lg

EXPOSE 8000

# Overridden by docker-compose.yml to point at the host's Ollama; this
# default only matters if the image is run standalone without compose.
ENV HLP_OLLAMA_HOST=http://host.docker.internal:11434
ENV HLP_AUDIT_DB_PATH=/data/audit.db

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=5 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["python", "-m", "uvicorn", "hybrid_llm_processor.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
