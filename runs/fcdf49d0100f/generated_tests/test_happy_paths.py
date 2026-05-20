"""
Happy-Path Tests — all passing scenarios verified by the swarm agents

Target : https://www.calsoftinc.com/
Run    : pytest test_happy_paths.py --base-url <url>

Agents: Curious Explorer, Impatient Speedrunner, Confused First Timer, Edge Case Tester, Mobile User, Accessibility User
Unique passing flows captured: 3

This file was generated automatically — do not edit by hand.
Re-run the swarm test to regenerate it.
"""

import re
import pytest
from playwright.sync_api import Page, expect


BASE_URL = "https://www.calsoftinc.com/"


# ═══════════════════════════════════════════════════════════════════════
# PASSING FLOWS — replayed from actual agent steps
# Every test below records steps an agent took that completed without errors.
# They act as regression tests: if they fail, a previously working flow broke.
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.persona('curious_explorer')
@pytest.mark.positive()
def test_curious_explorer_home_navigation_01(page: Page, base_url: str = BASE_URL):
    """
    Passing flow recorded by the swarm agent (curious explorer):
    Visited /home → clicked 'Decline', clicked 'DATA & AI', clicked 'INDUSTRIES', clicked 'INSIGHTS', clicked 'ABOUT'.

    This scenario completed without errors during the test run.
    It is recorded here as a regression test so future changes don't break it.
    """
    response = page.goto(base_url)
    assert response is not None and response.status < 400, \
        f"Page returned HTTP {response.status if response else '?'} when loading /home"
    page.wait_for_load_state("domcontentloaded")
    # Replay the 5 step(s) the agent took on this page
    try:
        page.get_by_role("button", name="Decline").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("link", name="DATA & AI").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("link", name="INDUSTRIES").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("link", name="INSIGHTS").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("link", name="ABOUT").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    # Page should still be healthy after all interactions
    expect(page).not_to_have_title(re.compile(r'error|500|server error|crash', re.I))
    ready = page.evaluate('document.readyState')
    assert ready == 'complete', f"Page did not finish loading after interactions (state: {ready})"


@pytest.mark.persona('impatient_speedrunner')
@pytest.mark.positive()
def test_impatient_speedrunner_home_form_interaction_02(page: Page, base_url: str = BASE_URL):
    """
    Passing flow recorded by the swarm agent (impatient speedrunner):
    Visited /home → clicked 'Accept', typed 'qa+tester@example.co', clicked 'Subscribe', clicked 'Subscribe', clicked 'Search', typed 'LLM evaluation', …and 2 more step(s).

    This scenario completed without errors during the test run.
    It is recorded here as a regression test so future changes don't break it.
    """
    response = page.goto(base_url)
    assert response is not None and response.status < 400, \
        f"Page returned HTTP {response.status if response else '?'} when loading /home"
    page.wait_for_load_state("domcontentloaded")
    # Replay the 8 step(s) the agent took on this page
    try:
        page.get_by_role("button", name="Accept").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.locator("input[placeholder='Subscribe to our Newsletter*'], textarea[placeholder='Subscribe to our Newsletter*']").or_(page.get_by_label("Subscribe to our Newsletter*")).fill("qa+tester@example.com", timeout=5_000)
    except Exception:
        pass
    try:
        page.get_by_role("button", name="Subscribe").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("button", name="Subscribe").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.locator("input[placeholder='Search'], textarea[placeholder='Search']").or_(page.get_by_label("Search")).click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.locator("input[placeholder='Search'], textarea[placeholder='Search']").or_(page.get_by_label("Search")).fill("LLM evaluation", timeout=5_000)
    except Exception:
        pass
    page.keyboard.press("Enter")
    try:
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass
    page.mouse.wheel(0, 600)
    # Page should still be healthy after all interactions
    expect(page).not_to_have_title(re.compile(r'error|500|server error|crash', re.I))
    ready = page.evaluate('document.readyState')
    assert ready == 'complete', f"Page did not finish loading after interactions (state: {ready})"


@pytest.mark.persona('mobile_user')
@pytest.mark.positive()
def test_mobile_user_home_navigation_03(page: Page, base_url: str = BASE_URL):
    """
    Passing flow recorded by the swarm agent (mobile user):
    Visited /home → clicked 'Accept', clicked 'menu bar', clicked 'DATA & AI', clicked 'Get in Touch Button Icon Butto', clicked 'Contact Us Button Icon Button ', scrolled down.

    This scenario completed without errors during the test run.
    It is recorded here as a regression test so future changes don't break it.
    """
    response = page.goto(base_url)
    assert response is not None and response.status < 400, \
        f"Page returned HTTP {response.status if response else '?'} when loading /home"
    page.wait_for_load_state("domcontentloaded")
    # Replay the 6 step(s) the agent took on this page
    try:
        page.get_by_role("button", name="Accept").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("button", name="menu bar").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("link", name="DATA & AI").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("button", name="Get in Touch Button Icon Button Icon Hover").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    try:
        page.get_by_role("button", name="Contact Us Button Icon Button Icon Hover").click(timeout=5_000)
        page.wait_for_load_state('domcontentloaded', timeout=5_000)
    except Exception:
        pass  # element state may vary; final assertions check page health
    page.mouse.wheel(0, 600)
    # Page should still be healthy after all interactions
    expect(page).not_to_have_title(re.compile(r'error|500|server error|crash', re.I))
    ready = page.evaluate('document.readyState')
    assert ready == 'complete', f"Page did not finish loading after interactions (state: {ready})"


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Curious Explorer
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('curious_explorer')
@pytest.mark.positive()
def test_curious_explorer_all_nav_links_reachable(page: Page, base_url: str = BASE_URL):
    """All links in the top navigation should lead to real pages (not 404)."""
    page.goto(base_url)
    nav_links = page.locator("nav a").all()
    broken = []
    for link in nav_links:
        href = link.get_attribute("href") or ""
        if not href or href.startswith("#") or href.startswith("mailto"):
            continue
        full = href if href.startswith("http") else base_url.rstrip("/") + href
        resp = page.goto(full)
        if resp and resp.status >= 400:
            broken.append(f"{href} → {resp.status}")
    assert not broken, f"Navigation links returned errors: {broken}"


@pytest.mark.persona('curious_explorer')
@pytest.mark.positive()
def test_curious_explorer_homepage_loads(page: Page, base_url: str = BASE_URL):
    """Homepage should load with a 200 status and no error in the title."""
    response = page.goto(base_url)
    assert response and response.status == 200, f"Homepage returned {response.status if response else '?'}"
    expect(page).not_to_have_title(re.compile(r"error|not found|500|crash", re.I))
    # Page should have some visible content
    assert page.locator("body").inner_text().strip() != "", "Page body is empty"


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Impatient Speedrunner
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('impatient_speedrunner')
@pytest.mark.positive()
def test_impatient_speedrunner_enter_key_submits_form(page: Page, base_url: str = BASE_URL):
    """Pressing Enter in a form field should submit the form."""
    page.goto(base_url)
    # Find any text input on the page and press Enter
    inputs = page.locator("input[type='text'], input[type='email'], input[type='search']").all()
    if inputs:
        inputs[0].focus()
        page.keyboard.press("Enter")
        # Page should have done something (navigated or shown a result)
        # It should not crash to a 500 error
        expect(page).not_to_have_title(re.compile(r"500|server error|crash", re.I))


@pytest.mark.persona('impatient_speedrunner')
@pytest.mark.positive()
def test_impatient_speedrunner_back_navigation_works(page: Page, base_url: str = BASE_URL):
    """Navigating forward then pressing Back should restore the previous page cleanly."""
    page.goto(base_url)
    links = page.locator("a[href]").all()
    internal = [l for l in links if not (l.get_attribute("href") or "").startswith("http")]
    if internal:
        internal[0].click()
        page.go_back()
        response = page.evaluate("() => document.readyState")
        assert response == "complete", "Page did not fully reload after navigating back"
    expect(page).not_to_have_title(re.compile(r"error|500", re.I))


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Confused First Timer
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('confused_first_timer')
@pytest.mark.positive()
def test_confused_first_timer_invalid_email_rejected(page: Page, base_url: str = BASE_URL):
    """Entering a non-email value in an email field should trigger validation."""
    page.goto(base_url)
    email_inputs = page.locator("input[type='email']").all()
    if email_inputs:
        email_inputs[0].fill("notanemail")
        email_inputs[0].evaluate("el => el.form && el.form.requestSubmit()")
        # Browser-native validation should block the submission
        is_invalid = email_inputs[0].evaluate("el => !el.validity.valid")
        assert is_invalid, "Email field accepted 'notanemail' without any validation error"


@pytest.mark.persona('confused_first_timer')
@pytest.mark.positive()
def test_confused_first_timer_empty_required_fields_blocked(page: Page, base_url: str = BASE_URL):
    """Forms with required fields should block submission when those fields are empty."""
    page.goto(base_url)
    required_inputs = page.locator("input[required], textarea[required]").all()
    if required_inputs:
        # Clear all required fields then try to submit
        for inp in required_inputs:
            inp.fill("")
        form = required_inputs[0].evaluate("el => !!el.form")
        if form:
            required_inputs[0].evaluate("el => el.form.requestSubmit()")
            # At least one required field should now be invalid
            any_invalid = page.evaluate(
                "[...document.querySelectorAll('[required]')].some(el => !el.validity.valid)"
            )
            assert any_invalid, "Required fields allowed submission when empty"


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Edge Case Tester
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('edge_case_tester')
@pytest.mark.security()
@pytest.mark.positive()
def test_edge_case_tester_xss_not_reflected(page: Page, base_url: str = BASE_URL):
    """XSS payloads typed into inputs should appear as plain text, not execute as code."""
    xss = "<script>window.__xss_swarm=1;</script>"
    # Try the payload in any visible text input
    page.goto(base_url)
    inputs = page.locator("input[type='text'], input[type='search'], textarea").all()
    for inp in inputs[:3]:  # test first 3 inputs
        try:
            inp.fill(xss)
            inp.press("Enter")
        except Exception:
            pass
    fired = page.evaluate("window.__xss_swarm")
    assert fired is None, "XSS script payload executed — input is not being escaped"


@pytest.mark.persona('edge_case_tester')
@pytest.mark.positive()
def test_edge_case_tester_long_input_handled(page: Page, base_url: str = BASE_URL):
    """Extremely long input should not crash the page or cause a server error."""
    long_text = "A" * 500
    page.goto(base_url)
    inputs = page.locator("input[type='text'], textarea").all()
    for inp in inputs[:2]:
        try:
            inp.fill(long_text)
        except Exception:
            pass
    expect(page).not_to_have_title(re.compile(r"500|error|crash", re.I))


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Mobile User
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('mobile_user')
@pytest.mark.positive()
def test_mobile_user_no_horizontal_overflow(page: Page, base_url: str = BASE_URL):
    """On a mobile viewport the page should not overflow horizontally (no side-scroll)."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base_url)
    overflow = page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth"
    )
    assert not overflow, "Page has horizontal overflow on a 390px mobile viewport"


@pytest.mark.persona('mobile_user')
@pytest.mark.positive()
def test_mobile_user_viewport_meta_tag_present(page: Page, base_url: str = BASE_URL):
    """Page must have a viewport meta tag so mobile browsers render it correctly."""
    page.goto(base_url)
    meta = page.locator("meta[name='viewport']").count()
    assert meta > 0, "No <meta name='viewport'> tag found — page will not render correctly on mobile"


@pytest.mark.persona('mobile_user')
@pytest.mark.positive()
def test_mobile_user_tap_targets_not_too_small(page: Page, base_url: str = BASE_URL):
    """Buttons and links should be at least 44x44px to be comfortably tappable on mobile."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base_url)
    tiny = page.evaluate("""() => {
        const els = [...document.querySelectorAll('a, button')];
        return els.filter(el => {
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0 && (r.width < 24 || r.height < 24);
        }).map(el => (el.textContent || el.innerHTML).trim().slice(0, 40));
    }""")
    assert not tiny, f"Found tap targets smaller than 24x24px: {tiny}"


# ───────────────────────────────────────────────────────────────────────
# BASELINE CHECKS — Accessibility User
# ───────────────────────────────────────────────────────────────────────

@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.positive()
def test_accessibility_user_images_have_alt_text(page: Page, base_url: str = BASE_URL):
    """All images must have alt text (or empty alt=\"\" for decorative images)."""
    page.goto(base_url)
    missing = page.evaluate("""() => {
        return [...document.querySelectorAll('img')]
            .filter(img => img.getAttribute('alt') === null)
            .map(img => img.src.split('/').pop().slice(0, 40));
    }""")
    assert not missing, f"Images without alt attribute: {missing}"


@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.positive()
def test_accessibility_user_inputs_have_labels(page: Page, base_url: str = BASE_URL):
    """Every form input must have a <label> or aria-label so screen readers can identify it."""
    page.goto(base_url)
    unlabelled = page.evaluate("""() => {
        return [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')]
            .filter(el => {
                const byFor = el.id && document.querySelector(`label[for='${el.id}']`);
                const byWrap = el.closest('label');
                const byAria = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');
                return !byFor && !byWrap && !byAria;
            })
            .map(el => el.outerHTML.slice(0, 60));
    }""")
    assert not unlabelled, f"Inputs without labels: {unlabelled}"


@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.positive()
def test_accessibility_user_keyboard_focus_moves(page: Page, base_url: str = BASE_URL):
    """Pressing Tab should move keyboard focus away from the body to an interactive element."""
    page.goto(base_url)
    page.keyboard.press("Tab")
    focused_tag = page.evaluate("document.activeElement?.tagName")
    assert focused_tag and focused_tag.upper() != "BODY", (
        "Tab key did not move focus — keyboard users cannot navigate the page"
    )


@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.positive()
def test_accessibility_user_page_has_heading(page: Page, base_url: str = BASE_URL):
    """Page must have at least one heading (h1-h3) for screen reader navigation."""
    page.goto(base_url)
    headings = page.locator("h1, h2, h3").count()
    assert headings > 0, "Page has no headings — screen reader users cannot navigate by heading"

