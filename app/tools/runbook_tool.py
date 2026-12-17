"""Runbook retrieval tool backed by ChromaDB."""

from typing import Optional

from app.api.schemas import RunbookEvidenceItem
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.rag.store import ChromaRunbookStore

logger = get_logger(__name__)


class RunbookRetrievalTool:
    """Read-only tool that queries ChromaDB for runbook evidence."""

    name = "retrieve_runbook"

    def __init__(
        self,
        store: Optional[ChromaRunbookStore] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._store = store

    def _get_store(self) -> ChromaRunbookStore:
        if self._store is None:
            self._store = ChromaRunbookStore(settings=self.settings)
        return self._store

    def run(
        self,
        query_text: str,
        top_k: Optional[int] = None,
    ) -> tuple[list[RunbookEvidenceItem], Optional[str]]:
        """Execute bounded runbook retrieval.

        Returns:
            Tuple of (retrieved_items, error_message_if_failed).
        """
        bounded_k = min(top_k or self.settings.retrieval_top_k, self.settings.retrieval_top_k)
        try:
            store = self._get_store()
            results = store.query(query_text=query_text, top_k=bounded_k)
            return results, None
        except Exception as exc:
            logger.warning("Runbook retrieval failed: %s", type(exc).__name__)
            return [], f"Runbook retrieval unavailable: {type(exc).__name__}"
