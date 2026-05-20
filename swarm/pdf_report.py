"""PDF report generator for swarm test runs.

Produces a professionally formatted PDF with:
- Cover page: run metadata and summary statistics
- Bugs section: sorted by severity (Critical → High → Medium → Low),
  each with title, severity badge, persona, expected vs actual, repro steps
- Observations section: grouped by persona, sorted by severity
- Session summaries per persona
"""

from __future__ import annotations

import datetime
import io
import re
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.colors import HexColor, white, black
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
    PageBreak,
    KeepTogether,
    Image,
)
from swarm.orchestrator import RunResult
from swarm.trace import BugReport, Observation


# ── Colour palette ────────────────────────────────────────────────────────────

_BRAND   = HexColor("#6c8bff")   # accent blue
_DARK    = HexColor("#0f1117")   # near-black (for headings)
_SURFACE = HexColor("#f8fafc")   # light background bands
_BORDER  = HexColor("#e2e8f0")   # light grey border
_MUTED   = HexColor("#64748b")   # muted text

_SEV_COLORS: dict[int, HexColor] = {
    5: HexColor("#ef4444"),  # Critical – red
    4: HexColor("#f97316"),  # High     – orange
    3: HexColor("#f59e0b"),  # Medium   – amber
    2: HexColor("#84cc16"),  # Low-Med  – green
    1: HexColor("#94a3b8"),  # Low      – slate
}

# Plain hex strings for embedding in reportlab markup (avoids hexval() quirks)
_SEV_HEX: dict[int, str] = {
    5: "#ef4444",
    4: "#f97316",
    3: "#f59e0b",
    2: "#84cc16",
    1: "#94a3b8",
}
_SEV_LABELS: dict[int, str] = {
    5: "Critical",
    4: "High",
    3: "Medium",
    2: "Low-Medium",
    1: "Low",
}
_CAT_LABELS: dict[str, str] = {
    "bug": "Bug",
    "ux": "UX",
    "a11y": "Accessibility",
    "perf": "Performance",
    "security": "Security",
}

PAGE_W, PAGE_H = A4
MARGIN = 20 * mm


# ── Text sanitiser ────────────────────────────────────────────────────────────

_VALID_RL_TAGS = re.compile(
    r"</?(?:b|i|u|br|font|super|sub|strike|underline|para|seq|a|link)(?:\s[^>]*)?>",
    re.IGNORECASE,
)


def _sanitize(text: str) -> str:
    """Strip unsupported HTML from LLM-generated text before passing to ReportLab.

    ReportLab's Paragraph XML parser only understands a small tag subset.
    LLM output frequently contains ``<span class="...">``, ``<code>``, ``<p>``,
    or even full HTML structures that make ReportLab raise a ValueError.

    Strategy:
    1. Unwrap ``<para>`` wrappers that LLMs sometimes add.
    2. Remove any tag that is NOT one of ReportLab's accepted tags.
    3. Fix bare ``&`` characters that are not already part of an HTML entity.
    4. Normalise angle brackets in code-like snippets so they don't look like tags.
    """
    if not text:
        return ""

    # Unwrap <para>…</para> and <p>…</p> wrappers added by some LLMs
    text = re.sub(r"</?(?:para|p|div|section|article)(?:\s[^>]*)?>", " ", text, flags=re.IGNORECASE)

    # Strip HTML tags that ReportLab doesn't understand
    # (anything with unsupported tag names or attributes like class=, id=, style=)
    def _strip_tag(m: re.Match) -> str:
        tag = m.group(0)
        # Keep it only if it looks like a simple valid ReportLab tag
        if _VALID_RL_TAGS.fullmatch(tag):
            # Also reject if it carries a class= or id= attribute
            if re.search(r'\b(?:class|id|style|data-)\s*=', tag, re.IGNORECASE):
                return ""
            return tag
        return ""

    text = re.sub(r"<[^>]+>", _strip_tag, text)

    # Fix bare ampersands (not part of &entity;) which also break ReportLab's parser
    text = re.sub(r"&(?!(?:[a-zA-Z]+|#\d+);)", "&amp;", text)

    return text.strip()


# ── Style helpers ─────────────────────────────────────────────────────────────

def _make_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    styles: dict[str, ParagraphStyle] = {}

    styles["title"] = ParagraphStyle(
        "title",
        fontSize=24,
        fontName="Helvetica-Bold",
        textColor=white,
        leading=30,
        spaceAfter=0,
    )
    styles["subtitle"] = ParagraphStyle(
        "subtitle",
        fontSize=11,
        fontName="Helvetica",
        textColor=HexColor("#c7d2fe"),
        leading=16,
        spaceAfter=0,
    )
    styles["section"] = ParagraphStyle(
        "section",
        fontSize=16,
        fontName="Helvetica-Bold",
        textColor=_BRAND,
        spaceBefore=6 * mm,
        spaceAfter=3 * mm,
        borderPad=(0, 0, 2 * mm, 0),
    )
    styles["subsection"] = ParagraphStyle(
        "subsection",
        fontSize=12,
        fontName="Helvetica-Bold",
        textColor=_DARK,
        spaceBefore=4 * mm,
        spaceAfter=2 * mm,
    )
    styles["body"] = ParagraphStyle(
        "body",
        fontSize=10,
        fontName="Helvetica",
        textColor=_DARK,
        leading=14,
        spaceAfter=1.5 * mm,
    )
    styles["body_muted"] = ParagraphStyle(
        "body_muted",
        fontSize=10,
        fontName="Helvetica",
        textColor=_MUTED,
        leading=14,
        spaceAfter=1 * mm,
    )
    styles["label"] = ParagraphStyle(
        "label",
        fontSize=9,
        fontName="Helvetica-Bold",
        textColor=_MUTED,
        spaceAfter=1 * mm,
    )
    styles["step"] = ParagraphStyle(
        "step",
        fontSize=10,
        fontName="Helvetica",
        textColor=_DARK,
        leading=14,
        leftIndent=4 * mm,
        spaceAfter=1 * mm,
    )
    styles["code"] = ParagraphStyle(
        "code",
        fontSize=9,
        fontName="Courier",
        textColor=_MUTED,
        leading=13,
        spaceAfter=1 * mm,
    )
    return styles


def _sev_label(n: int) -> str:
    return _SEV_LABELS.get(n, f"S{n}")


def _sev_color(n: int) -> HexColor:
    return _SEV_COLORS.get(n, _MUTED)


def _severity_badge_table(severity: int, st: dict[str, ParagraphStyle]) -> Table:
    """Return a coloured severity badge as a single-cell Table flowable."""
    label = f"{_sev_label(severity)}  (S{severity})"
    col = _sev_color(severity)
    cell = Paragraph(
        f'<font color="white"><b>{label}</b></font>',
        ParagraphStyle("badge", fontSize=9, fontName="Helvetica-Bold", textColor=white),
    )
    t = Table([[cell]], colWidths=[35 * mm], rowHeights=[6 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), col),
        ("ROUNDEDCORNERS", [3]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _screenshot_image(path: str | None, max_width: float = None) -> Image | None:
    """Return a reportlab Image flowable for the given path, or None if unavailable."""
    if not path:
        return None
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    try:
        max_w = max_width or (PAGE_W - 2 * MARGIN)
        max_h = 70 * mm
        img = Image(str(p))
        # Scale to fit while preserving aspect ratio
        iw, ih = img.imageWidth, img.imageHeight
        scale = min(max_w / iw, max_h / ih, 1.0)
        img.drawWidth  = iw * scale
        img.drawHeight = ih * scale
        return img
    except Exception:
        return None


def _hr(color: HexColor = _BORDER) -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.5, color=color, spaceAfter=3 * mm, spaceBefore=2 * mm)


# ── Section builders ──────────────────────────────────────────────────────────

def _build_cover(result: RunResult, st: dict[str, ParagraphStyle]) -> list:
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    total_bugs = result.total_bugs
    total_obs  = result.total_observations

    story = []
    story.append(Spacer(1, 6 * mm))

    # Header banner — title + subtitle in one coloured block, no overlap possible
    header_content = [
        [Paragraph("Swarm Test Report", st["title"])],
        [Paragraph("Automated UI Testing via AI Agent Swarm", st["subtitle"])],
    ]
    banner = Table(header_content, colWidths=[PAGE_W - 2 * MARGIN])
    banner.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), _BRAND),
        ("LEFTPADDING",   (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ("TOPPADDING",    (0, 0), (0, 0),   8),
        ("BOTTOMPADDING", (0, 0), (0, 0),   2),
        ("TOPPADDING",    (0, 1), (0, 1),   2),
        ("BOTTOMPADDING", (0, 1), (0, 1),   8),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(banner)
    story.append(Spacer(1, 5 * mm))

    # Metadata grid
    meta_rows = [
        ["Target URL", result.target_url],
        ["Run ID",     result.run_id],
        ["Generated",  now],
        ["Agents",     str(len(result.traces))],
    ]
    meta_table = Table(
        [[Paragraph(f"<b>{k}</b>", st["label"]), Paragraph(v, st["body"])] for k, v in meta_rows],
        colWidths=[35 * mm, PAGE_W - 2 * MARGIN - 35 * mm],
        hAlign="LEFT",
    )
    meta_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [_SURFACE, white]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 6 * mm))

    # Stats boxes
    stats = [
        ("Total Bugs",         str(total_bugs),    _SEV_HEX[4]),
        ("Total Observations", str(total_obs),      "#6c8bff"),
        ("Agents Run",         str(len(result.traces)), "#64748b"),
    ]

    col_w = (PAGE_W - 2 * MARGIN) / 3
    val_style  = ParagraphStyle("statval", fontSize=26, fontName="Helvetica-Bold",
                                alignment=TA_CENTER, leading=30, spaceAfter=2)
    lbl_style  = ParagraphStyle("statlbl", fontSize=9, fontName="Helvetica",
                                textColor=_MUTED, alignment=TA_CENTER, leading=12)

    # Two-row table: row 0 = values, row 1 = labels
    val_row = [Paragraph(f'<font color="{c}"><b>{v}</b></font>', val_style)
               for _, v, c in stats]
    lbl_row = [Paragraph(lbl, lbl_style) for lbl, _, _ in stats]

    stat_table = Table([val_row, lbl_row], colWidths=[col_w] * 3,
                       rowHeights=[14 * mm, 8 * mm])
    stat_table.setStyle(TableStyle([
        ("BOX",          (0, 0), (-1, -1), 0.5, _BORDER),
        ("INNERGRID",    (0, 0), (-1, -1), 0.5, _BORDER),
        ("BACKGROUND",   (0, 0), (-1, -1), _SURFACE),
        ("VALIGN",       (0, 0), (2, 0),   "BOTTOM"),
        ("VALIGN",       (0, 1), (2, 1),   "TOP"),
        ("ALIGN",        (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING",   (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 4),
    ]))
    story.append(stat_table)
    story.append(Spacer(1, 6 * mm))

    # Summary table per persona
    story.append(Paragraph("Agent Summary", st["section"]))
    headers = ["Persona", "Status", "Bugs", "Obs.", "Steps"]
    rows = [headers]
    for trace in result.traces:
        status = "Done" if trace.finished else "Incomplete"
        steps = len([e for e in trace.events if e.kind not in ("snapshot", "error")])
        rows.append([
            trace.persona_slug.replace("_", " ").title(),
            status,
            str(len(trace.bugs)),
            str(len(trace.observations)),
            str(steps),
        ])

    col_w_list = [60 * mm, 28 * mm, 18 * mm, 18 * mm, 18 * mm]
    summary_table = Table(rows, colWidths=col_w_list, hAlign="LEFT")
    summary_table.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0),   _DARK),
        ("TEXTCOLOR",    (0, 0), (-1, 0),   white),
        ("FONTNAME",     (0, 0), (-1, 0),   "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0),   10),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [_SURFACE, white]),
        ("FONTSIZE",     (0, 1), (-1, -1),  9),
        ("ALIGN",        (1, 0), (-1, -1),  "CENTER"),
        ("VALIGN",       (0, 0), (-1, -1),  "MIDDLE"),
        ("TOPPADDING",   (0, 0), (-1, -1),  4),
        ("BOTTOMPADDING",(0, 0), (-1, -1),  4),
        ("LEFTPADDING",  (0, 0), (-1, -1),  5),
        ("RIGHTPADDING", (0, 0), (-1, -1),  5),
        ("BOX",          (0, 0), (-1, -1),  0.5, _BORDER),
        ("INNERGRID",    (0, 0), (-1, -1),  0.5, _BORDER),
    ]))
    story.append(summary_table)
    return story


def _build_bugs(all_bugs: list[tuple[BugReport, str]], st: dict[str, ParagraphStyle]) -> list:
    if not all_bugs:
        return []

    story: list = [PageBreak(), Paragraph("Bugs Found", st["section"])]

    # Group by severity label for visual separation
    by_group: dict[str, list[tuple[BugReport, str]]] = {
        "Critical": [],
        "High": [],
        "Medium": [],
        "Low": [],
    }
    for bug, persona in all_bugs:
        if bug.severity >= 5:
            by_group["Critical"].append((bug, persona))
        elif bug.severity == 4:
            by_group["High"].append((bug, persona))
        elif bug.severity == 3:
            by_group["Medium"].append((bug, persona))
        else:
            by_group["Low"].append((bug, persona))

    global_idx = 1
    for group_name, group_bugs in by_group.items():
        if not group_bugs:
            continue

        # Group header
        sev_num = {"Critical": 5, "High": 4, "Medium": 3, "Low": 2}[group_name]
        story.append(
            Paragraph(
                f'<font color="{_SEV_HEX[sev_num]}">'
                f'{group_name} Priority — {len(group_bugs)} bug{"s" if len(group_bugs) != 1 else ""}'
                f'</font>',
                st["subsection"],
            )
        )
        story.append(_hr(_sev_color(sev_num)))

        for bug, persona in group_bugs:
            block: list = []

            # Bug title bar (coloured left border via table)
            title_text = Paragraph(
                f"<b>{global_idx}. {_sanitize(bug.title)}</b>",
                ParagraphStyle("bugtitle", fontSize=11, fontName="Helvetica-Bold", textColor=_DARK),
            )
            title_tbl = Table(
                [[title_text]],
                colWidths=[PAGE_W - 2 * MARGIN],
                hAlign="LEFT",
            )
            title_tbl.setStyle(TableStyle([
                ("BACKGROUND",    (0, 0), (-1, -1), _SURFACE),
                ("LINEAFTER",     (0, 0), (0, -1),  0, _SURFACE),
                ("LINEBEFORE",    (0, 0), (0, -1),  4, _sev_color(bug.severity)),
                ("TOPPADDING",    (0, 0), (-1, -1),  4),
                ("BOTTOMPADDING", (0, 0), (-1, -1),  4),
                ("LEFTPADDING",   (0, 0), (-1, -1),  8),
                ("RIGHTPADDING",  (0, 0), (-1, -1),  6),
            ]))
            block.append(title_tbl)
            block.append(Spacer(1, 2 * mm))

            # Meta row: severity badge + persona
            badge = _severity_badge_table(bug.severity, st)
            persona_p = Paragraph(
                f"Reported by: <b>{persona.replace('_', ' ').title()}</b>",
                ParagraphStyle("meta", fontSize=9, fontName="Helvetica", textColor=_MUTED),
            )
            meta_row = Table([[badge, persona_p]], colWidths=[38 * mm, PAGE_W - 2 * MARGIN - 38 * mm])
            meta_row.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            block.append(meta_row)
            block.append(Spacer(1, 2 * mm))

            # Expected / Actual
            block.append(Paragraph("<b>Expected:</b>", st["label"]))
            block.append(Paragraph(_sanitize(bug.expected), st["body"]))
            block.append(Paragraph("<b>Actual:</b>", st["label"]))
            block.append(Paragraph(_sanitize(bug.actual), st["body"]))
            block.append(Spacer(1, 1.5 * mm))

            # Repro steps
            if bug.repro_steps:
                block.append(Paragraph("<b>Steps to Reproduce:</b>", st["label"]))
                for step_i, step_text in enumerate(bug.repro_steps, 1):
                    # Strip any leading "N. " the LLM may have already prepended
                    clean = re.sub(r"^\d+[\.\)]\s*", "", step_text.strip())
                    block.append(Paragraph(f"{step_i}.  {_sanitize(clean)}", st["step"]))

            # Screenshot (if captured)
            img = _screenshot_image(bug.screenshot_path)
            if img:
                block.append(Paragraph("<b>Screenshot:</b>", st["label"]))
                block.append(img)
                block.append(Spacer(1, 2 * mm))

            block.append(Spacer(1, 4 * mm))
            story.append(KeepTogether(block))
            global_idx += 1

    return story


def _build_observations(result: RunResult, st: dict[str, ParagraphStyle]) -> list:
    all_obs = [(o, t.persona_slug) for t in result.traces for o in t.observations]
    if not all_obs:
        return []

    story: list = [PageBreak(), Paragraph("Observations", st["section"])]
    story.append(
        Paragraph(
            "Observations are UX, accessibility, performance, and security notes "
            "that are not confirmed bugs but are worth addressing.",
            st["body_muted"],
        )
    )
    story.append(_hr())

    for trace in result.traces:
        if not trace.observations:
            continue
        persona_title = trace.persona_slug.replace("_", " ").title()
        story.append(Paragraph(persona_title, st["subsection"]))

        sorted_obs: list[Observation] = sorted(trace.observations, key=lambda o: o.severity, reverse=True)
        for obs in sorted_obs:
            cat_label = _CAT_LABELS.get(obs.category, obs.category.upper())
            sev_hex   = _SEV_HEX.get(obs.severity, "#f59e0b")
            sev_str   = _sev_label(obs.severity)

            obs_block: list = []
            # Header row: category badge | severity | description
            header_cells = [
                Paragraph(f"<b>{cat_label}</b>",
                          ParagraphStyle("oc", fontSize=9, fontName="Helvetica-Bold")),
                Paragraph(f'<font color="{sev_hex}"><b>{sev_str}</b></font>',
                          ParagraphStyle("os", fontSize=9, fontName="Helvetica-Bold")),
                Paragraph(_sanitize(obs.description), st["body"]),
            ]
            col_w_obs = [28 * mm, 26 * mm, PAGE_W - 2 * MARGIN - 56 * mm]
            row_tbl = Table([header_cells], colWidths=col_w_obs, hAlign="LEFT")
            row_tbl.setStyle(TableStyle([
                ("BACKGROUND",    (0, 0), (-1, -1), _SURFACE),
                ("VALIGN",        (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING",    (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING",   (0, 0), (-1, -1), 5),
                ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
                ("BOX",           (0, 0), (-1, -1), 0.5, _BORDER),
                ("LINEAFTER",     (0, 0), (0, 0),   2, HexColor(sev_hex)),
            ]))
            obs_block.append(row_tbl)

            img = _screenshot_image(obs.screenshot_path, max_width=PAGE_W - 2 * MARGIN - 10 * mm)
            if img:
                obs_block.append(Spacer(1, 1 * mm))
                obs_block.append(img)

            obs_block.append(Spacer(1, 2 * mm))
            story.append(KeepTogether(obs_block))

        story.append(Spacer(1, 4 * mm))

    return story


def _build_summaries(result: RunResult, st: dict[str, ParagraphStyle]) -> list:
    story: list = [PageBreak(), Paragraph("Session Summaries", st["section"])]
    story.append(Paragraph("What each agent found during its testing session.", st["body_muted"]))
    story.append(_hr())

    for trace in result.traces:
        persona_title = trace.persona_slug.replace("_", " ").title()
        summary = _sanitize(trace.summary or "No summary provided.")
        story.append(Paragraph(persona_title, st["subsection"]))
        story.append(Paragraph(summary, st["body"]))
        story.append(Spacer(1, 3 * mm))

    return story


# ── Page footer callback ──────────────────────────────────────────────────────

def _add_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(_MUTED)
    canvas.drawString(MARGIN, 12 * mm, "Generated by swarm-tester")
    canvas.drawRightString(PAGE_W - MARGIN, 12 * mm, f"Page {doc.page}")
    canvas.restoreState()


# ── Public API ────────────────────────────────────────────────────────────────

def generate_pdf_bytes(result: RunResult) -> bytes:
    """Generate a PDF report and return the raw bytes."""
    buf = io.BytesIO()
    st = _make_styles()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=18 * mm,
        title=f"Swarm Test Report — {result.run_id}",
        author="swarm-tester",
    )

    all_bugs: list[tuple[BugReport, str]] = sorted(
        [(b, t.persona_slug) for t in result.traces for b in t.bugs],
        key=lambda x: x[0].severity,
        reverse=True,
    )

    story: list = []
    story += _build_cover(result, st)
    story += _build_bugs(all_bugs, st)
    story += _build_observations(result, st)
    story += _build_summaries(result, st)

    doc.build(story, onFirstPage=_add_footer, onLaterPages=_add_footer)
    return buf.getvalue()


def write_pdf(result: RunResult) -> Path:
    """Generate and write report.pdf into the run directory."""
    pdf_bytes = generate_pdf_bytes(result)
    pdf_path = result.run_dir / "report.pdf"
    pdf_path.write_bytes(pdf_bytes)
    return pdf_path
