"""Sign-up, sign-in (password or Google) and signed session tokens.

Passwords are stored as salted scrypt hashes. With DATABASE_URL set, accounts
live in PostgreSQL; otherwise in memory. The demo account is built in, so it
always works and is never written to the database.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request

# Public on purpose: shown on the login page so visitors can explore sample data.
DEMO_USERNAME = "rahul"
DEMO_PASSWORD = "rahul@3241"
RESERVED = {"rahul", "priya", "admin"}
SESSION_SECONDS = 7 * 24 * 3600
_USERNAME = re.compile(r"^[a-z0-9_.]{3,30}$")
_SCHEMA = (
    """create table if not exists finmate_accounts (
         user_id text primary key, username text unique, name text not null,
         password_hash text, google_sub text unique, created_at timestamptz default now())""",
    # Supabase exposes public tables through its REST API; with row level security
    # and no policy, only this server's database login can read the hashes.
    "alter table finmate_accounts enable row level security",
)


class AuthError(ValueError):
    pass


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(hash_password(password, bytes.fromhex(stored.split(":")[0])), stored)


class MemoryAccounts:
    def __init__(self):
        self._rows: list[dict] = []
        self._lock = threading.Lock()

    def find(self, field: str, value: str) -> dict | None:
        return next((r for r in self._rows if r.get(field) == value), None)

    def add(self, row: dict) -> None:
        with self._lock:
            if any(row.get(k) and self.find(k, row[k]) for k in ("username", "google_sub")):
                raise AuthError("That username is already taken")
            self._rows.append(row)


class PostgresAccounts:
    def __init__(self, url: str):
        self._url = url
        with self._connect() as db:
            for statement in _SCHEMA:
                db.execute(statement)

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self._url, autocommit=True, row_factory=dict_row,
                               prepare_threshold=None, connect_timeout=10)

    def find(self, field: str, value: str) -> dict | None:
        if field not in ("username", "google_sub"):
            raise ValueError(field)
        with self._connect() as db:
            return db.execute(f"select * from finmate_accounts where {field} = %s", (value,)).fetchone()

    def add(self, row: dict) -> None:
        from psycopg.errors import UniqueViolation
        try:
            with self._connect() as db:
                db.execute("insert into finmate_accounts (user_id, username, name, password_hash, google_sub) "
                           "values (%(user_id)s, %(username)s, %(name)s, %(password_hash)s, %(google_sub)s)", row)
        except UniqueViolation:
            raise AuthError("That username is already taken") from None


def open_accounts(url: str | None = None):
    url = os.getenv("DATABASE_URL", "") if url is None else url
    return PostgresAccounts(url.strip()) if url.strip() else MemoryAccounts()


def verify_google(credential: str, client_id: str) -> dict:
    """Ask Google to validate the ID token, then check it was issued to this app."""
    url = "https://oauth2.googleapis.com/tokeninfo?" + urllib.parse.urlencode({"id_token": credential})
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            claims = json.load(response)
    except (OSError, ValueError):
        raise AuthError("Google sign-in could not be verified") from None
    if (claims.get("aud") != client_id or not claims.get("sub")
            or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or int(claims.get("exp", 0)) < time.time()):
        raise AuthError("Google sign-in could not be verified")
    return claims


class Auth:
    def __init__(self, accounts=None, secret: str | None = None, google_client_id: str | None = None,
                 google_verifier=verify_google):
        self.accounts = accounts or MemoryAccounts()
        # Without a configured secret, sessions end when the server restarts.
        self._secret = (secret or secrets.token_hex(32)).encode()
        self.google_client_id = google_client_id or ""
        self._verify_google = google_verifier
        self._failures: dict[str, list[float]] = {}

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()

    def session(self, user_id: str, name: str) -> dict:
        payload = {"uid": user_id, "name": name, "exp": int(time.time()) + SESSION_SECONDS}
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        return {"token": f"{body}.{self._sign(body)}", "user_id": user_id, "name": name}

    def read(self, token: str) -> dict | None:
        body, _, signature = token.partition(".")
        if not signature or not hmac.compare_digest(signature.encode(), self._sign(body).encode()):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body))
        return payload if payload["exp"] > time.time() else None

    def signup(self, name: str, username: str, password: str) -> dict:
        name, username = name.strip(), username.strip().lower()
        if not name:
            raise AuthError("Enter your name")
        if not _USERNAME.match(username):
            raise AuthError("Username: 3 to 30 letters, numbers, dots or underscores")
        if len(password) < 8:
            raise AuthError("Password must be at least 8 characters")
        if username in RESERVED or self.accounts.find("username", username):
            raise AuthError("That username is already taken")
        user_id = f"u_{secrets.token_hex(8)}"
        self.accounts.add({"user_id": user_id, "username": username, "name": name,
                           "password_hash": hash_password(password), "google_sub": None})
        return self.session(user_id, name)

    def login(self, username: str, password: str) -> dict:
        username = username.strip().lower()
        if username == DEMO_USERNAME and hmac.compare_digest(password.encode(), DEMO_PASSWORD.encode()):
            return self.session("rahul", "Rahul")
        now = time.time()
        recent = [t for t in self._failures.get(username, []) if now - t < 300]
        if len(recent) >= 10:
            raise AuthError("Too many attempts. Wait a few minutes and try again")
        row = self.accounts.find("username", username)
        if not row or not row.get("password_hash") or not check_password(password, row["password_hash"]):
            self._failures[username] = [*recent, now]
            raise AuthError("Wrong username or password")
        return self.session(row["user_id"], row["name"])

    def google(self, credential: str) -> dict:
        if not self.google_client_id:
            raise AuthError("Google sign-in is not set up on this server")
        claims = self._verify_google(credential, self.google_client_id)
        row = self.accounts.find("google_sub", claims["sub"])
        if not row:
            row = {"user_id": f"u_{secrets.token_hex(8)}", "username": None, "password_hash": None,
                   "name": str(claims.get("name") or "there")[:80], "google_sub": claims["sub"]}
            self.accounts.add(row)
        return self.session(row["user_id"], row["name"])
