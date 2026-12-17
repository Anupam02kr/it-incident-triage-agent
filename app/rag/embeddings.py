"""Configurable embedding providers for runbook indexing and retrieval."""

import hashlib
import math
import re
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings

TOKEN_PATTERN = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    """Protocol for text embedding providers."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document chunks."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query."""
        ...


class LocalHashEmbeddingProvider:
    """Deterministic offline feature-hashing embedding provider.

    Uses weighted unigrams, bigrams, and character trigrams hashed into a
    fixed-dimension L2-normalized vector so retrieval works deterministically
    without external network calls.
    """

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def _hash_feature(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        raw_int = int.from_bytes(digest, "big")
        index = raw_int % self.dimensions
        sign = 1.0 if ((raw_int >> 63) & 1) == 0 else -1.0
        return index, sign

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        tokens = TOKEN_PATTERN.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        for token in tokens:
            idx, sign = self._hash_feature(f"w:{token}")
            vec[idx] += 2.0 * sign
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    trigram = token[i : i + 3]
                    t_idx, t_sign = self._hash_feature(f"c:{trigram}")
                    vec[t_idx] += 0.5 * t_sign

        for i in range(len(tokens) - 1):
            bigram = f"{tokens[i]}_{tokens[i + 1]}"
            idx, sign = self._hash_feature(f"b:{bigram}")
            vec[idx] += 1.5 * sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


class OpenAICompatibleEmbeddingProvider:
    """Embedding provider calling an OpenAI-compatible /embeddings endpoint."""

    def __init__(self, settings: Settings) -> None:
        if not settings.llm_api_key:
            raise ValueError("LLM_API_KEY must be set when EMBEDDING_PROVIDER=openai_compatible")
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.embedding_model
        self.timeout = settings.request_timeout_seconds

    def _request_embeddings(self, inputs: list[str]) -> list[list[float]]:
        url = f"{self.base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self.model, "input": inputs}
        with httpx.Client(timeout=self.timeout) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        items = sorted(data["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in items]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._request_embeddings(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._request_embeddings([text])[0]


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Build configured embedding provider."""
    cfg = settings or get_settings()
    if cfg.embedding_provider == "openai_compatible":
        return OpenAICompatibleEmbeddingProvider(cfg)
    return LocalHashEmbeddingProvider()
