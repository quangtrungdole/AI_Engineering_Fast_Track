"""Initialize additive W06 tables and the documented demo accounts."""

import os

from app.initializers.migrations import run_migrations
from app.services.auth import seed_users


def main() -> None:
    run_migrations()
    seed_users(password=os.getenv("SAFE_EVAL_PASSWORD", "123456789x@X"))
    print("W06 workflow schema and demo accounts are ready.")


if __name__ == "__main__":
    main()