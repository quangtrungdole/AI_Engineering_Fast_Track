"""Administrator and model-usage endpoints."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.services.auth import (
    User,
    get_current_user,
    hash_password,
    require_user_management,
)
from app.services.vector_store import _connect

router = APIRouter(tags=["administration"])


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    full_name: str = Field(min_length=1, max_length=200)
    allowed_project: str = Field(pattern=r"^(ALPHA|BETA|GAMMA)$")
    role: str = Field(default="member", pattern=r"^(member|pm)$")
    password: str = Field(min_length=12, max_length=256)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Full name is required")
        return value


class UserUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    allowed_project: str = Field(pattern=r"^(ALPHA|BETA|GAMMA)$")
    role: str = Field(pattern=r"^(member|pm)$")
    password: str | None = Field(default=None, min_length=12, max_length=256)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Full name is required")
        return value


@router.get("/admin/users")
def list_users(user: User = Depends(get_current_user),
               session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> list[dict[str, Any]]:
    require_user_management(user, user.allowed_project)
    session_id = session_id or uuid.uuid4()
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, username, full_name, allowed_project, is_admin, role, is_active, created_at "
                "FROM app_users WHERE (%s OR allowed_project = %s) ORDER BY username",
                (user.is_admin, user.allowed_project),
            )
            rows = cursor.fetchall()
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, outcome) "
                "VALUES (%s, %s, 'users_listed', 'success')", (user.id, session_id),
            )
        conn.commit()
    return [dict(id=row[0], username=row[1], full_name=row[2], allowed_project=row[3], is_admin=row[4], role=row[5],
                 is_active=row[6], created_at=row[7]) for row in rows]


@router.post("/admin/users", status_code=201)
def create_user(request: UserCreate, user: User = Depends(get_current_user),
                session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, str]:
    require_user_management(user, request.allowed_project)
    if not user.is_admin and request.role != "member":
        raise HTTPException(status_code=403, detail="Project managers may create member users only")
    session_id = session_id or uuid.uuid4()
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO app_users (username, full_name, password_hash, allowed_project, role) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (username) DO NOTHING RETURNING username",
                (request.username, request.full_name, hash_password(request.password), request.allowed_project,
                 request.role),
            )
            created = cursor.fetchone()
            if created is None:
                raise HTTPException(status_code=409, detail="Username is unavailable")
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'user_created', %s, 'user', %s, 'success')",
                (user.id, session_id, request.allowed_project, request.username),
            )
        conn.commit()
    return {"username": request.username, "message": "User created"}


@router.put("/admin/users/{user_id}")
def update_user(user_id: int, request: UserUpdate, user: User = Depends(get_current_user),
                session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, str]:
    require_user_management(user, request.allowed_project)
    if not user.is_admin and request.role != "member":
        raise HTTPException(status_code=403, detail="Project managers may manage member users only")
    session_id = session_id or uuid.uuid4()
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT username, allowed_project, role, is_admin FROM app_users WHERE id = %s FOR UPDATE",
                           (user_id,))
            target = cursor.fetchone()
            if target is None or target[3]:
                raise HTTPException(status_code=404, detail="User not found")
            require_user_management(user, target[1])
            if request.password:
                cursor.execute("UPDATE app_users SET full_name = %s, allowed_project = %s, role = %s, "
                               "password_hash = %s WHERE id = %s",
                               (request.full_name, request.allowed_project, request.role,
                                hash_password(request.password), user_id))
            else:
                cursor.execute("UPDATE app_users SET full_name = %s, allowed_project = %s, role = %s WHERE id = %s",
                               (request.full_name, request.allowed_project, request.role, user_id))
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'user_updated', %s, 'user', %s, 'success')",
                (user.id, session_id, request.allowed_project, str(user_id)),
            )
        conn.commit()
    return {"username": target[0], "message": "User updated"}


@router.delete("/admin/users/{user_id}", status_code=204)
def deactivate_user(user_id: int, user: User = Depends(get_current_user),
                    session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID"),
                    confirmed: bool = False) -> None:
    if not confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required")
    session_id = session_id or uuid.uuid4()
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT allowed_project, role, is_admin FROM app_users WHERE id = %s FOR UPDATE", (user_id,))
            target = cursor.fetchone()
            if target is None or target[2]:
                raise HTTPException(status_code=404, detail="User not found")
            require_user_management(user, target[0])
            if not user.is_admin and target[1] != "member":
                raise HTTPException(status_code=403, detail="Project managers may manage member users only")
            cursor.execute("UPDATE app_users SET is_active = FALSE WHERE id = %s", (user_id,))
            if cursor.rowcount != 1:
                raise HTTPException(status_code=404, detail="User not found")
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'user_deactivated', 'user', %s, 'success')",
                (user.id, session_id, str(user_id)),
            )
        conn.commit()


@router.get("/usage")
def usage(user_id: int | None = None, user: User = Depends(get_current_user),
          session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> list[dict[str, Any]]:
    session_id = session_id or uuid.uuid4()
    if not user.is_admin and user_id not in (None, user.id):
        raise HTTPException(status_code=403, detail="Usage access denied")
    selected_user_id = user_id if user.is_admin else user.id
    with _connect() as conn:
        with conn.cursor() as cursor:
            if selected_user_id is None:
                cursor.execute(
                    "SELECT m.user_id, u.full_name, m.model, m.input_tokens, m.output_tokens, m.estimated_price, m.created_at "
                    "FROM model_usage m JOIN app_users u ON u.id = m.user_id ORDER BY m.created_at DESC"
                )
            else:
                cursor.execute(
                    "SELECT m.user_id, u.full_name, m.model, m.input_tokens, m.output_tokens, m.estimated_price, m.created_at "
                    "FROM model_usage m JOIN app_users u ON u.id = m.user_id WHERE m.user_id = %s ORDER BY m.created_at DESC",
                    (selected_user_id,),
                )
            rows = cursor.fetchall()
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, outcome) "
                "VALUES (%s, %s, 'usage_viewed', 'success')", (user.id, session_id),
            )
    return [dict(user_id=row[0], name=row[1], model=row[2], input_tokens=row[3], output_tokens=row[4],
                 estimated_price=float(row[5]), created_at=row[6]) for row in rows]