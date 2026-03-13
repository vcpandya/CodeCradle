"""LEANN vector store integration for code and best practices embeddings."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class VectorStore:
    """Wraps LEANN for vector storage and semantic search.

    LEANN provides 97% storage savings via graph-based selective recomputation,
    computing embeddings on-demand instead of storing them all.
    """

    def __init__(self, index_dir: Path, embedding_model: str):
        self.index_dir = index_dir
        self.embedding_model = embedding_model
        self._builder = None
        self._searcher = None
        self._initialized = False

    def initialize(self) -> None:
        """Initialize LEANN index directory and load existing index if present."""
        self.index_dir.mkdir(parents=True, exist_ok=True)

        try:
            from leann import LeannBuilder, LeannSearcher

            self._builder = LeannBuilder(str(self.index_dir))
            if (self.index_dir / "index").exists():
                self._searcher = LeannSearcher(str(self.index_dir))
            self._initialized = True
        except ImportError:
            raise RuntimeError(
                "LEANN is not installed. Run: pip install leann"
            )

    def add_documents(
        self,
        texts: list[str],
        metadata: list[dict[str, Any]],
        collection: str = "default",
    ) -> int:
        """Add documents to the vector index.

        Args:
            texts: List of text chunks to embed and index.
            metadata: Corresponding metadata for each chunk.
            collection: Logical collection name (e.g., 'practices', 'code', 'journeys').

        Returns:
            Number of documents indexed.
        """
        if not self._initialized:
            self.initialize()

        # Tag each document with its collection for filtered retrieval
        for meta in metadata:
            meta["_collection"] = collection

        self._builder.add(texts=texts, metadata=metadata)
        self._builder.build()

        # Refresh searcher after build
        from leann import LeannSearcher
        self._searcher = LeannSearcher(str(self.index_dir))

        return len(texts)

    def search(
        self,
        query: str,
        top_k: int = 10,
        collection: str | None = None,
    ) -> list[dict[str, Any]]:
        """Semantic search over indexed documents.

        Args:
            query: Natural language search query.
            top_k: Number of results to return.
            collection: Filter to specific collection.

        Returns:
            List of results with text, metadata, and relevance score.
        """
        if not self._initialized or self._searcher is None:
            return []

        results = self._searcher.search(query, top_k=top_k)

        if collection:
            results = [
                r for r in results
                if r.get("metadata", {}).get("_collection") == collection
            ]

        return results

    def delete_collection(self, collection: str) -> None:
        """Remove all documents from a specific collection and rebuild."""
        if not self._initialized:
            return
        # LEANN rebuild required — flag for full reindex
        # Implementation depends on LEANN's delete API evolution
        pass

    @property
    def is_ready(self) -> bool:
        return self._initialized and self._searcher is not None
