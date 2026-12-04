import hashlib
import hmac
import secrets


COOKIE = "premortem_session"
ANON_CSRF = "premortem_form"
SESSION_AGE = 60 * 60 * 24 * 7
ROUNDS = 600_000


def token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ROUNDS)
    return f"{salt}:{result.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, _ = stored.split(":", 1)
    return hmac.compare_digest(hash_password(password, salt), stored)


DUMMY_PASSWORD = hash_password("no matching account", "f9c36181d0f31e3fc56f751882306804")
