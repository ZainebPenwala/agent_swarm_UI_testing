"""Trace recorder: JSON-lines log of every agent action and observation.

Each agent writes to its own file: runs/<run_id>/<persona_slug>.jsonl
Records are also kept in memory for codegen and report generation.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Literal


EventKind = Literal[
    "navigate",
    "click",
    "type_text",
    "press_key",
    "scroll",
    "wait_for",
    "snapshot",
    "observe",
    "report_bug",
    "finish",
    "error",
]


@dataclass
class TraceEvent:
    kind: EventKind
    ts: float = field(default_factory=time.time)
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "ts": self.ts, **self.data}

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


@dataclass
class BugReport:
    title: str
    repro_steps: list[str]
    expected: str
    actual: str
    screenshot_path: str | None
    severity: int
    persona: str
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Observation:
    category: str
    severity: int
    description: str
    screenshot_path: str | None
    persona: str
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentTrace:
    """Records all events for a single agent run."""

    def __init__(self, run_id: str, persona_slug: str, runs_dir: Path) -> None:
        self.run_id = run_id
        self.persona_slug = persona_slug
        self.events: list[TraceEvent] = []
        self.bugs: list[BugReport] = []
        self.observations: list[Observation] = []
        self.summary: str = ""
        self.finished: bool = False

        self._trace_dir = runs_dir / run_id
        self._trace_dir.mkdir(parents=True, exist_ok=True)
        self._trace_file = self._trace_dir / f"{persona_slug}.jsonl"
        self._fh = self._trace_file.open("a", buffering=1)

        # Subscribers receive (persona_slug, event_dict) tuples
        self._subscribers: list[asyncio.Queue] = []

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(q)
        return q

    def record(self, event: TraceEvent) -> None:
        self.events.append(event)
        line = event.to_json()
        self._fh.write(line + "\n")
        payload = {"persona": self.persona_slug, **event.to_dict()}
        for q in self._subscribers:
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def record_navigate(self, url: str, success: bool = True) -> None:
        self.record(TraceEvent("navigate", data={"url": url, "success": success}))

    def record_click(self, ref: str, label: str = "") -> None:
        self.record(TraceEvent("click", data={"ref": ref, "label": label}))

    def record_type_text(self, ref: str, text: str) -> None:
        self.record(TraceEvent("type_text", data={"ref": ref, "text": text}))

    def record_press_key(self, key: str) -> None:
        self.record(TraceEvent("press_key", data={"key": key}))

    def record_scroll(self, direction: str) -> None:
        self.record(TraceEvent("scroll", data={"direction": direction}))

    def record_snapshot(self, screenshot_path: str, url: str = "") -> None:
        self.record(TraceEvent("snapshot", data={"screenshot_path": screenshot_path, "url": url}))

    def record_observe(self, obs: Observation) -> None:
        self.observations.append(obs)
        self.record(TraceEvent("observe", data=obs.to_dict()))

    def record_bug(self, bug: BugReport) -> None:
        self.bugs.append(bug)
        self.record(TraceEvent("report_bug", data=bug.to_dict()))

    def record_finish(self, summary: str) -> None:
        self.summary = summary
        self.finished = True
        self.record(TraceEvent("finish", data={"summary": summary}))

    def record_error(self, message: str) -> None:
        self.record(TraceEvent("error", data={"message": message}))

    def close(self) -> None:
        self._fh.close()

    @property
    def trace_path(self) -> Path:
        return self._trace_file

    def navigation_steps(self) -> list[dict[str, Any]]:
        """Return ordered list of navigation/interaction events for codegen."""
        kinds = {"navigate", "click", "type_text", "press_key", "scroll"}
        return [e.to_dict() for e in self.events if e.kind in kinds]
