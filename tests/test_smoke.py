"""Smoke tests for swarm-tester.

These tests:
1. Spin up the demo app with intentional bugs
2. Run a minimal 2-agent swarm (edge_case_tester + curious_explorer) for 5 steps
3. Assert that a report.md and at least one generated test file are produced
4. Assert that traces are non-empty JSON-lines files
5. Verify codegen produces syntactically valid Python

These tests do NOT call a real LLM — they monkey-patch the chat function to
return scripted responses so the tests are fast and deterministic.
"""

from __future__ import annotations

import asyncio
import json
import textwrap
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
import uvicorn
from uvicorn import Config, Server

# ── Demo app fixture ──────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def demo_server():
    """Start the buggy demo app on a free port and yield its URL."""
    from tests.demo_app import app as demo_app
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    config = Config(app=demo_app, host="127.0.0.1", port=port, log_level="error")
    server = Server(config)
    thread = Thread(target=server.run, daemon=True)
    thread.start()

    # Wait for server to be ready
    import time
    import urllib.request
    for _ in range(30):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            break
        except Exception:
            time.sleep(0.2)

    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


# ── LLM mock ─────────────────────────────────────────────────────────────────

def make_scripted_llm(persona_slug: str):
    """Return a scripted chat() replacement for a given persona."""
    call_count = [0]

    async def mock_chat(messages, tools=None, model=None, **kwargs) -> dict[str, Any]:
        step = call_count[0]
        call_count[0] += 1

        if step == 0:
            return {
                "role": "assistant",
                "content": "Taking snapshot first.",
                "tool_calls": [
                    {"id": "tc1", "type": "function",
                     "function": {"name": "take_snapshot", "arguments": "{}"}}
                ],
            }
        elif step == 1:
            import re
            all_text = " ".join(str(m.get("content", "")) for m in messages)
            match = re.search(r"Navigate to:\s*(https?://\S+)", all_text)
            target = match.group(1).strip().rstrip(".") if match else "http://example.com"
            return {
                "role": "assistant",
                "content": "Navigating.",
                "tool_calls": [
                    {"id": "tc2", "type": "function",
                     "function": {"name": "navigate", "arguments": json.dumps({"url": target})}}
                ],
            }
        elif step == 2:
            return {
                "role": "assistant",
                "content": "Recording an observation.",
                "tool_calls": [
                    {"id": "tc3", "type": "function",
                     "function": {"name": "observe", "arguments": json.dumps({
                         "category": "bug",
                         "severity": 4,
                         "description": "Delete button has no confirmation dialog — data loss risk.",
                     })}}
                ],
            }
        elif step == 3:
            return {
                "role": "assistant",
                "content": "Reporting a bug.",
                "tool_calls": [
                    {"id": "tc4", "type": "function",
                     "function": {"name": "report_bug", "arguments": json.dumps({
                         "title": "Empty form accepted without validation",
                         "repro_steps": [
                             "Navigate to /contact",
                             "Leave all fields empty",
                             "Click Send Message",
                         ],
                         "expected": "Form should reject empty submission with an error message",
                         "actual": "Form was submitted successfully with no data",
                         "severity": 3,
                     })}}
                ],
            }
        else:
            return {
                "role": "assistant",
                "content": "Done testing.",
                "tool_calls": [
                    {"id": "tc5", "type": "function",
                     "function": {"name": "finish", "arguments": json.dumps({
                         "summary": f"[{persona_slug}] Found 1 bug and 1 observation. No auth, simple flow."
                     })}}
                ],
            }

    return mock_chat


# ── Smoke test ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_swarm_produces_report_and_tests(demo_server, tmp_path, monkeypatch):
    """Full integration smoke test with mocked LLM calls."""
    from swarm.orchestrator import Orchestrator, RunConfig
    from swarm.personas import PERSONA_MAP
    from swarm.codegen import write_test_files
    from swarm.report import write_report
    import swarm.llm as llm_module

    personas = [
        PERSONA_MAP["edge_case_tester"],
        PERSONA_MAP["curious_explorer"],
    ]

    # Create one persistent mock per persona (so step counter increments correctly)
    persona_mocks = {
        "edge_case_tester": make_scripted_llm("edge_case_tester"),
        "curious_explorer": make_scripted_llm("curious_explorer"),
    }

    async def patched_chat(messages, tools=None, model=None, **kwargs):
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        if "Edge-Case" in system:
            slug = "edge_case_tester"
        elif "Curious" in system:
            slug = "curious_explorer"
        else:
            slug = "edge_case_tester"
        return await persona_mocks[slug](messages, tools=tools, model=model)

    # agent.py imports `chat` directly, so we must patch it there
    import swarm.agent as agent_module
    monkeypatch.setattr(agent_module, "chat", patched_chat)

    config = RunConfig(
        target_url=demo_server,
        personas=personas,
        model="claude-sonnet-4-5",
        max_steps=6,
        step_timeout=30.0,
        run_timeout=120.0,
        max_concurrency=2,
        headless=True,
        runs_dir=tmp_path / "runs",
    )

    orch = Orchestrator(config=config)
    result = await orch.run()

    # ── Assertions: traces ────────────────────────────────────────────────────
    assert len(result.traces) == 2, "Should have 2 traces"

    for trace in result.traces:
        assert trace.trace_path.exists(), f"Trace file missing: {trace.trace_path}"
        lines = trace.trace_path.read_text().strip().splitlines()
        assert len(lines) >= 1, "Trace should have at least 1 event"
        # Verify each line is valid JSON
        for line in lines:
            parsed = json.loads(line)
            assert "kind" in parsed

    # ── Assertions: bugs and observations ─────────────────────────────────────
    assert result.total_bugs >= 1, "Should find at least 1 bug"
    assert result.total_observations >= 1, "Should have at least 1 observation"

    # ── Assertions: report ────────────────────────────────────────────────────
    report_path = write_report(result)
    assert report_path.exists(), "report.md should be created"
    report_text = report_path.read_text()
    assert "Swarm Test Report" in report_text
    assert result.run_id in report_text
    assert "Bugs Found" in report_text

    # ── Assertions: generated tests ───────────────────────────────────────────
    test_dir = result.run_dir / "generated_tests"
    test_files = write_test_files(result.traces, demo_server, test_dir)
    assert len(test_files) >= 1, "Should produce at least 1 test file"

    for tf in test_files:
        assert tf.exists()
        code = tf.read_text()
        # Must be valid Python
        compile(code, str(tf), "exec")
        # Must contain basic pytest structure
        assert "def test_" in code
        assert "Page" in code

    # ── Assertions: conftest ──────────────────────────────────────────────────
    conftest = test_dir / "conftest.py"
    assert conftest.exists(), "conftest.py should be generated"


def test_codegen_empty_trace(tmp_path):
    """Codegen on a trace with no bugs/observations should still produce a file."""
    from swarm.trace import AgentTrace
    from swarm.codegen import generate_tests

    trace = AgentTrace("run000", "curious_explorer", tmp_path)
    trace.record_navigate("http://example.com")
    trace.record_click("link:Home")
    trace.record_finish("Nothing found")
    trace.close()

    code = generate_tests(trace, "http://example.com")
    assert "def test_" in code
    compile(code, "<test>", "exec")


def test_report_no_bugs(tmp_path):
    """Report generation with no bugs should still produce valid markdown."""
    from swarm.trace import AgentTrace
    from swarm.orchestrator import RunResult
    from swarm.report import generate_report

    trace = AgentTrace("run001", "mobile_user", tmp_path)
    trace.record_finish("All good")
    trace.close()

    result = RunResult(
        run_id="run001",
        target_url="http://example.com",
        traces=[trace],
        run_dir=tmp_path,
    )
    md = generate_report(result)
    assert "Swarm Test Report" in md
    assert "run001" in md


def test_personas_loaded():
    """All 6 personas should be importable and have required fields."""
    from swarm.personas import PERSONAS
    assert len(PERSONAS) == 6
    for p in PERSONAS:
        assert p.slug
        assert p.name
        assert p.system_prompt
        assert "width" in p.viewport
        assert "height" in p.viewport


def test_llm_model_aliases():
    """Model alias resolution should handle known aliases."""
    from swarm.llm import resolve_model
    assert resolve_model("gpt-4o") == "gpt-4o"
    assert resolve_model("claude-sonnet-4.5") == "claude-sonnet-4-5"
    assert resolve_model("unknown-model-xyz") == "unknown-model-xyz"
