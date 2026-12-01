"""Optional local per-user workspace access over HTTP Basic authentication."""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque


def password_hash(password, salt=None):
    salt = secrets.token_hex(16) if salt is None else salt
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310_000)
    return f"{salt}:{digest.hex()}"


class Access:
    def __init__(self, path=None, config=None):
        self.failures = deque()
        self.lock = threading.Lock()
        self.users = json.loads(config if config is not None else path.read_text(encoding="utf-8"))
        if not isinstance(self.users, dict) or not self.users:
            raise ValueError("Expected a nonempty account mapping.")
        for account in self.users.values():
            if account.get("role", "analyst") not in {"owner", "analyst", "reviewer", "viewer"}:
                raise ValueError("Unknown account role.")
            salt, digest = account["password_hash"].split(":")
            if len(bytes.fromhex(salt)) != 16 or len(bytes.fromhex(digest)) != 32:
                raise ValueError("Invalid account password hash.")
            if not isinstance(account["workspaces"], list) or not all(
                isinstance(workspace, str) and 1 <= len(workspace) <= 100 and workspace == workspace.strip()
                for workspace in account["workspaces"]
            ):
                raise ValueError("Account workspaces must be a list of exact workspace names.")

    def authenticate(self, authorization):
        try:
            scheme, encoded = authorization.split(maxsplit=1)
            if scheme.lower() != "basic":
                return None
            user, password = base64.b64decode(encoded, validate=True).decode().split(":", 1)
            return self.verify(user, password)
        except (ValueError, UnicodeError, binascii.Error):
            pass
        return None

    def verify(self, user, password):
        if not isinstance(user, str) or not isinstance(password, str):
            raise ValueError("Invalid credentials")
        account = self.users.get(user)
        expected = account["password_hash"] if account else "0" * 32 + ":" + "0" * 64
        actual = password_hash(password, expected.split(":")[0])
        if hmac.compare_digest(actual, expected) and account:
            return user, set(account["workspaces"])
        return None

    def revision(self, actor):
        account = self.users.get(actor)
        return hashlib.sha256(json.dumps(account, sort_keys=True).encode()).hexdigest() if account else None

    def workspaces(self, authorization):
        identity = self.authenticate(authorization)
        return identity[1] if identity else None

    def limited(self):
        cutoff = time.monotonic() - 60
        with self.lock:
            while self.failures and self.failures[0] < cutoff:
                self.failures.popleft()
            return len(self.failures) >= 20

    def record_failure(self):
        with self.lock:
            self.failures.append(time.monotonic())
