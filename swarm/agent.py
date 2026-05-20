"""LangGraph-based agent loop for a single swarm persona.

State machine:
  [start] → call_llm → (has tool calls?) → execute_tools → call_llm → ...
                                         ↓ (finish called or step limit)
                                        [end]

Each agent is fully async and runs inside its own Playwright BrowserContext.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, TypedDict

from playwright.async_api import BrowserContext, Page

from swarm.llm import chat, parse_tool_call_args, build_tool_result_message
from swarm.personas import Persona
from swarm.trace import AgentTrace
from swarm.tools.browser import BrowserTools, BROWSER_TOOL_SCHEMAS
from swarm.tools.reporting import ReportingTools, REPORTING_TOOL_SCHEMAS

logger = logging.getLogger(__name__)

ALL_TOOL_SCHEMAS = BROWSER_TOOL_SCHEMAS + REPORTING_TOOL_SCHEMAS


class AgentState(TypedDict):
    messages: list[dict[str, Any]]
    step: int
    finished: bool


class SwarmAgent:
    """Single-persona agent that operates a browser and emits structured findings."""

    def __init__(
        self,
        persona: Persona,
        target_url: str,
        context: BrowserContext,
        trace: AgentTrace,
        screenshot_dir: Path,
        model: str = "claude-sonnet-4-5",
        max_steps: int = 30,
        step_timeout: float = 60.0,
    ) -> None:
        self.persona = persona
        self.target_url = target_url
        self.context = context
        self.trace = trace
        self.model = model
        self.max_steps = max_steps
        self.step_timeout = step_timeout
        self._screenshot_dir = screenshot_dir
        self._browser_tools: BrowserTools | None = None
        self._reporting_tools: ReportingTools | None = None

    async def run(self) -> AgentTrace:
        """Run the agent to completion and return the filled trace."""
        page: Page = await self.context.new_page()

        self._browser_tools = BrowserTools(
            page=page,
            trace=self.trace,
            screenshot_dir=self._screenshot_dir,
            base_url=self.target_url,
        )
        self._reporting_tools = ReportingTools(
            trace=self.trace,
            last_screenshot_fn=self._browser_tools.get_last_screenshot,
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._build_system_prompt()},
            {
                "role": "user",
                "content": (
                    f"Start your testing session. Navigate to: {self.target_url}\n\n"
                    "Begin by calling take_snapshot() to see what you're working with. "
                    f"You have up to {self.max_steps} steps. "
                    "Always call finish() when done."
                ),
            },
        ]

        step = 0
        finished = False
        consecutive_errors = 0
        _MAX_CONSECUTIVE_ERRORS = 3

        while step < self.max_steps and not finished:
            step += 1
            logger.debug("[%s] step %d/%d", self.persona.slug, step, self.max_steps)

            try:
                response = await asyncio.wait_for(
                    chat(messages=messages, tools=ALL_TOOL_SCHEMAS, model=self.model),
                    timeout=self.step_timeout,
                )
                consecutive_errors = 0  # reset on success
            except asyncio.TimeoutError:
                self.trace.record_error(f"LLM timeout on step {step}")
                consecutive_errors += 1
                if consecutive_errors >= _MAX_CONSECUTIVE_ERRORS:
                    logger.warning("[%s] %d consecutive timeouts — stopping", self.persona.slug, consecutive_errors)
                    break
                await asyncio.sleep(2)
                continue
            except Exception as exc:
                err_str = str(exc)
                self.trace.record_error(f"LLM error on step {step}: {exc}")
                # Rate limit: wait a moment and retry rather than killing the agent
                if "rate" in err_str.lower() or "429" in err_str or "RateLimit" in err_str:
                    consecutive_errors += 1
                    wait = min(5 * consecutive_errors, 20)
                    logger.warning("[%s] Rate limit (step %d) — waiting %ds before retry",
                                   self.persona.slug, step, wait)
                    if consecutive_errors >= _MAX_CONSECUTIVE_ERRORS:
                        logger.warning("[%s] Too many rate limit errors — stopping", self.persona.slug)
                        break
                    await asyncio.sleep(wait)
                    step -= 1  # don't count this failed attempt against the step budget
                    continue
                # For any other error, fail fast
                logger.warning("[%s] LLM error: %s", self.persona.slug, exc)
                consecutive_errors += 1
                if consecutive_errors >= _MAX_CONSECUTIVE_ERRORS:
                    break
                continue

            messages.append(response)

            tool_calls = response.get("tool_calls", [])
            if not tool_calls:
                # No tool calls — agent sent a plain message; nudge it to use tools
                if step < self.max_steps - 1:
                    messages.append({
                        "role": "user",
                        "content": (
                            "Continue testing. Use the available tools to interact with the page. "
                            "Call take_snapshot() first if you're unsure of the current state. "
                            "Remember to call finish() when done."
                        ),
                    })
                continue

            # Execute each tool call
            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                try:
                    args = parse_tool_call_args(tc)
                except (json.JSONDecodeError, KeyError) as exc:
                    result = {"error": f"invalid args: {exc}"}
                    messages.append(build_tool_result_message(tc["id"], json.dumps(result)))
                    continue

                result = await self._dispatch_tool(fn_name, args)
                messages.append(build_tool_result_message(tc["id"], json.dumps(result)))

                if fn_name == "finish" or self._reporting_tools.is_finished:
                    finished = True
                    break

            if finished:
                break

        # Auto-finish if step limit reached without explicit finish
        if not self.trace.finished:
            self.trace.record_finish(
                f"[auto-finish] Step limit {self.max_steps} reached. "
                f"Found {len(self.trace.bugs)} bugs, {len(self.trace.observations)} observations."
            )

        self.trace.close()
        await page.close()
        return self.trace

    def _build_system_prompt(self) -> str:
        return (
            f"{self.persona.system_prompt}\n\n"
            "--- TOOL USAGE NOTES ---\n"
            "- Use take_snapshot() at the start and after every navigation to see the current page.\n"
            "- Element refs use the format 'role:name', e.g. 'button:Submit', 'link:Home', 'textbox:Email'.\n"
            "- The a11y tree in take_snapshot output shows available roles and names.\n"
            "- Use observe() for UX/a11y notes and report_bug() for confirmed errors.\n"
            "- Always call finish() with a summary at the end of your session.\n"
        )

    async def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Route a tool call to the correct handler."""
        bt = self._browser_tools
        rt = self._reporting_tools

        try:
            if name == "navigate":
                return await bt.navigate(**args)
            elif name == "click":
                return await bt.click(**args)
            elif name == "type_text":
                return await bt.type_text(**args)
            elif name == "press_key":
                return await bt.press_key(**args)
            elif name == "scroll":
                return await bt.scroll(**args)
            elif name == "take_snapshot":
                return await bt.take_snapshot()
            elif name == "wait_for":
                return await bt.wait_for(**args)
            elif name == "observe":
                return rt.observe(**args)
            elif name == "report_bug":
                return rt.report_bug(**args)
            elif name == "finish":
                return rt.finish(**args)
            else:
                return {"error": f"Unknown tool: {name}"}
        except Exception as exc:
            self.trace.record_error(f"Tool {name} raised: {exc}")
            return {"error": str(exc)}
