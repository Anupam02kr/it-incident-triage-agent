"""Runbook ingestion utility: loads Markdown/text runbooks, chunks with metadata, and persists to ChromaDB."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Optional

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.rag.store import ChromaRunbookStore, RunbookChunk

logger = get_logger(__name__)

SUPPORTED_EXTENSIONS = {".md", ".txt"}
HEADING_PATTERN = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


def split_text_with_overlap(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split text into bounded character chunks with overlap on whitespace boundaries."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    text_len = len(cleaned)
    while start < text_len:
        end = min(start + chunk_size, text_len)
        if end < text_len:
            split_at = cleaned.rfind("\n", start, end)
            if split_at <= start + chunk_size // 3:
                split_at = cleaned.rfind(" ", start, end)
            if split_at > start + chunk_size // 3:
                end = split_at

        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= text_len:
            break
        next_start = max(end - chunk_overlap, start + 1)
        start = next_start
    return chunks


def parse_markdown_sections(content: str, fallback_title: str) -> tuple[str, list[tuple[str, str]]]:
    """Extract document title and (section_heading, section_body) pairs."""
    lines = content.splitlines()
    title = fallback_title
    sections: list[tuple[str, list[str]]] = []
    current_section = "Overview"
    current_lines: list[str] = []

    for line in lines:
        match = HEADING_PATTERN.match(line)
        if match:
            level = len(match.group(1))
            heading_text = match.group(2).strip()
            if level == 1 and title == fallback_title:
                title = heading_text
            if current_lines:
                body = "\n".join(current_lines).strip()
                if body:
                    sections.append((current_section, current_lines))
                current_lines = []
            current_section = heading_text
            current_lines.append(line)
        else:
            current_lines.append(line)

    if current_lines:
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_section, current_lines))

    cleaned_sections: list[tuple[str, str]] = []
    for sec, body_lines in sections:
        non_empty_lines = [ln for ln in body_lines if ln.strip()]
        text = "\n".join(body_lines).strip()
        if not text:
            continue
        # Skip standalone heading lines that have no body text underneath
        if len(non_empty_lines) == 1 and HEADING_PATTERN.match(non_empty_lines[0]):
            continue
        cleaned_sections.append((sec, text))

    if not cleaned_sections and content.strip():
        cleaned_sections = [(fallback_title, content.strip())]

    return title, cleaned_sections


def load_and_chunk_file(
    file_path: Path,
    chunk_size: int,
    chunk_overlap: int,
) -> list[RunbookChunk]:
    """Read a single .md or .txt runbook file and produce RunbookChunk instances."""
    raw_text = file_path.read_text(encoding="utf-8")
    source_id = file_path.stem
    fallback_title = file_path.stem.replace("-", " ").replace("_", " ").title()
    updated_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).isoformat()

    if file_path.suffix.lower() == ".md":
        title, sections = parse_markdown_sections(raw_text, fallback_title)
    else:
        title = fallback_title
        sections = [("General", raw_text.strip())] if raw_text.strip() else []

    chunks: list[RunbookChunk] = []
    chunk_index = 0
    for section_name, section_body in sections:
        pieces = split_text_with_overlap(section_body, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        for piece in pieces:
            chunks.append(
                RunbookChunk(
                    chunk_id=f"{source_id}::chunk_{chunk_index}",
                    source_id=source_id,
                    title=title,
                    section=section_name,
                    chunk_index=chunk_index,
                    content=piece,
                    updated_at=updated_at,
                )
            )
            chunk_index += 1
    return chunks


def ingest_runbooks(
    source_dir: Optional[Path] = None,
    settings: Optional[Settings] = None,
    store: Optional[ChromaRunbookStore] = None,
    rebuild: bool = False,
) -> dict[str, int]:
    """Ingest all supported runbooks in source_dir into ChromaDB."""
    cfg = settings or get_settings()
    target_dir = Path(source_dir or cfg.runbook_source_dir)
    if not target_dir.exists() or not target_dir.is_dir():
        raise FileNotFoundError(f"Runbook source directory does not exist: {target_dir}")

    runbook_store = store or ChromaRunbookStore(settings=cfg)
    if rebuild:
        runbook_store.reset_collection()

    files = sorted(
        p for p in target_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    all_chunks: list[RunbookChunk] = []
    for file_path in files:
        file_chunks = load_and_chunk_file(
            file_path=file_path,
            chunk_size=cfg.chunk_size,
            chunk_overlap=cfg.chunk_overlap,
        )
        all_chunks.extend(file_chunks)

    ingested_count = runbook_store.upsert_chunks(all_chunks, replace_existing_sources=True)
    logger.info(
        "Ingested %d chunks from %d runbook files into collection '%s'",
        ingested_count,
        len(files),
        runbook_store.collection_name,
    )
    return {
        "files_processed": len(files),
        "chunks_ingested": ingested_count,
        "collection_total": runbook_store.count(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest IT runbook documents into ChromaDB.")
    parser.add_argument("--source-dir", type=Path, default=None, help="Path to runbooks directory.")
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Reset collection before ingesting to guarantee clean state.",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level, extra_secrets=[settings.llm_api_key])
    stats = ingest_runbooks(source_dir=args.source_dir, settings=settings, rebuild=args.rebuild)
    print(
        f"Runbook ingestion complete: files={stats['files_processed']}, "
        f"chunks={stats['chunks_ingested']}, total_in_collection={stats['collection_total']}"
    )


if __name__ == "__main__":
    main()
