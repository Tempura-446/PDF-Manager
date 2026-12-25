# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Turbo Native Render Engine 2.0 — C++ PDFium rasterizer, doc handle pool & text search.

Designed for massive CAD drawings, vector-heavy architectural sheets, and 500+ page PDFs
where browser-based PDF.js slows down:
- Persistent thread-safe C++ ``PdfDocument`` handle pool avoids re-parsing xref tables.
- Bounded 64-entry / 96 MB bitmap LRU cache delivers sub-2 ms RAM hits.
- Background prefetch worker silently warms adjacent pages (+1, +2, -1) in C++.
- Native C++ ``PdfTextPage`` powers instant text extraction and Find-in-Page highlight boxes.
"""
from __future__ import annotations

import atexit
import hashlib
import io
import logging
import queue
import re
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path

_LOG = logging.getLogger("zpdf")

_CACHE_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_CACHE_BYTES = 0
_MAX_ENTRIES = 64
_MAX_BYTES = 96 * 1024 * 1024  # 96 MB cap

_DOC_POOL_LOCK = threading.Lock()
# Maps (resolved_path_str, mtime_ns) -> {"doc": PdfDocument, "lock": threading.Lock}
_DOC_POOL: OrderedDict[tuple[str, int], dict] = OrderedDict()
_MAX_OPEN_DOCS = 4

_PREFETCH_LOCK = threading.Lock()
_PREFETCH_QUEUE: queue.Queue[tuple[str, int, int, str, int]] = queue.Queue(maxsize=24)
_PREFETCH_PENDING: set[tuple[str, int, int, str, int]] = set()
_PREFETCH_STARTED = False

_VALID_ROTATIONS = {0, 90, 180, 270}
_MAX_TURBO_DIM = 4096
_MAX_TURBO_PIXELS = 12_000_000


def _normalize_rotation(rotation: int) -> int:
    try:
        r = int(rotation or 0) % 360
    except (TypeError, ValueError):
        return 0
    return r if r in _VALID_ROTATIONS else 0


def _close_doc_entry(entry: dict) -> None:
    from pdfmanager import core as _core

    doc = entry.get("doc")
    lock = entry.get("lock")
    if doc is None:
        return
    with _core.PDFIUM_LOCK:
        if lock is not None:
            with lock:
                if entry.get("doc") is None:
                    return
                try:
                    doc.close()
                except Exception as exc:
                    _LOG.debug("turborender doc.close failed: %s", exc)
                entry["doc"] = None
        else:
            try:
                doc.close()
            except Exception as exc:
                _LOG.debug("turborender doc.close failed: %s", exc)
            entry["doc"] = None


def close_doc_pool() -> None:
    """Close all pooled C++ PDFium document handles."""
    with _DOC_POOL_LOCK:
        entries = list(_DOC_POOL.values())
        _DOC_POOL.clear()
    for entry in entries:
        _close_doc_entry(entry)


atexit.register(close_doc_pool)


def clear_cache() -> None:
    """Drop all cached rendered page bitmaps and close pooled document handles."""
    global _CACHE_BYTES
    with _CACHE_LOCK:
        _CACHE.clear()
        _CACHE_BYTES = 0
    close_doc_pool()


def cache_stats() -> dict:
    """Return current Turbo Render LRU cache and document pool statistics."""
    with _CACHE_LOCK:
        entries = len(_CACHE)
        nbytes = _CACHE_BYTES
    with _DOC_POOL_LOCK:
        open_docs = len(_DOC_POOL)
    return {
        "entries": entries,
        "bytes": nbytes,
        "max_entries": _MAX_ENTRIES,
        "max_bytes": _MAX_BYTES,
        "open_docs": open_docs,
        "max_open_docs": _MAX_OPEN_DOCS,
    }


@contextmanager
def _acquire_doc(p: Path, mtime_ns: int, password: str | None = None, pool: bool = True):
    """Yield ``(PdfDocument, total_pages)`` with serialized global PDFium access.

    Password-protected documents and ``pool=False`` ephemeral temp files are
    never kept in the handle pool (avoiding credential retention and Windows
    WinError 32 file-lock errors when ``TemporaryDirectory`` cleans up).
    """
    import pypdfium2 as pdfium
    from pdfmanager import core as _core

    touch_activity()
    if password or not pool:
        with _core.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(p), password=password or None)
            try:
                yield doc, len(doc)
            finally:
                doc.close()
        return

    pool_key = (str(p.resolve()), mtime_ns)
    evicted = None
    with _DOC_POOL_LOCK:
        entry = _DOC_POOL.get(pool_key)
        if entry is not None and entry.get("doc") is not None:
            _DOC_POOL.move_to_end(pool_key)
        else:
            with _core.PDFIUM_LOCK:
                doc = pdfium.PdfDocument(str(p))
                total = len(doc)
            entry = {"doc": doc, "lock": threading.Lock(), "total": total}
            _DOC_POOL[pool_key] = entry
            while len(_DOC_POOL) > _MAX_OPEN_DOCS:
                _, evicted = _DOC_POOL.popitem(last=False)
                break
    if evicted is not None:
        _close_doc_entry(evicted)

    with _core.PDFIUM_LOCK:
        with entry["lock"]:
            doc = entry.get("doc")
            if doc is None:
                # Handle was evicted/closed while waiting; open one-shot fallback.
                doc = pdfium.PdfDocument(str(p))
                try:
                    yield doc, len(doc)
                finally:
                    doc.close()
                return
            yield doc, entry["total"]


def _ensure_prefetch_worker() -> None:
    global _PREFETCH_STARTED
    if _PREFETCH_STARTED:
        return
    with _PREFETCH_LOCK:
        if _PREFETCH_STARTED:
            return

        def _worker() -> None:
            while True:
                item = _PREFETCH_QUEUE.get()
                try:
                    path_str, pg, dpi, fmt, rot = item
                    try:
                        p = Path(path_str)
                        if p.is_file():
                            render_page_info(p, pg, dpi=dpi, fmt=fmt, rotation=rot)
                    except Exception as exc:
                        _LOG.debug("turborender prefetch failed: %s", exc)
                finally:
                    with _PREFETCH_LOCK:
                        _PREFETCH_PENDING.discard(item)
                    _PREFETCH_QUEUE.task_done()

        t = threading.Thread(target=_worker, name="pdfm-turbo-prefetch", daemon=True)
        t.start()
        _PREFETCH_STARTED = True


def prefetch_neighbors(
    pdf_path,
    page_num: int,
    *,
    total_pages: int | None = None,
    dpi: int = 144,
    fmt: str = "webp",
    rotation: int = 0,
    offsets: tuple[int, ...] = (1, 2, -1),
) -> int:
    """Silently warm adjacent pages in the background C++ PDFium LRU cache.

    Returns the number of newly enqueued neighbor pages.
    """
    p = Path(pdf_path)
    if not p.is_file():
        return 0
    try:
        st = p.stat()
    except OSError:
        return 0
    resolved = str(p.resolve())
    clamped_dpi = max(72, min(300, int(dpi or 144)))
    out_fmt = "png" if str(fmt or "webp").strip().lower() == "png" else "webp"
    rot = _normalize_rotation(rotation)
    base = max(1, int(page_num or 1))

    _ensure_prefetch_worker()
    queued = 0
    for delta in offsets:
        target = base + delta
        if target < 1:
            continue
        if total_pages is not None and target > total_pages:
            continue
        cache_key = (resolved, st.st_mtime_ns, target, clamped_dpi, out_fmt, rot, None)
        with _CACHE_LOCK:
            if cache_key in _CACHE:
                continue
        work_item = (resolved, target, clamped_dpi, out_fmt, rot)
        with _PREFETCH_LOCK:
            if work_item in _PREFETCH_PENDING:
                continue
            try:
                _PREFETCH_QUEUE.put_nowait(work_item)
                _PREFETCH_PENDING.add(work_item)
                queued += 1
            except queue.Full:
                break
    return queued


def render_page_info(
    pdf_path,
    page_num: int = 1,
    *,
    dpi: int = 144,
    fmt: str = "webp",
    rotation: int = 0,
    password: str | None = None,
    pool: bool = True,
    clip: tuple[float, float, float, float] | None = None,
) -> dict:
    """Render a 1-indexed PDF page (or normalized viewport tile) using native C++ PDFium.

    When ``clip=(x0, y0, x1, y1)`` (normalized ``[0..1]`` from top-left) is supplied,
    only that viewport tile is rasterized (allowing up to 600 DPI crisp zoom on giant CAD sheets).
    Returns a dict with ``bytes``, ``mime``, ``width``, ``height``, ``total_pages``,
    ``cache_hit``, ``render_ms``, and ``etag``.
    """
    global _CACHE_BYTES

    touch_activity()
    t0 = time.perf_counter()
    p = Path(pdf_path)
    st = p.stat()
    max_dpi = 600 if clip is not None else 300
    clamped_dpi = max(72, min(max_dpi, int(dpi or 144)))
    out_fmt = "png" if str(fmt or "webp").strip().lower() == "png" else "webp"
    rot = _normalize_rotation(rotation)
    req_page = max(1, int(page_num or 1))
    resolved = str(p.resolve())
    norm_clip: tuple[float, float, float, float] | None = None
    if clip is not None and len(clip) == 4:
        x0 = max(0.0, min(0.99, float(clip[0])))
        y0 = max(0.0, min(0.99, float(clip[1])))
        x1 = max(x0 + 0.01, min(1.0, float(clip[2])))
        y1 = max(y0 + 0.01, min(1.0, float(clip[3])))
        norm_clip = (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))
    cache_key = (resolved, st.st_mtime_ns, req_page, clamped_dpi, out_fmt, rot, norm_clip)

    if not password and pool:
        with _CACHE_LOCK:
            hit = _CACHE.get(cache_key)
            if hit is not None:
                _CACHE.move_to_end(cache_key)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return {**hit, "cache_hit": True, "render_ms": elapsed_ms}

    with _acquire_doc(p, st.st_mtime_ns, password=password, pool=pool) as (doc, total_pages):
        if total_pages <= 0:
            raise ValueError("PDF has no pages")
        idx = min(req_page, total_pages) - 1
        page = doc[idx]
        try:
            pw, ph = page.get_size()
            if rot in (90, 270):
                pw, ph = ph, pw
            crop_w = pw * (norm_clip[2] - norm_clip[0]) if norm_clip is not None else pw
            crop_h = ph * (norm_clip[3] - norm_clip[1]) if norm_clip is not None else ph
            scale = clamped_dpi / 72.0
            rw = max(1.0, crop_w * scale)
            rh = max(1.0, crop_h * scale)
            dim_cap = min(
                1.0,
                _MAX_TURBO_DIM / max(rw, rh),
                (_MAX_TURBO_PIXELS / (rw * rh)) ** 0.5,
            )
            if dim_cap < 1.0:
                scale *= dim_cap
            render_kwargs: dict[str, object] = {"scale": scale, "rotation": rot}
            if norm_clip is not None:
                cx0, cy0, cx1, cy1 = norm_clip
                # pypdfium2 crop=(left, bottom, right, top) in PDF points removed from each edge
                render_kwargs["crop"] = (cx0 * pw, (1.0 - cy1) * ph, (1.0 - cx1) * pw, cy0 * ph)
            try:
                bitmap = page.render(**render_kwargs, optimize_mode="lcd")
            except TypeError:
                bitmap = page.render(**render_kwargs)
            try:
                pil_img = bitmap.to_pil()
            finally:
                bitmap.close()
        finally:
            page.close()

    w, h = pil_img.size
    buf = io.BytesIO()
    if out_fmt == "png":
        pil_img.save(buf, format="PNG", optimize=False)
        mime = "image/png"
    elif norm_clip is not None or clamped_dpi >= 200:
        # Lossless WebP keeps 1px CAD hairlines and crisp zoomed text free of 4:2:0 ringing.
        pil_img.save(buf, format="WEBP", lossless=True, quality=50, method=2)
        mime = "image/webp"
    else:
        pil_img.save(buf, format="WEBP", quality=92, method=3)
        mime = "image/webp"
    raw = buf.getvalue()
    etag = f'"{hashlib.blake2b(raw, digest_size=12).hexdigest()}"'
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    entry = {
        "bytes": raw,
        "mime": mime,
        "width": w,
        "height": h,
        "total_pages": total_pages,
        "etag": etag,
    }

    if not password and pool:
        with _CACHE_LOCK:
            if cache_key in _CACHE:
                _CACHE_BYTES -= len(_CACHE[cache_key]["bytes"])
                del _CACHE[cache_key]
            _CACHE[cache_key] = entry
            _CACHE_BYTES += len(raw)
            while len(_CACHE) > _MAX_ENTRIES or _CACHE_BYTES > _MAX_BYTES:
                _, evicted = _CACHE.popitem(last=False)
                _CACHE_BYTES -= len(evicted["bytes"])

    return {**entry, "cache_hit": False, "render_ms": elapsed_ms}


def render_page(
    pdf_path,
    page_num: int = 1,
    *,
    dpi: int = 144,
    fmt: str = "webp",
    rotation: int = 0,
    password: str | None = None,
) -> tuple[bytes, str, int, int, int]:
    """Render a 1-indexed PDF page using native C++ PDFium.

    Returns ``(image_bytes, mime_type, width_px, height_px, total_pages)``.
    """
    info = render_page_info(
        pdf_path,
        page_num,
        dpi=dpi,
        fmt=fmt,
        rotation=rotation,
        password=password,
    )
    return (
        info["bytes"],
        info["mime"],
        info["width"],
        info["height"],
        info["total_pages"],
    )


def extract_page_text(
    pdf_path,
    page_num: int = 1,
    *,
    password: str | None = None,
    pool: bool = True,
) -> dict:
    """Extract plain text from a single page via native C++ PDFium."""
    p = Path(pdf_path)
    st = p.stat()
    req_page = max(1, int(page_num or 1))
    with _acquire_doc(p, st.st_mtime_ns, password=password, pool=pool) as (doc, total_pages):
        if total_pages <= 0:
            raise ValueError("PDF has no pages")
        idx = min(req_page, total_pages) - 1
        page = doc[idx]
        try:
            tp = page.get_textpage()
            try:
                text = tp.get_text_range() or ""
            finally:
                tp.close()
        finally:
            page.close()
    return {"page": idx + 1, "total_pages": total_pages, "text": text}


def _transform_rect_norm(
    left: float,
    bottom: float,
    right: float,
    top: float,
    pw: float,
    ph: float,
    rot: int,
) -> dict | None:
    if pw <= 0 or ph <= 0:
        return None
    u0 = max(0.0, min(1.0, left / pw))
    u1 = max(0.0, min(1.0, right / pw))
    v0 = max(0.0, min(1.0, 1.0 - (top / ph)))
    v1 = max(0.0, min(1.0, 1.0 - (bottom / ph)))
    if u1 <= u0 or v1 <= v0:
        return None
    if rot == 90:
        x, y, w, h = 1.0 - v1, u0, v1 - v0, u1 - u0
    elif rot == 180:
        x, y, w, h = 1.0 - u1, 1.0 - v1, u1 - u0, v1 - v0
    elif rot == 270:
        x, y, w, h = v0, 1.0 - u1, v1 - v0, u1 - u0
    else:
        x, y, w, h = u0, v0, u1 - u0, v1 - v0
    return {
        "x": round(max(0.0, min(1.0, x)), 4),
        "y": round(max(0.0, min(1.0, y)), 4),
        "w": round(max(0.0, min(1.0, w)), 4),
        "h": round(max(0.0, min(1.0, h)), 4),
    }


def _searchable(query):
    """The words to look for, without characters that aren't text: PDFium
    takes a NUL for the end, and looking for nothing never ends."""
    return re.sub(r"[\x00-\x08\x0e-\x1f\x7f]", "", str(query or "")).strip()


def search_page_text(
    pdf_path,
    page_num: int = 1,
    query: str = "",
    *,
    rotation: int = 0,
    max_matches: int = 120,
    password: str | None = None,
    pool: bool = True,
) -> dict:
    """Find text occurrences on a page via native C++ PDFium and return normalized [0..1] boxes."""
    p = Path(pdf_path)
    st = p.stat()
    req_page = max(1, int(page_num or 1))
    rot = _normalize_rotation(rotation)
    q = _searchable(query)
    matches: list[dict] = []

    with _acquire_doc(p, st.st_mtime_ns, password=password, pool=pool) as (doc, total_pages):
        if total_pages <= 0:
            raise ValueError("PDF has no pages")
        idx = min(req_page, total_pages) - 1
        if not q:
            return {"page": idx + 1, "total_pages": total_pages, "query": "", "matches": [], "count": 0}
        page = doc[idx]
        try:
            pw, ph = page.get_size()
            tp = page.get_textpage()
            try:
                searcher = tp.search(q, match_case=False, match_whole_word=False)
                try:
                    while len(matches) < max_matches:
                        hit = searcher.get_next()
                        if hit is None:
                            break
                        char_idx, char_cnt = hit
                        nrects = tp.count_rects(char_idx, char_cnt)
                        for ri in range(nrects):
                            left, bottom, right, top = tp.get_rect(ri)
                            box = _transform_rect_norm(left, bottom, right, top, pw, ph, rot)
                            if box is not None:
                                matches.append(box)
                                if len(matches) >= max_matches:
                                    break
                finally:
                    searcher.close()
            finally:
                tp.close()
        finally:
            page.close()

    return {
        "page": idx + 1,
        "total_pages": total_pages,
        "query": q,
        "matches": matches,
        "count": len(matches),
    }


def find_next_page(
    pdf_path,
    start_page: int = 1,
    query: str = "",
    *,
    direction: int = 1,
    password: str | None = None,
    pool: bool = True,
) -> dict:
    """Scan pages in native C++ PDFium to find the next (or previous) page
    containing ``query``, wrapping around once. Returns ``{found, page, total_pages}``."""
    p = Path(pdf_path)
    st = p.stat()
    q = _searchable(query)
    step = -1 if int(direction or 1) < 0 else 1

    with _acquire_doc(p, st.st_mtime_ns, password=password, pool=pool) as (doc, total_pages):
        if total_pages <= 0 or not q:
            return {"found": False, "page": None, "total_pages": max(0, total_pages), "query": q}
        cur = max(1, min(total_pages, int(start_page or 1)))
        for offset in range(1, total_pages + 1):
            idx = (cur - 1 + step * offset) % total_pages
            page = doc[idx]
            try:
                tp = page.get_textpage()
                try:
                    searcher = tp.search(q, match_case=False, match_whole_word=False)
                    try:
                        if searcher.get_next() is not None:
                            return {
                                "found": True,
                                "page": idx + 1,
                                "total_pages": total_pages,
                                "query": q,
                            }
                    finally:
                        searcher.close()
                finally:
                    tp.close()
            finally:
                page.close()
    return {"found": False, "page": None, "total_pages": total_pages, "query": q}


_LAST_USED = time.monotonic()
_IDLE_TRIMMER_LOCK = threading.Lock()
_IDLE_TRIMMER_STARTED = False


def _ensure_idle_trimmer() -> None:
    global _IDLE_TRIMMER_STARTED
    if _IDLE_TRIMMER_STARTED:
        return
    with _IDLE_TRIMMER_LOCK:
        if _IDLE_TRIMMER_STARTED:
            return

        def _trim_loop() -> None:
            while True:
                time.sleep(60.0)
                try:
                    trim_idle(max_age_s=180.0)
                except Exception as exc:  # noqa: BLE001 - background idle cleanup must stay alive
                    _LOG.debug("turborender idle trim failed: %s", exc)

        t = threading.Thread(target=_trim_loop, name="pdfm-turbo-idle-trim", daemon=True)
        t.start()
        _IDLE_TRIMMER_STARTED = True


def touch_activity() -> None:
    """Record recent Turbo Render activity for idle-memory trimming."""
    global _LAST_USED
    _LAST_USED = time.monotonic()
    _ensure_idle_trimmer()


def trim_idle(max_age_s: float = 180.0, *, force: bool = False) -> dict:
    """Release pooled C++ PdfDocument handles and trim half of the bitmap cache
    after ``max_age_s`` seconds of inactivity to keep idle RAM low."""
    global _CACHE_BYTES
    idle_s = time.monotonic() - _LAST_USED
    if not force and idle_s < max_age_s:
        return {"trimmed": False, "idle_s": round(idle_s, 1), **cache_stats()}
    close_doc_pool()
    with _CACHE_LOCK:
        target = len(_CACHE) // 2
        while len(_CACHE) > target:
            _, evicted = _CACHE.popitem(last=False)
            _CACHE_BYTES -= len(evicted["bytes"])
    return {"trimmed": True, "idle_s": round(idle_s, 1), **cache_stats()}


def ocr_region(
    pdf_path,
    page_num: int = 1,
    rect_pdf: tuple[float, float, float, float] | list[float] | None = None,
    *,
    dpi: int = 240,
    password: str | None = None,
    pool: bool = True,
) -> dict:
    """Rasterize a single broken-encoding paragraph region at high DPI in C++ PDFium
    and run offline OCR (RapidOCR or Tesseract) to recover clean Unicode text."""
    p = Path(pdf_path)
    st = p.stat()
    req_page = max(1, int(page_num or 1))
    clamped_dpi = max(144, min(300, int(dpi or 240)))

    with _acquire_doc(p, st.st_mtime_ns, password=password, pool=pool) as (doc, total_pages):
        if total_pages <= 0:
            raise ValueError("PDF has no pages")
        idx = min(req_page, total_pages) - 1
        page = doc[idx]
        try:
            pw, ph = page.get_size()
            scale = clamped_dpi / 72.0
            bitmap = page.render(scale=scale)
            try:
                img = bitmap.to_pil()
            finally:
                bitmap.close()
        finally:
            page.close()

    if rect_pdf and len(rect_pdf) == 4 and pw > 0 and ph > 0:
        x0, y0, x1, y1 = (float(v) for v in rect_pdf)
        rx0, rx1 = min(x0, x1), max(x0, x1)
        ry0, ry1 = min(y0, y1), max(y0, y1)
        pad = 6.0
        px0 = max(0, int((rx0 - pad) / pw * img.width))
        px1 = min(img.width, int((rx1 + pad) / pw * img.width))
        py0 = max(0, int((1.0 - (ry1 + pad) / ph) * img.height))
        py1 = min(img.height, int((1.0 - (ry0 - pad) / ph) * img.height))
        if px1 > px0 + 4 and py1 > py0 + 4:
            img = img.crop((px0, py0, px1, py1))

    # Use ZPDF's built-in RapidOCR v3 engine first, with Tesseract CLI fallback.
    text = ""
    engine = "none"
    try:
        from pdfmanager import ocr as zpdf_ocr

        lines = zpdf_ocr.recognise(img, quality="standard")
        if lines:
            text = " ".join(str(ln.text).strip() for ln in lines if getattr(ln, "text", "").strip())
            if text:
                engine = "rapidocr"
    except Exception as exc:
        _LOG.debug("ocr_region builtin rapidocr unavailable: %s", exc)

    if not text:
        try:
            import shutil
            import subprocess
            import tempfile

            tess = shutil.which("tesseract")
            if tess:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tmp_png = Path(tf.name)
                try:
                    img.save(tmp_png, format="PNG")
                    res = subprocess.run(
                        [tess, str(tmp_png), "stdout", "--psm", "6"],
                        capture_output=True, text=True, timeout=30,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if res.returncode == 0 and res.stdout.strip():
                        text = " ".join(res.stdout.split())
                        engine = "tesseract"
                finally:
                    tmp_png.unlink(missing_ok=True)
        except Exception as exc:
            _LOG.debug("ocr_region tesseract unavailable: %s", exc)

    return {
        "page": idx + 1,
        "text": text,
        "engine": engine,
        "width": img.width,
        "height": img.height,
    }
