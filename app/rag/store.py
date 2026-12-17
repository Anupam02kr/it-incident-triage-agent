"""ChromaDB vector store wrapper for runbook persistence and retrieval."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import chromadb

from app.api.schemas import RunbookEvidenceItem
from app.core.config import Settings, get_settings
from app.rag.embeddings import EmbeddingProvider, get_embedding_provider


@dataclass(frozen=True)
class RunbookChunk:
    """Structured runbook chunk ready for vector storage."""

    chunk_id: str
    source_id: str
    title: str
    section: str
    chunk_index: int
    content: str
    updated_at: str = ""

    def to_metadata(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "title": self.title,
            "section": self.section,
            "chunk_index": self.chunk_index,
            "updated_at": self.updated_at,
        }


class ChromaRunbookStore:
    """Persistence and query layer backed by ChromaDB."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        embedding_provider: Optional[EmbeddingProvider] = None,
        client: Optional[Any] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_provider = embedding_provider or get_embedding_provider(self.settings)
        if client is not None:
            self._client = client
        else:
            persist_path = Path(self.settings.chroma_persist_dir)
            persist_path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(persist_path))

        self.collection_name = self.settings.chroma_collection_name
        self._collection = self._get_or_create_collection()

    def _get_or_create_collection(self) -> Any:
        return self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def reset_collection(self) -> None:
        """Delete and recreate the collection cleanly."""
        try:
            self._client.delete_collection(name=self.collection_name)
        except Exception:
            pass
        self._collection = self._get_or_create_collection()

    def count(self) -> int:
        """Return total number of stored chunks."""
        return int(self._collection.count())

    def upsert_chunks(self, chunks: list[RunbookChunk], replace_existing_sources: bool = True) -> int:
        """Upsert chunks using stable IDs while preventing stale chunk duplicates."""
        if not chunks:
            return 0

        if replace_existing_sources:
            source_ids = sorted({chunk.source_id for chunk in chunks})
            for source_id in source_ids:
                existing = self._collection.get(where={"source_id": source_id})
                existing_ids = existing.get("ids") or []
                if existing_ids:
                    self._collection.delete(ids=existing_ids)

        ids = [chunk.chunk_id for chunk in chunks]
        documents = [chunk.content for chunk in chunks]
        metadatas = [chunk.to_metadata() for chunk in chunks]
        embeddings = self.embedding_provider.embed_documents(documents)

        self._collection.upsert(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=embeddings,
        )
        return len(chunks)

    def query(self, query_text: str, top_k: Optional[int] = None) -> list[RunbookEvidenceItem]:
        """Retrieve top-k relevant runbook chunks with source attribution."""
        cleaned = query_text.strip()
        if not cleaned:
            return []

        total_count = self.count()
        if total_count == 0:
            return []

        k = min(top_k or self.settings.retrieval_top_k, total_count)
        query_embedding = self.embedding_provider.embed_query(cleaned)
        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=k,
            include=["documents", "metadatas", "distances"],
        )

        docs = (results.get("documents") or [[]])[0]
        metas = (results.get("metadatas") or [[]])[0]
        distances = (results.get("distances") or [[]])[0]

        items: list[RunbookEvidenceItem] = []
        for idx, doc in enumerate(docs):
            meta = metas[idx] if idx < len(metas) and metas[idx] else {}
            distance = distances[idx] if idx < len(distances) else None
            score: Optional[float] = None
            if isinstance(distance, (int, float)):
                score = round(max(0.0, min(1.0, 1.0 - float(distance))), 4)

            items.append(
                RunbookEvidenceItem(
                    source_id=str(meta.get("source_id", "unknown-source")),
                    title=str(meta.get("title", "Untitled Runbook")),
                    section=str(meta.get("section", "General")),
                    chunk_index=int(meta.get("chunk_index", 0)),
                    excerpt=str(doc),
                    score=score,
                )
            )
        return items
