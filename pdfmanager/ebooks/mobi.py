# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Pure-Python DRM-free MOBI / PRC / AZW / AZW3 parser."""
from __future__ import annotations

import base64
import html as html_mod
import re
import struct
from pathlib import Path

from pdfmanager import core
from ._common import *  # noqa: F403
from .xhtml import *  # noqa: F403

# ---------------------------------------------------------------------------
# Pure-Python DRM-Free MOBI / PRC / AZW / AZW3 Parser (PalmDB + PalmDOC LZ77 + EXTH)
# ---------------------------------------------------------------------------

def _decompress_palmdoc(data: bytes) -> bytes:
    """Decompress PalmDOC LZ77 record bytes."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        c = data[i]
        i += 1
        if 1 <= c <= 8:
            end = min(n, i + c)
            out.extend(data[i:end])
            i = end
        elif c <= 0x7F:
            out.append(c)
        elif c >= 0xC0:
            out.append(0x20)
            out.append(c ^ 0x80)
        else:
            # 0x80..0xBF: 2-byte back-reference
            if i >= n:
                break
            b2 = data[i]
            i += 1
            pair = (c << 8) | b2
            dist = (pair >> 3) & 0x07FF
            length = (pair & 0x0007) + 3
            if dist == 0:
                continue
            for _ in range(length):
                if dist <= len(out):
                    out.append(out[-dist])
                else:
                    out.append(0x20)
    return bytes(out)


def _strip_mobi_trailing(rec: bytes, flags: int) -> bytes:
    if not flags:
        return rec
    pos = len(rec)
    # Process higher trailing entry bits down to bit 1, then bit 0 (multibyte overlap)
    mask = flags & ~1
    bit = 1 << 1
    while mask and pos > 0:
        if mask & bit:
            end_pos = pos
            size = 0
            shift = 0
            # Read backward varint: final byte (closest to end) has bit 7 set; preceding bytes have bit 7 clear
            first = rec[pos - 1]
            pos -= 1
            size = first & 0x7F
            shift = 7
            if first & 0x80:
                while pos > 0 and shift < 28:
                    b = rec[pos - 1]
                    if b & 0x80:
                        break
                    pos -= 1
                    size |= (b & 0x7F) << shift
                    shift += 7
            if 0 < size <= end_pos:
                pos = end_pos - size
            mask &= ~bit
        bit <<= 1
    if (flags & 1) and pos > 0:
        overlap = rec[pos - 1] & 0x03
        pos = max(0, pos - 1 - overlap)
    return rec[:pos]


def _parse_exth(rec0: bytes, exth_offset: int) -> dict[int, list[bytes]]:
    fields: dict[int, list[bytes]] = {}
    if exth_offset + 12 > len(rec0) or rec0[exth_offset:exth_offset + 4] != b"EXTH":
        return fields
    count = struct.unpack(">I", rec0[exth_offset + 8:exth_offset + 12])[0]
    pos = exth_offset + 12
    for _ in range(min(count, 256)):
        if pos + 8 > len(rec0):
            break
        rtype, rlen = struct.unpack(">II", rec0[pos:pos + 8])
        if rlen < 8 or pos + rlen > len(rec0):
            break
        val = rec0[pos + 8:pos + rlen]
        fields.setdefault(rtype, []).append(val)
        pos += rlen
    return fields


def _read_mobi_container(src: Path) -> dict:
    raw = src.read_bytes()
    if len(raw) < 78:
        raise core.PdfManagerError(f"not a valid MOBI/AZW file: {src.name}")
    pdb_name = raw[:32].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
    num_records = struct.unpack(">H", raw[76:78])[0]
    if num_records < 2 or 78 + num_records * 8 > len(raw):
        raise core.PdfManagerError(f"corrupt PalmDB record table in {src.name}")

    offsets = [struct.unpack(">I", raw[78 + i * 8:82 + i * 8])[0] for i in range(num_records)]
    records: list[bytes] = []
    for i in range(num_records):
        start = offsets[i]
        end = offsets[i + 1] if i + 1 < num_records else len(raw)
        if start > len(raw) or end < start:
            raise core.PdfManagerError(f"invalid record offset in {src.name}")
        records.append(raw[start:end])

    rec0 = records[0]
    if len(rec0) < 16:
        raise core.PdfManagerError(f"truncated PalmDOC header in {src.name}")

    compression = struct.unpack(">H", rec0[0:2])[0]
    text_length = struct.unpack(">I", rec0[4:8])[0]
    text_record_count = struct.unpack(">H", rec0[8:10])[0]
    encryption_type = struct.unpack(">H", rec0[12:14])[0]

    if encryption_type != 0:
        raise core.PdfManagerError(
            "This Kindle/MOBI e-book is DRM-protected and cannot be opened offline."
        )
    if compression not in (1, 2):
        raise core.PdfManagerError(
            "Unsupported MOBI compression (HUFF/CDIC); convert to DRM-free EPUB or PalmDOC MOBI first."
        )

    encoding = "cp1252"
    title = pdb_name or book_stem(src)
    authors: list[str] = []
    publisher = ""
    description = ""
    isbn = ""
    subjects: list[str] = []
    published = ""
    language = ""
    cover_idx: int | None = None
    first_image_idx: int | None = None
    extra_data_flags = 0

    if len(rec0) >= 132 and rec0[16:20] == b"MOBI":
        mobi_len = struct.unpack(">I", rec0[20:24])[0]
        text_enc = struct.unpack(">I", rec0[28:32])[0]
        encoding = "utf-8" if text_enc == 65001 else "cp1252"
        if len(rec0) >= 92:
            fn_off, fn_len = struct.unpack(">II", rec0[84:92])
            if 0 < fn_off < len(rec0) and fn_len > 0:
                fn_raw = rec0[fn_off:min(len(rec0), fn_off + fn_len)]
                fn_str = fn_raw.decode(encoding, errors="replace").strip("\x00 \t\r\n")
                if fn_str:
                    title = fn_str
        if len(rec0) >= 112:
            fii = struct.unpack(">I", rec0[108:112])[0]
            if fii < len(records):
                first_image_idx = fii
        if len(rec0) >= 132:
            exth_flags = struct.unpack(">I", rec0[128:132])[0]
            if exth_flags & 0x40:
                exth = _parse_exth(rec0, 16 + mobi_len)
                if 503 in exth:
                    t503 = exth[503][0].decode(encoding, errors="replace").strip("\x00 ")
                    if t503:
                        title = t503
                for val in exth.get(100, ()):
                    a = val.decode(encoding, errors="replace").strip("\x00 ")
                    if a:
                        authors.append(a)
                if 101 in exth:
                    publisher = exth[101][0].decode(encoding, errors="replace").strip("\x00 ")
                if 103 in exth:
                    raw_desc = exth[103][0].decode(encoding, errors="replace").strip("\x00 ")
                    description = " ".join(re.sub(r"<[^>]+>", " ", html_mod.unescape(raw_desc)).split())[:4000]
                if 104 in exth:
                    isbn = exth[104][0].decode(encoding, errors="replace").strip("\x00 ")[:32]
                for val in exth.get(105, ()):
                    s = val.decode(encoding, errors="replace").strip("\x00 ")
                    if s:
                        subjects.append(s)
                if 106 in exth:
                    published = exth[106][0].decode(encoding, errors="replace").strip("\x00 ")[:32]
                if 524 in exth:
                    language = exth[524][0].decode(encoding, errors="replace").strip("\x00 ")[:24]
                if 201 in exth and len(exth[201][0]) >= 4:
                    cov_rel = struct.unpack(">I", exth[201][0][:4])[0]
                    if cov_rel != 0xFFFFFFFF and first_image_idx is not None:
                        cand_idx = first_image_idx + cov_rel
                        if cand_idx < len(records):
                            cover_idx = cand_idx
        if mobi_len >= 228 and 16 + 228 <= len(rec0):
            extra_data_flags = struct.unpack(">H", rec0[16 + 226:16 + 228])[0]

    return {
        "records": records,
        "compression": compression,
        "text_length": text_length,
        "text_record_count": text_record_count,
        "encoding": encoding,
        "extra_data_flags": extra_data_flags,
        "first_image_idx": first_image_idx,
        "cover_idx": cover_idx,
        "title": title,
        "authors": authors,
        "publisher": publisher,
        "description": description,
        "isbn": isbn,
        "subjects": subjects,
        "published": published,
        "language": language,
    }


def parse_mobi(path, *, load_assets: bool = True, parse_chapters: bool = True) -> dict:
    """Parse a DRM-free ``.mobi``/``.prc``/``.azw``/``.azw3`` e-book into a BookDocument dict."""
    src = Path(path)
    if not src.is_file():
        raise core.PdfManagerError(f"MOBI file not found: {src}")
    info = _read_mobi_container(src)
    records = info["records"]

    # Extract embedded image records
    assets: dict[str, tuple[bytes, str]] = {}
    asset_map: dict[str, str] = {}
    recindex_to_asset: dict[int, str] = {}
    cover_bytes = None
    cover_mime = None

    cov_idx = info["cover_idx"]
    if cov_idx is not None and cov_idx < len(records):
        mime_c = _sniff_image_mime(records[cov_idx])
        if mime_c:
            cover_bytes = records[cov_idx]
            cover_mime = mime_c

    fii = info["first_image_idx"]
    if (load_assets or parse_chapters) and fii is not None:
        img_num = 0
        for rec_i in range(fii, len(records)):
            if len(assets) >= MAX_ASSET_COUNT:
                break
            data = records[rec_i]
            mime = _sniff_image_mime(data)
            img_num += 1
            if mime and len(data) <= MAX_ASSET_BYTES:
                ext = _ext_for_mime(mime)
                key = f"img_{img_num:04d}{ext}"
                assets[key] = (data, mime)
                asset_map[key] = key
                recindex_to_asset[img_num] = key

    chapters: list[dict] = []
    toc: list[dict] = []
    total_words = 0

    if parse_chapters:
        max_rec = min(1 + info["text_record_count"], len(records))
        text_chunks: list[bytes] = []
        total_raw = 0
        for rec in records[1:max_rec]:
            stripped = _strip_mobi_trailing(rec, info["extra_data_flags"])
            decomp = _decompress_palmdoc(stripped) if info["compression"] == 2 else stripped
            total_raw += len(decomp)
            if total_raw > MAX_EBOOK_UNCOMPRESSED_BYTES:
                raise core.PdfManagerError("MOBI text stream exceeds safe uncompressed size limit")
            text_chunks.append(decomp)
        raw_bytes = b"".join(text_chunks)
        if info["text_length"] > 0 and len(raw_bytes) > info["text_length"]:
            raw_bytes = raw_bytes[:info["text_length"]]
        html_str = raw_bytes.decode(info["encoding"], errors="replace")

        # Resolve MOBI's <img recindex="N"> into standard <img src="img_NNNN.ext">
        def _sub_recindex(match: re.Match) -> str:
            idx_val = int(match.group(1))
            key = recindex_to_asset.get(idx_val)
            return f'src="{key}"' if key else match.group(0)

        html_str = re.sub(r'\brecindex\s*=\s*["\']?(\d+)["\']?', _sub_recindex, html_str, flags=re.I)

        # Split on explicit Kindle pagebreaks (<mbp:pagebreak/>)
        parts = re.split(r"<mbp:pagebreak\b[^>]*/?>", html_str, flags=re.I)
        if len(parts) <= 1:
            # Also split gently before major <h1> chapter headings when present
            h1_splits = re.split(r"(?=<h1\b[^>]*>)", html_str, flags=re.I)
            parts = [p for p in h1_splits if p.strip()] or [html_str]

        for part in parts:
            if not part.strip():
                continue
            ex = _RichXhtmlExtractor(base_dir="", asset_map=asset_map)
            ex.feed(part)
            ex.close()
            clean_html = ex.finish()
            if not ex.blocks and not clean_html.strip():
                continue
            idx = len(chapters)
            heading_title = ""
            for blk in ex.blocks:
                if blk["kind"] == "heading" and blk.get("text"):
                    heading_title = blk["text"][:100]
                    break
            ch_title = heading_title or (info["title"] if idx == 0 else f"Section {idx + 1}")
            wc = sum(len((b.get("text") or "").split()) for b in ex.blocks)
            total_words += wc
            chapters.append({
                "index": idx,
                "id": f"mobi_{idx}",
                "title": ch_title,
                "href": f"mobi_{idx}",
                "html": clean_html,
                "blocks": ex.blocks,
                "footnotes": ex.footnotes,
                "word_count": wc,
            })
            toc.append({"title": ch_title, "chapter_index": idx, "anchor": "", "level": 0})

    rtl = (info["language"] or "").lower().split("-")[0] in _RTL_LANGS
    meta = _normalize_meta({
        "title": info["title"],
        "authors": info["authors"],
        "publisher": info["publisher"],
        "language": info["language"],
        "description": info["description"],
        "subjects": info["subjects"],
        "isbn": info["isbn"],
        "published": info["published"],
        "rtl": rtl,
        "format": "mobi",
        "word_count": total_words,
    })
    return {
        "metadata": meta,
        "chapters": chapters,
        "toc": toc,
        "cover_bytes": cover_bytes,
        "cover_mime": cover_mime,
        "assets": assets,
    }



__all__ = ['_decompress_palmdoc', '_strip_mobi_trailing', '_parse_exth', '_read_mobi_container', 'parse_mobi']
