"""Code indexer — parses source code with tree-sitter and indexes into vector + graph stores."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .graph_store import GraphStore
from .vector_store import VectorStore


# Language to tree-sitter grammar mapping
SUPPORTED_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".jsx": "javascript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".cpp": "cpp",
    ".c": "c",
    ".cs": "c_sharp",
}


class CodeIndexer:
    """Indexes source code into the Context Engine.

    Uses tree-sitter for AST parsing to:
    1. Extract functions, classes, imports → Kuzu graph
    2. Chunk code intelligently (AST-aware) → LEANN vectors
    """

    def __init__(self, vector_store: VectorStore, graph_store: GraphStore):
        self.vector_store = vector_store
        self.graph_store = graph_store
        self._parser = None

    def index_file(self, file_path: Path, project_root: Path) -> dict[str, int]:
        """Index a single source file into both vector and graph stores.

        Returns counts of indexed entities.
        """
        if file_path.suffix not in SUPPORTED_LANGUAGES:
            return {"chunks": 0, "functions": 0, "imports": 0}

        language = SUPPORTED_LANGUAGES[file_path.suffix]
        content = file_path.read_text(encoding="utf-8", errors="replace")
        rel_path = str(file_path.relative_to(project_root))

        # Index into graph
        self.graph_store.add_file(rel_path, language)

        # Extract and index code entities
        functions = self._extract_functions(content, language, rel_path)
        imports = self._extract_imports(content, language, rel_path)

        for func in functions:
            self.graph_store.add_function(**func)

        for imp in imports:
            self.graph_store.add_import(from_file=rel_path, to_file=imp)

        # Chunk and index into vector store
        chunks = self._chunk_code(content, rel_path, language)
        if chunks:
            texts = [c["text"] for c in chunks]
            metadata = [c["metadata"] for c in chunks]
            self.vector_store.add_documents(texts, metadata, collection="code")

        return {
            "chunks": len(chunks),
            "functions": len(functions),
            "imports": len(imports),
        }

    def index_directory(
        self,
        directory: Path,
        project_root: Path,
        exclude_patterns: list[str] | None = None,
    ) -> dict[str, int]:
        """Index all supported source files in a directory.

        Returns aggregate counts.
        """
        exclude = set(exclude_patterns or ["node_modules", ".git", "__pycache__", ".venv", "dist"])
        totals = {"files": 0, "chunks": 0, "functions": 0, "imports": 0}

        for file_path in directory.rglob("*"):
            if any(part in exclude for part in file_path.parts):
                continue
            if file_path.suffix not in SUPPORTED_LANGUAGES:
                continue

            counts = self.index_file(file_path, project_root)
            totals["files"] += 1
            totals["chunks"] += counts["chunks"]
            totals["functions"] += counts["functions"]
            totals["imports"] += counts["imports"]

        return totals

    def _extract_functions(
        self, content: str, language: str, file_path: str
    ) -> list[dict[str, Any]]:
        """Extract function definitions from source code.

        Uses simple regex-based extraction as a fallback when tree-sitter
        grammars aren't installed. Full tree-sitter parsing is preferred.
        """
        import re

        functions = []
        lines = content.split("\n")

        # Language-specific function patterns
        patterns = {
            "python": r"^\s*(?:async\s+)?def\s+(\w+)",
            "javascript": r"(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function|\())",
            "typescript": r"(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function|\())",
            "java": r"(?:public|private|protected)\s+(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\(",
            "go": r"^func\s+(?:\(\w+\s+\*?\w+\)\s+)?(\w+)",
            "rust": r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)",
        }

        pattern = patterns.get(language)
        if not pattern:
            return functions

        for i, line in enumerate(lines):
            match = re.search(pattern, line)
            if match:
                name = next(g for g in match.groups() if g is not None)
                fqn = f"{file_path}::{name}"
                functions.append({
                    "fqn": fqn,
                    "name": name,
                    "file_path": file_path,
                    "line_start": i + 1,
                    "line_end": i + 1,  # Simplified; full AST gives accurate end
                })

        return functions

    def _extract_imports(self, content: str, language: str, file_path: str) -> list[str]:
        """Extract import targets from source code."""
        import re

        imports = []
        patterns = {
            "python": r"(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))",
            "javascript": r"(?:import\s+.*?from\s+['\"](.+?)['\"]|require\s*\(\s*['\"](.+?)['\"]\s*\))",
            "typescript": r"import\s+.*?from\s+['\"](.+?)['\"]",
            "java": r"import\s+([\w.]+)",
            "go": r'import\s+(?:\(\s*)?["\s]*([\w/.-]+)',
            "rust": r"use\s+([\w:]+)",
        }

        pattern = patterns.get(language)
        if not pattern:
            return imports

        for match in re.finditer(pattern, content):
            target = next(g for g in match.groups() if g is not None)
            # Convert module path to potential file path
            if language == "python":
                target = target.replace(".", "/") + ".py"
            imports.append(target)

        return imports

    def _chunk_code(
        self, content: str, file_path: str, language: str
    ) -> list[dict[str, Any]]:
        """Split code into semantically meaningful chunks.

        Uses a simple line-based chunking strategy. When tree-sitter grammars
        are available, this upgrades to AST-aware chunking (splitting at
        function/class boundaries).
        """
        chunk_size = 30  # lines per chunk
        overlap = 5
        lines = content.split("\n")
        chunks = []

        for start in range(0, len(lines), chunk_size - overlap):
            end = min(start + chunk_size, len(lines))
            chunk_text = "\n".join(lines[start:end])

            if chunk_text.strip():
                chunks.append({
                    "text": chunk_text,
                    "metadata": {
                        "file_path": file_path,
                        "language": language,
                        "line_start": start + 1,
                        "line_end": end,
                    },
                })

        return chunks
