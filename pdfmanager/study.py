# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Study & Research Mode: Highlights & PDF pages -> Anki Flashcards & Study Guides.

100% offline. Extracts PDF highlights, sticky notes, definitions, and key factual
sentences into Anki-importable `.tsv` / `.csv` flashcards or formatted `.md` / `.pdf`
Study Guides, with optional local-LLM Q&A refinement.
"""
from __future__ import annotations

import csv
import html as _html
import logging
import re
from pathlib import Path

from pdfmanager import comments, core, pageranges

_LOG = logging.getLogger("zpdf")

_DEF_RE = re.compile(
    r"^(?P<term>[A-Z][A-Za-z0-9 /\-]{2,48}?)\s+"
    r"(?:is defined as|refers to|means|is a|is an|are)\s+"
    r"(?P<body>.{18,280})$"
)
_COLON_DEF_RE = re.compile(
    r"^(?P<term>[A-Z][A-Za-z0-9 /\-]{2,42}):\s+(?P<body>.{18,280})$"
)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
_CLOZE_NUM_RE = re.compile(r"\b(\d+(?:[.,]\d+)?(?:\s*%|\s*(?:days|years|months|mg|kg|km|MB|GB|Hz|V|W|USD|EUR|GBP))?|\$\d[\d,.]*)\b")
_CLOZE_TERM_RE = re.compile(r"\b([A-Z][a-z]{3,}(?:\s+[A-Z][a-z]{3,}){0,2})\b")


def _clean_line(text: str) -> str:
    return " ".join(str(text or "").split()).strip()


def _slug_tag(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "study").strip()).strip("_")
    return s[:40] or "zpdf_study"


def _make_cloze(sentence: str) -> tuple[str, str] | None:
    """Turn a factual sentence into a (cloze_front, answer_back) pair."""
    m = _CLOZE_NUM_RE.search(sentence)
    if m and len(m.group(0)) >= 2:
        target = m.group(0)
        front = sentence[:m.start()] + "{{c1::" + target + "}}" + sentence[m.end():]
        return front, target
    # Look for a capitalized key phrase not at index 0
    for m2 in _CLOZE_TERM_RE.finditer(sentence):
        if m2.start() > 4:
            target = m2.group(0)
            front = sentence[:m2.start()] + "{{c1::" + target + "}}" + sentence[m2.end():]
            return front, target
    return None


def _cards_from_ai(text_blocks: list[tuple[int, str]], max_cards: int, model: str | None) -> list[dict]:
    """Ask the configured local LLM to synthesize concise Q&A flashcards."""
    from pdfmanager import assistant

    joined = "\n\n".join(f"[Page {p}] {t}" for p, t in text_blocks)[:10000]
    if not joined.strip():
        return []
    prompt = (
        f"Create up to {min(max_cards, 25)} concise study flashcards from the excerpt below.\n"
        "Format each card strictly as two lines:\n"
        "Q: <clear question>\n"
        "A: <concise, accurate answer>\n"
        "Do not add extra commentary.\n\n"
        f"{joined}"
    )
    reply, _used_model = assistant._chat(
        [
            {"role": "system", "content": "You are a precise study tutor creating Anki flashcards."},
            {"role": "user", "content": prompt},
        ],
        model=model,
    )
    cards = []
    cur_q = None
    for raw_line in str(reply or "").splitlines():
        line = raw_line.strip()
        if line.startswith(("Q:", "Question:")):
            cur_q = line.split(":", 1)[1].strip()
        elif line.startswith(("A:", "Answer:")) and cur_q:
            ans = line.split(":", 1)[1].strip()
            if cur_q and ans:
                cards.append({"front": cur_q, "back": ans, "page": text_blocks[0][0], "kind": "ai"})
            cur_q = None
            if len(cards) >= max_cards:
                break
    return cards


def generate_flashcards(
    pdf_path,
    *,
    pages: str | None = None,
    password: str | None = None,
    max_cards: int = 40,
    use_ai: bool = False,
    model: str | None = None,
) -> dict:
    """Generate study flashcards from PDF highlights, notes, and page text."""
    src = Path(pdf_path)
    reader = core.open_pdf(src, password)
    total_pages = len(reader.pages)
    if pages and str(pages).strip():
        selected = pageranges.parse_page_ranges(str(pages), total_pages)
    else:
        selected = list(range(1, min(total_pages, 40) + 1))
    selected_set = set(selected)

    base_tag = _slug_tag(src.stem)
    cards: list[dict] = []
    seen_fronts: set[str] = set()

    def _add(front: str, back: str, page: int, kind: str) -> bool:
        f = _clean_line(front)
        b = _clean_line(back)
        if len(f) < 6 or len(b) < 2:
            return False
        key = f.lower()
        if key in seen_fronts:
            return False
        seen_fronts.add(key)
        cards.append({
            "front": f,
            "back": b,
            "page": int(page),
            "kind": kind,
            "tags": [base_tag, f"page_{page}", kind],
        })
        return len(cards) >= max_cards

    # 1. Highlights & annotations first (highest signal!)
    highlight_count = 0
    ai_blocks: list[tuple[int, str]] = []
    try:
        found = comments.collect(src, password=password)
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("study.comments.collect %s: %s", src, exc)
        found = []

    for item in found:
        pg = int(item.get("page") or 1)
        if pg not in selected_set:
            continue
        marked = _clean_line(item.get("marked") or "")
        note = _clean_line(item.get("text") or "")
        if marked and note:
            highlight_count += 1
            ai_blocks.append((pg, f"Highlight: {marked} | Note: {note}"))
            if _add(f"{note} (p. {pg})", marked, pg, "highlight"):
                break
        elif marked:
            highlight_count += 1
            ai_blocks.append((pg, marked))
            cloze = _make_cloze(marked)
            if cloze:
                if _add(f"{cloze[0]} (p. {pg})", cloze[1], pg, "cloze"):
                    break
            elif _add(f"Key highlight (p. {pg}): {marked[:90]}…", marked, pg, "highlight"):
                break
        elif note and len(note) >= 15:
            highlight_count += 1
            ai_blocks.append((pg, note))
            if _add(f"Study note (p. {pg})", note, pg, "note"):
                break

    # 2. Extract page text for definitions / cloze / optional AI
    for pg in selected:
        try:
            raw_txt = reader.pages[pg - 1].extract_text() or ""
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("study.extract_text p%d: %s", pg, exc)
            continue
        clean_txt = _clean_line(raw_txt)
        if not clean_txt:
            continue
        if len(ai_blocks) < 16:
            ai_blocks.append((pg, clean_txt[:1200]))
        if len(cards) >= max_cards:
            continue

        # Check line-level colon definitions first
        for line in raw_txt.splitlines():
            ln = _clean_line(line)
            m_col = _COLON_DEF_RE.match(ln)
            if m_col:
                if _add(f"What is {m_col.group('term')}? (p. {pg})", m_col.group("body"), pg, "definition"):
                    break
        if len(cards) >= max_cards:
            continue

        # Sentence-level definitions & cloze cards
        for sent in _SENT_SPLIT_RE.split(clean_txt):
            s = _clean_line(sent)
            if len(s) < 28 or len(s) > 320:
                continue
            m_def = _DEF_RE.match(s)
            if m_def:
                if _add(f"Define: {m_def.group('term')} (p. {pg})", s, pg, "definition"):
                    break
                continue
            cloze = _make_cloze(s)
            if cloze:
                if _add(f"{cloze[0]} (p. {pg})", f"{cloze[1]} — {s}", pg, "cloze"):
                    break

    # 3. Optional local LLM Q&A refinement
    used_ai = False
    if use_ai and ai_blocks:
        try:
            ai_cards = _cards_from_ai(ai_blocks, max_cards=max_cards, model=model)
            if ai_cards:
                used_ai = True
                for c in ai_cards:
                    c["tags"] = [base_tag, f"page_{c['page']}", "ai"]
                # Put AI cards first while keeping highlight cards
                hl_cards = [c for c in cards if c["kind"] in ("highlight", "note")]
                cards = (hl_cards + ai_cards)[:max_cards]
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("study.use_ai fallback: %s", exc)

    return {
        "source": src.name,
        "total_pages": total_pages,
        "scanned_pages": len(selected),
        "highlights_used": highlight_count,
        "used_ai": used_ai,
        "cards": cards[:max_cards],
    }


def export_anki_tsv(deck: dict, out_path) -> Path:
    """Write an Anki 2.1+ UTF-8 tab-separated deck (.tsv) with import directives."""
    out = Path(out_path)
    lines = [
        "#separator:tab",
        "#html:false",
        "#tags column:3",
    ]
    for card in deck.get("cards") or ():
        front = _clean_line(card.get("front") or "").replace("\t", " ")
        back = _clean_line(card.get("back") or "").replace("\t", " ")
        tags = " ".join(card.get("tags") or ())
        lines.append(f"{front}\t{back}\t{tags}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def export_anki_csv(deck: dict, out_path) -> Path:
    """Write a standard CSV flashcard deck (Front, Back, Page, Kind, Tags)."""
    out = Path(out_path)
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Front", "Back", "Page", "Kind", "Tags"])
        for card in deck.get("cards") or ():
            writer.writerow([
                _clean_line(card.get("front") or ""),
                _clean_line(card.get("back") or ""),
                card.get("page", ""),
                card.get("kind", ""),
                " ".join(card.get("tags") or ()),
            ])
    return out


def export_study_guide_md(deck: dict, out_path) -> Path:
    """Write a structured Markdown Study Guide grouped by page."""
    out = Path(out_path)
    cards = deck.get("cards") or []
    lines = [
        f"# Study Guide: {deck.get('source', 'Document')}",
        "",
        f"- **Cards generated:** {len(cards)}",
        f"- **Pages covered:** {deck.get('scanned_pages', 0)} of {deck.get('total_pages', 0)}",
        f"- **Highlights & notes used:** {deck.get('highlights_used', 0)}",
        "",
    ]
    if not cards:
        lines.append("_No study cards could be extracted from the selected pages._")
    else:
        by_page: dict[int, list[dict]] = {}
        for c in cards:
            by_page.setdefault(int(c.get("page") or 1), []).append(c)
        for pg in sorted(by_page):
            lines.append(f"## Page {pg}")
            lines.append("")
            for i, c in enumerate(by_page[pg], 1):
                lines.append(f"**{i}. {c['front']}**")
                lines.append(f"> {c['back']}")
                lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def export_study_guide_pdf(deck: dict, out_path) -> Path:
    """Render a clean ReportLab Study Guide PDF."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    out = Path(out_path)
    doc = SimpleDocTemplate(
        str(out),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=f"Study Guide - {deck.get('source', 'Document')}",
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("StudyTitle", parent=styles["Heading1"], fontSize=16, spaceAfter=8)
    h2_st = ParagraphStyle("StudyH2", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#1d4ed8"), spaceBefore=10, spaceAfter=4)
    q_st = ParagraphStyle("StudyQ", parent=styles["BodyText"], fontSize=10.5, leading=14, spaceBefore=4, spaceAfter=2)
    a_st = ParagraphStyle("StudyA", parent=styles["BodyText"], fontSize=9.8, leading=13.5, leftIndent=14, textColor=colors.HexColor("#374151"), spaceAfter=6)

    cards = deck.get("cards") or []
    story = [
        Paragraph(_html.escape(f"Study Guide: {deck.get('source', 'Document')}"), title_st),
        Spacer(1, 4),
    ]
    tbl = Table(
        [
            ["Cards", "Pages Covered", "Highlights Used", "AI Assisted"],
            [
                str(len(cards)),
                f"{deck.get('scanned_pages', 0)} / {deck.get('total_pages', 0)}",
                str(deck.get("highlights_used", 0)),
                "Yes" if deck.get("used_ai") else "Offline Rules",
            ],
        ],
        colWidths=[1.4 * inch, 1.8 * inch, 1.8 * inch, 1.8 * inch],
    )
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([tbl, Spacer(1, 10)])

    if not cards:
        story.append(Paragraph("No study cards could be extracted from the selected pages.", a_st))
    else:
        by_page: dict[int, list[dict]] = {}
        for c in cards:
            by_page.setdefault(int(c.get("page") or 1), []).append(c)
        for pg in sorted(by_page):
            story.append(Paragraph(f"Page {pg}", h2_st))
            for i, c in enumerate(by_page[pg], 1):
                story.append(Paragraph(f"<b>{i}.</b> {_html.escape(c['front'])}", q_st))
                story.append(Paragraph(_html.escape(c["back"]), a_st))

    doc.build(story)
    return out


def export_study(
    pdf_path,
    out_path,
    *,
    fmt: str = "tsv",
    pages: str | None = None,
    password: str | None = None,
    max_cards: int = 40,
    use_ai: bool = False,
    model: str | None = None,
) -> dict:
    """End-to-end helper: generate flashcards and write to tsv, csv, md, or pdf."""
    deck = generate_flashcards(
        pdf_path,
        pages=pages,
        password=password,
        max_cards=max_cards,
        use_ai=use_ai,
        model=model,
    )
    f = str(fmt or "tsv").strip().lower().lstrip(".")
    if f == "csv":
        export_anki_csv(deck, out_path)
    elif f in ("md", "markdown"):
        export_study_guide_md(deck, out_path)
    elif f == "pdf":
        export_study_guide_pdf(deck, out_path)
    else:
        export_anki_tsv(deck, out_path)
    return deck
