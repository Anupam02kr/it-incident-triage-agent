"""Integration tests for runbook ingestion and ChromaDB vector retrieval."""

from app.rag.store import ChromaRunbookStore


def test_chromadb_retrieval_returns_relevant_runbook_with_metadata(populated_store: ChromaRunbookStore):
    assert populated_store.count() >= 5

    auth_hits = populated_store.query("oauth token 503 redis session cache", top_k=3)
    assert len(auth_hits) > 0
    assert auth_hits[0].source_id == "auth-service-runbook"
    assert auth_hits[0].title == "Auth Service Incident Runbook"
    assert auth_hits[0].section

    pg_hits = populated_store.query("postgres connection pool replication lag orders_ledger", top_k=3)
    assert len(pg_hits) > 0
    assert pg_hits[0].source_id == "postgres-primary-runbook"
