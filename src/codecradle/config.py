"""Central configuration for CodeCradle."""

from __future__ import annotations

from pathlib import Path
from pydantic import BaseModel, Field


class EngineConfig(BaseModel):
    """Context & Retrieval Engine configuration."""

    leann_index_dir: Path = Field(
        default=Path(".codecradle/vector_index"),
        description="Directory for LEANN vector index storage",
    )
    kuzu_db_dir: Path = Field(
        default=Path(".codecradle/graph_db"),
        description="Directory for Kuzu graph database",
    )
    embedding_model: str = Field(
        default="jinaai/jina-embeddings-v2-base-code",
        description="Code embedding model identifier",
    )
    chunk_size: int = Field(default=512, description="Code chunk size in tokens")
    chunk_overlap: int = Field(default=64, description="Overlap between chunks")


class BankConfig(BaseModel):
    """Best Practices Bank configuration."""

    practices_dir: Path = Field(
        default=Path("practices"),
        description="Root directory for best practices storage",
    )
    global_repo_url: str = Field(
        default="",
        description="Git remote URL for global best practices sync",
    )


class JourneyConfig(BaseModel):
    """Journey Tracker configuration."""

    journeys_dir: Path = Field(
        default=Path("journeys"),
        description="Local git repo for interaction journeys",
    )


class CodeCradleConfig(BaseModel):
    """Root configuration."""

    project_root: Path = Field(default_factory=Path.cwd)
    engine: EngineConfig = Field(default_factory=EngineConfig)
    bank: BankConfig = Field(default_factory=BankConfig)
    journeys: JourneyConfig = Field(default_factory=JourneyConfig)
    anthropic_api_key: str = Field(default="", description="API key for clarifier agent calls")

    def resolve_paths(self) -> "CodeCradleConfig":
        """Resolve all relative paths against project_root."""
        self.engine.leann_index_dir = self.project_root / self.engine.leann_index_dir
        self.engine.kuzu_db_dir = self.project_root / self.engine.kuzu_db_dir
        self.bank.practices_dir = self.project_root / self.bank.practices_dir
        self.journeys.journeys_dir = self.project_root / self.journeys.journeys_dir
        return self


def load_config(project_root: Path | None = None) -> CodeCradleConfig:
    """Load configuration, merging defaults with any .codecradle/config.json if present."""
    root = project_root or Path.cwd()
    config_file = root / ".codecradle" / "config.json"

    if config_file.exists():
        return CodeCradleConfig.model_validate_json(config_file.read_text()).resolve_paths()

    return CodeCradleConfig(project_root=root).resolve_paths()
