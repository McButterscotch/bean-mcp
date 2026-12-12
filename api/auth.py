"""API-key authentication and role checks.

Every request carries an X-API-Key header. The key is hashed and looked up;
the matching user and role decide what the request may do.
"""
import hashlib
import secrets

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader

from .db import connect

ROLE_RANK = {"viewer": 1, "staff": 2, "owner": 3}

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_key(key: str) -> str:
    # Keys are long random strings, so a plain SHA-256 is enough (no bcrypt needed, unlike passwords).
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return "bt_" + secrets.token_urlsafe(24)


def current_user(key: str | None = Security(api_key_header)) -> dict:
    if not key:
        raise HTTPException(401, "Missing X-API-Key header.")
    with connect() as c:
        row = c.execute("SELECT id, name, role FROM users WHERE key_hash = ?", (hash_key(key),)).fetchone()
    if row is None:
        raise HTTPException(401, "Invalid API key.")
    return dict(row)


def require(role: str):
    """Dependency factory: require('staff') lets staff and owner through, blocks viewer."""
    def dependency(user: dict = Depends(current_user)) -> dict:
        if ROLE_RANK[user["role"]] < ROLE_RANK[role]:
            raise HTTPException(
                403, f"This action needs role '{role}' or higher; '{user['name']}' has role '{user['role']}'."
            )
        return user
    return dependency
