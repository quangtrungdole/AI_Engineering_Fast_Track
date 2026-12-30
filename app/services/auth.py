"""Password and bearer-token authentication for workflow APIs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.services.vector_store import _connect

TOKEN_TTL_SECONDS = 3600
PASSWORD_ITERATIONS = 310_000
bearer_scheme = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/auth", tags=["authentication"])


@dataclass(frozen=True)
class User:
    id: int
    username: str
    allowed_project: str | None
    is_admin: bool
    role: str = "member"
    full_name: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = TOKEN_TTL_SECONDS


class UserResponse(BaseModel):
    username: str
    full_name: str | None = None
    allowed_project: str | None
    is_admin: bool
    role: str


@router.post("/token", response_model=TokenResponse)
def login(request: LoginRequest) -> TokenResponse:
    user = authenticate(request.username, request.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return TokenResponse(access_token=issue_token(user))


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        calculated = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        ).hex()
        return hmac.compare_digest(calculated, digest_hex)
    except (ValueError, TypeError):
        return False


def _token_secret() -> bytes:
    secret = os.getenv("AUTH_TOKEN_SECRET")
    if not secret:
        raise RuntimeError("AUTH_TOKEN_SECRET must be configured before issuing tokens")
    return secret.encode()


def issue_token(user: User, *, now: int | None = None) -> str:
    issued = int(time.time()) if now is None else now
    payload = {"sub": user.id, "username": user.username, "iat": issued, "exp": issued + TOKEN_TTL_SECONDS}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    signature = hmac.new(_token_secret(), body, hashlib.sha256).digest()
    return body.decode() + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode()


def decode_token(token: str, *, now: int | None = None) -> dict[str, Any]:
    try:
        body_text, signature_text = token.split(".", 1)
        body = body_text.encode()
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        expected = hmac.new(_token_secret(), body, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        payload = json.loads(base64.urlsafe_b64decode(body_text + "=" * (-len(body_text) % 4)))
        current = int(time.time()) if now is None else now
        if not isinstance(payload.get("sub"), int) or payload.get("exp", 0) <= current:
            raise ValueError
        return payload
    except (ValueError, TypeError, json.JSONDecodeError, RuntimeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired bearer token") from exc


def seed_users(*, dsn: str | None = None, password: str = "123456789x@X") -> None:
    """Idempotently create the three project users and full-access admin."""
    records: list[tuple[str, str, str | None, bool, str]] = [
        (project, f"{project.title()} Project Manager", project, False, "pm")
        for project in ("ALPHA", "BETA", "GAMMA")
    ]
    records.append(("admin", "Administrator", None, True, "admin"))
    with _connect(dsn) as conn:
        with conn.cursor() as cursor:
            for username, full_name, project, is_admin, role in records:
                cursor.execute(
                    "INSERT INTO app_users (username, full_name, password_hash, allowed_project, is_admin, role) "
                    "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (username) DO UPDATE SET "
                    "full_name = EXCLUDED.full_name, "
                    "password_hash = EXCLUDED.password_hash, "
                    "allowed_project = EXCLUDED.allowed_project, is_admin = EXCLUDED.is_admin, "
                    "role = EXCLUDED.role, is_active = TRUE",
                    (username, full_name, hash_password(password), project, is_admin, role),
                )
        conn.commit()


def authenticate(username: str, password: str, *, dsn: str | None = None) -> User | None:
    with _connect(dsn) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, username, password_hash, allowed_project, is_admin, is_active, role "
                "FROM app_users WHERE username = %s", (username,),
            )
            row = cursor.fetchone()
    if row is None or not row[5] or not verify_password(password, row[2]):
        return None
    return User(id=row[0], username=row[1], allowed_project=row[3], is_admin=row[4], role=row[6])


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Bearer authentication required")
    payload = decode_token(credentials.credentials)
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, username, allowed_project, is_admin, is_active, role, full_name "
                "FROM app_users WHERE id = %s", (payload["sub"],),
            )
            row = cursor.fetchone()
    if row is None or not row[4]:
        raise HTTPException(status_code=401, detail="Invalid or inactive user")
    return User(id=row[0], username=row[1], allowed_project=row[2], is_admin=row[3], role=row[5], full_name=row[6])


@router.get("/me", response_model=UserResponse)
def current_user(user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse(username=user.username, full_name=user.full_name, allowed_project=user.allowed_project,
                        is_admin=user.is_admin, role=user.role)


def require_project_access(user: User, project_id: str) -> None:
    if not user.is_admin and user.allowed_project != project_id.upper():
        raise HTTPException(status_code=403, detail="Project access denied")


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def require_project_manager(user: User, project_id: str) -> None:
    require_project_access(user, project_id)
    if not user.is_admin and user.role != "pm":
        raise HTTPException(status_code=403, detail="Project manager approval required")


def require_user_management(user: User, project_id: str | None = None) -> None:
    if user.is_admin:
        return
    if user.role != "pm" or project_id is None or user.allowed_project != project_id.upper():
        raise HTTPException(status_code=403, detail="User management access denied")