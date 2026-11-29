# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Turbo Native Render Engine — C++ PDFium server-side rasterization with bounded LRU cache.

Designed for massive CAD drawings, vector-heavy architectural sheets, and 500+ page PDFs
where browser-based PDF.js slows down. Renders pages natively in C++ via pypdfium2 and
serves WebP/PNG images with millisecond cache hits.
"""
from __future__ import annotations

import io
import threading
from collections import OrderedDict
from pathlib import Path

_CACHE_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple, tuple[bytes, str, int, int, int]] = OrderedDict()
_CACHE_BYTES = 0
_MAX_ENTRIES = 32
_MAX_BYTES = 48 * 1024 * 1024  # 48 MB cap


def clear_cache() -> None:
    """Drop all cached rendered page bitmaps."""
    global _CACHE_BYTES
    with _CACHE_LOCK:
        _CACHE.clear()
        _CACHE_BYTES = 0


def cache_stats() -> dict:
    """Return current Turbo Render LRU cache statistics."""
    with _CACHE_LOCK:
        return {
            "entries": len(_CACHE),
            "bytes": _CACHE_BYTES,
            "max_entries": _MAX_ENTRIES,
            "max_bytes": _MAX_BYTES,
        }


def render_page(
    pdf_path,
    page_num: int = 1,
    *,
    dpi: int = 144,
    fmt: str = "webp",
    password: str | None = None,
) -> tuple[bytes, str, int, int, int]:
    """Render a 1-indexed PDF page using native C++ PDFium.

    Returns ``(image_bytes, mime_type, width_px, height_px, total_pages)``.
    """
    global _CACHE_BYTES
    import pypdfium2 as pdfium

    p = Path(pdf_path)
    st = p.stat()
    clamped_dpi = max(72, min(300, int(dpi or 144)))
    out_fmt = "png" if str(fmt or "webp").strip().lower() == "png" else "webp"
    req_page = max(1, int(page_num or 1))
    cache_key = (str(p.resolve()), st.st_mtime_ns, req_page, clamped_dpi, out_fmt)

    with _CACHE_LOCK:
        hit = _CACHE.get(cache_key)
        if hit is not None:
            _CACHE.move_to_end(cache_key)
            return hit

    doc = pdfium.PdfDocument(str(p), password=password or None)
    try:
        total_pages = len(doc)
        if total_pages <= 0:
            raise ValueError("PDF has no pages")
        idx = min(req_page, total_pages) - 1
        page = doc[idx]
        try:
            scale = clamped_dpi / 72.0
            bitmap = page.render(scale=scale)
            try:
                pil_img = bitmap.to_pil()
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        doc.close()

    w, h = pil_img.size
    buf = io.BytesIO()
    if out_fmt == "png":
        pil_img.save(buf, format="PNG", optimize=False)
        mime = "image/png"
    else:
        pil_img.save(buf, format="WEBP", quality=86, method=2)
        mime = "image/webp"
    raw = buf.getvalue()
    result = (raw, mime, w, h, total_pages)

    with _CACHE_LOCK:
        if cache_key in _CACHE:
            _CACHE_BYTES -= len(_CACHE[cache_key][0])
            del _CACHE[cache_key]
        _CACHE[cache_key] = result
        _CACHE_BYTES += len(raw)
        while len(_CACHE) > _MAX_ENTRIES or _CACHE_BYTES > _MAX_BYTES:
            _, evicted = _CACHE.popitem(last=False)
            _CACHE_BYTES -= len(evicted[0])

    return result
