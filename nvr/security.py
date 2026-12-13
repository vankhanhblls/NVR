import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, Tuple

from .database import DATA_DIR, log_event

KEY_FILE = DATA_DIR / ".nvr_secret.key"


def _get_master_key() -> bytes:
    if KEY_FILE.exists():
        return KEY_FILE.read_bytes()
    key = secrets.token_bytes(32)
    KEY_FILE.write_bytes(key)
    try:
        os.chmod(KEY_FILE, 0o600)
    except Exception:
        pass
    return key


def encrypt_secret(plaintext: str) -> str:
    """Encrypt sensitive strings (e.g. camera passwords) at rest using authenticated keystream."""
    if not plaintext or plaintext.startswith("enc:v1:"):
        return plaintext
    key = _get_master_key()
    nonce = secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    # Derive keystream blocks via SHA-256(key || nonce || counter)
    ks = bytearray()
    counter = 0
    while len(ks) < len(pt):
        ks.extend(hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest())
        counter += 1
    ct = bytes(a ^ b for a, b in zip(pt, ks[: len(pt)]))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()[:16]
    blob = base64.urlsafe_b64encode(nonce + tag + ct).decode("ascii")
    return f"enc:v1:{blob}"


def decrypt_secret(stored: str) -> str:
    """Decrypt secret encrypted by encrypt_secret(); passes through legacy plaintext safely."""
    if not stored or not stored.startswith("enc:v1:"):
        return stored or ""
    try:
        raw = base64.urlsafe_b64decode(stored[7:].encode("ascii"))
        nonce, tag, ct = raw[:16], raw[16:32], raw[32:]
        key = _get_master_key()
        expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected):
            return ""
        ks = bytearray()
        counter = 0
        while len(ks) < len(ct):
            ks.extend(hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest())
            counter += 1
        return bytes(a ^ b for a, b in zip(ct, ks[: len(ct)])).decode("utf-8")
    except Exception:
        return ""


class LoginRateLimiter:
    """Brute-force protection: lock out IP/username after max_attempts failed logins."""

    def __init__(self, max_attempts: int = 5, window_sec: int = 300, lock_sec: int = 600):
        self.max_attempts = max_attempts
        self.window_sec = window_sec
        self.lock_sec = lock_sec
        self._attempts: Dict[str, list] = defaultdict(list)
        self._locked_until: Dict[str, float] = {}

    def check_allowed(self, key: str) -> Tuple[bool, int]:
        now = time.time()
        until = self._locked_until.get(key, 0)
        if until > now:
            return False, int(until - now)
        return True, 0

    def record_failure(self, key: str, username: str = ""):
        now = time.time()
        arr = [t for t in self._attempts[key] if now - t < self.window_sec]
        arr.append(now)
        self._attempts[key] = arr
        if len(arr) >= self.max_attempts:
            self._locked_until[key] = now + self.lock_sec
            self._attempts[key] = []
            log_event(
                "security",
                f"Cảnh báo Brute-Force: Đã khóa tạm thời '{key}' ({username}) trong {self.lock_sec // 60} phút do đăng nhập sai {self.max_attempts} lần",
                severity="danger",
            )

    def record_success(self, key: str):
        self._attempts.pop(key, None)
        self._locked_until.pop(key, None)


login_limiter = LoginRateLimiter(max_attempts=5, window_sec=300, lock_sec=600)
