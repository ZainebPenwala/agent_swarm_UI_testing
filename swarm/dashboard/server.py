"""FastAPI dashboard server for live agent monitoring.

Serves:
- GET /         → static single-page app
- GET /api/state → current run state as JSON
- WS  /ws       → stream of trace events (JSON per line)
- GET /screenshots/<path> → static screenshot files
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Swarm Tester Dashboard", docs_url=None, redoc_url=None)

# ── Shared state set by the CLI before starting uvicorn ──────────────────────

_event_bus: asyncio.Queue | None = None
_agent_states: dict[str, dict[str, Any]] = {}
_run_meta: dict[str, Any] = {}
_ws_clients: list[WebSocket] = []
_run_dir: Path | None = None


def configure(
    event_bus: asyncio.Queue,
    run_meta: dict[str, Any],
    run_dir: Path,
) -> None:
    """Called by the CLI to inject runtime state before serving."""
    global _event_bus, _run_meta, _run_dir
    _event_bus = event_bus
    _run_meta = run_meta
    _run_dir = run_dir


# ── Background event fan-out ─────────────────────────────────────────────────

async def event_fanout_loop() -> None:
    """Read events from the bus, update agent state, broadcast to WS clients."""
    if _event_bus is None:
        return
    while True:
        try:
            event: dict[str, Any] = await asyncio.wait_for(_event_bus.get(), timeout=1.0)
        except asyncio.TimeoutError:
            continue
        except Exception:
            break

        persona = event.get("persona", "unknown")
        kind = event.get("kind", "")

        # Maintain per-agent summary state for the /api/state endpoint
        if persona not in _agent_states:
            _agent_states[persona] = {
                "persona": persona,
                "status": "running",
                "steps": 0,
                "bugs": 0,
                "observations": 0,
                "last_screenshot": None,
                "last_action": "",
                "log": [],
            }

        state = _agent_states[persona]
        state["steps"] += 1
        state["last_action"] = f"{kind}"

        if kind == "snapshot":
            state["last_screenshot"] = event.get("screenshot_path")
        elif kind == "report_bug":
            state["bugs"] += 1
        elif kind == "observe":
            state["observations"] += 1
        elif kind == "finish":
            state["status"] = "done"
            state["summary"] = event.get("summary", "")

        # Keep a rolling log (last 100 entries)
        log_entry = {"kind": kind, "ts": event.get("ts", 0)}
        if kind == "navigate":
            log_entry["detail"] = event.get("url", "")
        elif kind in ("click", "type_text"):
            log_entry["detail"] = event.get("ref", "")
        elif kind in ("report_bug", "observe"):
            log_entry["detail"] = event.get("title") or event.get("description", "")[:80]
        elif kind == "finish":
            log_entry["detail"] = event.get("summary", "")[:100]

        state["log"].append(log_entry)
        if len(state["log"]) > 100:
            state["log"] = state["log"][-100:]

        # Broadcast to all connected WebSocket clients
        payload = json.dumps({"persona": persona, **event})
        dead: list[WebSocket] = []
        for ws in _ws_clients:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            _ws_clients.remove(ws)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.get("/api/state")
async def get_state():
    return JSONResponse({
        "run_meta": _run_meta,
        "agents": list(_agent_states.values()),
    })


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    _ws_clients.append(websocket)
    try:
        await websocket.send_text(json.dumps({
            "kind": "init",
            "run_meta": _run_meta,
            "agents": list(_agent_states.values()),
        }))
        while True:
            await asyncio.sleep(30)
            try:
                await websocket.send_text(json.dumps({"kind": "ping"}))
            except Exception:
                # Client closed the connection between sleep and send.
                # WebSocketDisconnect is raised on receive; RuntimeError is raised
                # on send to an already-closed socket. Both mean: stop the loop.
                break
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        if websocket in _ws_clients:
            _ws_clients.remove(websocket)


@app.get("/api/report")
async def get_report():
    """Return the contents of report.md for the current run.

    Screenshot paths in the markdown are rewritten from the relative form
    (screenshots/persona/file.png) to the absolute API form
    (/screenshots/<run_id>/screenshots/persona/file.png) so the browser
    can load them directly via the /screenshots route.
    """
    if _run_dir is None:
        return JSONResponse({"error": "no run dir"}, status_code=404)
    report_path = _run_dir / "report.md"
    if not report_path.exists():
        return JSONResponse({"error": "report not ready"}, status_code=404)

    run_id = _run_meta.get("run_id", _run_dir.name)
    content = report_path.read_text(encoding="utf-8")

    # Rewrite relative screenshot paths so the browser resolves them correctly.
    # Markdown images look like: ![screenshot](screenshots/persona/file.png)
    # They need to become:       ![screenshot](/screenshots/<run_id>/screenshots/persona/file.png)
    import re as _re
    content = _re.sub(
        r"!\[screenshot\]\(screenshots/",
        f"![screenshot](/screenshots/{run_id}/screenshots/",
        content,
    )
    return JSONResponse({"content": content})


@app.get("/api/report/download")
async def download_report():
    """Download report.md as a file attachment."""
    if _run_dir is None:
        return JSONResponse({"error": "no run dir"}, status_code=404)
    report_path = _run_dir / "report.md"
    if not report_path.exists():
        return JSONResponse({"error": "report not ready"}, status_code=404)
    return FileResponse(
        str(report_path),
        media_type="text/markdown",
        filename=f"report-{_run_dir.name}.md",
        headers={"Content-Disposition": f'attachment; filename="report-{_run_dir.name}.md"'},
    )


@app.get("/api/report/pdf")
async def download_pdf_report():
    """Download a formatted PDF report. Serves pre-generated report.pdf if it
    exists, otherwise generates on the fly from the run data."""
    if _run_dir is None:
        return JSONResponse({"error": "no run dir"}, status_code=404)

    pdf_path = _run_dir / "report.pdf"
    if pdf_path.exists():
        return FileResponse(
            str(pdf_path),
            media_type="application/pdf",
            filename=f"report-{_run_dir.name}.pdf",
            headers={"Content-Disposition": f'attachment; filename="report-{_run_dir.name}.pdf"'},
        )

    # Fallback: regenerate from JSONL traces on the fly
    jsonl_files = list(_run_dir.glob("*.jsonl"))
    if not jsonl_files:
        return JSONResponse({"error": "no trace data found"}, status_code=404)

    try:
        import json as _json
        from swarm.trace import AgentTrace, BugReport, Observation
        from swarm.orchestrator import RunResult
        from swarm.pdf_report import generate_pdf_bytes

        traces: list[AgentTrace] = []
        for jsonl_file in sorted(jsonl_files):
            persona_slug = jsonl_file.stem
            trace = AgentTrace(_run_dir.name, persona_slug, _run_dir.parent)
            with jsonl_file.open() as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    event = _json.loads(line)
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

        run_result = RunResult(
            run_id=_run_dir.name,
            target_url=_run_meta.get("target_url", "(unknown)"),
            traces=traces,
            run_dir=_run_dir,
        )
        pdf_bytes = generate_pdf_bytes(run_result)

        from fastapi.responses import Response
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="report-{_run_dir.name}.pdf"'},
        )
    except Exception as exc:
        logger.exception("PDF generation failed: %s", exc)
        return JSONResponse({"error": f"PDF generation failed: {exc}"}, status_code=500)


@app.get("/screenshots/{run_id}/{rest:path}")
async def serve_screenshot(run_id: str, rest: str):
    """Serve screenshot files from the run directory."""
    if _run_dir is None:
        return JSONResponse({"error": "no run dir"}, status_code=404)
    path = _run_dir / rest
    if not path.exists() or not path.is_file():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(str(path))
