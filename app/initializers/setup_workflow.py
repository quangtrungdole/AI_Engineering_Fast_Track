"""Initialize additive W06 tables and the documented demo accounts."""

from app.services.auth import seed_users
from app.initializers.migrations import run_migrations


def main() -> None:
    run_migrations()
    seed_users()
    print("W06 workflow schema and demo accounts are ready.")


if __name__ == "__main__":
    main()