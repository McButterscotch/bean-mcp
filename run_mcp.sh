#!/usr/bin/env bash
# Starts the MCP server (stdio). Reads BEAN_API_URL and BEAN_API_KEY from .env.
cd "$(dirname "$0")"
set -a
[ -f .env ] && . ./.env
set +a
exec .venv/bin/python -m mcp_server.server
