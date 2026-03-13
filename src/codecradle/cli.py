"""CodeCradle CLI — manage practices, journeys, and engine operations."""

from __future__ import annotations

import click
from rich.console import Console
from rich.table import Table

from .config import load_config

console = Console()


@click.group()
@click.pass_context
def main(ctx: click.Context) -> None:
    """CodeCradle — Self-improving harness for Claude Code."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config()


# --- Practices commands ---


@main.group()
def practices() -> None:
    """Manage the Best Practices Bank."""
    pass


@practices.command("list")
@click.option("--category", "-c", default=None, help="Filter by category")
@click.pass_context
def practices_list(ctx: click.Context, category: str | None) -> None:
    """List all practices in the bank."""
    from .bank.models import PracticeCategory
    from .bank.store import PracticeStore

    config = ctx.obj["config"]
    store = PracticeStore(config.bank.practices_dir)

    cat = PracticeCategory(category) if category else None
    practices = store.list_all(category=cat)

    if not practices:
        console.print("[dim]No practices found.[/dim]")
        return

    table = Table(title="Best Practices Bank")
    table.add_column("ID", style="cyan")
    table.add_column("Category", style="green")
    table.add_column("Title")
    table.add_column("Source", style="yellow")
    table.add_column("Confidence", justify="right")
    table.add_column("Applied", justify="right")

    for p in practices:
        table.add_row(
            p.id,
            p.category.value,
            p.title,
            p.source_type.value,
            f"{p.confidence:.2f}",
            str(p.applied_count),
        )

    console.print(table)


@practices.command("add")
@click.option("--title", "-t", required=True)
@click.option("--category", "-c", required=True)
@click.option("--practice", "-p", required=True, help="The recommendation")
@click.option("--why", "-w", required=True, help="Why it matters")
@click.option("--example", "-e", default="")
@click.option("--tags", default="", help="Comma-separated tags")
@click.option("--triggers", default="", help="Comma-separated context triggers")
@click.pass_context
def practices_add(
    ctx: click.Context,
    title: str,
    category: str,
    practice: str,
    why: str,
    example: str,
    tags: str,
    triggers: str,
) -> None:
    """Add a practice manually."""
    from .bank.importer import PracticeImporter
    from .bank.models import PracticeCategory
    from .bank.store import PracticeStore

    config = ctx.obj["config"]
    store = PracticeStore(config.bank.practices_dir)
    importer = PracticeImporter(store)

    p = importer.from_manual(
        title=title,
        practice=practice,
        why=why,
        category=PracticeCategory(category),
        example=example,
        tags=[t.strip() for t in tags.split(",") if t.strip()],
        triggers=[t.strip() for t in triggers.split(",") if t.strip()],
    )

    console.print(f"[green]Added practice:[/green] {p.id} — {p.title}")


@practices.command("import")
@click.argument("source")
@click.option("--format", "-f", "fmt", default="auto", help="json, markdown, or auto")
@click.pass_context
def practices_import(ctx: click.Context, source: str, fmt: str) -> None:
    """Import practices from a file (JSON or Markdown)."""
    from pathlib import Path

    from .bank.importer import PracticeImporter
    from .bank.store import PracticeStore

    config = ctx.obj["config"]
    store = PracticeStore(config.bank.practices_dir)
    importer = PracticeImporter(store)

    path = Path(source)
    if not path.exists():
        console.print(f"[red]File not found:[/red] {source}")
        return

    if fmt == "auto":
        fmt = "markdown" if path.suffix == ".md" else "json"

    if fmt == "json":
        practices = importer.from_json_file(path)
    else:
        practices = importer.from_markdown_file(path)

    console.print(f"[green]Imported {len(practices)} practices from {path.name}[/green]")


@practices.command("index")
@click.pass_context
def practices_index(ctx: click.Context) -> None:
    """Index all practices into the vector store for semantic search."""
    from .bank.indexer import PracticeIndexer
    from .bank.store import PracticeStore
    from .engine.vector_store import VectorStore

    config = ctx.obj["config"]
    store = PracticeStore(config.bank.practices_dir)
    vs = VectorStore(config.engine.leann_index_dir, config.engine.embedding_model)
    vs.initialize()

    indexer = PracticeIndexer(store, vs)
    count = indexer.index_all()
    console.print(f"[green]Indexed {count} practices into vector store[/green]")


@practices.command("stats")
@click.pass_context
def practices_stats(ctx: click.Context) -> None:
    """Show bank statistics."""
    from .bank.store import PracticeStore

    config = ctx.obj["config"]
    store = PracticeStore(config.bank.practices_dir)
    stats = store.stats()

    console.print(f"\n[bold]Best Practices Bank Stats[/bold]")
    console.print(f"  Total practices: {stats['total_practices']}")
    console.print(f"  Total applied: {stats['total_applied']}")
    console.print(f"  Overall success rate: {stats['overall_success_rate']:.1%}")
    console.print(f"  Avg confidence: {stats['avg_confidence']:.2f}")
    console.print(f"\n  By category: {stats['by_category']}")
    console.print(f"  By source: {stats['by_source']}")


# --- Journey commands ---


@main.group()
def journey() -> None:
    """View interaction journeys and learning insights."""
    pass


@journey.command("list")
@click.option("--limit", "-n", default=20, help="Number of journeys to show")
@click.option("--outcome", "-o", default=None, help="Filter by outcome (success/failure/blocked)")
def journey_list(limit: int, outcome: str | None) -> None:
    """List recent journeys."""
    from pathlib import Path

    from .pillars.p04_journey_tracker import JourneyStore, format_journey_list

    store = JourneyStore(Path.cwd() / ".codecradle")
    journeys = store.list_journeys(limit=limit, outcome=outcome)
    console.print(format_journey_list(journeys))


@journey.command("stats")
def journey_stats() -> None:
    """Show journey statistics."""
    from pathlib import Path

    from .pillars.p04_journey_tracker import JourneyStore

    store = JourneyStore(Path.cwd() / ".codecradle")
    stats = store.stats()

    console.print(f"\n[bold]Journey Statistics[/bold]")
    console.print(f"  Total journeys: {stats['total']}")
    console.print(f"  Success: {stats['success']}")
    console.print(f"  Failure: {stats['failure']}")
    console.print(f"  Blocked: {stats['blocked']}")
    console.print(f"  Pending: {stats['pending']}")
    console.print(f"  Success rate: {stats['success_rate']:.1%}")


@journey.command("learn")
@click.option("--lookback", "-n", default=50, help="Journeys to analyze")
def journey_learn(lookback: int) -> None:
    """Run the learning engine to extract patterns from failures."""
    from pathlib import Path

    from .bank.store import PracticeStore
    from .config import load_config
    from .pillars.p04_journey_tracker import JourneyStore
    from .pillars.p05_learning_engine import LearningEngine, format_learning_report

    config = load_config()
    journey_store = JourneyStore(Path.cwd() / ".codecradle")
    practice_store = PracticeStore(config.bank.practices_dir)

    engine = LearningEngine(journey_store, practice_store)
    report = engine.analyze(lookback=lookback)
    console.print(format_learning_report(report))


# --- Checkpoint commands ---


@main.group()
def checkpoint() -> None:
    """Manage rollback checkpoints."""
    pass


@checkpoint.command("list")
@click.option("--limit", "-n", default=20, help="Number of checkpoints to show")
def checkpoint_list(limit: int) -> None:
    """List recent checkpoints."""
    from pathlib import Path

    from .pillars.p08_rollback import CheckpointManager, format_checkpoint_list

    manager = CheckpointManager(Path.cwd())
    checkpoints = manager.list_checkpoints(limit=limit)
    console.print(format_checkpoint_list(checkpoints))


@checkpoint.command("rollback")
@click.argument("checkpoint_id")
def checkpoint_rollback(checkpoint_id: str) -> None:
    """Rollback to a specific checkpoint."""
    from pathlib import Path

    from .pillars.p08_rollback import CheckpointManager

    manager = CheckpointManager(Path.cwd())
    success, message = manager.rollback(checkpoint_id)

    if success:
        console.print(f"[green]{message}[/green]")
    else:
        console.print(f"[red]{message}[/red]")


@checkpoint.command("cleanup")
@click.option("--keep", "-k", default=50, help="Number of checkpoints to keep")
def checkpoint_cleanup(keep: int) -> None:
    """Remove old checkpoints beyond the keep limit."""
    from pathlib import Path

    from .pillars.p08_rollback import CheckpointManager

    manager = CheckpointManager(Path.cwd())
    removed = manager.cleanup(keep=keep)
    console.print(f"[green]Removed {removed} old checkpoints[/green]")


# --- Engine commands ---


@main.group()
def engine() -> None:
    """Manage the Context & Retrieval Engine."""
    pass


@engine.command("index")
@click.argument("path", default=".")
@click.pass_context
def engine_index(ctx: click.Context, path: str) -> None:
    """Index a codebase into the retrieval engine."""
    from pathlib import Path

    config = ctx.obj["config"]
    console.print(f"[yellow]Indexing {path}...[/yellow]")

    from .engine.graph_store import GraphStore
    from .engine.indexer import CodeIndexer
    from .engine.vector_store import VectorStore

    vs = VectorStore(config.engine.leann_index_dir, config.engine.embedding_model)
    gs = GraphStore(config.engine.kuzu_db_dir)

    vs.initialize()
    gs.initialize()

    indexer = CodeIndexer(vs, gs)
    totals = indexer.index_directory(Path(path), Path(path))

    console.print(f"[green]Indexed:[/green] {totals['files']} files, {totals['chunks']} chunks, "
                  f"{totals['functions']} functions, {totals['imports']} imports")


@engine.command("search")
@click.argument("query")
@click.option("--top-k", "-k", default=5)
@click.option("--collection", "-c", default=None)
@click.pass_context
def engine_search(ctx: click.Context, query: str, top_k: int, collection: str | None) -> None:
    """Search the retrieval engine."""
    config = ctx.obj["config"]

    from .engine.graph_store import GraphStore
    from .engine.retriever import HybridRetriever
    from .engine.vector_store import VectorStore

    vs = VectorStore(config.engine.leann_index_dir, config.engine.embedding_model)
    gs = GraphStore(config.engine.kuzu_db_dir)

    vs.initialize()
    gs.initialize()

    retriever = HybridRetriever(vs, gs)
    results = retriever.retrieve(query, top_k=top_k, collection=collection)

    for i, r in enumerate(results, 1):
        console.print(f"\n[cyan]#{i}[/cyan] [{r.source}] score={r.score:.3f}")
        console.print(f"  {r.text[:200]}")


# --- Implementation Library commands ---


@main.group()
def impl() -> None:
    """Manage the Reusable Implementation Library."""
    pass


@impl.command("list")
@click.option("--category", "-c", default=None, help="Filter by category")
@click.option("--limit", "-n", default=20)
def impl_list(category: str | None, limit: int) -> None:
    """List stored implementations."""
    from pathlib import Path

    from .pillars.p11_implementation_library import (
        ImplementationStore,
        format_implementation_list,
    )

    store = ImplementationStore(Path.cwd() / ".codecradle")
    impls = store.list_all(category=category, limit=limit)
    console.print(format_implementation_list(impls))


@impl.command("search")
@click.argument("query")
@click.option("--category", "-c", default=None)
@click.option("--top-k", "-k", default=5)
def impl_search(query: str, category: str | None, top_k: int) -> None:
    """Search implementations by keyword."""
    from pathlib import Path

    from .pillars.p11_implementation_library import (
        ImplementationStore,
        format_implementation_list,
    )

    store = ImplementationStore(Path.cwd() / ".codecradle")
    results = store.search(query, max_results=top_k, category=category)
    console.print(format_implementation_list(results))


@impl.command("scan")
@click.option("--project", "-p", default=".", help="Project root to scan")
def impl_scan(project: str) -> None:
    """Scan a project for reusable implementation patterns."""
    from pathlib import Path

    from .pillars.p11_implementation_library import (
        ImplementationExtractor,
        ImplementationStore,
        format_implementation_list,
    )

    project_root = Path(project).resolve()
    store = ImplementationStore(Path.cwd() / ".codecradle")
    extractor = ImplementationExtractor(project_root)
    impls = extractor.scan()

    for impl in impls:
        store.save(impl)

    console.print(f"[green]Discovered {len(impls)} implementations[/green]")
    if impls:
        console.print(format_implementation_list(impls))


@impl.command("add")
@click.option("--title", "-t", required=True)
@click.option("--description", "-d", default="")
@click.option("--category", "-c", default="")
@click.option("--tags", default="", help="Comma-separated tags")
@click.option("--files", "-f", required=True, help="Comma-separated file paths")
@click.option("--project", "-p", default=".", help="Project root")
def impl_add(
    title: str,
    description: str,
    category: str,
    tags: str,
    files: str,
    project: str,
) -> None:
    """Manually add an implementation from specific files."""
    from pathlib import Path

    from .pillars.p11_implementation_library import (
        ImplementationExtractor,
        ImplementationStore,
    )

    project_root = Path(project).resolve()
    store = ImplementationStore(Path.cwd() / ".codecradle")
    extractor = ImplementationExtractor(project_root)

    file_list = [f.strip() for f in files.split(",") if f.strip()]
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]

    impl = extractor.extract_from_files(
        file_paths=file_list,
        title=title,
        description=description,
        category=category,
        tags=tag_list,
    )

    if impl:
        store.save(impl)
        console.print(f"[green]Added implementation:[/green] {impl.id} — {impl.title}")
    else:
        console.print("[red]No valid files found to extract.[/red]")


if __name__ == "__main__":
    main()
