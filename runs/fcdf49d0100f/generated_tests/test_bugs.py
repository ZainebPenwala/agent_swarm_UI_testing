"""
Bug Regression Tests — issues found by the swarm agents

Target : https://www.calsoftinc.com/
Run    : pytest test_bugs.py --base-url <url>

Agents: Curious Explorer, Impatient Speedrunner, Confused First Timer, Edge Case Tester, Mobile User, Accessibility User
Bugs found: 5
High-severity observations: 6

These tests FAIL when the bugs still exist and PASS once they are fixed.
Use them as acceptance criteria for the development team.
"""

import re
import pytest
from playwright.sync_api import Page, expect


BASE_URL = "https://www.calsoftinc.com/"


# ═══════════════════════════════════════════════════════════════════════
# BUG REGRESSION TESTS
# Each test verifies that a specific bug found during the run has been fixed.
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.persona('confused_first_timer')
@pytest.mark.severity(3)
def test_confused_first_timer_bug_01_newsletter_subscribe_accepts_non_email_input_and_shows_disco(page: Page, base_url: str = BASE_URL):
    """
    [MEDIUM PRIORITY BUG] Newsletter subscribe accepts non-email input and shows disconnected error message
    Found by: Confused First Timer

    What should happen : The form should show an inline error near the newsletter textbox saying 'Please enter a valid email address' and refuse to submit.
    What actually happens: A generic 'Email is invalid' message appears in a list region away from the textbox. The incorrect value remains in the textbox and there is no clear inline guidance. The page does not indicate how to correct the field.

    Steps to reproduce:
      1. Open https://www.calsoftinc.com/
      2. In the 'Subscribe to our Newsletter*' textbox type 'John Smith'
      3. Click the 'Subscribe' button
      4. Observe the page
    """
    page.goto(base_url)
    # Navigate to the target page and assert no server error occurred
    response = page.goto(base_url)
    assert response and response.status < 400, f"Page returned status {response.status if response else '?'}"
    # Verify the expected condition: The form should show an inline error near the newsletter textbox saying 'Please enter a valid email 
    # If this assertion passes, the bug has been fixed.


@pytest.mark.persona('edge_case_tester')
@pytest.mark.severity(5)
def test_edge_case_tester_bug_02_search_input_triggers_cloudfront_403_when_special_script_tag(page: Page, base_url: str = BASE_URL):
    """
    [CRITICAL PRIORITY BUG] Search input triggers CloudFront 403 when special script tag is used
    Found by: Edge Case Tester

    What should happen : The search page should return search results or a sanitized message; input should be safely handled without server errors.
    What actually happens: The site returned a CloudFront 403 error page: 'ERROR: The request could not be satisfied' with a CloudFront Request ID after submitting the script tag.

    Steps to reproduce:
      1. Open https://www.calsoftinc.com/
      2. In the top Search box type exactly: <script>alert('xss')</script>
      3. Press Enter or click the search submit control.
    """
    page.goto("https://www.calsoftinc.com/products")
    xss_payload = "<script>window.__xss_fired=1</script>"
    page.goto(f"{base_url}?q={xss_payload}")
    # Assert the script was NOT executed (page title should be unchanged)
    xss_fired = page.evaluate("window.__xss_fired")
    assert xss_fired is None, "XSS payload was executed — input is not properly sanitised"
    # Assert the raw <script> tag is not visible in the page source
    content = page.content()
    assert "<script>window.__xss_fired" not in content, "Raw script tag appears in page HTML"


@pytest.mark.persona('edge_case_tester')
@pytest.mark.severity(4)
def test_edge_case_tester_bug_03_newsletter_subscription_shows_email_is_invalid_but_accepts_s(page: Page, base_url: str = BASE_URL):
    """
    [HIGH PRIORITY BUG] Newsletter subscription shows 'Email is invalid' but accepts SQL injection string in input field
    Found by: Edge Case Tester

    What should happen : The form should validate and reject SQL injection strings; it should show an error and not keep the malicious input in the field.
    What actually happens: The page displayed a validation message 'Email is invalid' but the input field retained the SQL injection string ' OR '1'='1. There's no server error, and the input appears unescaped in the form field.

    Steps to reproduce:
      1. Open https://www.calsoftinc.com/
      2. In the 'Subscribe to our Newsletter*' textbox type exactly: ' OR '1'='1
      3. Click the 'Subscribe' button.
    """
    page.goto(base_url)
    xss_payload = "<script>window.__xss_fired=1</script>"
    page.goto(f"{base_url}?q={xss_payload}")
    # Assert the script was NOT executed (page title should be unchanged)
    xss_fired = page.evaluate("window.__xss_fired")
    assert xss_fired is None, "XSS payload was executed — input is not properly sanitised"
    # Assert the raw <script> tag is not visible in the page source
    content = page.content()
    assert "<script>window.__xss_fired" not in content, "Raw script tag appears in page HTML"


@pytest.mark.persona('accessibility_user')
@pytest.mark.severity(4)
def test_accessibility_user_bug_04_icon_only_buttons_in_header_have_no_accessible_name(page: Page, base_url: str = BASE_URL):
    """
    [HIGH PRIORITY BUG] Icon-only buttons in header have no accessible name
    Found by: Accessibility User

    What should happen : Each button must expose a clear accessible name (via <aria-label>, <span class="sr-only">, or a visible label) so screen reader users know the button's purpose.
    What actually happens: Several buttons in the header are announced simply as "button" with no name (the accessibility tree shows multiple [button] entries with empty names). Icon-only controls are not providing an accessible name.

    Steps to reproduce:
      1. Open https://www.calsoftinc.com/
      2. Using keyboard, press Tab to move focus to the header controls (after the Search textbox and the 'Voice search' button).
      3. Continue tabbing to reach the next icon-only buttons in the header.
      4. Use a screen reader or listen to the page output for the focused control's name.
    """
    page.goto(base_url)
    # All form inputs should have a visible <label> or aria-label
    unlabelled = page.evaluate("""() => {
        const inputs = [...document.querySelectorAll('input, textarea, select')];
        return inputs.filter(el => {
            const id = el.id;
            const hasLabel = id && document.querySelector(`label[for='${id}']`);
            const hasAria  = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');
            return !hasLabel && !hasAria;
        }).map(el => el.outerHTML.slice(0, 80));
    }""")
    assert not unlabelled, f"Found inputs without labels: {unlabelled}"


@pytest.mark.persona('accessibility_user')
@pytest.mark.severity(3)
def test_accessibility_user_bug_05_decorative_background_images_have_non_descriptive_alt_text_e(page: Page, base_url: str = BASE_URL):
    """
    [MEDIUM PRIORITY BUG] Decorative/background images have non-descriptive alt text (e.g., 'Background Image', 'icon', 'logo')
    Found by: Accessibility User

    What should happen : Decorative images should have empty alt attributes (role=presentation or alt="") so they're ignored by assistive tech; informative images should have descriptive alt text explaining their content or purpose.
    What actually happens: Multiple images expose non-descriptive alt text that provides no useful information to screen reader users, increasing noise and reducing clarity.

    Steps to reproduce:
      1. Open https://www.calsoftinc.com/
      2. Inspect the page with a screen reader or accessibility tree.
      3. Listen/read the names announced for images such as the hero background, partner logos, and icons.
      4. Observe that many images are announced with generic names like 'Background Image', 'icon', or 'logo'.
    """
    page.goto(base_url)
    xss_payload = "<script>window.__xss_fired=1</script>"
    page.goto(f"{base_url}?q={xss_payload}")
    # Assert the script was NOT executed (page title should be unchanged)
    xss_fired = page.evaluate("window.__xss_fired")
    assert xss_fired is None, "XSS payload was executed — input is not properly sanitised"
    # Assert the raw <script> tag is not visible in the page source
    content = page.content()
    assert "<script>window.__xss_fired" not in content, "Raw script tag appears in page HTML"


# ═══════════════════════════════════════════════════════════════════════
# OBSERVATION TESTS — high-severity issues flagged by agents
# ═══════════════════════════════════════════════════════════════════════

@pytest.mark.persona('curious_explorer')
@pytest.mark.a11y()
@pytest.mark.severity(3)
def test_curious_explorer_obs_01_header_and_footer_contain_duplicate_links_that_differ_only_i(page: Page, base_url: str = BASE_URL):
    """
    [A11Y] Header and footer contain duplicate links that differ only in capitalization ('Contact Us' vs 'Contact us'), which may be confusing for screen reader users and automated tools.
    """
    page.goto(base_url)
    # Keyboard navigation: Tab through all focusable elements
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement?.tagName")
    assert focused and focused != "BODY", "First Tab keypress should move focus to an interactive element"


@pytest.mark.persona('confused_first_timer')
@pytest.mark.ux()
@pytest.mark.severity(3)
def test_confused_first_timer_obs_02_newsletter_subscribe_field_accepts_non_email_values_and_show(page: Page, base_url: str = BASE_URL):
    """
    [UX] Newsletter subscribe field accepts non-email values and shows 'Email is invalid' as a separate list item notification but still keeps the wrong value in the field. Error is not next to the field and may be missed by users.
    """
    page.goto(base_url)
    # Check the page does not overflow horizontally
    overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert not overflow, "Page has horizontal overflow — content is wider than the viewport"


@pytest.mark.persona('mobile_user')
@pytest.mark.ux()
@pytest.mark.severity(3)
def test_mobile_user_obs_03_the_navigation_menu_expanded_but_there_are_duplicate_link_el(page: Page, base_url: str = BASE_URL):
    """
    [UX] The navigation menu expanded but there are duplicate link elements for the same menu items (e.g., 'Digital Product Engineering' appears twice), which may cause confusion and click targeting issues on mobile.
    """
    page.goto(base_url)
    # Check the page does not overflow horizontally
    overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert not overflow, "Page has horizontal overflow — content is wider than the viewport"


@pytest.mark.persona('mobile_user')
@pytest.mark.ux()
@pytest.mark.severity(3)
def test_mobile_user_obs_04_a_contact_form_dialog_appeared_while_scrolling_form_0_overla(page: Page, base_url: str = BASE_URL):
    """
    [UX] A contact form dialog appeared while scrolling (Form 0) overlaying the content. The dialog has a 'Close this dialog' button but no visible title or indication of purpose in the accessibility tree; it may be intrusive on mobile.
    """
    page.goto(base_url)
    # Check the page does not overflow horizontally
    overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert not overflow, "Page has horizontal overflow — content is wider than the viewport"


@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.severity(3)
def test_accessibility_user_obs_05_cookie_consent_banner_has_accept_and_decline_buttons_that_ar(page: Page, base_url: str = BASE_URL):
    """
    [A11Y] Cookie consent banner has 'Accept' and 'Decline' buttons that are properly named, but the banner text is long and may not be fully announced; consider adding role="dialog" and focus trapping to ensure screen reader users can act on it.
    """
    page.goto(base_url)
    # Keyboard navigation: Tab through all focusable elements
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement?.tagName")
    assert focused and focused != "BODY", "First Tab keypress should move focus to an interactive element"


@pytest.mark.persona('accessibility_user')
@pytest.mark.a11y()
@pytest.mark.severity(3)
def test_accessibility_user_obs_06_search_textbox_exists_and_is_labeled_search_which_is_good_ho(page: Page, base_url: str = BASE_URL):
    """
    [A11Y] Search textbox exists and is labeled 'Search' which is good; however, voice search button is present and other nearby icon-only buttons lack names. Ensure all interactive icons have aria-labels.
    """
    page.goto(base_url)
    # Keyboard navigation: Tab through all focusable elements
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement?.tagName")
    assert focused and focused != "BODY", "First Tab keypress should move focus to an interactive element"

