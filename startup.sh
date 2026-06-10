#!/bin/sh
set -e

echo "Running Alembic migrations..." >&2
alembic upgrade head || { echo "Alembic migrations failed!" >&2; exit 1; }

echo "Starting FastAPI..." >&2

if [ "$ENVIRONMENT" = "development" ]; then
  uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
else
  uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
fi
