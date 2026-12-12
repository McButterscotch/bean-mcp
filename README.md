# Bean There: FastAPI backend + MCP adapter

A mock coffee roastery for learning MCP server design. The work is split in two:

```
Claude ──stdio──► mcp_server/ ──HTTP + X-API-Key──► api/ (FastAPI) ──► shop.db
                  (adapter: tools,                   (system of record: data,
                   retries, confirmation)             rules, roles, audit)
```

- `api/` owns the data and the rules: authentication with API keys, roles
  (viewer < staff < owner), error mapping to HTTP status codes, idempotent order
  creation and an audit log that records who changed what.
- `mcp_server/` holds no data and no rules. It turns endpoints into tools, turns
  HTTP errors into messages Claude can act on, retries only when that is safe,
  and adds the preview-then-confirm step for cancelling orders.

The first version, where the MCP server talked to SQLite directly, is in the git history.

## Setup (WSL / Ubuntu)

```bash
cd ~/bean-mcp
bash deploy/setup.sh
```

This creates `.venv`, fills `shop.db` with fake data (`seed.py`) and creates one API
key per role (`create_users.py`): all keys go to `keys.local`, the staff key to `.env`.
Both files are ignored by git. To start over: `.venv/bin/python seed.py --reset`
followed by `.venv/bin/python create_users.py`.

## Run

Terminal 1, the API (interactive docs at http://127.0.0.1:8001/docs):

```bash
~/bean-mcp/run_api.sh
```

Claude Desktop (`claude_desktop_config.json`), the MCP server:

```json
"bean-there": {
  "command": "wsl",
  "args": ["-e", "bash", "-c", "~/bean-mcp/run_mcp.sh"]
}
```

The MCP server uses the **staff** key from `.env` (least privilege). To let
Claude cancel orders and restock, put the `owner` key from `keys.local` in `.env`
and restart Claude.

To run the API as a background service instead of in a terminal, see
`deploy/bean-api.service`.
