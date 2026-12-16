FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -e ".[dev]"

COPY alembic.ini alembic_sandbox.ini ./
COPY alembic ./alembic
COPY alembic_sandbox ./alembic_sandbox
COPY notes ./notes
COPY app ./app
COPY tests ./tests

EXPOSE 8000
CMD ["sh", "-c", "python -m app.startup && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
