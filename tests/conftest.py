"""Shared pytest fixtures using isolated ChromaDB directories and ASGI transports."""

import logging
from pathlib import Path
import shutil
import uuid

import httpx
import pytest

from app.core.config import Settings
from app.rag.ingest import ingest_runbooks
from app.rag.store import ChromaRunbookStore
from app.tools.health_tool import ServiceHealthTool
from app.tools.runbook_tool import RunbookRetrievalTool
from mock_services.app import create_mock_sync_transport


@pytest.fixture
def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def temp_chroma_dir(tmp_path: Path) -> Path:
    chroma_dir = tmp_path / f"chroma_{uuid.uuid4().hex[:8]}"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    yield chroma_dir
    shutil.rmtree(chroma_dir, ignore_errors=True)


@pytest.fixture
def test_settings(temp_chroma_dir: Path, project_root: Path) -> Settings:
    return Settings(
        chroma_persist_dir=str(temp_chroma_dir),
        chroma_collection_name=f"test_runbooks_{uuid.uuid4().hex[:6]}",
        runbook_source_dir=str(project_root / "data" / "runbooks"),
        llm_provider="mock_deterministic",
        embedding_provider="local_hash",
        max_tool_calls=4,
        max_graph_iterations=12,
    )


@pytest.fixture
def populated_store(test_settings: Settings) -> ChromaRunbookStore:
    store = ChromaRunbookStore(settings=test_settings)
    ingest_runbooks(
        source_dir=Path(test_settings.runbook_source_dir),
        settings=test_settings,
        store=store,
        rebuild=True,
    )
    return store


@pytest.fixture
def runbook_tool(populated_store: ChromaRunbookStore, test_settings: Settings) -> RunbookRetrievalTool:
    return RunbookRetrievalTool(store=populated_store, settings=test_settings)


@pytest.fixture
def mock_health_transport() -> httpx.BaseTransport:
    return create_mock_sync_transport()


@pytest.fixture
def health_tool(test_settings: Settings, mock_health_transport: httpx.BaseTransport) -> ServiceHealthTool:
    return ServiceHealthTool(settings=test_settings, transport=mock_health_transport)


@pytest.fixture(autouse=True)
def reset_root_logger_filters():
    yield
    root = logging.getLogger()
    for handler in root.handlers:
        handler.filters.clear()
