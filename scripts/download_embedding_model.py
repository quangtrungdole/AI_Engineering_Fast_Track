"""Download the configured sentence-transformer model into the Docker build context."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
MODEL_NAME = os.getenv(
    "EMBEDDING_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2"
)
MODEL_DIRECTORY = ROOT / "model_bundle"


def main() -> None:
    model = SentenceTransformer(MODEL_NAME)
    model.save(str(MODEL_DIRECTORY))
    print(f"Downloaded embedding model to {MODEL_DIRECTORY}")


if __name__ == "__main__":
    main()