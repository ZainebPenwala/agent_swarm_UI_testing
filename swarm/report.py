"""Report generator: walk all agent traces and emit a clear, human-readable markdown report.

Output: runs/<run_id>/report.md

Plain-English principles applied throughout:
- No internal tool names (take_snapshot, ref strings, a11y tree, etc.)
- Bug priorities are "High Priority Bug" not "S4 bug"
- Repro steps read like instructions you'd give to a colleague
- Observations are written as actionable suggestions
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

from swarm.orchestrator import RunResult
from swarm.trace import AgentTrace, BugReport, Observation


# ── Label maps ────────────────────────────────────────────────────────────────

_SEV_LABELS = {
    1: "Low",
    2: "Low",
    3: "Medium",
    4: "High",
    5: "Critical",
}

_SEV_BADGE = {
    1: "🟢 Low",
    2: "🟡 Low",
    3: "🟠 Medium",
    4: "🔴 High",
    5: "🚨 Critical",
}

_CAT_LABELS = {
    "bug":      "Functional Bug",
    "ux":       "Usability Issue",
    "a11y":     "Accessibility Issue",
    "perf":     "Performance Issue",
    "security": "Security Concern",
}

_CAT_EMOJI = {
    "bug":      "🐛",
    "ux":       "🎨",
    "a11y":     "♿",
    "perf":     "⚡",
    "security": "🔒",
}

_PERSONA_NAMES = {
    "curious_explorer":      "Curious Explorer",
    "impatient_speedrunner": "Impatient Speedrunner",
    "confused_first_timer":  "Confused First-Timer",
    "edge_case_tester":      "Edge-Case Tester",
    "mobile_user":           "Mobile User",
    "accessibility_user":    "Accessibility Auditor",
}

_PERSONA_DESC = {
    "curious_explorer":      "Clicks everything, follows all links, explores the full site",
    "impatient_speedrunner": "Submits forms rapidly, double-clicks, uses back/forward navigation",
    "confused_first_timer":  "Enters wrong data, leaves fields blank, misunderstands labels",
    "edge_case_tester":      "Tests security inputs, boundary values, and extreme data",
    "mobile_user":           "Browses on a small iPhone screen, tests touch targets and layout",
    "accessibility_user":    "Navigates by keyboard only, checks screen reader support",
}


# ── Text cleaners ─────────────────────────────────────────────────────────────

# Patterns to strip internal jargon and tool references
_JARGON_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"take_snapshot\(\)", re.I),                   "view the page"),
    (re.compile(r"\btake_snapshot\b", re.I),                   "view the page"),
    (re.compile(r"\ba11y tree\b", re.I),                       "accessibility information"),
    (re.compile(r"\ba11y\b", re.I),                            "accessibility"),
    (re.compile(r"\bDOM\b"),                                    "page structure"),
    (re.compile(r"\bref\b(?= element|\b)"),                    "element"),
    (re.compile(r"\bbutton:[A-Za-z0-9_\- ]+"),                "button"),
    (re.compile(r"\blink:[A-Za-z0-9_\- ]+"),                  "link"),
    (re.compile(r"\btextbox:[A-Za-z0-9_\- ]+"),               "text field"),
    (re.compile(r"\bheading:[A-Za-z0-9_\- ]+"),               "heading"),
    (re.compile(r"\bXPath\b", re.I),                           "element selector"),
    (re.compile(r"\blocator\b", re.I),                         "element"),
    (re.compile(r"\bPlaywright\b", re.I),                      "the browser"),
    (re.compile(r"\basync\b", re.I),                           ""),
    (re.compile(r"page\.goto\(['\"]([^'\"]+)['\"].*?\)"),      r"go to \1"),
    (re.compile(r"\[auto-finish\]\s*"),                        ""),
    (re.compile(r"\bStep limit \d+ reached\.\s*"),             ""),
    (re.compile(r"\bWCAG\b"),                                  "accessibility guidelines (WCAG)"),
    (re.compile(r"\baria-label\b"),                            "accessibility label"),
    (re.compile(r"\baria-labelledby\b"),                       "accessibility label reference"),
    (re.compile(r"\bfocusable\b"),                             "reachable by keyboard"),
    (re.compile(r"\bfocus ring\b"),                            "keyboard focus indicator"),
    (re.compile(r"\bLuhn\b"),                                  "standard card number"),
]


def _clean(text: str) -> str:
    """Replace internal jargon with plain English."""
    for pattern, replacement in _JARGON_PATTERNS:
        text = pattern.sub(replacement, text)
    return text.strip()


def _clean_step(step: str) -> str:
    """Clean a single repro step — remove leading numbers and jargon."""
    step = re.sub(r"^\d+[\.\)]\s*", "", step.strip())
    step = _clean(step)
    # Capitalise first letter
    return step[0].upper() + step[1:] if step else step


def _clean_summary(summary: str) -> str:
    """Convert auto-finish message into a friendly sentence."""
    m = re.match(
        r"\[?auto-finish\]?\s*Step limit \d+ reached\.\s*"
        r"Found (\d+) bugs?,\s*(\d+) observations?\.",
        summary,
    )
    if m:
        bugs, obs = int(m.group(1)), int(m.group(2))
        parts = []
        if bugs:
            parts.append(f"{bugs} bug{'s' if bugs != 1 else ''}")
        if obs:
            parts.append(f"{obs} suggestion{'s' if obs != 1 else ''}")
        if parts:
            return f"Finished testing. Found {' and '.join(parts)}."
        return "Finished testing. No issues found."
    return _clean(summary)


def _sev_badge(n: int) -> str:
    return _SEV_BADGE.get(n, f"🟠 Severity {n}")


def _sev_label(n: int) -> str:
    return _SEV_LABELS.get(n, str(n))


def _persona_name(slug: str) -> str:
    return _PERSONA_NAMES.get(slug, slug.replace("_", " ").title())


def _screenshot_md(path: str | None, run_dir: Path) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.exists():
        return ""
    try:
        rel = p.relative_to(run_dir)
        return f"\n  ![screenshot]({rel})\n"
    except ValueError:
        return f"\n  ![screenshot]({path})\n"


# ── Main report generator ─────────────────────────────────────────────────────

def generate_report(result: RunResult) -> str:
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = []

    total_bugs = result.total_bugs
    total_obs  = result.total_observations

    # ── Cover block ──────────────────────────────────────────────────────────
    # Derive a short site name from the URL for the report title
    import ipaddress
    from urllib.parse import urlparse as _urlparse
    _parsed = _urlparse(result.target_url)
    _host = _parsed.hostname or result.target_url
    try:
        ipaddress.ip_address(_host)
        _site_name = "Demo Site"  # IP address — use generic name
    except ValueError:
        _site_name = _host.removeprefix("www.").split(".")[0].capitalize()

    lines += [
        f"# {_site_name} — Automated QA Test Report",
        "",
        f"> **Website tested:** {result.target_url}  ",
        f"> **Report generated:** {now}  ",
        f"> **Run ID:** `{result.run_id}`  ",
        "",
        "---",
        "",
        "## What Is This Report?",
        "",
        "This report was produced by **Swarm Tester** — an AI-powered QA tool that sends "
        "six virtual testers to browse your website at the same time. Each tester has a "
        "different personality and focuses on different types of problems.",
        "",
        "The testers look for:",
        "- **Bugs** — things that are clearly broken and need to be fixed",
        "- **Observations** — things that work but could be improved for users",
        "",
        "---",
        "",
    ]

    # ── High-level summary ───────────────────────────────────────────────────
    all_bugs = [(b, t.persona_slug) for t in result.traces for b in t.bugs]
    critical_count = sum(1 for b, _ in all_bugs if b.severity >= 4)
    medium_count   = sum(1 for b, _ in all_bugs if b.severity == 3)
    low_count      = sum(1 for b, _ in all_bugs if b.severity <= 2)

    if total_bugs == 0 and total_obs == 0:
        headline = "✅ No issues were found during this test run."
    elif critical_count > 0:
        headline = f"🚨 {critical_count} high-priority issue{'s' if critical_count != 1 else ''} found that need immediate attention."
    elif total_bugs > 0:
        headline = f"🐛 {total_bugs} issue{'s' if total_bugs != 1 else ''} found — none are critical, but they should be addressed."
    else:
        headline = f"👀 No bugs found, but {total_obs} improvement suggestion{'s' if total_obs != 1 else ''} were noted."

    lines += [
        "## Summary",
        "",
        headline,
        "",
        f"| | Count |",
        f"| --- | --- |",
        f"| 🚨 High / Critical Bugs | {critical_count} |",
        f"| 🟠 Medium Priority Bugs | {medium_count} |",
        f"| 🟡 Low Priority Bugs | {low_count} |",
        f"| 📝 Improvement Suggestions | {total_obs} |",
        "",
        "---",
        "",
    ]

    # ── Tester results table ─────────────────────────────────────────────────
    lines += [
        "## Who Tested the Site",
        "",
        "Six AI testers ran simultaneously, each simulating a different type of real user.",
        "",
        "| Tester | What They Do | Status | Bugs Found | Suggestions |",
        "| --- | --- | --- | --- | --- |",
    ]
    for trace in result.traces:
        status = "✅ Done" if trace.finished else "⚠️ Timed out"
        desc = _PERSONA_DESC.get(trace.persona_slug, "")
        lines.append(
            f"| **{_persona_name(trace.persona_slug)}** "
            f"| {desc} "
            f"| {status} "
            f"| {len(trace.bugs)} "
            f"| {len(trace.observations)} |"
        )
    lines += ["", "---", ""]

    # ── Bugs section ─────────────────────────────────────────────────────────
    if all_bugs:
        all_bugs.sort(key=lambda x: x[0].severity, reverse=True)

        lines += [
            "## Bugs Found",
            "",
            "> A **bug** is something that is clearly broken. It needs to be fixed.",
            "",
        ]

        for i, (bug, persona) in enumerate(all_bugs, 1):
            badge   = _sev_badge(bug.severity)
            cat_str = _CAT_LABELS.get("bug", "Bug")

            lines += [
                f"### Bug {i}: {_clean(bug.title)}",
                "",
                f"| | |",
                f"| --- | --- |",
                f"| **Priority** | {badge} |",
                f"| **Found by** | {_persona_name(persona)} |",
                "",
                f"**What should happen:**  ",
                f"{_clean(bug.expected)}",
                "",
                f"**What actually happens:**  ",
                f"{_clean(bug.actual)}",
                "",
                "**Steps to reproduce this bug:**",
                "",
            ]

            for j, step in enumerate(bug.repro_steps, 1):
                clean_step = _clean_step(step)
                if clean_step:
                    lines.append(f"{j}. {clean_step}")

            shot = _screenshot_md(bug.screenshot_path, result.run_dir)
            if shot:
                lines.append(shot)

            lines += ["", "---", ""]

    else:
        lines += [
            "## Bugs Found",
            "",
            "✅ No bugs were found during this test run.",
            "",
            "---",
            "",
        ]

    # ── Observations section ─────────────────────────────────────────────────
    all_obs = [(o, t.persona_slug) for t in result.traces for o in t.observations]
    if all_obs:
        all_obs.sort(key=lambda x: x[0].severity, reverse=True)

        lines += [
            "## Improvement Suggestions",
            "",
            "> These are not critical bugs, but fixing them will make the site easier and "
            "more pleasant to use — especially for users with disabilities or on mobile devices.",
            "",
        ]

        for obs, persona in all_obs:
            cat_icon  = _CAT_EMOJI.get(obs.category, "📌")
            cat_label = _CAT_LABELS.get(obs.category, obs.category.title())
            badge     = _sev_badge(obs.severity)

            lines += [
                f"- {cat_icon} **{cat_label}** — {badge}  ",
                f"  {_clean(obs.description)}  ",
                f"  *(Noticed by: {_persona_name(persona)})*",
            ]
            shot = _screenshot_md(obs.screenshot_path, result.run_dir)
            if shot:
                lines.append(shot)

        lines.append("")
        lines += ["", "---", ""]

    # ── Per-persona session narratives ───────────────────────────────────────
    lines += [
        "## What Each Tester Found",
        "",
        "A plain-English summary of each tester's session.",
        "",
    ]

    for trace in result.traces:
        bug_count = len(trace.bugs)
        obs_count = len(trace.observations)
        summary   = _clean_summary(trace.summary) if trace.summary else ""

        # Build a narrative from the bugs/obs if no summary
        if not summary:
            if bug_count == 0 and obs_count == 0:
                summary = "This tester did not find any issues."
            else:
                parts = []
                if bug_count:
                    parts.append(f"found **{bug_count} bug{'s' if bug_count != 1 else ''}**")
                if obs_count:
                    parts.append(f"noted **{obs_count} suggestion{'s' if obs_count != 1 else ''}**")
                summary = "This tester " + " and ".join(parts) + "."

        lines += [
            f"### {_persona_name(trace.persona_slug)}",
            "",
            summary,
            "",
        ]

        # List bug titles inline
        if trace.bugs:
            for bug in trace.bugs:
                badge = _sev_badge(bug.severity)
                lines.append(f"- {badge} — {_clean(bug.title)}")
            lines.append("")

    # ── Footer ───────────────────────────────────────────────────────────────
    lines += [
        "---",
        "",
        "*Generated by [Swarm Tester](https://github.com/swarm-tester/swarm-tester) — AI-powered UI testing*",
    ]

    return "\n".join(lines)


def write_report(result: RunResult) -> Path:
    """Generate and write report.md (and report.pdf) into the run directory."""
    content = generate_report(result)
    report_path = result.run_dir / "report.md"
    report_path.write_text(content, encoding="utf-8")

    try:
        from swarm.pdf_report import write_pdf
        write_pdf(result)
    except Exception as _pdf_err:
        import logging as _logging
        _logging.getLogger(__name__).warning("PDF generation failed: %s", _pdf_err, exc_info=True)

    return report_path
