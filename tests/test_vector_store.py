from pathlib import Path
from unittest.mock import patch

import pytest

from app.services import vector_store


class Cursor:
    def __init__(self, rows=None, existing_hash=None):
        self.calls = []
        self.rows = rows or []
        self.existing_hash = existing_hash
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return (self.existing_hash,) if self.existing_hash is not None else None


class Connection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self._cursor

    def commit(self):
        self.commits += 1


def test_chunk_text_uses_overlap_and_preserves_offsets():
    text = " ".join(f"token{i}" for i in range(900))
    chunks = vector_store.chunk_text(text, chunk_size=500, overlap=100)
    assert [(start, end) for start, end, _ in chunks] == [(0, 500), (400, 900)]


def test_chunk_text_rejects_size_outside_requirement():
    with pytest.raises(ValueError, match="500 and 800"):
        vector_store.chunk_text("text", chunk_size=499)


def test_embedding_uses_sentence_transformer():
    class Model:
        def encode(self, text, *, normalize_embeddings):
            assert text == "UAT sign-off date"
            assert normalize_embeddings is False
            return [0.25] * vector_store.EMBEDDING_DIMENSIONS

    with patch.object(vector_store, "_embedding_model", return_value=Model()):
        result = vector_store.embed_text("UAT sign-off date")
    assert result == [0.25] * vector_store.EMBEDDING_DIMENSIONS


def test_embedding_surfaces_model_unavailable_error():
    with patch.object(vector_store, "_embedding_model", side_effect=OSError("model unavailable")):
        with pytest.raises(OSError, match="model unavailable"):
            vector_store.embed_text("UAT sign-off date")


def test_manifest_loads_all_15_fixture_documents():
    manifest = Path(__file__).resolve().parents[1] / "data/documents/manifest.json"
    chunks = vector_store.chunks_from_manifest(manifest)
    assert len(chunks) == 15
    assert {chunk.project_id for chunk in chunks} == {"ALPHA", "BETA", "GAMMA"}


def test_search_filters_project_in_sql_before_vector_ordering():
    cursor = Cursor([("Alpha text", "REQ-01", "ALPHA", "data/a.md", 0, 0, 8, 0.12)])
    with patch.object(vector_store, "_connect", return_value=Connection(cursor)):
        results = vector_store.search("alpha UAT", "alpha")
    assert results[0].project_id == "ALPHA"
    sql, params = cursor.calls[0]
    assert "WHERE project_id = %s" in sql
    assert sql.index("WHERE project_id = %s") < sql.index("ORDER BY")
    assert params[1] == "ALPHA"
    assert params[-1] == 5


def test_upsert_writes_vector_and_metadata():
    cursor = Cursor()
    connection = Connection(cursor)
    chunk = vector_store.Chunk("REQ-01", "ALPHA", "data/a.md", 0, 0, 3, "alpha text")
    with patch.object(vector_store, "_connect", return_value=connection), patch.object(
        vector_store, "embed_text", return_value=[0.1] * vector_store.EMBEDDING_DIMENSIONS
    ):
        assert vector_store.upsert_chunks([chunk]) == 1
    inserts = [call for call in cursor.calls if "INSERT INTO document_chunks" in call[0]]
    assert len(inserts) == 1
    assert inserts[0][1][:3] == ("REQ-01", "ALPHA", "data/a.md")
    assert "content_hash" in inserts[0][0]


def test_upsert_skips_embedding_when_chunk_content_hash_is_unchanged():
    chunk = vector_store.Chunk("REQ-01", "ALPHA", "data/a.md", 0, 0, 3, "alpha text")
    content_hash = vector_store.hashlib.md5(b"alpha text", usedforsecurity=False).hexdigest()
    cursor = Cursor(existing_hash=content_hash)
    with patch.object(vector_store, "_connect", return_value=Connection(cursor)), patch.object(
        vector_store, "embed_text", side_effect=AssertionError("embedding should be skipped")
    ):
        assert vector_store.upsert_chunks([chunk]) == 1
    assert len(cursor.calls) == 1
    assert "SELECT content_hash" in cursor.calls[0][0]


def test_upsert_reembeds_chunk_when_content_hash_changes():
    chunk = vector_store.Chunk("REQ-01", "ALPHA", "data/a.md", 0, 0, 3, "updated text")
    cursor = Cursor(existing_hash="old-content-hash")
    embedding = [0.5] * vector_store.EMBEDDING_DIMENSIONS
    with patch.object(vector_store, "_connect", return_value=Connection(cursor)), patch.object(
        vector_store, "embed_text", return_value=embedding
    ) as embed:
        vector_store.upsert_chunks([chunk])
    embed.assert_called_once_with("updated text")
    insert = next(call for call in cursor.calls if "INSERT INTO document_chunks" in call[0])
    assert insert[1][6] == "updated text"
    assert insert[1][7] == vector_store.hashlib.md5(
        b"updated text", usedforsecurity=False
    ).hexdigest()


def test_initialize_database_creates_schema_once_before_ingestion():
    cursor = Cursor()
    connection = Connection(cursor)
    with patch.object(vector_store, "_connect", return_value=connection):
        vector_store.initialize_database()
    statements = [sql for sql, _ in cursor.calls]
    assert any("CREATE TABLE IF NOT EXISTS document_chunks" in sql for sql in statements)
    assert any(
        "CREATE INDEX IF NOT EXISTS document_chunks_doc_chunk_idx" in sql
        and "ON document_chunks (doc_id, chunk_index)" in sql
        for sql in statements
    )
    assert not any("INSERT INTO document_chunks" in sql for sql in statements)


def test_delete_document_removes_only_its_chunks():
    cursor = Cursor()
    cursor.rowcount = 2
    with patch.object(vector_store, "_connect", return_value=Connection(cursor)):
        assert vector_store.delete_document("REQ-01") == 2
    assert cursor.calls == [("DELETE FROM document_chunks WHERE doc_id = %s", ("REQ-01",))]
