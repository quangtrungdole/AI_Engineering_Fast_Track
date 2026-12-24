"""Apply pending SQL schema migrations to DATABASE_URL."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.initializers.migrations import run_migrations


def main() -> None:
    applied = run_migrations()
    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("Database schema is up to date.")


if __name__ == "__main__":
    main()
