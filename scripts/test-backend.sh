#!/usr/bin/env bash
# Run the backend test suite in Docker (the server has no python3-venv).
# Usage: scripts/test-backend.sh [pytest args...]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"

docker build -q -t mediashelf-api-test -f - "$REPO/backend" >/dev/null <<'DOCKERFILE'
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt
DOCKERFILE

docker run --rm -v "$REPO/backend:/app" -e PYTHONDONTWRITEBYTECODE=1 mediashelf-api-test \
  python -m pytest -q -p no:cacheprovider "$@"
