"""Hybrid retriever — combines vector (LEANN), graph (Kuzu), and lexical search."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .graph_store import GraphStore
from .vector_store import VectorStore


@dataclass
class RetrievalResult:
    """A single retrieval result with source attribution."""

    text: str
    source: str  # "vector", "graph", or "lexical"
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


class HybridRetriever:
    """Combines vector similarity, graph traversal, and keyword matching
    for comprehensive context retrieval.

    Used by:
    - P2 (Context Injector): retrieve relevant best practices
    - P7 (Impact Radius): query code dependency graph
    - P10 (Context Intelligence): re-inject compacted context
    - P11 (Reusable Implementations): find similar past implementations
    """

    def __init__(self, vector_store: VectorStore, graph_store: GraphStore):
        self.vector_store = vector_store
        self.graph_store = graph_store

    def retrieve(
        self,
        query: str,
        top_k: int = 10,
        collection: str | None = None,
        include_graph: bool = True,
        weights: dict[str, float] | None = None,
    ) -> list[RetrievalResult]:
        """Hybrid retrieval combining vector and graph results.

        Args:
            query: Natural language query.
            top_k: Max results to return.
            collection: Filter vector search to collection ('practices', 'code', 'journeys').
            include_graph: Whether to include graph-based results.
            weights: Relative weights for result sources. Defaults to equal.

        Returns:
            Ranked list of RetrievalResults.
        """
        w = weights or {"vector": 0.6, "graph": 0.4}
        results: list[RetrievalResult] = []

        # Vector search via LEANN
        if self.vector_store.is_ready:
            vector_results = self.vector_store.search(
                query, top_k=top_k, collection=collection
            )
            for vr in vector_results:
                results.append(RetrievalResult(
                    text=vr.get("text", ""),
                    source="vector",
                    score=vr.get("score", 0.0) * w.get("vector", 0.6),
                    metadata=vr.get("metadata", {}),
                ))

        # Graph-based retrieval
        if include_graph and self.graph_store.is_ready:
            graph_results = self._graph_retrieve(query)
            for gr in graph_results:
                results.append(RetrievalResult(
                    text=gr["text"],
                    source="graph",
                    score=gr.get("score", 0.5) * w.get("graph", 0.4),
                    metadata=gr.get("metadata", {}),
                ))

        # Sort by score descending and limit
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:top_k]

    def retrieve_practices(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        """Shortcut: retrieve best practices relevant to a query."""
        return self.retrieve(query, top_k=top_k, collection="practices")

    def retrieve_code(self, query: str, top_k: int = 10) -> list[RetrievalResult]:
        """Shortcut: retrieve code chunks relevant to a query."""
        return self.retrieve(query, top_k=top_k, collection="code")

    def retrieve_implementations(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        """Shortcut: retrieve past implementations for reuse (P11)."""
        return self.retrieve(
            query,
            top_k=top_k,
            collection="implementations",
            weights={"vector": 0.7, "graph": 0.3},
        )

    def get_impact_radius(self, file_path: str, depth: int = 3) -> list[RetrievalResult]:
        """Get all files impacted by changes to a given file (P7)."""
        dependents = self.graph_store.get_impact_radius(file_path, depth)
        return [
            RetrievalResult(
                text=f"File {d['path']} depends on {file_path}",
                source="graph",
                score=1.0,
                metadata={"path": d["path"], "relationship": "imports"},
            )
            for d in dependents
        ]

    def _graph_retrieve(self, query: str) -> list[dict[str, Any]]:
        """Extract entities from query and traverse graph for related context.

        Simple keyword extraction — upgraded to NER/embedding-based matching
        when the full pipeline is active.
        """
        # Extract potential file/function names from query
        keywords = [w for w in query.lower().split() if len(w) > 2]

        results = []
        for keyword in keywords[:5]:  # Limit to avoid excessive queries
            # Search for matching functions
            try:
                funcs = self.graph_store.execute(
                    "MATCH (f:Function) WHERE f.name CONTAINS $kw RETURN f.fqn AS fqn, f.file_path AS path LIMIT 3",
                    {"kw": keyword},
                )
                for func in funcs:
                    results.append({
                        "text": f"Function {func[0]} in {func[1]}",
                        "score": 0.5,
                        "metadata": {"type": "function", "fqn": func[0]},
                    })
            except Exception:
                pass

        return results
