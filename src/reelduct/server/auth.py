"""Fail-closed operator session authentication, password hashing, rate limiting, and node bearer auth."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import deque
from dataclasses import dataclass
from threading import Lock

from fastapi import HTTPException, Request

from reelduct.server.config import ServerConfig

SESSION_COOKIE_NAME = "reelduct_session"


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted scrypt."""
    if not password:
        raise ValueError("Password must not be empty")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored scrypt hash in constant time."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(derived, expected)


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


class LoginRateLimiter:
    """Sliding-window rate limiter per client IP and globally."""

    def __init__(self, window_sec: int = 300, max_per_ip: int = 10, max_global: int = 40) -> None:
        self.window_sec = window_sec
        self.max_per_ip = max_per_ip
        self.max_global = max_global
        self._lock = Lock()
        self._by_ip: dict[str, deque[float]] = {}
        self._global: deque[float] = deque()

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_sec
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def check_and_record_failure(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(self._global, now)
            bucket = self._by_ip.setdefault(ip, deque())
            self._prune(bucket, now)
            bucket.append(now)
            self._global.append(now)

    def is_blocked(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            self._prune(self._global, now)
            if len(self._global) >= self.max_global:
                return True
            bucket = self._by_ip.get(ip)
            if bucket:
                self._prune(bucket, now)
                if len(bucket) >= self.max_per_ip:
                    return True
            return False


@dataclass
class AuthService:
    config: ServerConfig
    rate_limiter: LoginRateLimiter

    def _pass_fingerprint(self) -> str:
        return hashlib.sha256(self.config.operator_pass_hash.encode("utf-8")).hexdigest()[:12]

    def _signing_key(self) -> bytes:
        return self.config.session_secret.encode("utf-8")

    def can_login(self) -> bool:
        return bool(self.config.operator_pass_hash and self.config.session_secret)

    def create_session_token(self, username: str) -> str:
        if not self.config.session_secret:
            raise RuntimeError("REELDUCT_SESSION_SECRET is required to issue session tokens")
        payload = {
            "u": username,
            "exp": int(time.time()) + self.config.session_ttl_sec,
            "v": self._pass_fingerprint(),
        }
        body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        sig = hmac.new(self._signing_key(), body.encode("ascii"), hashlib.sha256).digest()
        return f"{body}.{_b64url_encode(sig)}"

    def verify_session_token(self, token: str | None) -> str | None:
        if not token or not self.config.session_secret:
            return None
        parts = token.split(".")
        if len(parts) != 2:
            return None
        body, sig_b64 = parts
        expected_sig = hmac.new(self._signing_key(), body.encode("ascii"), hashlib.sha256).digest()
        try:
            provided_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(provided_sig, expected_sig):
                return None
            payload = json.loads(_b64url_decode(body).decode("utf-8"))
        except Exception:
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if payload.get("v") != self._pass_fingerprint():
            return None
        user = payload.get("u")
        if not isinstance(user, str) or user != self.config.operator_user:
            return None
        return user

    def get_current_user(self, request: Request) -> str | None:
        if not self.config.auth_required:
            return self.config.operator_user or "local-dev"
        token = request.cookies.get(SESSION_COOKIE_NAME)
        return self.verify_session_token(token)

    def require_operator(self, request: Request) -> str:
        user = self.get_current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail="Operator login required")
        return user

    def verify_node_bearer(self, authorization: str | None) -> bool:
        expected = self.config.node_token
        if not expected or not authorization:
            return False
        prefix = "Bearer "
        if not authorization.startswith(prefix):
            return False
        provided = authorization[len(prefix):].strip()
        return hmac.compare_digest(provided, expected)

    def client_ip(self, request: Request) -> str:
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()
        xff = request.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",")[0].strip()
        return request.client.host if request.client else "unknown"
