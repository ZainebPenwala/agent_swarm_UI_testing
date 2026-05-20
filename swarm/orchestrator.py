"""Orchestrator: spawns and supervises all swarm agents in parallel.

Manages:
- Playwright browser lifecycle (one BrowserContext per agent)
- asyncio task supervision with timeouts
- Event bus (shared asyncio.Queue) fed by all agent traces
- Aggregation of all traces into a RunResult
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright, Browser, BrowserContext

from swarm.agent import SwarmAgent
from swarm.personas import Persona, PERSONAS
from swarm.trace import AgentTrace

logger = logging.getLogger(__name__)

RUNS_DIR = Path("runs")


@dataclass
class RunConfig:
    target_url: str
    personas: list[Persona] = field(default_factory=lambda: list(PERSONAS))
    model: str = "claude-sonnet-4-5"
    max_steps: int = 30
    step_timeout: float = 90.0
    run_timeout: float = 600.0
    max_concurrency: int = 6
    headless: bool = True
    runs_dir: Path = field(default_factory=lambda: RUNS_DIR)


@dataclass
class RunResult:
    run_id: str
    target_url: str
    traces: list[AgentTrace]
    run_dir: Path

    @property
    def all_bugs(self):
        return [b for t in self.traces for b in t.bugs]

    @property
    def all_observations(self):
        return [o for t in self.traces for o in t.observations]

    @property
    def total_bugs(self) -> int:
        return len(self.all_bugs)

    @property
    def total_observations(self) -> int:
        return len(self.all_observations)


class Orchestrator:
    """Runs the full agent swarm for a given URL and config."""

    def __init__(self, config: RunConfig, event_bus: asyncio.Queue | None = None) -> None:
        self.config = config
        self.event_bus = event_bus or asyncio.Queue()
        self._run_id = uuid.uuid4().hex[:12]
        self._run_dir: Path = config.runs_dir / self._run_id
        self._run_dir.mkdir(parents=True, exist_ok=True)
        self._screenshot_dir = self._run_dir / "screenshots"
        self._screenshot_dir.mkdir(exist_ok=True)

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def run_dir(self) -> Path:
        return self._run_dir

    async def run(self) -> RunResult:
        """Execute all agents and return aggregated results."""
        cfg = self.config
        logger.info(
            "Starting run %s: %d personas → %s",
            self._run_id, len(cfg.personas), cfg.target_url,
        )

        async with async_playwright() as pw:
            browser: Browser = await pw.chromium.launch(headless=cfg.headless)
            try:
                traces = await self._run_agents(browser)
            finally:
                await browser.close()

        return RunResult(
            run_id=self._run_id,
            target_url=cfg.target_url,
            traces=traces,
            run_dir=self._run_dir,
        )

    async def _run_agents(self, browser: Browser) -> list[AgentTrace]:
        """Spawn all agents respecting max_concurrency."""
        cfg = self.config
        semaphore = asyncio.Semaphore(cfg.max_concurrency)
        tasks: list[asyncio.Task] = []

        for persona in cfg.personas:
            context = await self._make_context(browser, persona)
            trace = AgentTrace(self._run_id, persona.slug, cfg.runs_dir)

            # Forward trace events to the shared event bus
            q = trace.subscribe()
            asyncio.create_task(self._forward_events(q))

            agent = SwarmAgent(
                persona=persona,
                target_url=cfg.target_url,
                context=context,
                trace=trace,
                screenshot_dir=self._screenshot_dir / persona.slug,
                model=cfg.model,
                max_steps=cfg.max_steps,
                step_timeout=cfg.step_timeout,
            )

            task = asyncio.create_task(
                self._run_with_semaphore(semaphore, agent, context, cfg.run_timeout),
                name=f"agent-{persona.slug}",
            )
            tasks.append(task)

        results = await asyncio.gather(*tasks, return_exceptions=True)
        traces: list[AgentTrace] = []
        for i, result in enumerate(results):
            if isinstance(result, BaseException):
                persona = cfg.personas[i]
                logger.error("Agent %s failed: %s", persona.slug, result)
            else:
                traces.append(result)

        return traces

    async def _run_with_semaphore(
        self,
        sem: asyncio.Semaphore,
        agent: SwarmAgent,
        context: BrowserContext,
        timeout: float,
    ) -> AgentTrace:
        async with sem:
            try:
                return await asyncio.wait_for(agent.run(), timeout=timeout)
            except asyncio.TimeoutError:
                agent.trace.record_error(f"Run timeout after {timeout}s")
                agent.trace.record_finish(f"[timeout] Run exceeded {timeout}s")
                agent.trace.close()
                return agent.trace
            finally:
                try:
                    await context.close()
                except Exception:
                    pass

    async def _make_context(self, browser: Browser, persona: Persona) -> BrowserContext:
        """Create a browser context configured for the given persona."""
        kwargs: dict[str, Any] = {
            "viewport": persona.viewport,
        }
        if persona.extra_context_kwargs:
            kwargs.update(persona.extra_context_kwargs)
        return await browser.new_context(**kwargs)

    async def _forward_events(self, q: asyncio.Queue) -> None:
        """Forward events from an agent's trace queue to the shared event bus."""
        while True:
            try:
                event = await asyncio.wait_for(q.get(), timeout=1.0)
                await self.event_bus.put(event)
            except asyncio.TimeoutError:
                continue
            except Exception:
                break
