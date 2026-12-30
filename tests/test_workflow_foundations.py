from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.initializers import migrations, workflow_store
from app.services import auth


def test_password_hash_is_salted_and_verifies():
    first = auth.hash_password("123456789x@X", salt=b"a" * 16)
    second = auth.hash_password("123456789x@X", salt=b"b" * 16)
    assert first != second
    assert auth.verify_password("123456789x@X", first)
    assert not auth.verify_password("incorrect", first)


def test_seed_users_refreshes_password_hash_for_existing_accounts(monkeypatch):
    class Cursor:
        def __init__(self):
            self.executed = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, bind_values):
            self.executed.append((query, bind_values))

    class Connection:
        def __init__(self):
            self.cursor_value = Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return self.cursor_value

        def commit(self):
            pass

    connection = Connection()
    monkeypatch.setattr(auth, "hash_password", lambda _password: "updated-password-hash")

    with patch("app.services.auth._connect", return_value=connection):
        auth.seed_users(password="new-evaluation-password")

    assert len(connection.cursor_value.executed) == 4
    for query_text, bound_values in connection.cursor_value.executed:
        assert "password_hash = EXCLUDED.password_hash" in query_text
        assert bound_values[2] == "updated-password-hash"


def test_signed_token_round_trip_expiry_and_tamper(monkeypatch):
    monkeypatch.setenv("AUTH_TOKEN_SECRET", "test-only-secret")
    user = auth.User(12, "ALPHA", "ALPHA", False)
    token = auth.issue_token(user, now=100)
    assert auth.decode_token(token, now=101)["sub"] == 12
    with pytest.raises(HTTPException) as expired:
        auth.decode_token(token, now=3700)
    assert expired.value.status_code == 401
    with pytest.raises(HTTPException):
        auth.decode_token(token + "x", now=101)


def test_project_access_enforces_scope_and_admin_bypass():
    auth.require_project_access(auth.User(1, "ALPHA", "ALPHA", False), "alpha")
    with pytest.raises(HTTPException) as denied:
        auth.require_project_access(auth.User(1, "ALPHA", "ALPHA", False), "BETA")
    assert denied.value.status_code == 403
    auth.require_project_access(auth.User(2, "admin", None, True), "GAMMA")


def test_user_management_permissions_are_project_and_role_scoped():
    pm = auth.User(3, "alpha_pm", "ALPHA", False, role="pm")
    auth.require_user_management(pm, "alpha")
    with pytest.raises(HTTPException) as member_denied:
        auth.require_user_management(auth.User(4, "member", "ALPHA", False), "ALPHA")
    assert member_denied.value.status_code == 403
    with pytest.raises(HTTPException) as cross_project_denied:
        auth.require_user_management(pm, "BETA")
    assert cross_project_denied.value.status_code == 403
    with pytest.raises(HTTPException) as member_approval_denied:
        auth.require_project_manager(auth.User(4, "member", "ALPHA", False), "ALPHA")
    assert member_approval_denied.value.status_code == 403
    auth.require_user_management(auth.User(1, "admin", None, True), None)


def test_schema_initialization_is_additive_and_commits():
    with patch("app.initializers.workflow_store.run_migrations") as run:
        workflow_store.initialize_workflow_schema()
    run.assert_called_once_with(dsn=None)


def test_migration_runner_applies_numbered_sql_once_and_records_version(tmp_path, monkeypatch):
    (tmp_path / "001_create.sql").write_text("CREATE TABLE sample (id INT)", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not a migration", encoding="utf-8")
    monkeypatch.setattr(migrations, "MIGRATIONS_DIR", tmp_path)

    class Cursor:
        def __init__(self):
            self.versions = set()
            self.executed = []
            self.result = []
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, sql, params=None):
            self.executed.append(sql)
            if sql.startswith("SELECT version"):
                self.result = [(version,) for version in self.versions]
            elif sql.startswith("INSERT INTO schema_migrations"):
                self.versions.add(params[0])
        def fetchall(self): return self.result

    class Connection:
        def __init__(self): self.cursor_value, self.commits = Cursor(), 0
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def cursor(self): return self.cursor_value
        def commit(self): self.commits += 1

    connection = Connection()
    with patch("app.initializers.migrations._connect", return_value=connection):
        assert migrations.run_migrations() == ["001_create.sql"]
        assert migrations.run_migrations() == []
    assert connection.cursor_value.executed.count("CREATE TABLE sample (id INT)") == 1
    assert connection.commits == 2