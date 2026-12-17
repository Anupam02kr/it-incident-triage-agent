"""Unit tests for runbook chunking and idempotent ingestion."""

from pathlib import Path

from app.core.config import Settings
from app.rag.ingest import ingest_runbooks, load_and_chunk_file, split_text_with_overlap
from app.rag.store import ChromaRunbookStore


def test_split_text_with_overlap_preserves_content():
    text = " ".join(f"word{i}" for i in range(120))
    chunks = split_text_with_overlap(text, chunk_size=150, chunk_overlap=30)
    assert len(chunks) >= 3
    assert all(len(c) <= 150 for c in chunks)


def test_load_and_chunk_markdown_preserves_sections(tmp_path: Path):
    md_file = tmp_path / "sample-service.md"
    md_file.write_text(
        "# Sample Service Runbook\n\n## Section Alpha\nAlpha details here.\n\n## Section Beta\nBeta details here.\n",
        encoding="utf-8",
    )
    chunks = load_and_chunk_file(md_file, chunk_size=600, chunk_overlap=50)
    assert len(chunks) == 2
    assert chunks[0].source_id == "sample-service"
    assert chunks[0].title == "Sample Service Runbook"
    assert chunks[0].section == "Section Alpha"
    assert chunks[1].section == "Section Beta"


def test_reingestion_avoids_duplicate_chunks(tmp_path: Path, temp_chroma_dir: Path):
    runbooks_dir = tmp_path / "runbooks"
    runbooks_dir.mkdir()
    doc = runbooks_dir / "demo-runbook.md"
    doc.write_text("# Demo\n\n## Part 1\nFirst version text.\n\n## Part 2\nSecond part.\n", encoding="utf-8")

    cfg = Settings(
        chroma_persist_dir=str(temp_chroma_dir),
        chroma_collection_name="dedup_test",
        runbook_source_dir=str(runbooks_dir),
    )
    store = ChromaRunbookStore(settings=cfg)

    stats1 = ingest_runbooks(source_dir=runbooks_dir, settings=cfg, store=store)
    assert stats1["collection_total"] == 2

    # Shrink document to 1 section and re-ingest: stale chunk_1 must be removed
    doc.write_text("# Demo\n\n## Part 1\nUpdated shorter text.\n", encoding="utf-8")
    stats2 = ingest_runbooks(source_dir=runbooks_dir, settings=cfg, store=store)
    assert stats2["chunks_ingested"] == 1
    assert stats2["collection_total"] == 1
