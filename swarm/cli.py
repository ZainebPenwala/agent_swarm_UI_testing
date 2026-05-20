"""Swarm Tester CLI.

Usage:
  swarm test <url> [OPTIONS]
  swarm report <run-dir>
  swarm personas
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from pathlib import Path
from typing import Optional

import typer
import uvicorn
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich import print as rprint

from swarm.orchestrator import Orchestrator, RunConfig
from swarm.personas import PERSONAS, PERSONA_MAP
from swarm.codegen import write_test_files
from swarm.report import write_report

load_dotenv()

app = typer.Typer(
    name="swarm",
    help="AI agent swarm that tests UIs by simulating real user personas.",
    add_completion=False,
)
console = Console()


@app.command()
def test(
    url: str = typer.Argument(..., help="Target URL to test (e.g. https://example.com)"),
    agents: int = typer.Option(
        0,
        "--agents",
        "-n",
        help="Number of agents to run (0 = all 6 built-in personas).",
    ),
    steps: int = typer.Option(
        30,
        "--steps",
        "-s",
        help="Maximum number of steps per agent.",
    ),
    model: str = typer.Option(
        "claude-sonnet-4-5",
        "--model",
        "-m",
        help="LLM model (e.g. claude-sonnet-4-5, gpt-4o).",
    ),
    personas_filter: Optional[str] = typer.Option(
        None,
        "--personas",
        "-p",
        help="Comma-separated persona slugs to use (default: all).",
    ),
    no_dashboard: bool = typer.Option(
        False,
        "--no-dashboard",
        help="Disable the live web dashboard.",
    ),
    dashboard_port: int = typer.Option(
        8000,
        "--port",
        help="Dashboard port.",
    ),
    headless: bool = typer.Option(
        True,
        "--headless/--no-headless",
        help="Run browsers in headless mode.",
    ),
    runs_dir: Path = typer.Option(
        Path("runs"),
        "--runs-dir",
        help="Directory to store run artifacts.",
    ),
    timeout: float = typer.Option(
        600.0,
        "--timeout",
        help="Maximum run duration in seconds.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging."),
) -> None:
    """Launch a swarm of AI agents to test a UI."""

    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    # Select personas
    selected_personas = list(PERSONAS)
    if personas_filter:
        slugs = [s.strip() for s in personas_filter.split(",")]
        selected_personas = []
        for slug in slugs:
            if slug not in PERSONA_MAP:
                console.print(f"[red]Unknown persona: {slug}[/red]")
                console.print(f"Available: {', '.join(PERSONA_MAP.keys())}")
                raise typer.Exit(1)
            selected_personas.append(PERSONA_MAP[slug])

    if agents > 0 and agents < len(selected_personas):
        selected_personas = selected_personas[:agents]

    max_concurrency = min(len(selected_personas), int(os.getenv("SWARM_MAX_CONCURRENCY", "6")))

    config = RunConfig(
        target_url=url,
        personas=selected_personas,
        model=model,
        max_steps=steps,
        run_timeout=timeout,
        max_concurrency=max_concurrency,
        headless=headless,
        runs_dir=runs_dir,
    )

    # Print run summary
    console.print(Panel.fit(
        f"[bold cyan]Swarm Tester[/bold cyan]\n\n"
        f"  Target:   [link={url}]{url}[/link]\n"
        f"  Agents:   {len(selected_personas)} personas\n"
        f"  Steps:    {steps} max per agent\n"
        f"  Model:    {model}\n"
        f"  Headless: {headless}",
        title="Starting Run",
        border_style="cyan",
    ))

    asyncio.run(_run_test(config, no_dashboard, dashboard_port))


async def _run_test(
    config: RunConfig,
    no_dashboard: bool,
    dashboard_port: int,
) -> None:
    from swarm.dashboard.server import app as dash_app, configure as dash_configure, event_fanout_loop

    event_bus: asyncio.Queue = asyncio.Queue()
    orch = Orchestrator(config=config, event_bus=event_bus)

    run_meta = {
        "run_id": orch.run_id,
        "target_url": config.target_url,
        "model": config.model,
        "personas": [p.slug for p in config.personas],
        "launcher_url": "http://127.0.0.1:8080",
    }

    dash_configure(event_bus=event_bus, run_meta=run_meta, run_dir=orch.run_dir)

    # Start dashboard in background thread
    server_task = None
    if not no_dashboard:
        uv_config = uvicorn.Config(
            app=dash_app,
            host="127.0.0.1",
            port=dashboard_port,
            log_level="error",
        )
        server = uvicorn.Server(uv_config)

        def _run_server():
            asyncio.run(server.serve())

        thread = threading.Thread(target=_run_server, daemon=True)
        thread.start()
        console.print(f"\n[green]Dashboard:[/green] http://127.0.0.1:{dashboard_port}")

    # Run event fan-out + orchestrator concurrently
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    ) as progress:
        task_id = progress.add_task(
            f"[cyan]Running {len(config.personas)} agents…", total=None
        )

        if not no_dashboard:
            fanout = asyncio.create_task(event_fanout_loop())
        result = await orch.run()
        if not no_dashboard:
            fanout.cancel()

    # Write outputs
    report_path = write_report(result)
    test_dir = orch.run_dir / "test_cases"
    test_files = write_test_files(result.traces, config.target_url, test_dir)

    # Print summary
    console.print()
    _print_summary(result, report_path, test_files)

    # Keep the dashboard alive so the user can view/download the report
    if not no_dashboard:
        console.print(
            f"\n[green]Dashboard still running at[/green] http://127.0.0.1:{dashboard_port}"
            " — [dim]press Ctrl+C to exit[/dim]"
        )
        try:
            while True:
                await asyncio.sleep(3600)
        except (asyncio.CancelledError, KeyboardInterrupt):
            pass


def _print_summary(result, report_path: Path, test_files: list[Path]) -> None:
    console.print(Panel.fit(
        f"[bold green]Run Complete[/bold green]\n\n"
        f"  Run ID:  [dim]{result.run_id}[/dim]\n"
        f"  Bugs:    [red]{result.total_bugs}[/red]\n"
        f"  Obs.:    [yellow]{result.total_observations}[/yellow]\n"
        f"  Report:  [link=file://{report_path.absolute()}]{report_path}[/link]\n"
        f"  Tests:   {len(test_files)} files in {report_path.parent / 'test_cases'}",
        title="Results",
        border_style="green",
    ))

    if result.total_bugs > 0:
        table = Table(title="Bugs Found", show_header=True, header_style="bold red")
        table.add_column("Severity", width=10)
        table.add_column("Persona", width=22)
        table.add_column("Title")

        for bug in sorted(result.all_bugs, key=lambda b: b.severity, reverse=True):
            sev_color = ["dim", "green", "yellow", "orange1", "red"][min(bug.severity - 1, 4)]
            table.add_row(
                f"[{sev_color}]S{bug.severity}[/{sev_color}]",
                bug.persona.replace("_", " ").title(),
                bug.title,
            )
        console.print(table)


@app.command()
def report(
    run_dir: Path = typer.Argument(..., help="Path to a run directory."),
) -> None:
    """Re-generate the report for a completed run."""
    from swarm.orchestrator import RunResult
    from swarm.trace import AgentTrace
    import json

    if not run_dir.exists():
        console.print(f"[red]Run directory not found: {run_dir}[/red]")
        raise typer.Exit(1)

    # Re-read traces from JSONL files
    traces: list[AgentTrace] = []
    for jsonl_file in sorted(run_dir.glob("*.jsonl")):
        persona_slug = jsonl_file.stem
        trace = AgentTrace(run_dir.name, persona_slug, run_dir.parent)
        with jsonl_file.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                event = json.loads(line)
                # Reconstruct bugs and observations
                from swarm.trace import BugReport, Observation, TraceEvent
                kind = event.get("kind")
                if kind == "report_bug":
                    trace.bugs.append(BugReport(**{
                        k: v for k, v in event.items()
                        if k in BugReport.__dataclass_fields__
                    }))
                elif kind == "observe":
                    trace.observations.append(Observation(**{
                        k: v for k, v in event.items()
                        if k in Observation.__dataclass_fields__
                    }))
                elif kind == "finish":
                    trace.summary = event.get("summary", "")
                    trace.finished = True
        traces.append(trace)

    from swarm.orchestrator import RunResult
    result = RunResult(
        run_id=run_dir.name,
        target_url="(reconstructed)",
        traces=traces,
        run_dir=run_dir,
    )
    report_path = write_report(result)
    console.print(f"[green]Report written to:[/green] {report_path}")


@app.command()
def personas() -> None:
    """List all built-in personas."""
    table = Table(title="Built-in Personas", show_header=True, header_style="bold cyan")
    table.add_column("Slug", width=28)
    table.add_column("Name", width=24)
    table.add_column("Viewport")

    for p in PERSONAS:
        vp = f"{p.viewport['width']}×{p.viewport['height']}"
        table.add_row(p.slug, p.name, vp)

    console.print(table)


@app.command()
def ui(
    port: int = typer.Option(8080, "--port", help="Port to serve the launcher UI on."),
) -> None:
    """Start the web-based launcher UI at http://127.0.0.1:<port>."""
    import uvicorn
    from swarm.launcher import app as launcher_app

    console.print(
        f"\n[green]Swarm Tester UI:[/green] http://127.0.0.1:{port}\n"
        "[dim]Open this URL in your browser, fill in your test details, and click Start.[/dim]\n"
    )
    uvicorn.run(launcher_app, host="127.0.0.1", port=port, log_level="error")


if __name__ == "__main__":
    app()
