# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDF → Markdown (.md), offline.

Builds on ``webpage.flow``'s column-aware reading order, running header/footer
removal, heading/list classification, and ``tables.py`` table extraction so
the Markdown matches ZPDF's flowing HTML structure cleanly.
"""

import os
import re
import tempfile
import urllib.parse
from pathlib import Path

from pdfmanager import core, layout, progress, webpage

_BULLET_OR_NUM = layout.LIST_ITEM


def _yaml_quote(value):
    text = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\t", " ")
    )
    text = re.sub(r"[\x00-\x1f\x7f]", "", text)
    return f'"{text}"'


def _escape_table_cell(text):
    text = " ".join((text or "").replace("\r", "\n").split("\n")).strip()
    return text.replace("|", "\\|")


def _wrap_code(text):
    if "`" not in text:
        return f"`{text}`"
    fence = "``"
    while fence in text:
        fence += "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _format_run(text, bold, italic, mono, heading=False):
    if not text:
        return ""
    if not mono:
        text = re.sub(r"[ \t]+", " ", text)
    lead = len(text) - len(text.lstrip(" "))
    trail = len(text) - len(text.rstrip(" "))
    core_text = text[lead: len(text) - trail if trail else len(text)]
    if not core_text:
        return text
    if mono:
        styled = _wrap_code(core_text)
    else:
        use_bold = bold and not heading
        if use_bold and italic:
            styled = f"***{core_text}***"
        elif use_bold:
            styled = f"**{core_text}**"
        elif italic:
            styled = f"*{core_text}*"
        else:
            styled = core_text
    return (" " * lead) + styled + (" " * trail)


_MONO_HINTS = ("courier", "mono", "consolas", "menlo", "inconsolata", "code", "fixed")


def _is_mono(ch):
    fam = (getattr(ch, "family", None) or "").lower()
    return any(hint in fam for hint in _MONO_HINTS)


def _format_md_url(uri):
    """Validate and safely format a URL for Markdown [text](url)."""
    safe = webpage._safe_uri(uri)
    if not safe:
        return None
    if any(c in safe for c in (" ", "(", ")", "<", ">")):
        return f"<{safe.replace('<', '%3C').replace('>', '%3E')}>"
    return safe


def _format_segments(segments, links=None, heading=False):
    """Render ``[(text, layout.Char)]`` to inline Markdown, grouping adjacent
    segments with the same style or link target."""
    if not segments:
        return ""
    links = links or ()

    # Group contiguous segments by link target first so a multi-style link
    # becomes one [styled text](url) rather than separate links per word.
    link_groups = []
    for text, ch in segments:
        if not text:
            continue
        idx = getattr(ch, "link", None)
        uri = None
        if idx is not None and 0 <= idx < len(links):
            uri = links[idx].get("uri")
        if link_groups and link_groups[-1][0] == uri:
            link_groups[-1][1].append((text, ch))
        else:
            link_groups.append((uri, [(text, ch)]))

    parts = []
    for uri, group in link_groups:
        # Merge runs with identical (bold, italic, mono) inside the group.
        runs = []
        for text, ch in group:
            style = (bool(ch.bold), bool(ch.italic), _is_mono(ch))
            if runs and runs[-1][1] == style:
                runs[-1][0] += text
            else:
                runs.append([text, style])
        rendered = "".join(_format_run(t, *style, heading=heading) for t, style in runs)
        md_url = _format_md_url(uri) if uri else None
        if md_url and rendered.strip():
            lead = len(rendered) - len(rendered.lstrip(" "))
            trail = len(rendered) - len(rendered.rstrip(" "))
            inner = rendered[lead: len(rendered) - trail if trail else len(rendered)]
            rendered = (" " * lead) + f"[{inner}]({md_url})" + (" " * trail)
        parts.append(rendered)

    return "".join(parts).strip()


def _is_code_block(segments):
    non_space = [(t, c) for t, c in segments if t.strip()]
    if not non_space:
        return False
    return all(_is_mono(c) for _, c in non_space) and len("".join(t for t, _ in non_space)) >= 12


def _format_list_item(segments, links):
    raw = "".join(t for t, _ in segments).lstrip()
    m = _BULLET_OR_NUM.match(raw)
    if not m:
        return "ul", f"- {_format_segments(segments, links)}"
    # Strip the marker prefix from segments while preserving inline styles.
    leading_ws = len("".join(t for t, _ in segments)) - len(raw)
    body_segments = webpage._drop_marker(segments, leading_ws + m.end())
    body = _format_segments(body_segments, links)
    if not body:
        return None, ""
    ordered = m.group(1)
    if ordered and ordered.isdigit():
        return "ol", f"{int(ordered)}. {body}"
    if ordered:  # Markdown numbers its lists in figures only: "b)" stays as it is written
        return "ul", f"- {raw[:m.end()].strip()} {body}"
    return "ul", f"- {body}"


def _format_table(rows):
    if not rows:
        return ""
    cols = max(len(r) for r in rows)
    if cols == 0:
        return ""

    def pad(row):
        cells = [_escape_table_cell(c) for c in row]
        if len(cells) < cols:
            cells.extend([""] * (cols - len(cells)))
        return "| " + " | ".join(cells) + " |"

    out = [pad(rows[0]), "| " + " | ".join(["---"] * cols) + " |"]
    for row in rows[1:]:
        out.append(pad(row))
    return "\n".join(out)


def _read_metadata(path, password):
    reader = core.open_pdf(path, password)
    meta = reader.metadata or {}
    return {
        "title": (meta.get("/Title") or "").strip(),
        "creator": (meta.get("/Author") or "").strip(),
        "subject": (meta.get("/Subject") or "").strip(),
    }


def _front_matter_block(source_name, meta, title, page_count):
    doc_title = (meta or {}).get("title") or title
    creator = (meta or {}).get("creator") or ""
    subject = (meta or {}).get("subject") or ""
    lines = ["---", f"title: {_yaml_quote(doc_title)}"]
    if creator:
        lines.append(f"author: {_yaml_quote(creator)}")
    if subject:
        lines.append(f"subject: {_yaml_quote(subject)}")
    lines.append(f"pages: {page_count}")
    lines.append(f"source: {_yaml_quote(source_name)}")
    lines.append("---")
    return "\n".join(lines)


def _render_markdown(source_name, pages_items, title, meta=None, output=None,
                     extract_images=False, page_breaks=False, front_matter=False):
    blocks = []
    stats = {"pages": len(pages_items), "headings": 0, "tables": 0, "images": 0,
             "blocks": 0, "assets_dir": None}

    if front_matter:
        blocks.append(_front_matter_block(source_name, meta, title, len(pages_items)))

    out_path = Path(output) if output is not None else None
    assets_dir = (out_path.parent / f"{out_path.stem}_assets") if (extract_images and out_path) else None
    fig_num = 0

    for page_idx, items in enumerate(pages_items, start=1):
        progress.check()
        page_blocks = []
        list_buf = []
        list_kind = None
        img_on_page = 0

        def flush_list():
            nonlocal list_kind
            if list_buf:
                page_blocks.append("\n".join(list_buf))
                list_buf.clear()
            list_kind = None

        for item in items:
            kind = item["kind"]
            if kind == "heading":
                flush_list()
                level = max(1, min(6, int(item.get("level") or 1)))
                text = _format_segments(item["segments"], item.get("links"), heading=True)
                if text:
                    page_blocks.append(f"{'#' * level} {text}")
                    stats["headings"] += 1
                    stats["blocks"] += 1
            elif kind == "item":
                lkind, line = _format_list_item(item["segments"], item.get("links"))
                if line:
                    if list_kind and list_kind != lkind:
                        flush_list()
                    list_kind = lkind
                    list_buf.append(line)
                    stats["blocks"] += 1
            elif kind == "paragraph":
                flush_list()
                segs = item["segments"]
                if _is_code_block(segs):
                    code = "".join(t for t, _ in segs).strip()
                    if code:
                        fence = "```"
                        while fence in code:
                            fence += "`"
                        page_blocks.append(f"{fence}\n{code}\n{fence}")
                        stats["blocks"] += 1
                else:
                    text = _format_segments(segs, item.get("links"))
                    if text:
                        page_blocks.append(text)
                        stats["blocks"] += 1
            elif kind == "table":
                flush_list()
                tbl = _format_table(item.get("rows") or [])
                if tbl:
                    page_blocks.append(tbl)
                    stats["tables"] += 1
                    stats["blocks"] += 1
            elif kind == "image" and extract_images and assets_dir is not None:
                flush_list()
                if item.get("data"):
                    progress.check()
                    assets_dir.mkdir(parents=True, exist_ok=True)
                    img_on_page += 1
                    fig_num += 1
                    fname = f"page{page_idx}_img{img_on_page}.png"
                    (assets_dir / fname).write_bytes(item["data"])
                    rel = f"{urllib.parse.quote(assets_dir.name)}/{urllib.parse.quote(fname)}"
                    page_blocks.append(f"![Figure {fig_num}]({rel})")
                    stats["images"] += 1
                    stats["blocks"] += 1
                    stats["assets_dir"] = str(assets_dir)

        flush_list()
        if page_blocks:
            if page_breaks and page_idx > 1 and blocks:
                blocks.append(f"<!-- Page {page_idx} -->\n\n---")
            blocks.extend(page_blocks)

    text = "\n\n".join(blocks) + ("\n" if blocks else "")
    stats["textless"] = stats["blocks"] == 0
    return text, stats


def to_markdown_text(path, password=None, pages=None, page_breaks=False, front_matter=False):
    """Convert a PDF to a Markdown string without writing to disk."""
    title, pages_items = webpage.flow(path, password=password, pages=pages, pictures=None)
    meta = _read_metadata(path, password) if front_matter else None
    text, _ = _render_markdown(Path(path).name, pages_items, title, meta=meta,
                               extract_images=False, page_breaks=page_breaks,
                               front_matter=front_matter)
    return text


def pdf_to_markdown(path, output, password=None, pages=None, extract_images=False,
                    page_breaks=False, front_matter=False):
    """Convert ``path`` to a Markdown file at ``output`` (UTF-8).

    When ``extract_images`` is True, page pictures are saved as PNGs in
    ``<output_stem>_assets/`` beside ``output`` and referenced with relative
    Markdown image links.
    """
    out = Path(output)
    if out.is_dir():
        raise core.PdfManagerError(f"{out} is a folder; give the name of the file to write")
    title, pages_items = webpage.flow(path, password=password, pages=pages,
                                       pictures="png" if extract_images else None)
    meta = _read_metadata(path, password) if front_matter else None
    text, stats = _render_markdown(Path(path).name, pages_items, title, meta=meta,
                                   output=out, extract_images=extract_images,
                                   page_breaks=page_breaks, front_matter=front_matter)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".part", dir=out.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, out)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    stats["output"] = str(out)
    return stats


def _format_notes_section(found, *, style="obsidian"):
    """Format PDF highlights & sticky notes as Obsidian callouts or Notion blockquotes."""
    if not found:
        return ""
    lines = ["", "## Highlights & Notes", ""]
    use_callout = str(style or "obsidian").strip().lower() != "notion"
    for item in found:
        pg = item.get("page") or 1
        kind = str(item.get("kind") or "Note").strip()
        author = str(item.get("author") or "").strip()
        marked = " ".join(str(item.get("marked") or "").split()).strip()
        note = " ".join(str(item.get("text") or "").split()).strip()
        if not marked and not note:
            continue
        header = f"Page {pg} · {kind}" + (f" ({author})" if author else "")
        if use_callout:
            callout_type = "quote" if marked else "note"
            lines.append(f"> [!{callout_type}] {header}")
            if marked:
                lines.append(f"> {marked}")
            if note:
                if marked:
                    lines.append(">")
                lines.append(f"> **Note:** {note}")
            lines.append("")
        else:
            lines.append(f"### {header}")
            if marked:
                lines.append(f"> {marked}")
                lines.append("")
            if note:
                lines.append(note)
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def export_knowledge_bundle(
    path,
    output_zip,
    *,
    password=None,
    pages=None,
    include_images=True,
    include_notes=True,
    style="obsidian",
):
    """Export a PDF as a portable Knowledge-Base .zip bundle containing:
    - Clean Markdown with YAML frontmatter (title, author, page count, source)
    - Extracted figures in ``<stem>_assets/`` referenced via relative links
    - PDF highlights & sticky notes appended as Obsidian callouts or Notion quotes
    """
    import tempfile
    import zipfile

    from pdfmanager import comments

    src = Path(path)
    out_zip = Path(output_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    stem = src.stem or "document"

    with tempfile.TemporaryDirectory(prefix="pdfm-kb-") as tmp:
        tmp_dir = Path(tmp)
        md_path = tmp_dir / f"{stem}.md"
        stats = pdf_to_markdown(
            src,
            md_path,
            password=password,
            pages=pages,
            extract_images=bool(include_images),
            page_breaks=True,
            front_matter=True,
        )
        notes_count = 0
        if include_notes:
            try:
                found = comments.collect(src, password=password)
            except Exception:
                found = []
            if found and pages:
                try:
                    from pdfmanager.pageranges import parse_page_ranges

                    total_pgs = len(core.open_pdf(src, password).pages)
                    allowed_pgs = {i + 1 for i in parse_page_ranges(pages, total_pgs)}
                    found = [it for it in found if (it.get("page") or 1) in allowed_pgs]
                except (core.PdfManagerError, ValueError):
                    pass
            if found:
                notes_md = _format_notes_section(found, style=style)
                if notes_md.strip():
                    notes_count = sum(
                        1 for it in found
                        if (it.get("text") or "").strip() or (it.get("quoted") or "").strip()
                    )
                    with md_path.open("a", encoding="utf-8", newline="\n") as f:
                        f.write(notes_md)

        fd, tmp_zip = tempfile.mkstemp(prefix=f".{out_zip.name}.", suffix=".part", dir=out_zip.parent)
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(md_path, arcname=md_path.name)
                assets_dir = tmp_dir / f"{stem}_assets"
                if assets_dir.is_dir():
                    for asset in sorted(assets_dir.iterdir()):
                        if asset.is_file():
                            zf.write(asset, arcname=f"{assets_dir.name}/{asset.name}")
            os.replace(tmp_zip, out_zip)
        except BaseException:
            Path(tmp_zip).unlink(missing_ok=True)
            raise

    stats["notes"] = notes_count
    stats["style"] = str(style or "obsidian").lower()
    stats["output"] = str(out_zip)
    return stats

