"""Create one API user per role and write the staff key to .env for the MCP server.

Usage:  python create_users.py   (run after seed.py; replaces existing users)

Keys are shown ONCE and only their hash is stored in the database. They are also
written to keys.local (readable only by you) so you can switch roles while learning.
In a real system you would hand each key to one person or service, and never save them in a file.
"""
import os
from pathlib import Path

from api.auth import hash_key, new_key
from api.db import PROJECT_DIR, connect, init_schema

USERS = [("owner", "owner"), ("staff", "staff"), ("viewer", "viewer")]  # (name, role)


def write_private(path: Path, text: str) -> None:
    path.write_text(text)
    os.chmod(path, 0o600)


def main() -> None:
    init_schema()
    keys = {}
    with connect() as c:
        c.execute("DELETE FROM idempotency")
        c.execute("DELETE FROM users")
        for name, role in USERS:
            keys[name] = new_key()
            c.execute("INSERT INTO users (name, role, key_hash) VALUES (?, ?, ?)", (name, role, hash_key(keys[name])))

    write_private(PROJECT_DIR / "keys.local", "".join(f"{n}={k}\n" for n, k in keys.items()))
    # The MCP server gets the STAFF key by default: least privilege.
    write_private(PROJECT_DIR / ".env", f"BEAN_API_URL=http://127.0.0.1:8001\nBEAN_API_KEY={keys['staff']}\n")

    for name, key in keys.items():
        print(f"{name:7} {key}")
    print("\nWrote keys.local (all keys) and .env (staff key, used by the MCP server).")


if __name__ == "__main__":
    main()
