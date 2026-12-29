FROM python:3.12-slim-bookworm AS backend
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 INVOICE_HOME=/work/state
RUN apt-get update && apt-get install --no-install-recommends -y tesseract-ocr tesseract-ocr-eng libgomp1 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv==0.14.0
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src src
RUN uv sync --locked --no-dev --no-editable && useradd -m ledger && mkdir -p /work && chown ledger /work /app
FROM python:3.12-slim-bookworm AS static-base
WORKDIR /site
FROM node:24-bookworm-slim AS frontend
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /web
RUN npm install --global pnpm@11.25.0
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts
COPY web/ ./
COPY data/clean.pdf /data/clean.pdf
RUN pnpm build
FROM static-base AS site
COPY --from=frontend /web/out /site
USER nobody
CMD ["python","-m","http.server","3000","--directory","/site"]
FROM backend AS test
COPY contracts contracts
COPY data data
COPY tests tests
COPY tools/demo.py tools/demo.py
COPY tools/scan.py tools/scan.py
RUN uv sync --locked --no-editable
USER ledger
CMD ["python","-m","pytest","-q"]
FROM backend AS service
USER ledger
CMD ["python","-m","invoice_engine.entrypoints.worker"]
