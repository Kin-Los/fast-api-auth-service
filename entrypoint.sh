#!/usr/bin/env sh
set -e

echo "[entrypoint] Running DB migrations..."
# до 30 попыток применить миграции, если БД ещё не поднялась
max_retries=30
i=1
until alembic upgrade head
do
  if [ $i -ge $max_retries ]; then
    echo "[entrypoint] Migrations failed after $i attempts. Exiting."
    exit 1
  fi
  echo "[entrypoint] Alembic attempt $i failed. Retrying in 2s..."
  i=$((i+1))
  sleep 2
done

echo "[entrypoint] Starting API..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
