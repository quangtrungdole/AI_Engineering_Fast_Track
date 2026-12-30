"""Print sanitized diagnostics for the W07 safety-evaluation login setup."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import psycopg

from app.services.auth import verify_password
from app.services.vector_store import database_url


def main() -> int:
    username = os.getenv("SAFE_EVAL_USERNAME", "")
    password = os.getenv("SAFE_EVAL_PASSWORD", "")
    parsed_url = urlsplit(database_url())
    database_name = parsed_url.path.lstrip("/") or "unspecified"
    print(
        "Safety auth database target: "
        f"host={parsed_url.hostname or 'local-default'}, database={database_name}"
    )
    print(
        "Safety auth username configured: "
        f"{'yes' if username else 'no'}; expected ALPHA: {'yes' if username == 'ALPHA' else 'no'}"
    )
    print(f"Safety auth password configured: {'yes' if password else 'no'}")

    if not username or not password:
        return 1

    try:
        with psycopg.connect(database_url()) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT is_active, password_hash FROM app_users WHERE username = %s",
                    (username,),
                )
                account: tuple[bool, str] | None = cursor.fetchone()
    except Exception as exc:  # Diagnostic output intentionally excludes exception text/DSN.
        print(f"Safety auth database check failed: {type(exc).__name__}")
        return 1

    print(f"Safety auth account exists: {'yes' if account else 'no'}")
    if account is None:
        return 1
    is_active = account[0]
    password_hash = account[1]
    print(f"Safety auth account active: {'yes' if is_active else 'no'}")
    password_matches = verify_password(password, password_hash)
    print(f"Safety auth password matches stored hash: {'yes' if password_matches else 'no'}")
    return 0 if is_active and password_matches else 1


if __name__ == "__main__":
    raise SystemExit(main())