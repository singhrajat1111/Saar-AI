import hashlib
import re
from fastapi import Header, HTTPException

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{32,64}$")


def owner_from_token(token: str) -> str:
    """Derive a deterministic, non-reversible owner ID from a bearer session token."""
    if not token or not _TOKEN_RE.fullmatch(token):
        raise HTTPException(status_code=401, detail="Missing or invalid session token")
    return hashlib.sha256(token.encode()).hexdigest()[:32]


def current_owner(x_session_token: str = Header(default="")) -> str:
    """FastAPI dependency extracting and validating X-Session-Token."""
    return owner_from_token(x_session_token)
