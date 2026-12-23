"""Dashboard login (TDD section 11).

- One user. The password is checked against an Argon2 hash (DASHBOARD_PASSWORD_HASH).
- The session is a signed cookie: HttpOnly, Secure, SameSite=Lax, 14 days.
- Every change (POST, PUT, DELETE) needs the X-CSRF-Token header, which is
  derived from the session and returned by /api/login and /api/session.
- After 5 failed logins in 15 minutes, logins are refused for a while.
"""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

COOKIE = "ja_session"
CSRF_HEADER = "X-CSRF-Token"
SESSION_SECONDS = 14 * 24 * 3600
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _sign(secret: str, message: str) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class SessionInfo:
    nonce: str
    expires: int


def new_session(secret: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_SECONDS)
    nonce = secrets.token_urlsafe(18)
    body = f"{expires}.{nonce}"
    return f"{body}.{_sign(secret, body)}"


def read_session(secret: str, token: str | None, now: float | None = None) -> SessionInfo | None:
    if not token or token.count(".") != 2:
        return None
    expires, nonce, signature = token.split(".")
    if not hmac.compare_digest(signature, _sign(secret, f"{expires}.{nonce}")):
        return None
    if not expires.isdigit() or int(expires) < (now or time.time()):
        return None
    return SessionInfo(nonce, int(expires))


def csrf_token(secret: str, session: SessionInfo) -> str:
    return _sign(secret, f"csrf:{session.nonce}")[:40]


def csrf_ok(secret: str, session: SessionInfo, header: str | None) -> bool:
    return bool(header) and hmac.compare_digest(header, csrf_token(secret, session))


class LoginLimiter:
    """Counts failed logins in a sliding window. One user, so one counter for everyone."""

    def __init__(
        self, max_failures: int = MAX_FAILURES, window: float = FAILURE_WINDOW_SECONDS
    ) -> None:
        self.max_failures, self.window = max_failures, window
        self._failures: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, now: float) -> None:
        while self._failures and self._failures[0] < now - self.window:
            self._failures.popleft()

    def retry_after(self, now: float | None = None) -> int:
        """Seconds until the next attempt is allowed; 0 if allowed now."""
        now = now or time.time()
        with self._lock:
            self._trim(now)
            if len(self._failures) < self.max_failures:
                return 0
            return int(self._failures[0] + self.window - now) + 1

    def failed(self, now: float | None = None) -> None:
        with self._lock:
            self._failures.append(now or time.time())

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
