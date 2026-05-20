"""Playwright async browser tool wrappers.

All tools operate on a shared BrowserContext and Page.
They log to an AgentTrace and serialize the accessible page state
(a11y tree + screenshot) so the LLM can perceive the UI without raw HTML.

Tool schemas (OpenAI function-calling format) are exported as BROWSER_TOOL_SCHEMAS.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

from playwright.async_api import Page, BrowserContext, TimeoutError as PWTimeout

from swarm.trace import AgentTrace


# ── Accessibility snapshot helper ────────────────────────────────────────────

async def _get_a11y_tree(page: Page, max_nodes: int = 200) -> str:
    """Extract a compact accessibility tree from the page."""
    try:
        snapshot = await page.accessibility.snapshot(interesting_only=True)
        if not snapshot:
            return "(empty accessibility tree)"
        lines: list[str] = []
        _walk_a11y(snapshot, lines, depth=0, counter=[0], max_nodes=max_nodes)
        return "\n".join(lines)
    except Exception as exc:
        return f"(a11y tree unavailable: {exc})"


def _walk_a11y(
    node: dict[str, Any],
    lines: list[str],
    depth: int,
    counter: list[int],
    max_nodes: int,
) -> None:
    if counter[0] >= max_nodes:
        return
    counter[0] += 1

    role = node.get("role", "")
    name = node.get("name", "")
    value = node.get("value", "")
    description = node.get("description", "")
    checked = node.get("checked")
    disabled = node.get("disabled", False)

    parts = [f"[{role}]"]
    if name:
        parts.append(f'name="{name}"')
    if value:
        parts.append(f'value="{value}"')
    if description:
        parts.append(f'desc="{description}"')
    if checked is not None:
        parts.append(f"checked={checked}")
    if disabled:
        parts.append("disabled")

    indent = "  " * depth
    lines.append(f"{indent}{' '.join(parts)}")

    for child in node.get("children", []):
        _walk_a11y(child, lines, depth + 1, counter, max_nodes)


# ── Screenshot helper ─────────────────────────────────────────────────────────

async def _take_screenshot(page: Page, screenshot_dir: Path, label: str = "") -> str:
    """Take a screenshot and save it; return the file path string."""
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time() * 1000)
    slug = label.replace(" ", "_")[:30] if label else "snap"
    path = screenshot_dir / f"{slug}_{ts}.png"
    try:
        await page.screenshot(path=str(path), full_page=False, timeout=5000)
        return str(path)
    except Exception:
        return ""


# ── BrowserTools class ────────────────────────────────────────────────────────

class BrowserTools:
    """Stateful browser tool executor bound to one agent's page + trace."""

    def __init__(
        self,
        page: Page,
        trace: AgentTrace,
        screenshot_dir: Path,
        base_url: str = "",
    ) -> None:
        self.page = page
        self.trace = trace
        self.screenshot_dir = screenshot_dir
        self.base_url = base_url
        self._last_screenshot: str = ""

    # ── Public tool methods ───────────────────────────────────────────────────

    async def navigate(self, url: str) -> dict[str, Any]:
        """Navigate to a URL."""
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=15000)
            await self.page.wait_for_load_state("networkidle", timeout=8000)
            self.trace.record_navigate(url, success=True)
            return {"success": True, "url": self.page.url}
        except PWTimeout:
            # Partial load is ok
            self.trace.record_navigate(url, success=True)
            return {"success": True, "url": self.page.url, "note": "timeout but partial load"}
        except Exception as exc:
            self.trace.record_navigate(url, success=False)
            self.trace.record_error(str(exc))
            return {"success": False, "error": str(exc)}

    async def click(self, ref: str) -> dict[str, Any]:
        """Click an element identified by its accessible role+name (ref string)."""
        try:
            locator = self._resolve_ref(ref)
            await locator.click(timeout=5000)
            await self.page.wait_for_load_state("domcontentloaded", timeout=5000)
            self.trace.record_click(ref)
            return {"success": True, "ref": ref, "url": self.page.url}
        except Exception as exc:
            self.trace.record_error(f"click({ref}): {exc}")
            return {"success": False, "ref": ref, "error": str(exc)}

    async def type_text(self, ref: str, text: str) -> dict[str, Any]:
        """Focus an input element and type text into it."""
        try:
            locator = self._resolve_ref(ref)
            await locator.click(timeout=3000)
            await locator.fill(text, timeout=5000)
            self.trace.record_type_text(ref, text)
            return {"success": True, "ref": ref, "text": text}
        except Exception as exc:
            self.trace.record_error(f"type_text({ref}): {exc}")
            return {"success": False, "ref": ref, "error": str(exc)}

    async def press_key(self, key: str) -> dict[str, Any]:
        """Press a keyboard key on the focused element."""
        try:
            await self.page.keyboard.press(key)
            self.trace.record_press_key(key)
            return {"success": True, "key": key}
        except Exception as exc:
            self.trace.record_error(f"press_key({key}): {exc}")
            return {"success": False, "key": key, "error": str(exc)}

    async def scroll(self, direction: str = "down") -> dict[str, Any]:
        """Scroll the page up or down."""
        try:
            delta = 600 if direction == "down" else -600
            await self.page.mouse.wheel(0, delta)
            await asyncio.sleep(0.3)
            self.trace.record_scroll(direction)
            return {"success": True, "direction": direction}
        except Exception as exc:
            self.trace.record_error(f"scroll({direction}): {exc}")
            return {"success": False, "error": str(exc)}

    async def take_snapshot(self) -> dict[str, Any]:
        """Take a screenshot and return the accessibility tree + screenshot path."""
        screenshot_path = await _take_screenshot(
            self.page, self.screenshot_dir, label=self.trace.persona_slug
        )
        self._last_screenshot = screenshot_path
        a11y = await _get_a11y_tree(self.page)
        current_url = self.page.url
        self.trace.record_snapshot(screenshot_path, url=current_url)
        return {
            "url": current_url,
            "screenshot_path": screenshot_path,
            "a11y_tree": a11y,
        }

    async def wait_for(self, ms: int) -> dict[str, Any]:
        """Wait for the specified number of milliseconds."""
        ms = min(ms, 5000)
        await asyncio.sleep(ms / 1000)
        return {"success": True, "waited_ms": ms}

    def get_last_screenshot(self) -> str:
        return self._last_screenshot

    # ── Ref resolver ──────────────────────────────────────────────────────────

    def _resolve_ref(self, ref: str):
        """Convert a ref string to a Playwright locator.

        Ref format examples:
          - "link:Sign up"
          - "button:Submit"
          - "textbox:Email"
          - "heading:Welcome"
          - "text:Click here"   (fallback: get_by_text)
          - raw CSS/XPath if no colon found
        """
        if ":" in ref:
            role, _, name = ref.partition(":")
            role = role.strip()
            name = name.strip()
            if role == "text":
                return self.page.get_by_text(name, exact=False)
            return self.page.get_by_role(role, name=name)  # type: ignore[arg-type]
        # Fallback: treat as CSS selector
        return self.page.locator(ref)


# ── Tool schema definitions (OpenAI function-calling format) ──────────────────

BROWSER_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "navigate",
            "description": "Navigate to a URL in the browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL to navigate to."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click",
            "description": (
                "Click an element using its accessible ref string. "
                "Format: 'role:name' e.g. 'button:Submit', 'link:Home', 'textbox:Email'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "Element ref in 'role:name' format."},
                },
                "required": ["ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into a form field. Clears existing content first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "Element ref in 'role:name' format."},
                    "text": {"type": "string", "description": "Text to type into the field."},
                },
                "required": ["ref", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Press a keyboard key (e.g. 'Enter', 'Tab', 'Escape', 'ArrowDown').",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Key name as used by Playwright."},
                },
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": "Scroll the page vertically.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down"],
                        "description": "Scroll direction.",
                    },
                },
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_snapshot",
            "description": (
                "Take a screenshot and get the page's accessibility tree. "
                "Call this to orient yourself whenever you navigate somewhere new."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_for",
            "description": "Wait for a specified number of milliseconds (max 5000).",
            "parameters": {
                "type": "object",
                "properties": {
                    "ms": {"type": "integer", "description": "Milliseconds to wait (max 5000)."},
                },
                "required": ["ms"],
            },
        },
    },
]
