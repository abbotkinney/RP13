"""Short-lived RPJ browser session tokens and one-use join invitations.

The browser receives only a scoped bearer token. Per-node RPJ HMAC keys remain
on the host and are used by the signing bridge. Invite codes are consumed once.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Mapping


class SessionError(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True)
class SessionClaims:
    node_id: int
    gateway_id: int
    issued_at: int
    expires_at: int
    nonce: str
    scopes: tuple[str, ...]


class RPJSessionIssuer:
    def __init__(self, secret: bytes, join_codes: Mapping[str, Mapping[str, int]],
                 *, ttl_seconds: int = 600, now=time.time, store_path: str = "rpj_sessions.sqlite3"):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("session secret must be at least 32 bytes")
        if not 60 <= ttl_seconds <= 3600:
            raise ValueError("session TTL must be 60..3600 seconds")
        self.secret = secret
        self.join_codes = {str(k): dict(v) for k, v in join_codes.items()}
        self.ttl_seconds = ttl_seconds
        self.now = now
        self.db = sqlite3.connect(store_path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS consumed_join_codes (code_hash TEXT PRIMARY KEY, consumed_at INTEGER NOT NULL)")
        self.db.commit()

    def issue(self, join_code: str, *, gateway_id: int) -> tuple[str, SessionClaims]:
        if not isinstance(join_code, str) or not join_code or len(join_code) > 256:
            raise SessionError("invalid join code")
        record = self.join_codes.get(join_code)
        if record is None:
            raise SessionError("join code is invalid or already used")
        node_id = record.get("node_id")
        expected_gateway = record.get("gateway_id")
        if (isinstance(node_id, bool) or not isinstance(node_id, int) or not 1 <= node_id <= 0xFFFE or
                isinstance(gateway_id, bool) or not isinstance(gateway_id, int) or
                isinstance(expected_gateway, bool) or not isinstance(expected_gateway, int) or
                expected_gateway != gateway_id or not 1 <= gateway_id <= 0xFFFFFFFF):
            raise SessionError("join code identity binding failed")
        now = int(self.now())
        claims = SessionClaims(node_id, gateway_id, now, now + self.ttl_seconds,
                               secrets.token_urlsafe(18), ("read", "publish", "signal"))
        payload = {
            "v": 1, "n": claims.node_id, "g": claims.gateway_id, "iat": claims.issued_at,
            "exp": claims.expires_at, "jti": claims.nonce, "scp": list(claims.scopes),
        }
        body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
        signature = _b64(hmac.new(self.secret, b"RPJ-SESSION-1|" + body.encode(), hashlib.sha256).digest())
        digest = hashlib.sha256(join_code.encode("utf-8")).hexdigest()
        try:
            with self.db:
                self.db.execute("INSERT INTO consumed_join_codes(code_hash, consumed_at) VALUES (?, ?)", (digest, now))
        except sqlite3.IntegrityError:
            raise SessionError("join code is invalid or already used") from None
        return body + "." + signature, claims

    def verify(self, token: str, *, scope: str | None = None) -> SessionClaims:
        if not isinstance(token, str) or len(token) > 4096 or token.count(".") != 1:
            raise SessionError("invalid session token")
        body, supplied = token.split(".", 1)
        expected = _b64(hmac.new(self.secret, b"RPJ-SESSION-1|" + body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(supplied, expected):
            raise SessionError("invalid session signature")
        try:
            data = json.loads(_unb64(body))
            if data.get("v") != 1 or not isinstance(data.get("scp"), list):
                raise ValueError("claims schema")
            if any(isinstance(data.get(k), bool) or not isinstance(data.get(k), int) for k in ("n", "g", "iat", "exp")):
                raise ValueError("claims types")
            if not isinstance(data.get("jti"), str) or not data["jti"]:
                raise ValueError("claims nonce")
            claims = SessionClaims(data["n"], data["g"], data["iat"], data["exp"],
                                   data["jti"], tuple(data["scp"]))
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise SessionError("invalid session claims") from None
        now = int(self.now())
        if (claims.expires_at <= now or claims.issued_at > now + 30 or
                claims.expires_at - claims.issued_at > self.ttl_seconds or
                claims.node_id < 1 or claims.node_id > 0xFFFE or
                claims.gateway_id < 1 or claims.gateway_id > 0xFFFFFFFF):
            raise SessionError("session expired or invalid")
        if scope is not None and scope not in claims.scopes:
            raise SessionError("session scope denied")
        return claims
