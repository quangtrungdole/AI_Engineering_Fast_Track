"""Apply ordered SQL migrations exactly once per database."""

from pathlib import Path

from app.services.vector_store import _connect

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrate"


def run_migrations(*, dsn: str | None = None) -> list[str]:
    applied: list[str] = []
    with _connect(dsn) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            cursor.execute("SELECT version FROM schema_migrations")
            completed = {row[0] for row in cursor.fetchall()}
            for migration in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
                if migration.name in completed:
                    continue
                print(f"Applying database migration: {migration.name}")
                cursor.execute(migration.read_text(encoding="utf-8"))
                cursor.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (migration.name,))
                applied.append(migration.name)
        conn.commit()
    if not applied:
        print("Database migrations are up to date.")
    return applied
