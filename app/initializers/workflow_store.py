"""Versioned PostgreSQL schema initialization for the W06 workflow."""

from app.initializers.migrations import run_migrations


def initialize_workflow_schema(*, dsn: str | None = None) -> None:
    """Apply pending workflow schema migrations."""
    run_migrations(dsn=dsn)
