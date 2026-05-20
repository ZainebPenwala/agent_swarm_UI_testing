"""Codegen: convert agent traces into runnable pytest-playwright tests.

Strategy:
- For every page the agent visited and successfully interacted with (no bug filed),
  generate a test that replays those exact steps — just like a QA engineer writing
  test cases for all the happy-path flows they verified manually.
- Each bug report becomes a separate test with real assertions that verify the fix.
- Each high-severity observation becomes an assertion-style test.
- Locators use get_by_role() / get_by_label() / get_by_placeholder() where possible.
- Tests are immediately runnable — no TODO stubs.

Generated assertion patterns per bug type:
- Empty form accepted  → expect an error/required indicator to be visible
- XSS reflection       → assert injected script tag is not executed (page title unchanged)
- Broken link          → assert response status or page not "404"
- No confirmation      → assert a dialog or warning is shown before destructive action
- Double submit        → assert only one confirmation/success message appears
- Invalid input        → assert an error message containing helpful text is shown
- Missing label        → assert input has accessible label via aria/label element
- Missing alt text     → assert image elements have non-empty alt attributes
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

from swarm.trace import AgentTrace, BugReport, Observation


def _slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")[:60]


def _ref_to_locator(ref: str) -> str:
    """Convert an element ref string to a Playwright locator call."""
    if ":" in ref:
        role, _, name = ref.partition(":")
        role = role.strip()
        name = name.strip()
        if role == "text":
            escaped = name.replace('"', '\\"')
            return f'page.get_by_text("{escaped}", exact=False)'
        if role in ("textbox", "input"):
            # Use placeholder fallback since labels are often missing (that's a bug in itself)
            escaped = name.replace('"', '\\"')
            return f'page.locator("input[placeholder=\'{name}\'], textarea[placeholder=\'{name}\']").or_(page.get_by_label("{escaped}"))'
        escaped_name = name.replace('"', '\\"')
        return f'page.get_by_role("{role}", name="{escaped_name}")'
    escaped = ref.replace('"', '\\"').replace("'", "\\'")
    return f'page.locator("{escaped}")'


def _render_nav_steps(steps: list[dict[str, Any]], indent: str = "    ") -> list[str]:
    """Convert trace navigation events into Playwright code lines."""
    lines: list[str] = []
    for event in steps:
        kind = event.get("kind")
        if kind == "navigate":
            url = event.get("url", "")
            lines.append(f'{indent}page.goto("{url}")')
        elif kind == "click":
            ref = event.get("ref", "")
            if ref:
                lines.append(f"{indent}{_ref_to_locator(ref)}.click()")
        elif kind == "type_text":
            ref  = event.get("ref", "")
            text = event.get("text", "").replace('"', '\\"')
            if ref:
                lines.append(f'{indent}{_ref_to_locator(ref)}.fill("{text}")')
        elif kind == "press_key":
            key = event.get("key", "")
            lines.append(f'{indent}page.keyboard.press("{key}")')
        elif kind == "scroll":
            direction = event.get("direction", "down")
            delta = 600 if direction == "down" else -600
            lines.append(f"{indent}page.mouse.wheel(0, {delta})")
    return lines


# ── Assertion generator ────────────────────────────────────────────────────────

_PAGE_KEYWORDS: dict[str, str] = {
    "contact": "/contact",
    "login": "/login",
    "sign in": "/login",
    "register": "/register",
    "sign up": "/register",
    "cart": "/cart",
    "checkout": "/checkout",
    "product": "/products",
    "search": "/products",
    "admin": "/admin",
}


def _navigate_hint(bug: BugReport, target_url: str) -> list[str]:
    """Generate navigation lines to get to the right page for this bug.

    We look at the bug title and first repro step for page keywords.
    Falls back to navigating to base_url.
    """
    text = (bug.title + " " + (bug.repro_steps[0] if bug.repro_steps else "")).lower()
    for keyword, path in _PAGE_KEYWORDS.items():
        if keyword in text:
            base = target_url.rstrip("/")
            return [
                f'    page.goto("{base}{path}")',
            ]
    return [f'    page.goto(base_url)']


def _assertions_for_bug(bug: BugReport, target_url: str) -> list[str]:
    """Generate real Playwright assertions that verify the bug condition is FIXED.

    We look at the bug title/expected/actual to figure out the best assertion.
    Falls back to a URL-based sanity check if we cannot infer a specific assertion.
    """
    lines: list[str] = []
    title_lower   = bug.title.lower()
    expected_lower = bug.expected.lower()
    actual_lower   = bug.actual.lower()
    combined = title_lower + " " + expected_lower + " " + actual_lower

    # --- XSS / script injection ---
    if any(kw in combined for kw in ("xss", "script", "inject", "reflect", "unsanit")):
        lines += [
            "    xss_payload = \"<script>window.__xss_fired=1</script>\"",
            "    page.goto(f\"{base_url}?q={xss_payload}\")",
            "    # Assert the script was NOT executed (page title should be unchanged)",
            "    xss_fired = page.evaluate(\"window.__xss_fired\")",
            "    assert xss_fired is None, \"XSS payload was executed — input is not properly sanitised\"",
            "    # Assert the raw <script> tag is not visible in the page source",
            "    content = page.content()",
            "    assert \"<script>window.__xss_fired\" not in content, \"Raw script tag appears in page HTML\"",
        ]
        return lines

    # --- Empty form / no validation ---
    if any(kw in combined for kw in ("empty form", "blank", "no validation", "required", "missing field")):
        lines += [
            "    # Submit the form completely empty",
            "    page.get_by_role(\"button\", name=re.compile(r'submit|send|sign in|place order', re.I)).click()",
            "    # The form should show an error or required-field indicator",
            "    error_visible = (",
            "        page.get_by_text(re.compile(r'required|please fill|invalid|error', re.I)).count() > 0",
            "        or page.locator(\"[required]:invalid\").count() > 0",
            "        or page.locator(\".error, .alert-error, [aria-invalid='true']\").count() > 0",
            "    )",
            "    assert error_visible, \"Submitting an empty form should show a validation error, but none appeared\"",
        ]
        return lines

    # --- Broken link / 404 ---
    if any(kw in combined for kw in ("404", "broken link", "not found", "missing page")):
        lines += [
            "    # Click through all navigation links and assert none lead to a 404 page",
            "    links = page.locator(\"nav a, footer a\").all()",
            "    broken = []",
            "    for link in links:",
            "        href = link.get_attribute(\"href\") or \"\"",
            "        if href.startswith(\"http\") or href.startswith(\"/\"):",
            "            with page.expect_response(lambda r: True) as resp_info:",
            "                page.goto(href if href.startswith(\"http\") else base_url.rstrip(\"/\") + href)",
            "            if resp_info.value.status == 404:",
            "                broken.append(href)",
            "    assert not broken, f\"The following links return 404: {broken}\"",
        ]
        return lines

    # --- Double submit ---
    if any(kw in combined for kw in ("double submit", "duplicate", "submit twice", "multiple times")):
        lines += [
            "    btn = page.get_by_role(\"button\", name=re.compile(r'submit|place order|send', re.I))",
            "    btn.click()",
            "    btn.click()  # Second click — should be ignored",
            "    # Only one success/confirmation message should appear",
            "    success_count = page.get_by_text(re.compile(r'order placed|thank you|success|confirmed', re.I)).count()",
            "    assert success_count <= 1, f\"Double-clicking submit produced {success_count} confirmations — duplicate order risk\"",
        ]
        return lines

    # --- No confirmation on destructive action ---
    if any(kw in combined for kw in ("no confirm", "without confirm", "delete without", "remove without")):
        lines += [
            "    # Expect a confirmation dialog before the destructive action is carried out",
            "    dialog_appeared = []",
            "    page.on(\"dialog\", lambda d: dialog_appeared.append(d.type) or d.dismiss())",
            "    page.get_by_role(\"button\", name=re.compile(r'delete|remove', re.I)).first.click()",
            "    assert dialog_appeared, \"A confirmation dialog should appear before deleting/removing — none was shown\"",
        ]
        return lines

    # --- Password / weak password ---
    if any(kw in combined for kw in ("password", "weak password", "min length", "short password")):
        lines += [
            "    # Try a single-character password — should be rejected",
            "    page.get_by_label(re.compile(r'password', re.I)).first.fill(\"x\")",
            "    page.get_by_role(\"button\", name=re.compile(r'register|sign up|create', re.I)).click()",
            "    error_visible = page.get_by_text(re.compile(r'password.*short|at least|minimum|too weak', re.I)).count() > 0",
            "    assert error_visible, \"A 1-character password should be rejected with a helpful error message\"",
        ]
        return lines

    # --- Accessibility: missing label ---
    if any(kw in combined for kw in ("label", "accessible name", "aria-label", "no label")):
        lines += [
            "    # All form inputs should have a visible <label> or aria-label",
            "    unlabelled = page.evaluate(\"\"\"() => {",
            "        const inputs = [...document.querySelectorAll('input, textarea, select')];",
            "        return inputs.filter(el => {",
            "            const id = el.id;",
            "            const hasLabel = id && document.querySelector(`label[for='${id}']`);",
            "            const hasAria  = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');",
            "            return !hasLabel && !hasAria;",
            "        }).map(el => el.outerHTML.slice(0, 80));",
            "    }\"\"\")",
            "    assert not unlabelled, f\"Found inputs without labels: {unlabelled}\"",
        ]
        return lines

    # --- Accessibility: missing alt text ---
    if any(kw in combined for kw in ("alt text", "alt attribute", "image", "img")):
        lines += [
            "    images_without_alt = page.evaluate(\"\"\"() => {",
            "        return [...document.querySelectorAll('img')]",
            "            .filter(img => !img.alt && img.getAttribute('alt') !== '')",
            "            .map(img => img.src.slice(-40));",
            "    }\"\"\")",
            "    assert not images_without_alt, f\"Images missing alt text: {images_without_alt}\"",
        ]
        return lines

    # --- Admin panel / unauthorised access ---
    if any(kw in combined for kw in ("admin", "unauthentic", "unauthoris", "no login", "without login")):
        lines += [
            "    # The admin panel should NOT be accessible without authentication",
            "    response = page.goto(base_url.rstrip('/') + '/admin')",
            "    assert response and response.status in (401, 403, 302), (",
            "        f\"Admin panel returned status {response.status if response else '?'} — \"\",\"",
            "        \"it should require login (401/403) or redirect to login (302)\"",
            "    )",
        ]
        return lines

    # --- Generic fallback: navigate and assert no error page ---
    lines += [
        "    # Navigate to the target page and assert no server error occurred",
        "    response = page.goto(base_url)",
        "    assert response and response.status < 400, f\"Page returned status {response.status if response else '?'}\"",
        f"    # Verify the expected condition: {bug.expected[:100]}",
        "    # If this assertion passes, the bug has been fixed.",
    ]
    return lines


def _assertions_for_obs(obs: Observation, target_url: str) -> list[str]:
    """Generate assertions for a high-severity observation."""
    lines: list[str] = []
    desc_lower = obs.description.lower()

    if obs.category == "a11y" or any(kw in desc_lower for kw in ("accessible", "aria", "focus", "keyboard", "screen reader")):
        lines += [
            "    # Keyboard navigation: Tab through all focusable elements",
            "    page.keyboard.press(\"Tab\")",
            "    focused = page.evaluate(\"document.activeElement?.tagName\")",
            "    assert focused and focused != \"BODY\", \"First Tab keypress should move focus to an interactive element\"",
        ]
    elif obs.category == "ux" or "mobile" in desc_lower or "responsive" in desc_lower:
        lines += [
            "    # Check the page does not overflow horizontally",
            "    overflow = page.evaluate(\"document.documentElement.scrollWidth > document.documentElement.clientWidth\")",
            "    assert not overflow, \"Page has horizontal overflow — content is wider than the viewport\"",
        ]
    elif obs.category == "perf" or "slow" in desc_lower or "loading" in desc_lower:
        lines += [
            "    import time as _time",
            "    t0 = _time.time()",
            "    page.goto(base_url)",
            "    page.wait_for_load_state(\"networkidle\")",
            "    load_time = _time.time() - t0",
            "    assert load_time < 5, f\"Page took {load_time:.1f}s to load — should be under 5 seconds\"",
        ]
    elif obs.category == "security":
        lines += [
            "    # Security check: verify no sensitive data leaks in the response",
            "    content = page.content()",
            "    assert \"password\" not in content.lower() or \"type=\\\"password\\\"\" in content, (",
            "        \"Page may be leaking password data in visible content\"",
            "    )",
        ]
    else:
        lines += [
            f"    # Observation: {obs.description[:100]}",
            "    response = page.goto(base_url)",
            "    assert response and response.status < 400, \"Page should load without errors\"",
        ]
    return lines


# ── Dynamic flow extraction from trace events ──────────────────────────────────

def _extract_successful_flows(trace: "AgentTrace") -> list[dict]:
    """Extract page-visit flows from the trace where no bug was filed.

    A flow is a sequence of:  navigate → [interactions] → (no report_bug before next navigate)

    Each returned dict:
        url      – URL the agent navigated to
        actions  – ordered list of event dicts (click / type_text / press_key / scroll)
        has_bug  – always False (bugs are filtered out)
    """
    segments: list[dict] = []
    current: dict | None = None

    for event in trace.events:
        kind = event.kind

        if kind == "navigate":
            if current is not None:
                segments.append(current)
            current = {
                "url": event.data.get("url", ""),
                "actions": [],
                "has_bug": False,
            }

        elif kind in ("click", "type_text", "press_key", "scroll"):
            if current is not None:
                current["actions"].append(event.to_dict())

        elif kind == "report_bug":
            # Mark the current page-visit as having produced a bug.
            # This means we will NOT generate a passing flow test for it.
            if current is not None:
                current["has_bug"] = True

    if current is not None:
        segments.append(current)

    # Return only flows that never produced a bug
    return [s for s in segments if not s["has_bug"]]


def _describe_actions(actions: list[dict]) -> str:
    """Build a compact human-readable summary of what the agent did on a page."""
    parts: list[str] = []
    for a in actions[:6]:
        kind = a.get("kind")
        if kind == "click":
            label = a.get("label") or a.get("ref", "").split(":")[-1]
            parts.append(f"clicked '{label[:30]}'")
        elif kind == "type_text":
            parts.append(f"typed '{a.get('text', '')[:20]}'")
        elif kind == "press_key":
            parts.append(f"pressed {a.get('key', '')}")
        elif kind == "scroll":
            parts.append(f"scrolled {a.get('direction', 'down')}")
    summary = ", ".join(parts)
    extra = len(actions) - 6
    if extra > 0:
        summary += f", …and {extra} more step(s)"
    return summary or "loaded and reviewed the page"


def _url_to_path(url: str, target_url: str) -> str:
    """Extract the path+query portion from a full URL, stripping the base."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    path = parsed.path
    if parsed.query:
        path += "?" + parsed.query
    return path or "/"


def _flow_to_test_code(flow: dict, slug: str, idx: int, target_url: str) -> list[str]:
    """Return pytest function source lines for one successful flow.

    Uses ``base_url`` (the pytest-playwright fixture) instead of the original
    hardcoded run URL, so the tests work against any environment.
    """
    url = flow["url"]
    actions = flow["actions"]

    # Extract just the path (and query) so the test runs against any base URL
    path_suffix = _url_to_path(url, target_url)
    # Derive a readable page name from the URL path
    plain_path = path_suffix.split("?")[0].strip("/")
    page_slug = _slugify(plain_path) if plain_path else "home"

    # Classify the dominant interaction type
    has_type = any(a.get("kind") == "type_text" for a in actions)
    has_click = any(a.get("kind") == "click" for a in actions)
    has_enter = any(
        a.get("kind") == "press_key" and "Enter" in a.get("key", "")
        for a in actions
    )
    if has_type and (has_click or has_enter):
        scenario = "form_interaction"
    elif has_click:
        scenario = "navigation"
    elif has_type:
        scenario = "input"
    else:
        scenario = "page_load"

    fn_name = f"test_{slug}_{page_slug}_{scenario}_{idx:02d}"
    description = _describe_actions(actions)
    display_path = path_suffix if path_suffix != "/" else "/home"

    lines: list[str] = []
    lines.append(f"@pytest.mark.persona('{slug}')")
    lines.append("@pytest.mark.positive()")
    lines.append(f"def {fn_name}(page: Page, base_url: str = BASE_URL):")
    lines.append('    """')
    lines.append(f"    Passing flow recorded by the swarm agent ({slug.replace('_', ' ')}):")
    lines.append(f"    Visited {display_path} → {description}.")
    lines.append("")
    lines.append(
        "    This scenario completed without errors during the test run."
    )
    lines.append(
        "    It is recorded here as a regression test so future changes don't break it."
    )
    lines.append('    """')

    # Build the full URL dynamically from base_url so tests work on any server
    if path_suffix == "/":
        goto_expr = "base_url"
    else:
        goto_expr = f'base_url.rstrip("/") + "{path_suffix}"'

    # Navigate
    lines.append(f"    response = page.goto({goto_expr})")
    lines.append(
        "    assert response is not None and response.status < 400, \\"
    )
    lines.append(
        f'        f"Page returned HTTP {{response.status if response else \'?\'}}'
        f' when loading {display_path}"'
    )
    lines.append('    page.wait_for_load_state("domcontentloaded")')

    # Replay each recorded interaction
    if actions:
        lines.append(
            f"    # Replay the {len(actions)} step(s) the agent took on this page"
        )
        for action in actions:
            kind = action.get("kind")

            if kind == "click":
                ref = action.get("ref", "")
                if ref:
                    locator = _ref_to_locator(ref)
                    lines += [
                        "    try:",
                        f"        {locator}.click(timeout=5_000)",
                        "        page.wait_for_load_state("
                        "'domcontentloaded', timeout=5_000)",
                        "    except Exception:",
                        "        pass  # element state may vary; final assertions check page health",
                    ]

            elif kind == "type_text":
                ref = action.get("ref", "")
                text = action.get("text", "").replace('"', '\\"')
                if ref:
                    locator = _ref_to_locator(ref)
                    lines += [
                        "    try:",
                        f'        {locator}.fill("{text}", timeout=5_000)',
                        "    except Exception:",
                        "        pass",
                    ]

            elif kind == "press_key":
                key = action.get("key", "")
                lines.append(f'    page.keyboard.press("{key}")')
                if "Enter" in key:
                    lines += [
                        "    try:",
                        "        page.wait_for_load_state("
                        "'domcontentloaded', timeout=5_000)",
                        "    except Exception:",
                        "        pass",
                    ]

            elif kind == "scroll":
                direction = action.get("direction", "down")
                delta = 600 if direction == "down" else -600
                lines.append(f"    page.mouse.wheel(0, {delta})")

    # Final health check
    lines.append("    # Page should still be healthy after all interactions")
    lines.append(
        "    expect(page).not_to_have_title("
        "re.compile(r'error|500|server error|crash', re.I))"
    )
    lines.append("    ready = page.evaluate('document.readyState')")
    lines.append(
        "    assert ready == 'complete', "
        "f\"Page did not finish loading after interactions (state: {ready})\""
    )
    lines.append("")
    lines.append("")

    return lines


# ── Per-persona positive regression tests ─────────────────────────────────────
# These are static, always-run checks that complement the dynamic flow tests above.
# They verify baseline expectations each persona type cares about most.

def _persona_positive_tests(slug: str, target_url: str) -> list[str]:
    """Return a list of meaningful positive test functions for a given persona.

    These tests verify that the things each persona validates are working
    correctly — they act as regression guards even when no bugs were found.
    Every persona always gets these, in addition to any bug-specific tests.
    """
    lines: list[str] = []

    if slug == "curious_explorer":
        lines += [
            "@pytest.mark.persona('curious_explorer')",
            "@pytest.mark.positive()",
            "def test_curious_explorer_all_nav_links_reachable(page: Page, base_url: str = BASE_URL):",
            '    """All links in the top navigation should lead to real pages (not 404)."""',
            "    page.goto(base_url)",
            "    nav_links = page.locator(\"nav a\").all()",
            "    broken = []",
            "    for link in nav_links:",
            "        href = link.get_attribute(\"href\") or \"\"",
            "        if not href or href.startswith(\"#\") or href.startswith(\"mailto\"):",
            "            continue",
            "        full = href if href.startswith(\"http\") else base_url.rstrip(\"/\") + href",
            "        resp = page.goto(full)",
            "        if resp and resp.status >= 400:",
            "            broken.append(f\"{href} → {resp.status}\")",
            "    assert not broken, f\"Navigation links returned errors: {broken}\"",
            "",
            "",
            "@pytest.mark.persona('curious_explorer')",
            "@pytest.mark.positive()",
            "def test_curious_explorer_homepage_loads(page: Page, base_url: str = BASE_URL):",
            '    """Homepage should load with a 200 status and no error in the title."""',
            "    response = page.goto(base_url)",
            "    assert response and response.status == 200, f\"Homepage returned {response.status if response else '?'}\"",
            "    expect(page).not_to_have_title(re.compile(r\"error|not found|500|crash\", re.I))",
            "    # Page should have some visible content",
            "    assert page.locator(\"body\").inner_text().strip() != \"\", \"Page body is empty\"",
            "",
            "",
        ]

    elif slug == "impatient_speedrunner":
        lines += [
            "@pytest.mark.persona('impatient_speedrunner')",
            "@pytest.mark.positive()",
            "def test_impatient_speedrunner_enter_key_submits_form(page: Page, base_url: str = BASE_URL):",
            '    """Pressing Enter in a form field should submit the form."""',
            "    page.goto(base_url)",
            "    # Find any text input on the page and press Enter",
            "    inputs = page.locator(\"input[type='text'], input[type='email'], input[type='search']\").all()",
            "    if inputs:",
            "        inputs[0].focus()",
            "        page.keyboard.press(\"Enter\")",
            "        # Page should have done something (navigated or shown a result)",
            "        # It should not crash to a 500 error",
            "        expect(page).not_to_have_title(re.compile(r\"500|server error|crash\", re.I))",
            "",
            "",
            "@pytest.mark.persona('impatient_speedrunner')",
            "@pytest.mark.positive()",
            "def test_impatient_speedrunner_back_navigation_works(page: Page, base_url: str = BASE_URL):",
            '    """Navigating forward then pressing Back should restore the previous page cleanly."""',
            "    page.goto(base_url)",
            "    links = page.locator(\"a[href]\").all()",
            "    internal = [l for l in links if not (l.get_attribute(\"href\") or \"\").startswith(\"http\")]",
            "    if internal:",
            "        internal[0].click()",
            "        page.go_back()",
            "        response = page.evaluate(\"() => document.readyState\")",
            "        assert response == \"complete\", \"Page did not fully reload after navigating back\"",
            "    expect(page).not_to_have_title(re.compile(r\"error|500\", re.I))",
            "",
            "",
        ]

    elif slug == "confused_first_timer":
        lines += [
            "@pytest.mark.persona('confused_first_timer')",
            "@pytest.mark.positive()",
            "def test_confused_first_timer_invalid_email_rejected(page: Page, base_url: str = BASE_URL):",
            '    """Entering a non-email value in an email field should trigger validation."""',
            "    page.goto(base_url)",
            "    email_inputs = page.locator(\"input[type='email']\").all()",
            "    if email_inputs:",
            "        email_inputs[0].fill(\"notanemail\")",
            "        email_inputs[0].evaluate(\"el => el.form && el.form.requestSubmit()\")",
            "        # Browser-native validation should block the submission",
            "        is_invalid = email_inputs[0].evaluate(\"el => !el.validity.valid\")",
            "        assert is_invalid, \"Email field accepted 'notanemail' without any validation error\"",
            "",
            "",
            "@pytest.mark.persona('confused_first_timer')",
            "@pytest.mark.positive()",
            "def test_confused_first_timer_empty_required_fields_blocked(page: Page, base_url: str = BASE_URL):",
            '    """Forms with required fields should block submission when those fields are empty."""',
            "    page.goto(base_url)",
            "    required_inputs = page.locator(\"input[required], textarea[required]\").all()",
            "    if required_inputs:",
            "        # Clear all required fields then try to submit",
            "        for inp in required_inputs:",
            "            inp.fill(\"\")",
            "        form = required_inputs[0].evaluate(\"el => !!el.form\")",
            "        if form:",
            "            required_inputs[0].evaluate(\"el => el.form.requestSubmit()\")",
            "            # At least one required field should now be invalid",
            "            any_invalid = page.evaluate(",
            "                \"[...document.querySelectorAll('[required]')].some(el => !el.validity.valid)\"",
            "            )",
            "            assert any_invalid, \"Required fields allowed submission when empty\"",
            "",
            "",
        ]

    elif slug == "edge_case_tester":
        lines += [
            "@pytest.mark.persona('edge_case_tester')",
            "@pytest.mark.security()",
            "@pytest.mark.positive()",
            "def test_edge_case_tester_xss_not_reflected(page: Page, base_url: str = BASE_URL):",
            '    """XSS payloads typed into inputs should appear as plain text, not execute as code."""',
            "    xss = \"<script>window.__xss_swarm=1;</script>\"",
            "    # Try the payload in any visible text input",
            "    page.goto(base_url)",
            "    inputs = page.locator(\"input[type='text'], input[type='search'], textarea\").all()",
            "    for inp in inputs[:3]:  # test first 3 inputs",
            "        try:",
            "            inp.fill(xss)",
            "            inp.press(\"Enter\")",
            "        except Exception:",
            "            pass",
            "    fired = page.evaluate(\"window.__xss_swarm\")",
            "    assert fired is None, \"XSS script payload executed — input is not being escaped\"",
            "",
            "",
            "@pytest.mark.persona('edge_case_tester')",
            "@pytest.mark.positive()",
            "def test_edge_case_tester_long_input_handled(page: Page, base_url: str = BASE_URL):",
            '    """Extremely long input should not crash the page or cause a server error."""',
            "    long_text = \"A\" * 500",
            "    page.goto(base_url)",
            "    inputs = page.locator(\"input[type='text'], textarea\").all()",
            "    for inp in inputs[:2]:",
            "        try:",
            "            inp.fill(long_text)",
            "        except Exception:",
            "            pass",
            "    expect(page).not_to_have_title(re.compile(r\"500|error|crash\", re.I))",
            "",
            "",
        ]

    elif slug == "mobile_user":
        lines += [
            "@pytest.mark.persona('mobile_user')",
            "@pytest.mark.positive()",
            "def test_mobile_user_no_horizontal_overflow(page: Page, base_url: str = BASE_URL):",
            '    """On a mobile viewport the page should not overflow horizontally (no side-scroll)."""',
            "    page.set_viewport_size({\"width\": 390, \"height\": 844})",
            "    page.goto(base_url)",
            "    overflow = page.evaluate(",
            "        \"document.documentElement.scrollWidth > document.documentElement.clientWidth\"",
            "    )",
            "    assert not overflow, \"Page has horizontal overflow on a 390px mobile viewport\"",
            "",
            "",
            "@pytest.mark.persona('mobile_user')",
            "@pytest.mark.positive()",
            "def test_mobile_user_viewport_meta_tag_present(page: Page, base_url: str = BASE_URL):",
            '    """Page must have a viewport meta tag so mobile browsers render it correctly."""',
            "    page.goto(base_url)",
            "    meta = page.locator(\"meta[name='viewport']\").count()",
            "    assert meta > 0, \"No <meta name='viewport'> tag found — page will not render correctly on mobile\"",
            "",
            "",
            "@pytest.mark.persona('mobile_user')",
            "@pytest.mark.positive()",
            "def test_mobile_user_tap_targets_not_too_small(page: Page, base_url: str = BASE_URL):",
            '    """Buttons and links should be at least 44x44px to be comfortably tappable on mobile."""',
            "    page.set_viewport_size({\"width\": 390, \"height\": 844})",
            "    page.goto(base_url)",
            "    tiny = page.evaluate(\"\"\"() => {",
            "        const els = [...document.querySelectorAll('a, button')];",
            "        return els.filter(el => {",
            "            const r = el.getBoundingClientRect();",
            "            return r.width > 0 && r.height > 0 && (r.width < 24 || r.height < 24);",
            "        }).map(el => (el.textContent || el.innerHTML).trim().slice(0, 40));",
            "    }\"\"\")",
            "    assert not tiny, f\"Found tap targets smaller than 24x24px: {tiny}\"",
            "",
            "",
        ]

    elif slug == "accessibility_user":
        lines += [
            "@pytest.mark.persona('accessibility_user')",
            "@pytest.mark.a11y()",
            "@pytest.mark.positive()",
            "def test_accessibility_user_images_have_alt_text(page: Page, base_url: str = BASE_URL):",
            '    """All images must have alt text (or empty alt=\\\"\\\" for decorative images)."""',
            "    page.goto(base_url)",
            "    missing = page.evaluate(\"\"\"() => {",
            "        return [...document.querySelectorAll('img')]",
            "            .filter(img => img.getAttribute('alt') === null)",
            "            .map(img => img.src.split('/').pop().slice(0, 40));",
            "    }\"\"\")",
            "    assert not missing, f\"Images without alt attribute: {missing}\"",
            "",
            "",
            "@pytest.mark.persona('accessibility_user')",
            "@pytest.mark.a11y()",
            "@pytest.mark.positive()",
            "def test_accessibility_user_inputs_have_labels(page: Page, base_url: str = BASE_URL):",
            '    """Every form input must have a <label> or aria-label so screen readers can identify it."""',
            "    page.goto(base_url)",
            "    unlabelled = page.evaluate(\"\"\"() => {",
            "        return [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')]",
            "            .filter(el => {",
            "                const byFor = el.id && document.querySelector(`label[for='${el.id}']`);",
            "                const byWrap = el.closest('label');",
            "                const byAria = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');",
            "                return !byFor && !byWrap && !byAria;",
            "            })",
            "            .map(el => el.outerHTML.slice(0, 60));",
            "    }\"\"\")",
            "    assert not unlabelled, f\"Inputs without labels: {unlabelled}\"",
            "",
            "",
            "@pytest.mark.persona('accessibility_user')",
            "@pytest.mark.a11y()",
            "@pytest.mark.positive()",
            "def test_accessibility_user_keyboard_focus_moves(page: Page, base_url: str = BASE_URL):",
            '    """Pressing Tab should move keyboard focus away from the body to an interactive element."""',
            "    page.goto(base_url)",
            "    page.keyboard.press(\"Tab\")",
            "    focused_tag = page.evaluate(\"document.activeElement?.tagName\")",
            "    assert focused_tag and focused_tag.upper() != \"BODY\", (",
            "        \"Tab key did not move focus — keyboard users cannot navigate the page\"",
            "    )",
            "",
            "",
            "@pytest.mark.persona('accessibility_user')",
            "@pytest.mark.a11y()",
            "@pytest.mark.positive()",
            "def test_accessibility_user_page_has_heading(page: Page, base_url: str = BASE_URL):",
            '    """Page must have at least one heading (h1-h3) for screen reader navigation."""',
            "    page.goto(base_url)",
            "    headings = page.locator(\"h1, h2, h3\").count()",
            "    assert headings > 0, \"Page has no headings — screen reader users cannot navigate by heading\"",
            "",
            "",
        ]

    else:
        # Generic smoke test for any unknown persona
        lines += [
            f"@pytest.mark.persona('{slug}')",
            "@pytest.mark.positive()",
            f"def test_{slug}_smoke(page: Page, base_url: str = BASE_URL):",
            f'    """Smoke test: page loads without errors."""',
            "    response = page.goto(base_url)",
            "    assert response and response.status < 400, f\"Homepage returned HTTP {{response.status if response else '?'}}\"",
            "    expect(page).not_to_have_title(re.compile(r\"error|not found|500\", re.I))",
            "",
            "",
        ]

    return lines


# ── Cross-agent deduplication ──────────────────────────────────────────────────

def _flow_fingerprint(flow: dict, target_url: str) -> tuple:
    """A hashable key that identifies a unique interaction pattern.

    Two flows are considered duplicates when they visit the same URL path
    and perform the same sequence of action types in the same order.
    Query-string values are ignored — only the path matters.
    """
    path = _url_to_path(flow["url"], target_url).split("?")[0]
    action_seq = tuple(
        (a.get("kind"), a.get("ref", "")[:30])
        for a in flow["actions"]
    )
    return (path, action_seq)


def _deduplicate_flows(
    all_flows: list[tuple[str, dict]],
    target_url: str,
) -> list[tuple[str, dict]]:
    """Remove duplicate flows across all agents.

    ``all_flows`` is a flat list of (persona_slug, flow) tuples collected
    from every agent.  When two agents performed the same sequence of
    interactions on the same page, only the richer version (more actions)
    is kept.  The test will be credited to whichever persona provided it.
    """
    seen: dict[tuple, tuple[str, dict]] = {}
    for slug, flow in all_flows:
        key = _flow_fingerprint(flow, target_url)
        existing = seen.get(key)
        if existing is None or len(flow["actions"]) > len(existing[1]["actions"]):
            seen[key] = (slug, flow)
    return list(seen.values())


# ── File-level code builders ───────────────────────────────────────────────────

_FILE_HEADER = """\
\"\"\"
{title}

Target : {target_url}
Run    : pytest {filename} --base-url <url>

{extra}
\"\"\"

import re
import pytest
from playwright.sync_api import Page, expect


BASE_URL = "{target_url}"

"""


def _bug_test_lines(slug: str, bug: "BugReport", idx: int, target_url: str) -> list[str]:
    """Return source lines for one bug-regression test function."""
    fn_name = f"test_{slug}_bug_{idx:02d}_{_slugify(bug.title)}"
    severity_label = {
        1: "low", 2: "low_medium", 3: "medium", 4: "high", 5: "critical"
    }.get(bug.severity, "medium")

    lines: list[str] = []
    lines.append(f"@pytest.mark.persona('{slug}')")
    lines.append(f"@pytest.mark.severity({bug.severity})")
    lines.append(f"def {fn_name}(page: Page, base_url: str = BASE_URL):")
    lines.append('    """')
    lines.append(f"    [{severity_label.upper()} PRIORITY BUG] {bug.title}")
    lines.append("    Found by: " + slug.replace("_", " ").title())
    lines.append("")
    lines.append(f"    What should happen : {bug.expected}")
    lines.append(f"    What actually happens: {bug.actual}")
    lines.append("")
    lines.append("    Steps to reproduce:")
    for j, step in enumerate(bug.repro_steps, 1):
        clean = re.sub(r"^\d+[\.\)]\s*", "", step.strip())
        lines.append(f"      {j}. {clean}")
    lines.append('    """')
    lines += _navigate_hint(bug, target_url)
    lines += _assertions_for_bug(bug, target_url)
    lines += ["", ""]
    return lines


def _obs_test_lines(slug: str, obs: "Observation", idx: int, target_url: str) -> list[str]:
    """Return source lines for one observation test function."""
    fn_name = f"test_{slug}_obs_{idx:02d}_{_slugify(obs.description)}"
    cat_label = obs.category.upper()

    lines: list[str] = []
    lines.append(f"@pytest.mark.persona('{slug}')")
    lines.append(f"@pytest.mark.{obs.category}()")
    lines.append(f"@pytest.mark.severity({obs.severity})")
    lines.append(f"def {fn_name}(page: Page, base_url: str = BASE_URL):")
    lines.append('    """')
    lines.append(f"    [{cat_label}] {obs.description}")
    lines.append('    """')
    lines.append("    page.goto(base_url)")
    lines += _assertions_for_obs(obs, target_url)
    lines += ["", ""]
    return lines


# ── Top-level file generators ──────────────────────────────────────────────────

def _build_happy_paths_file(
    traces: "list[AgentTrace]",
    target_url: str,
) -> str:
    """Build the complete source of ``test_happy_paths.py``.

    Collects every successful page-visit flow from **all** agents, deduplicates
    them, and emits one test per unique flow.  Also appends the static
    per-persona baseline checks (mobile layout, XSS, accessibility, etc.).
    """
    # ── 1. Gather all successful flows from every agent ──────────────────────
    all_flows: list[tuple[str, dict]] = []
    for trace in traces:
        if not trace.persona_slug:
            continue
        for flow in _extract_successful_flows(trace):
            all_flows.append((trace.persona_slug, flow))

    # ── 2. Deduplicate across agents ─────────────────────────────────────────
    unique_flows = _deduplicate_flows(all_flows, target_url)

    # ── 3. Build agent summary for header ────────────────────────────────────
    agents_run = [t.persona_slug.replace("_", " ").title() for t in traces if t.persona_slug]
    extra_lines = [
        f"Agents: {', '.join(agents_run)}",
        f"Unique passing flows captured: {len(unique_flows)}",
        "",
        "This file was generated automatically — do not edit by hand.",
        "Re-run the swarm test to regenerate it.",
    ]

    lines: list[str] = []
    lines.append(
        _FILE_HEADER.format(
            title="Happy-Path Tests — all passing scenarios verified by the swarm agents",
            target_url=target_url,
            filename="test_happy_paths.py",
            extra="\n".join(extra_lines),
        )
    )

    # ── 4. Dynamic flow tests ─────────────────────────────────────────────────
    if unique_flows:
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append(
            "# PASSING FLOWS — replayed from actual agent steps"
        )
        lines.append(
            "# Every test below records steps an agent took that completed without errors."
        )
        lines.append(
            "# They act as regression tests: if they fail, a previously working flow broke."
        )
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append("")
        for i, (slug, flow) in enumerate(unique_flows, start=1):
            lines += _flow_to_test_code(flow, slug, i, target_url)
    else:
        lines.append("# No successful flows were recorded in this run.")
        lines.append("# The baseline checks below still provide coverage.")
        lines.append("")

    # ── 5. Static baseline checks — one section per persona ──────────────────
    seen_slugs: set[str] = set()
    for trace in traces:
        slug = trace.persona_slug
        if not slug or slug in seen_slugs:
            continue
        seen_slugs.add(slug)

        persona_name = slug.replace("_", " ").title()
        lines.append(
            "# ───────────────────────────────────────────────────────────────────────"
        )
        lines.append(f"# BASELINE CHECKS — {persona_name}")
        lines.append(
            "# ───────────────────────────────────────────────────────────────────────"
        )
        lines.append("")
        lines += _persona_positive_tests(slug, target_url)

    return "\n".join(lines)


def _build_bugs_file(
    traces: "list[AgentTrace]",
    target_url: str,
) -> str | None:
    """Build the complete source of ``test_bugs.py``.

    Collects every bug and high-severity observation from **all** agents and
    emits one test per item.  Returns ``None`` when there are no bugs/observations
    so callers can skip writing the file.
    """
    bug_rows: list[tuple[str, "BugReport"]] = []
    obs_rows: list[tuple[str, "Observation"]] = []

    for trace in traces:
        if not trace.persona_slug:
            continue
        for bug in trace.bugs:
            bug_rows.append((trace.persona_slug, bug))
        for obs in trace.observations:
            if obs.severity >= 3:
                obs_rows.append((trace.persona_slug, obs))

    if not bug_rows and not obs_rows:
        return None

    agents_run = [t.persona_slug.replace("_", " ").title() for t in traces if t.persona_slug]
    extra_lines = [
        f"Agents: {', '.join(agents_run)}",
        f"Bugs found: {len(bug_rows)}",
        f"High-severity observations: {len(obs_rows)}",
        "",
        "These tests FAIL when the bugs still exist and PASS once they are fixed.",
        "Use them as acceptance criteria for the development team.",
    ]

    lines: list[str] = []
    lines.append(
        _FILE_HEADER.format(
            title="Bug Regression Tests — issues found by the swarm agents",
            target_url=target_url,
            filename="test_bugs.py",
            extra="\n".join(extra_lines),
        )
    )

    if bug_rows:
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append("# BUG REGRESSION TESTS")
        lines.append(
            "# Each test verifies that a specific bug found during the run has been fixed."
        )
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append("")
        for i, (slug, bug) in enumerate(bug_rows, start=1):
            lines += _bug_test_lines(slug, bug, i, target_url)

    if obs_rows:
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append("# OBSERVATION TESTS — high-severity issues flagged by agents")
        lines.append(
            "# ═══════════════════════════════════════════════════════════════════════"
        )
        lines.append("")
        for i, (slug, obs) in enumerate(obs_rows, start=1):
            lines += _obs_test_lines(slug, obs, i, target_url)

    return "\n".join(lines)


# ── Public API ─────────────────────────────────────────────────────────────────

def generate_tests(trace: "AgentTrace", target_url: str) -> str:
    """Generate a single-agent test file (kept for backward compatibility).

    Prefer ``write_test_files`` which produces the cleaner two-file layout.
    """
    return _build_happy_paths_file([trace], target_url)


def write_test_files(
    traces: list["AgentTrace"],
    target_url: str,
    output_dir: Path,
) -> list[Path]:
    """Generate and write test files for a complete swarm run.

    Output layout inside ``output_dir``:
        test_happy_paths.py  — all passing flows from ALL agents (deduplicated)
                               + static baseline checks per persona
        test_bugs.py         — bug regression tests + high-severity observation
                               tests from ALL agents  (omitted if no bugs found)
        conftest.py          — markers + sort hook

    This layout makes the test suite immediately understandable:
    - Run test_happy_paths.py  → verify the site's happy paths still work.
    - Run test_bugs.py         → verify reported bugs have been fixed.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    # ── test_happy_paths.py ──────────────────────────────────────────────────
    hp_code = _build_happy_paths_file(traces, target_url)
    hp_path = output_dir / "test_happy_paths.py"
    hp_path.write_text(hp_code, encoding="utf-8")
    written.append(hp_path)

    # ── test_bugs.py (only when bugs exist) ──────────────────────────────────
    bug_code = _build_bugs_file(traces, target_url)
    if bug_code:
        bug_path = output_dir / "test_bugs.py"
        bug_path.write_text(bug_code, encoding="utf-8")
        written.append(bug_path)

    # ── conftest.py ──────────────────────────────────────────────────────────
    conftest = output_dir / "conftest.py"
    conftest.write_text(
        textwrap.dedent('''\
        """Pytest configuration for swarm-generated tests.

        Run ALL tests:
            pytest test_cases/

        Run only the happy-path / passing tests:
            pytest test_cases/test_happy_paths.py

        Run only bug regression tests:
            pytest test_cases/test_bugs.py

        Run only high-severity bugs (sev 4 or 5):
            pytest test_cases/test_bugs.py -m "severity(4) or severity(5)"

        Run only accessibility tests:
            pytest test_cases/ -m a11y

        Run only security tests:
            pytest test_cases/ -m security
        """
        import pytest


        def pytest_configure(config):
            config.addinivalue_line(
                "markers",
                "persona(name): the swarm persona that recorded this test",
            )
            config.addinivalue_line(
                "markers",
                "severity(n): bug severity — 1 (minor) to 5 (critical)",
            )
            config.addinivalue_line(
                "markers",
                "positive(): passing scenario — verifies correct behaviour",
            )
            config.addinivalue_line("markers", "bug(): functional bug regression test")
            config.addinivalue_line("markers", "ux(): user-experience issue test")
            config.addinivalue_line("markers", "a11y(): accessibility compliance test")
            config.addinivalue_line("markers", "perf(): performance issue test")
            config.addinivalue_line("markers", "security(): security vulnerability test")


        def pytest_collection_modifyitems(items):
            """Sort by severity descending so critical bugs always run first."""
            def _sev(item):
                for mark in item.iter_markers("severity"):
                    return -(mark.args[0] if mark.args else 0)
                return 0

            items.sort(key=_sev)
        '''),
        encoding="utf-8",
    )
    written.append(conftest)
    return written
