"""``nood`` command-line entrypoint.

Phase 0 surface: ``--health`` (verify Ollama + config + RAM) and ``--version``.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys

import psutil
from rich.console import Console
from rich.table import Table

from nood import __version__
from nood.config.settings import Settings, get_settings
from nood.llm.ollama_client import OllamaClient, OllamaError
from nood.logging_config import setup_logging

console = Console()


def _render_config(settings: Settings) -> Table:
    table = Table(title="Configuration", show_header=False, title_justify="left")
    table.add_row("ollama_host", settings.ollama_host)
    table.add_row("router_model", settings.router_model)
    table.add_row("coder_model", settings.coder_model)
    table.add_row("embed_model", settings.embed_model)
    table.add_row("keep_alive", settings.keep_alive)
    table.add_row("context_limit", str(settings.context_limit))
    table.add_row("workspace_path", str(settings.workspace_path))
    return table


def _render_ram() -> Table:
    vm = psutil.virtual_memory()
    table = Table(title="Memory", show_header=False, title_justify="left")
    table.add_row("total", f"{vm.total / 1e9:.1f} GB")
    table.add_row("available", f"{vm.available / 1e9:.1f} GB")
    table.add_row("used", f"{vm.percent:.0f}%")
    return table


async def _health(settings: Settings) -> int:
    client = OllamaClient(settings.ollama_host, timeout=settings.request_timeout)
    try:
        models = await client.list_models()
        loaded = await client.ps()
    except OllamaError as exc:
        console.print(f"[red]Ollama unreachable at {settings.ollama_host}:[/red] {exc}")
        return 1
    finally:
        await client.aclose()

    console.print(_render_config(settings))

    available = {model.name for model in models}
    models_table = Table(title="Available models", title_justify="left")
    models_table.add_column("name")
    models_table.add_column("size", justify="right")
    for model in sorted(models, key=lambda m: m.name):
        models_table.add_row(model.name, f"{model.size / 1e9:.1f} GB" if model.size else "-")
    console.print(models_table)

    if loaded:
        loaded_table = Table(title="Loaded (resident)", title_justify="left")
        loaded_table.add_column("name")
        loaded_table.add_column("size", justify="right")
        for resident in loaded:
            size = f"{resident.size / 1e9:.1f} GB" if resident.size else "-"
            loaded_table.add_row(resident.name, size)
        console.print(loaded_table)

    console.print(_render_ram())

    required = {settings.router_model, settings.coder_model}
    missing = required - available
    if missing:
        console.print(f"[yellow]Missing required models:[/yellow] {', '.join(sorted(missing))}")
        console.print(f"Pull them with: [cyan]ollama pull {' '.join(sorted(missing))}[/cyan]")
        return 1

    console.print("[green]Health check passed.[/green]")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nood", description="Local agentic developer CLI.")
    parser.add_argument("--health", action="store_true", help="Verify Ollama, config, and RAM.")
    parser.add_argument("--version", action="store_true", help="Print version and exit.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    _ensure_utf8()
    settings = get_settings()
    setup_logging(settings.log_level)

    if args.version:
        console.print(__version__)
        return 0
    if args.health:
        return asyncio.run(_health(settings))

    return _launch_tui(settings)


def _ensure_utf8() -> None:
    """Force UTF-8 stdio so banner/box-drawing glyphs render on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8")


def _launch_tui(settings: Settings) -> int:
    from nood.tui.app import NoodREPL

    client = OllamaClient(settings.ollama_host, timeout=settings.request_timeout)
    repl = NoodREPL(
        client=client,
        model=settings.coder_model,
        keep_alive=settings.keep_alive,
        context_limit=settings.context_limit,
        workspace=settings.workspace_path,
        own_client=True,
        embed_model=settings.embed_model,
        index_db=settings.workspace_path / ".nood" / "index.db",
        watch=True,
    )
    asyncio.run(repl.run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
