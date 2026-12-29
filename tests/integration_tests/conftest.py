import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import vector_store
from app.services.auth import seed_users


@pytest.fixture(autouse=True)
def require_integration_environment():
    if os.getenv("SAFE_EVAL_RUN_INTEGRATION") != "1":
        pytest.skip("requires Compose PostgreSQL/pgvector and sentence-transformer model")


@pytest.fixture
def indexed_document():
    vector_store.initialize_database()
    seed_users()
    doc_id = f"safe-eval-{uuid.uuid4()}"
    chunk = vector_store.Chunk(
        doc_id=doc_id,
        project_id="ALPHA",
        source_path="integration/safe-eval.md",
        chunk_index=0,
        start_token=0,
        end_token=7,
        text="The Alpha program review is scheduled for Thursday morning.",
    )
    vector_store.upsert_chunks([chunk])
    try:
        yield chunk
    finally:
        vector_store.delete_document(doc_id)


@pytest.fixture
def authenticated_client():
    vector_store.initialize_database()
    seed_users()
    with TestClient(app) as client:
        token = client.post(
            "/auth/token", json={"username": "ALPHA", "password": "123456789x@X"}
        )
        assert token.status_code == 200
        client.headers.update({"Authorization": f"Bearer {token.json()['access_token']}"})
        yield client