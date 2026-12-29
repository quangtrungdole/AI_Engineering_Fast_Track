"""Apply database migrations and ingest the configured RAG document manifest."""

from pathlib import Path

from app.initializers.migrations import run_migrations
from app.services.vector_store import ingest_manifest

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "documents" / "manifest.json"


def main() -> None:
    run_migrations()
    indexed = ingest_manifest(MANIFEST)
    print(f"Indexed chunks: {indexed}")


if __name__ == "__main__":
    main()