# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Fast in-memory trigram & inverted full-text search index for open PDF documents.

Extracts page text once per ``(path, mtime_ns, size)`` using pypdfium2 (with pypdf fallback)
and caches a lightweight 3-gram posting list in an LRU cache so repeated searches across
multi-hundred-page PDFs resolve in milliseconds without re-parsing the PDF on every keystroke.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

_LOG = logging.getLogger("zpdf")
_CACHE_LOCK = threading.Lock()
_MAX_CACHED_DOCS = 8
_DOC_CACHE: OrderedDict[tuple[str, int, int], "FastDocSearchIndex"] = OrderedDict()


def _extract_pages_text(pdf_path: Path, password: str | None = None) -> list[str]:
    """Extract plain text for each 0-indexed page using pypdfium2 (fast) with pypdf fallback."""
    from pdfmanager import core

    pages: list[str] = []
    try:
        import pypdfium2 as pdfium

        with core.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(pdf_path), password=password or None)
            try:
                for i in range(len(doc)):
                    page = doc[i]
                    try:
                        tp = page.get_textpage()
                        try:
                            pages.append(tp.get_text_range() or "")
                        finally:
                            tp.close()
                    finally:
                        page.close()
            finally:
                doc.close()
        return pages
    except Exception as exc:
        _LOG.debug("fast_search pypdfium2 fallback to pypdf: %s", exc)

    from pypdf import PdfReader

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            res = reader.decrypt(password or "")
            if not res:
                raise core.PdfManagerError("this PDF is password-protected; provide the password to search it")
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception as _exc:
                _LOG.debug("fast_search pypdf page extract: %s", _exc)
                pages.append("")
    except core.PdfManagerError:
        raise
    except Exception as exc:
        raise core.PdfManagerError(f"could not read PDF for search: {exc}") from None
    return pages


def _trigrams(text_lower: str) -> set[str]:
    n = len(text_lower)
    if n < 3:
        return set()
    return {text_lower[i:i + 3] for i in range(n - 2)}


class FastDocSearchIndex:
    """In-memory per-document trigram index for sub-5ms full-text search."""

    def __init__(self, pages: list[str]):
        self.pages = pages
        self.pages_lower = [p.lower() for p in pages]
        self.trigram_map: dict[str, set[int]] = {}
        for idx, low in enumerate(self.pages_lower):
            for tg in _trigrams(low):
                bucket = self.trigram_map.get(tg)
                if bucket is None:
                    self.trigram_map[tg] = {idx}
                else:
                    bucket.add(idx)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def _candidate_pages(self, term_lower: str) -> set[int]:
        if len(term_lower) < 3:
            return set(range(len(self.pages)))
        tgs = _trigrams(term_lower)
        sets = [self.trigram_map.get(tg) for tg in tgs]
        if any(s is None for s in sets):
            return set()
        sets_nonnull = [s for s in sets if s is not None]
        sets_nonnull.sort(key=len)
        acc = set(sets_nonnull[0])
        for s in sets_nonnull[1:]:
            acc.intersection_update(s)
            if not acc:
                break
        return acc

    def search(
        self,
        query: str,
        *,
        case_sensitive: bool = False,
        max_results: int = 100,
        snippet_radius: int = 48,
    ) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        terms = [t for t in q.split() if t]
        if not terms:
            return []

        # Intersect candidate pages across all whitespace-separated query terms
        candidates: set[int] | None = None
        for term in terms:
            c = self._candidate_pages(term.lower())
            if candidates is None:
                candidates = c
            else:
                candidates.intersection_update(c)
            if not candidates:
                return []

        results: list[dict[str, Any]] = []
        primary = terms[0] if case_sensitive else terms[0].lower()

        for page_idx in sorted(candidates or ()):
            raw = self.pages[page_idx]
            hay = raw if case_sensitive else self.pages_lower[page_idx]
            if not all((t if case_sensitive else t.lower()) in hay for t in terms):
                continue

            # Count matches of primary term and extract first clean snippet
            pos = hay.find(primary)
            if pos < 0:
                continue
            count = 0
            scan = pos
            step = max(1, len(primary))
            while scan >= 0:
                count += 1
                scan = hay.find(primary, scan + step)

            start = max(0, pos - snippet_radius)
            end = min(len(raw), pos + len(primary) + snippet_radius)
            snippet = " ".join(raw[start:end].split())
            if start > 0:
                snippet = "…" + snippet
            if end < len(raw):
                snippet = snippet + "…"

            results.append({
                "page": page_idx + 1,
                "count": count,
                "snippet": snippet,
            })
            if len(results) >= max_results:
                break
        return results


_CACHE_SALT = __import__("os").urandom(16)


def get_index(
    pdf_path: Path,
    password: str | None = None,
    *,
    cache_key_path: Path | None = None,
) -> FastDocSearchIndex:
    """Return a cached FastDocSearchIndex for ``pdf_path``, building it on first access."""
    import hashlib

    resolved = Path(pdf_path).resolve()
    key_source = Path(cache_key_path).resolve() if cache_key_path is not None else resolved
    pw_tag = (
        hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _CACHE_SALT, 100_000)
        if password
        else b""
    )
    try:
        st = key_source.stat()
        key = (str(key_source), int(st.st_mtime_ns), int(st.st_size), pw_tag)
    except OSError:
        key = (str(key_source), 0, 0, pw_tag)

    with _CACHE_LOCK:
        cached = _DOC_CACHE.get(key)
        if cached is not None:
            _DOC_CACHE.move_to_end(key)
            return cached

    pages = _extract_pages_text(resolved, password=password)
    index = FastDocSearchIndex(pages)

    with _CACHE_LOCK:
        _DOC_CACHE[key] = index
        _DOC_CACHE.move_to_end(key)
        while len(_DOC_CACHE) > _MAX_CACHED_DOCS:
            _DOC_CACHE.popitem(last=False)
    return index


def search_document(
    pdf_path: Path,
    query: str,
    *,
    password: str | None = None,
    case_sensitive: bool = False,
    max_results: int = 100,
    cache_key_path: Path | None = None,
) -> dict[str, Any]:
    """Search ``pdf_path`` via the cached trigram index and return hits + metadata."""
    idx = get_index(pdf_path, password=password, cache_key_path=cache_key_path)
    hits = idx.search(query, case_sensitive=case_sensitive, max_results=max_results)
    return {
        "query": query,
        "page_count": idx.page_count,
        "hit_pages": len(hits),
        "hits": hits,
    }


def clear_cache() -> None:
    with _CACHE_LOCK:
        _DOC_CACHE.clear()
