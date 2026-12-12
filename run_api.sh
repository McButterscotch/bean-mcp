#!/usr/bin/env bash
# Starts the REST API on localhost only. Interactive docs: http://127.0.0.1:8001/docs
cd "$(dirname "$0")"
exec .venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8001 "$@"
