"""Kuzu graph database integration for code relationships and practice graphs."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class GraphStore:
    """Wraps Kuzu embedded graph database for code relationship modeling.

    Stores and queries:
    - Code relationships (imports, function calls, API connections)
    - Practice ↔ category ↔ failure_pattern relationships
    - Frontend ↔ Backend connectivity maps
    - Cross-project implementation links
    """

    def __init__(self, db_dir: Path):
        self.db_dir = db_dir
        self._db = None
        self._conn = None
        self._initialized = False

    def initialize(self) -> None:
        """Initialize Kuzu database and create schema if needed."""
        self.db_dir.mkdir(parents=True, exist_ok=True)

        try:
            import kuzu

            self._db = kuzu.Database(str(self.db_dir))
            self._conn = kuzu.Connection(self._db)
            self._create_schema()
            self._initialized = True
        except ImportError:
            raise RuntimeError("Kuzu is not installed. Run: pip install kuzu")

    def _create_schema(self) -> None:
        """Create graph schema for code and practices relationships."""
        schema_statements = [
            # Code entity nodes
            "CREATE NODE TABLE IF NOT EXISTS File (path STRING, language STRING, PRIMARY KEY (path))",
            "CREATE NODE TABLE IF NOT EXISTS Function (fqn STRING, name STRING, file_path STRING, line_start INT64, line_end INT64, PRIMARY KEY (fqn))",
            "CREATE NODE TABLE IF NOT EXISTS Class (fqn STRING, name STRING, file_path STRING, PRIMARY KEY (fqn))",
            "CREATE NODE TABLE IF NOT EXISTS APIEndpoint (path STRING, method STRING, handler STRING, PRIMARY KEY (path))",
            "CREATE NODE TABLE IF NOT EXISTS UIComponent (name STRING, file_path STRING, PRIMARY KEY (name))",

            # Practice nodes
            "CREATE NODE TABLE IF NOT EXISTS Practice (id STRING, title STRING, category STRING, confidence DOUBLE, PRIMARY KEY (id))",
            "CREATE NODE TABLE IF NOT EXISTS FailurePattern (id STRING, description STRING, frequency INT64, PRIMARY KEY (id))",

            # Code relationship edges
            "CREATE REL TABLE IF NOT EXISTS IMPORTS (FROM File TO File)",
            "CREATE REL TABLE IF NOT EXISTS CALLS (FROM Function TO Function)",
            "CREATE REL TABLE IF NOT EXISTS DEFINED_IN (FROM Function TO File)",
            "CREATE REL TABLE IF NOT EXISTS CONTAINS (FROM Class TO Function)",
            "CREATE REL TABLE IF NOT EXISTS HANDLES (FROM Function TO APIEndpoint)",
            "CREATE REL TABLE IF NOT EXISTS CONSUMES (FROM UIComponent TO APIEndpoint)",

            # Practice relationship edges
            "CREATE REL TABLE IF NOT EXISTS PREVENTS (FROM Practice TO FailurePattern)",
            "CREATE REL TABLE IF NOT EXISTS RELATED_TO (FROM Practice TO Practice)",
        ]

        for stmt in schema_statements:
            try:
                self._conn.execute(stmt)
            except Exception:
                pass  # Table already exists

    def execute(self, query: str, parameters: dict[str, Any] | None = None) -> list[dict]:
        """Execute a Cypher query and return results as list of dicts."""
        if not self._initialized:
            self.initialize()

        result = self._conn.execute(query, parameters or {})
        rows = []
        while result.has_next():
            row = result.get_next()
            rows.append(row)
        return rows

    # --- Code relationship methods ---

    def add_file(self, path: str, language: str) -> None:
        self.execute(
            "MERGE (f:File {path: $path}) SET f.language = $lang",
            {"path": path, "lang": language},
        )

    def add_import(self, from_file: str, to_file: str) -> None:
        self.execute(
            "MATCH (a:File {path: $from}), (b:File {path: $to}) MERGE (a)-[:IMPORTS]->(b)",
            {"from": from_file, "to": to_file},
        )

    def add_function(
        self, fqn: str, name: str, file_path: str, line_start: int, line_end: int
    ) -> None:
        self.execute(
            "MERGE (f:Function {fqn: $fqn}) SET f.name = $name, f.file_path = $fp, f.line_start = $ls, f.line_end = $le",
            {"fqn": fqn, "name": name, "fp": file_path, "ls": line_start, "le": line_end},
        )

    def add_api_endpoint(self, path: str, method: str, handler: str) -> None:
        self.execute(
            "MERGE (e:APIEndpoint {path: $path}) SET e.method = $method, e.handler = $handler",
            {"path": path, "method": method, "handler": handler},
        )

    def add_ui_component(self, name: str, file_path: str) -> None:
        self.execute(
            "MERGE (c:UIComponent {name: $name}) SET c.file_path = $fp",
            {"name": name, "fp": file_path},
        )

    def add_consumes(self, component_name: str, endpoint_path: str) -> None:
        self.execute(
            "MATCH (c:UIComponent {name: $comp}), (e:APIEndpoint {path: $ep}) MERGE (c)-[:CONSUMES]->(e)",
            {"comp": component_name, "ep": endpoint_path},
        )

    # --- Query methods ---

    def get_impact_radius(self, file_path: str, depth: int = 3) -> list[dict]:
        """Find all files affected by changes to a given file, up to N hops."""
        return self.execute(
            f"MATCH (f:File {{path: $path}})<-[:IMPORTS*1..{depth}]-(dependent:File) RETURN DISTINCT dependent.path AS path",
            {"path": file_path},
        )

    def get_orphan_endpoints(self) -> list[dict]:
        """Find API endpoints with no UI consumer."""
        return self.execute(
            "MATCH (e:APIEndpoint) WHERE NOT EXISTS { MATCH (c:UIComponent)-[:CONSUMES]->(e) } RETURN e.path AS path, e.method AS method",
        )

    def get_orphan_components(self) -> list[dict]:
        """Find UI components that don't consume any API."""
        return self.execute(
            "MATCH (c:UIComponent) WHERE NOT EXISTS { MATCH (c)-[:CONSUMES]->(e:APIEndpoint) } RETURN c.name AS name, c.file_path AS file_path",
        )

    def get_dead_functions(self) -> list[dict]:
        """Find functions that are never called by other functions."""
        return self.execute(
            "MATCH (f:Function) WHERE NOT EXISTS { MATCH (caller:Function)-[:CALLS]->(f) } RETURN f.fqn AS fqn, f.file_path AS file_path",
        )

    @property
    def is_ready(self) -> bool:
        return self._initialized
