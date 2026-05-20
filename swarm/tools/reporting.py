"""Reporting tools: observe(), report_bug(), finish().

These tools allow agents to record structured findings during a run.
Findings flow into the trace, which is then used for codegen and reports.
"""

from __future__ import annotations

from typing import Any, Literal

from swarm.trace import AgentTrace, BugReport, Observation


CategoryType = Literal["bug", "ux", "a11y", "perf", "security"]


class ReportingTools:
    """Stateful reporting tool executor bound to one agent's trace."""

    def __init__(self, trace: AgentTrace, last_screenshot_fn) -> None:
        self.trace = trace
        # Callable that returns the current screenshot path from BrowserTools
        self._last_screenshot_fn = last_screenshot_fn
        self._finished: bool = False

    @property
    def is_finished(self) -> bool:
        return self._finished

    def observe(
        self,
        category: str,
        severity: int,
        description: str,
    ) -> dict[str, Any]:
        """Record a general observation about the UI."""
        screenshot = self._last_screenshot_fn()
        obs = Observation(
            category=category,
            severity=max(1, min(5, severity)),
            description=description,
            screenshot_path=screenshot or None,
            persona=self.trace.persona_slug,
        )
        self.trace.record_observe(obs)
        return {"recorded": True, "category": category, "severity": obs.severity}

    def report_bug(
        self,
        title: str,
        repro_steps: list[str],
        expected: str,
        actual: str,
        severity: int = 3,
    ) -> dict[str, Any]:
        """Record a formal bug report with reproduction steps."""
        screenshot = self._last_screenshot_fn()
        bug = BugReport(
            title=title,
            repro_steps=repro_steps,
            expected=expected,
            actual=actual,
            screenshot_path=screenshot or None,
            severity=max(1, min(5, severity)),
            persona=self.trace.persona_slug,
        )
        self.trace.record_bug(bug)
        return {"recorded": True, "title": title, "severity": bug.severity}

    def finish(self, summary: str) -> dict[str, Any]:
        """Signal that this agent has completed its testing session."""
        self.trace.record_finish(summary)
        self._finished = True
        return {"finished": True, "summary": summary}


# ── Tool schemas ──────────────────────────────────────────────────────────────

REPORTING_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "observe",
            "description": (
                "Record a general observation about the UI. Use for UX issues, "
                "accessibility problems, or performance notes that aren't full bugs."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": ["bug", "ux", "a11y", "perf", "security"],
                        "description": "Category of the observation.",
                    },
                    "severity": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 5,
                        "description": "Severity 1=minor, 5=critical.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Clear description of the issue observed.",
                    },
                },
                "required": ["category", "severity", "description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report_bug",
            "description": (
                "Report a confirmed bug with reproduction steps. Use when you have "
                "directly observed a broken behavior (error, crash, wrong output)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Short, descriptive bug title.",
                    },
                    "repro_steps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ordered steps to reproduce the bug.",
                    },
                    "expected": {
                        "type": "string",
                        "description": "What should have happened.",
                    },
                    "actual": {
                        "type": "string",
                        "description": "What actually happened.",
                    },
                    "severity": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 5,
                        "description": "Severity 1=minor, 5=critical.",
                    },
                },
                "required": ["title", "repro_steps", "expected", "actual"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": (
                "Call this when you have finished testing. Provide a summary of what "
                "you found. You MUST call this to end your session."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Summary of your testing session and key findings.",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]
