#!/usr/bin/env bash
# Starts the MCP server. No args = stdio (for SSH). --http = HTTP on 127.0.0.1:8000.
cd "$(dirname "$0")"
exec .venv/bin/python -m bean_mcp.server "$@"