# Calsoftinc — Automated QA Test Report

> **Website tested:** https://www.calsoftinc.com/  
> **Report generated:** 2026-05-19 08:40 UTC  
> **Run ID:** `fcdf49d0100f`  

---

## What Is This Report?

This report was produced by **Swarm Tester** — an AI-powered QA tool that sends six virtual testers to browse your website at the same time. Each tester has a different personality and focuses on different types of problems.

The testers look for:
- **Bugs** — things that are clearly broken and need to be fixed
- **Observations** — things that work but could be improved for users

---

## Summary

🚨 3 high-priority issues found that need immediate attention.

| | Count |
| --- | --- |
| 🚨 High / Critical Bugs | 3 |
| 🟠 Medium Priority Bugs | 2 |
| 🟡 Low Priority Bugs | 0 |
| 📝 Improvement Suggestions | 8 |

---

## Who Tested the Site

Six AI testers ran simultaneously, each simulating a different type of real user.

| Tester | What They Do | Status | Bugs Found | Suggestions |
| --- | --- | --- | --- | --- |
| **Curious Explorer** | Clicks everything, follows all links, explores the full site | ✅ Done | 0 | 3 |
| **Impatient Speedrunner** | Submits forms rapidly, double-clicks, uses back/forward navigation | ✅ Done | 0 | 0 |
| **Confused First-Timer** | Enters wrong data, leaves fields blank, misunderstands labels | ✅ Done | 1 | 1 |
| **Edge-Case Tester** | Tests security inputs, boundary values, and extreme data | ✅ Done | 2 | 0 |
| **Mobile User** | Browses on a small iPhone screen, tests touch targets and layout | ✅ Done | 0 | 2 |
| **Accessibility Auditor** | Navigates by keyboard only, checks screen reader support | ✅ Done | 2 | 2 |

---

## Bugs Found

> A **bug** is something that is clearly broken. It needs to be fixed.

### Bug 1: Search input triggers CloudFront 403 when special script tag is used

| | |
| --- | --- |
| **Priority** | 🚨 Critical |
| **Found by** | Edge-Case Tester |

**What should happen:**  
The search page should return search results or a sanitized message; input should be safely handled without server errors.

**What actually happens:**  
The site returned a CloudFront 403 error page: 'ERROR: The request could not be satisfied' with a CloudFront Request ID after submitting the script tag.

**Steps to reproduce this bug:**

1. Open https://www.calsoftinc.com/
2. In the top Search box type exactly: <script>alert('xss')</script>
3. Press Enter or click the search submit control.

  ![screenshot](screenshots/edge_case_tester/edge_case_tester_1779179980153.png)


---

### Bug 2: Newsletter subscription shows 'Email is invalid' but accepts SQL injection string in input field

| | |
| --- | --- |
| **Priority** | 🔴 High |
| **Found by** | Edge-Case Tester |

**What should happen:**  
The form should validate and reject SQL injection strings; it should show an error and not keep the malicious input in the field.

**What actually happens:**  
The page displayed a validation message 'Email is invalid' but the input field retained the SQL injection string ' OR '1'='1. There's no server error, and the input appears unescaped in the form field.

**Steps to reproduce this bug:**

1. Open https://www.calsoftinc.com/
2. In the 'Subscribe to our Newsletter*' textbox type exactly: ' OR '1'='1
3. Click the 'Subscribe' button.

  ![screenshot](screenshots/edge_case_tester/edge_case_tester_1779179996471.png)


---

### Bug 3: Icon-only buttons in header have no accessible name

| | |
| --- | --- |
| **Priority** | 🔴 High |
| **Found by** | Accessibility Auditor |

**What should happen:**  
Each button must expose a clear accessible name (via <accessibility label>, <span class="sr-only">, or a visible label) so screen reader users know the button's purpose.

**What actually happens:**  
Several buttons in the header are announced simply as "button" with no name (the accessibility tree shows multiple [button] entries with empty names). Icon-only controls are not providing an accessible name.

**Steps to reproduce this bug:**

1. Open https://www.calsoftinc.com/
2. Using keyboard, press Tab to move focus to the header controls (after the Search textbox and the 'Voice search' button).
3. Continue tabbing to reach the next icon-only buttons in the header.
4. Use a screen reader or listen to the page output for the focused control's name.

  ![screenshot](screenshots/accessibility_user/accessibility_user_1779179961112.png)


---

### Bug 4: Newsletter subscribe accepts non-email input and shows disconnected error message

| | |
| --- | --- |
| **Priority** | 🟠 Medium |
| **Found by** | Confused First-Timer |

**What should happen:**  
The form should show an inline error near the newsletter textbox saying 'Please enter a valid email address' and refuse to submit.

**What actually happens:**  
A generic 'Email is invalid' message appears in a list region away from the textbox. The incorrect value remains in the textbox and there is no clear inline guidance. The page does not indicate how to correct the field.

**Steps to reproduce this bug:**

1. Open https://www.calsoftinc.com/
2. In the 'Subscribe to our Newsletter*' textbox type 'John Smith'
3. Click the 'Subscribe' button
4. Observe the page

  ![screenshot](screenshots/confused_first_timer/confused_first_timer_1779179970652.png)


---

### Bug 5: Decorative/background images have non-descriptive alt text (e.g., 'Background Image', 'icon', 'logo')

| | |
| --- | --- |
| **Priority** | 🟠 Medium |
| **Found by** | Accessibility Auditor |

**What should happen:**  
Decorative images should have empty alt attributes (role=presentation or alt="") so they're ignored by assistive tech; informative images should have descriptive alt text explaining their content or purpose.

**What actually happens:**  
Multiple images expose non-descriptive alt text that provides no useful information to screen reader users, increasing noise and reducing clarity.

**Steps to reproduce this bug:**

1. Open https://www.calsoftinc.com/
2. Inspect the page with a screen reader or accessibility tree.
3. Listen/read the names announced for images such as the hero background, partner logos, and icons.
4. Observe that many images are announced with generic names like 'Background Image', 'icon', or 'logo'.

  ![screenshot](screenshots/accessibility_user/accessibility_user_1779179981791.png)


---

## Improvement Suggestions

> These are not critical bugs, but fixing them will make the site easier and more pleasant to use — especially for users with disabilities or on mobile devices.

- ♿ **Accessibility Issue** — 🟠 Medium  
  Header and footer contain duplicate links that differ only in capitalization ('Contact Us' vs 'Contact us'), which may be confusing for screen reader users and automated tools.  
  *(Noticed by: Curious Explorer)*

  ![screenshot](screenshots/curious_explorer/curious_explorer_1779179987013.png)

- 🎨 **Usability Issue** — 🟠 Medium  
  Newsletter subscribe field accepts non-email values and shows 'Email is invalid' as a separate list item notification but still keeps the wrong value in the field. Error is not next to the field and may be missed by users.  
  *(Noticed by: Confused First-Timer)*

  ![screenshot](screenshots/confused_first_timer/confused_first_timer_1779179970652.png)

- 🎨 **Usability Issue** — 🟠 Medium  
  The navigation menu expanded but there are duplicate link elements for the same menu items (e.g., 'Digital Product Engineering' appears twice), which may cause confusion and click targeting issues on mobile.  
  *(Noticed by: Mobile User)*

  ![screenshot](screenshots/mobile_user/mobile_user_1779179953912.png)

- 🎨 **Usability Issue** — 🟠 Medium  
  A contact form dialog appeared while scrolling (Form 0) overlaying the content. The dialog has a 'Close this dialog' button but no visible title or indication of purpose in the accessibility tree; it may be intrusive on mobile.  
  *(Noticed by: Mobile User)*

  ![screenshot](screenshots/mobile_user/mobile_user_1779179985538.png)

- ♿ **Accessibility Issue** — 🟠 Medium  
  Cookie consent banner has 'Accept' and 'Decline' buttons that are properly named, but the banner text is long and may not be fully announced; consider adding role="dialog" and focus trapping to ensure screen reader users can act on it.  
  *(Noticed by: Accessibility Auditor)*

  ![screenshot](screenshots/accessibility_user/accessibility_user_1779179961112.png)

- ♿ **Accessibility Issue** — 🟠 Medium  
  Search textbox exists and is labeled 'Search' which is good; however, voice search button is present and other nearby icon-only buttons lack names. Ensure all interactive icons have aria-labels.  
  *(Noticed by: Accessibility Auditor)*

  ![screenshot](screenshots/accessibility_user/accessibility_user_1779180009205.png)

- 🎨 **Usability Issue** — 🟡 Low  
  Two links with the same visible text 'Digital Product Engineering' exist in the page header, causing element ambiguity for assistive tools and automated scripts. Clicking via role:name fails due to multiple matches.  
  *(Noticed by: Curious Explorer)*

  ![screenshot](screenshots/curious_explorer/curious_explorer_1779179960025.png)

- 🎨 **Usability Issue** — 🟡 Low  
  Multiple 'Careers' links exist in different page regions (header, content, footer) which create ambiguity for automated clickers and may confuse keyboard navigation order.  
  *(Noticed by: Curious Explorer)*

  ![screenshot](screenshots/curious_explorer/curious_explorer_1779179987013.png)



---

## What Each Tester Found

A plain-English summary of each tester's session.

### Curious Explorer

Finished testing. Found 3 suggestions.

### Impatient Speedrunner

Finished testing. No issues found.

### Confused First-Timer

Finished testing. Found 1 bug and 1 suggestion.

- 🟠 Medium — Newsletter subscribe accepts non-email input and shows disconnected error message

### Edge-Case Tester

Finished testing. Found 2 bugs.

- 🚨 Critical — Search input triggers CloudFront 403 when special script tag is used
- 🔴 High — Newsletter subscription shows 'Email is invalid' but accepts SQL injection string in input field

### Mobile User

Finished testing. Found 2 suggestions.

### Accessibility Auditor

Finished testing. Found 2 bugs and 2 suggestions.

- 🔴 High — Icon-only buttons in header have no accessible name
- 🟠 Medium — Decorative/background images have non-descriptive alt text (e.g., 'Background Image', 'icon', 'logo')

---

*Generated by [Swarm Tester](https://github.com/swarm-tester/swarm-tester) — AI-powered UI testing*