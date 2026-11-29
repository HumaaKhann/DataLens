FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATALENS_ENV=production \
    DATALENS_API_HOST=0.0.0.0 \
    DATALENS_API_PORT=8000

RUN groupadd --system datalens && useradd --system --gid datalens --home /app datalens

WORKDIR /app

COPY pyproject.toml README.md ./
COPY backend ./backend
COPY sql ./sql
COPY data/metadata ./data/metadata

RUN pip install --no-cache-dir . && chown -R datalens:datalens /app

USER datalens

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
