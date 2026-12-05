FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_PROGRESS=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.28
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/app/.venv/bin:${PATH}"
COPY main.py alembic.ini ./
COPY src/__init__.py src/
COPY src/services src/services
COPY src/data src/data
COPY skills/yookassa-mcp/scripts/mcp_client.py skills/yookassa-mcp/scripts/mcp_client.py
RUN install -d -o 65534 -g 65534 -m 0700 /var/lib/registr/secrets
USER 65534:65534
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM base AS tests
USER root
RUN uv sync --frozen --no-install-project
COPY tests tests
USER 65534:65534
CMD ["sh", "-ec", "alembic upgrade head && alembic check && pytest -q -p no:cacheprovider"]
