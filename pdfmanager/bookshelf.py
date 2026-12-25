# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Visual Cover-Art Bookshelf library manager and sibling chapter navigation.

Manages user-selected local folders containing PDF, CBZ, CBR, and EPUB books,
generates cached JPEG cover thumbnails, and resolves natural-sorted Next/Prev
chapter neighbors in the same folder.
"""

import hashlib
import io
import json
import logging
import os
import re
import threading
import zipfile
from pathlib import Path

from pdfmanager import appdata, cbz, core, ebooks, universal

BOOK_EXTS = universal.BOOKSHELF_EXTS
_LOG = logging.getLogger("zpdf")
_CACHE_LOCK = threading.Lock()
_SCAN_KEY = None
_SCAN_ITEMS = []
_ID_INDEX = {}
_MAX_SCAN_DEPTH = 4
_EBOOK_FORMATS = frozenset({"EPUB", "FB2", "FB2.ZIP", "MOBI", "PRC", "AZW", "AZW3"})
_COMIC_FORMATS = frozenset({"CBZ", "CBR"})


def _invalidate_cache():
    global _SCAN_KEY, _SCAN_ITEMS, _ID_INDEX
    with _CACHE_LOCK:
        _SCAN_KEY = None
        _SCAN_ITEMS = []
        _ID_INDEX = {}


def _natural_key(text):
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", str(text))]


def _config_path():
    return appdata.data_dir() / "bookshelf.json"


def _bookmeta_cache_path():
    return appdata.data_dir() / "bookshelf-bookmeta.json"


def _thumbs_dir():
    d = appdata.data_dir() / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _book_id(path):
    return hashlib.sha256(str(Path(path).resolve()).encode("utf-8", errors="ignore")).hexdigest()[:16]


_FOLDERS_LOCK = threading.Lock()
_BOOKMETA_LOCK = threading.Lock()


def _atomic_write_json(path, data):
    import os
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def list_folders():
    """Return the saved list of library folder paths."""
    with _FOLDERS_LOCK:
        p = _config_path()
        if not p.is_file():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return [str(f) for f in (data.get("folders") or []) if isinstance(f, str) and f.strip()]
        except Exception:
            return []


def _save_folders(folders):
    p = _config_path()
    _atomic_write_json(p, {"folders": list(dict.fromkeys(folders))})
    _invalidate_cache()


def add_folder(folder_path):
    """Add a local directory path to the Bookshelf library."""
    import os

    raw = str(folder_path or "").strip()
    if not raw or "\x00" in raw:
        raise core.PdfManagerError("enter a valid folder path")
    norm = os.path.normpath(os.path.expanduser(raw))
    with _FOLDERS_LOCK:
        p = _config_path()
        folders = []
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                folders = [str(f) for f in (data.get("folders") or []) if isinstance(f, str) and f.strip()]
            except Exception:
                folders = []
        if norm not in folders:
            folders.append(norm)
            _save_folders(folders)
        return folders


def remove_folder(folder_path):
    """Remove a directory from the Bookshelf library."""
    import os

    raw = str(folder_path or "").strip()
    norm = os.path.normpath(os.path.expanduser(raw)) if raw else ""
    with _FOLDERS_LOCK:
        p = _config_path()
        folders = []
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                folders = [str(f) for f in (data.get("folders") or []) if isinstance(f, str) and f.strip()]
            except Exception:
                folders = []
        folders = [f for f in folders if f != raw and f != norm]
        _save_folders(folders)
        return folders


def _folders_fingerprint(folders):
    stamps = []
    for folder in folders:
        root = Path(folder)
        if not root.is_dir():
            stamps.append((folder, 0))
            continue
        try:
            root_resolved = root.resolve()
            visited = set()
            stack = [(root, 0)]
            while stack:
                cur, depth = stack.pop()
                try:
                    st = cur.stat()
                except OSError:
                    continue
                ident = (getattr(st, "st_dev", 0), getattr(st, "st_ino", 0))
                if ident in visited:
                    continue
                visited.add(ident)
                stamps.append((str(cur), st.st_mtime_ns))
                if depth < _MAX_SCAN_DEPTH:
                    try:
                        with os.scandir(cur) as it:
                            for e in it:
                                if e.name.startswith(".") or not e.is_dir(follow_symlinks=True):
                                    continue
                                if Path(e.path).resolve().is_relative_to(root_resolved):
                                    stack.append((Path(e.path), depth + 1))
                    except OSError:
                        pass
        except OSError:
            stamps.append((folder, 0))
    return (str(_config_path()), tuple(sorted(stamps)))


def _load_bookmeta_cache():
    p = _bookmeta_cache_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_bookmeta_cache(data):
    try:
        if len(data) > 2500:
            data = dict(list(data.items())[-2500:])
        _atomic_write_json(_bookmeta_cache_path(), data)
    except OSError as exc:
        _LOG.debug("bookshelf._save_bookmeta_cache: %s", exc)


def _cached_book_metadata(resolved_path: Path, ext_lower: str, mtime_ns: int, size_bytes: int, cache: dict) -> tuple[dict, bool]:
    key = str(resolved_path)
    hit = cache.get(key)
    if isinstance(hit, dict) and hit.get("mtime_ns") == mtime_ns and hit.get("size_bytes") == size_bytes:
        m = hit.get("meta")
        if isinstance(m, dict):
            return m, False

    meta = {}
    if ext_lower in ebooks.EBOOK_EXTS or ext_lower in (".cbz", ".pdf"):
        try:
            meta = ebooks.read_metadata(resolved_path)
        except Exception as exc:
            _LOG.debug("bookshelf._cached_book_metadata %s: %s", resolved_path, exc)
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    cache[key] = {"mtime_ns": mtime_ns, "size_bytes": size_bytes, "meta": meta}
    return meta, True


def _all_items_cached(folders):
    global _SCAN_KEY, _SCAN_ITEMS, _ID_INDEX
    fp = _folders_fingerprint(folders)
    with _CACHE_LOCK:
        if _SCAN_KEY == fp:
            return _SCAN_ITEMS

    items = []
    seen = set()
    id_map = {}

    with _BOOKMETA_LOCK:
        bookmeta_cache = _load_bookmeta_cache()
        cache_dirty = False

        for folder in folders:
            root = Path(folder)
            if not root.is_dir():
                continue
            try:
                root_resolved = root.resolve()
            except OSError:
                continue

            visited_dirs = set()
            dir_stack = [(root, 0)]
            candidates = []  # (rel_posix, resolved_path, size_bytes, mtime, mtime_ns, ext_lower)
            while dir_stack:
                cur_dir, depth = dir_stack.pop()
                try:
                    st_dir = cur_dir.stat()
                except OSError:
                    continue
                ident = (getattr(st_dir, "st_dev", 0), getattr(st_dir, "st_ino", 0))
                if ident in visited_dirs:
                    continue
                visited_dirs.add(ident)
                try:
                    with os.scandir(cur_dir) as it:
                        for entry in it:
                            if entry.name.startswith("."):
                                continue
                            try:
                                if entry.is_dir(follow_symlinks=True):
                                    if depth < _MAX_SCAN_DEPTH and Path(entry.path).resolve().is_relative_to(root_resolved):
                                        dir_stack.append((Path(entry.path), depth + 1))
                                    continue
                                if not entry.is_file(follow_symlinks=True):
                                    continue
                                ext_lower = universal.file_ext(entry.name)
                                if ext_lower not in BOOK_EXTS:
                                    continue
                                resolved_path = Path(entry.path).resolve()
                            except OSError:
                                continue
                            if not resolved_path.is_relative_to(root_resolved):
                                continue
                            resolved = str(resolved_path)
                            if resolved in seen:
                                continue
                            seen.add(resolved)
                            try:
                                st = entry.stat(follow_symlinks=True)
                                size_bytes = int(st.st_size)
                                mtime_ns = int(st.st_mtime_ns)
                                mtime = int(st.st_mtime)
                            except OSError:
                                continue
                            rel_path = resolved_path.relative_to(root_resolved).as_posix()
                            candidates.append((rel_path, resolved_path, size_bytes, mtime, mtime_ns, ext_lower))
                except OSError:
                    continue

            candidates.sort(key=lambda c: _natural_key(c[0]))
            for rel_path, resolved_path, size_bytes, mtime, mtime_ns, ext_lower in candidates:
                resolved = str(resolved_path)
                name = resolved_path.name
                stem = ebooks.book_stem(name)
                bid = _book_id(resolved)
                id_map[bid] = resolved_path
                subfolder = str(resolved_path.parent.relative_to(root_resolved).as_posix())
                if subfolder == ".":
                    subfolder = ""

                bmeta, dirty = _cached_book_metadata(resolved_path, ext_lower, mtime_ns, size_bytes, bookmeta_cache)
                if dirty:
                    cache_dirty = True

                items.append({
                    "id": bid,
                    "path": resolved,
                    "name": name,
                    "stem": stem,
                    "ext": ext_lower.lstrip(".").upper(),
                    "folder": root.name or str(root),
                    "subfolder": subfolder,
                    "size_bytes": size_bytes,
                    "mtime": mtime,
                    "mtime_ns": mtime_ns,
                    "title": ebooks.real_title(bmeta.get("title"), stem),
                    "author": ebooks.real_author(bmeta.get("author")),
                    "authors": list(bmeta.get("authors") or ()),
                    "series": bmeta.get("series") or "",
                    "series_index": bmeta.get("series_index") or "",
                    "description": bmeta.get("description") or "",
                    "language": bmeta.get("language") or "",
                    "subjects": list(bmeta.get("subjects") or ()),
                    "word_count": int(bmeta.get("word_count") or 0),
                    "est_read_min": int(bmeta.get("est_read_min") or 0),
                })

        if cache_dirty:
            _save_bookmeta_cache(bookmeta_cache)

    with _CACHE_LOCK:
        _SCAN_KEY = fp
        _SCAN_ITEMS = items
        _ID_INDEX = id_map
    return items


def _book_status(prog: dict | None) -> str:
    if not prog:
        return "unread"
    explicit = str(prog.get("status") or "").lower()
    if explicit in ("unread", "reading", "finished"):
        return explicit
    pct = int(prog.get("percent") or 0)
    if pct >= 98:
        return "finished"
    if pct > 0 or int(prog.get("page") or 0) > 1 or int(prog.get("chapter") or 0) > 0:
        return "reading"
    return "unread"


def _matches_fmt(ext_upper: str, fmt_filter: str) -> bool:
    f = str(fmt_filter or "").strip().lower()
    if not f or f == "all":
        return True
    if f in ("ebook", "ebooks"):
        return ext_upper in _EBOOK_FORMATS
    if f in ("comic", "comics", "manga"):
        return ext_upper in _COMIC_FORMATS
    if f == "pdf":
        return ext_upper == "PDF"
    return ext_upper.lower() == f.lstrip(".")


def scan_library(query="", *, tag="", favorite_only=False, fmt="", status="", sort="natural", max_items=400):
    """Scan all configured Bookshelf folders and return sorted book items
    enriched with rich metadata, reading progress, favorites, tags, and filters."""
    folders = list_folders()
    all_items = _all_items_cached(folders)
    prog_map = _load_progress()
    with _META_LOCK:
        meta_map = _load_meta()

    tag_counts = {}
    favorites_count = 0
    format_counts = {"all": len(all_items), "ebook": 0, "comic": 0, "pdf": 0}
    for it in all_items:
        ext_u = it["ext"]
        if ext_u in _EBOOK_FORMATS:
            format_counts["ebook"] += 1
        elif ext_u in _COMIC_FORMATS:
            format_counts["comic"] += 1
        elif ext_u == "PDF":
            format_counts["pdf"] += 1
        m = meta_map.get(it["path"]) or {}
        if m.get("favorite"):
            favorites_count += 1
        for t in m.get("tags") or ():
            tag_counts[t] = tag_counts.get(t, 0) + 1

    q = str(query or "").strip().lower()
    want_tag = str(tag or "").strip().lower()
    want_status = str(status or "").strip().lower()
    filtered = []
    for idx_orig, it in enumerate(all_items):
        m = meta_map.get(it["path"]) or {}
        fav = bool(m.get("favorite"))
        tags = list(m.get("tags") or ())
        p = prog_map.get(it["path"])
        st_val = _book_status(p)
        if favorite_only and not fav:
            continue
        if want_tag and not any(t.lower() == want_tag for t in tags):
            continue
        if fmt and not _matches_fmt(it["ext"], fmt):
            continue
        if want_status and want_status != "all" and st_val != want_status:
            continue
        if q:
            hay = (
                it["name"].lower(),
                it.get("title", "").lower(),
                it.get("author", "").lower(),
                it.get("series", "").lower(),
                it["folder"].lower(),
                it.get("subfolder", "").lower(),
                *(t.lower() for t in tags),
            )
            if not any(q in h for h in hay):
                continue
        filtered.append((idx_orig, it, fav, tags, p, st_val))

    sort_key = str(sort or "natural").strip().lower()
    if sort_key == "title":
        filtered.sort(key=lambda row: _natural_key(row[1].get("title") or row[1]["stem"]))
    elif sort_key == "author":
        filtered.sort(key=lambda row: (0 if row[1].get("author") else 1, _natural_key(row[1].get("author") or row[1].get("title") or row[1]["stem"])))
    elif sort_key == "recent":
        filtered.sort(key=lambda row: (float((row[4] or {}).get("updated_at") or 0), row[1]["mtime"]), reverse=True)
    elif sort_key == "progress":
        filtered.sort(key=lambda row: (int((row[4] or {}).get("percent") or 0), float((row[4] or {}).get("updated_at") or 0)), reverse=True)
    elif sort_key == "size":
        filtered.sort(key=lambda row: row[1]["size_bytes"], reverse=True)

    enriched = []
    for _, it, fav, tags, p, st_val in filtered[:max_items]:
        copy = dict(it)
        copy["favorite"] = fav
        copy["tags"] = tags
        copy["status"] = st_val
        if p:
            copy["progress"] = dict(p)
        enriched.append(copy)

    all_tags = [
        {"name": k, "count": v}
        for k, v in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    ]
    recent = list_recent_progress(limit=8, _prog_map=prog_map)
    named = titles_of([item["path"] for item in recent])
    for item in recent:
        item["title"], item["author"] = named.get(item["path"], (item["stem"], ""))
    return {
        "folders": folders,
        "items": enriched,
        "total_items": len(filtered),
        "format_counts": format_counts,
        "recent": recent,
        "all_tags": all_tags,
        "favorites_count": favorites_count,
    }


def find_by_id(book_id):
    """Resolve a 16-char bookshelf item id back to its Path on disk in O(1)."""
    with _CACHE_LOCK:
        hit = _ID_INDEX.get(book_id)
    if hit is not None and hit.is_file():
        return hit
    _all_items_cached(list_folders())
    with _CACHE_LOCK:
        hit = _ID_INDEX.get(book_id)
    if hit is not None and hit.is_file():
        return hit
    # Fallback: check recently read books (which may live outside configured folders)
    for raw_path in _load_progress():
        if _book_id(raw_path) == book_id:
            p = Path(raw_path)
            if p.is_file():
                return p
    return None


def _render_cover_pil(path, max_w=240):
    from PIL import Image, ImageOps

    p = Path(path)
    ext = universal.file_ext(p)
    if ext == ".pdf":
        import pypdfium2 as pdfium

        with core.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(p))
            try:
                if len(doc) == 0:
                    return None
                page = doc[0]
                try:
                    bm = page.render(scale=0.5)
                    try:
                        pil = bm.to_pil().convert("RGB")
                    finally:
                        bm.close()
                finally:
                    page.close()
            finally:
                doc.close()
    elif ext in (".cbz", ".cbr") and zipfile.is_zipfile(p):
        with zipfile.ZipFile(p, "r") as zf:
            imgs = [
                inf for inf in zf.infolist()
                if not inf.is_dir()
                and inf.file_size <= 32 * 1024 * 1024
                and not Path(inf.filename).name.startswith(".")
                and "__MACOSX" not in inf.filename.split("/")
                and Path(inf.filename).suffix.lower() in cbz.IMAGE_EXTS
            ]
            if not imgs:
                return None
            imgs.sort(key=lambda inf: _natural_key(inf.filename))
            with Image.open(io.BytesIO(zf.read(imgs[0]))) as im:
                pil = ImageOps.exif_transpose(im).convert("RGB")
    elif ext in ebooks.EBOOK_EXTS:
        cov = ebooks.extract_cover_bytes(p)
        if cov:
            with Image.open(io.BytesIO(cov[0])) as im:
                pil = ImageOps.exif_transpose(im).convert("RGB")
        else:
            return None
    elif ext in universal.CONVERTIBLE_EXTS:
        pdf_bytes = universal.to_pdf_bytes_cached(p)
        if isinstance(pdf_bytes, Exception):
            return None
        import pypdfium2 as pdfium

        with core.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(pdf_bytes)
            try:
                if len(doc) <= 0:
                    return None
                page = doc[0]
                try:
                    pw, _ = page.get_size()
                    scale = max(0.35, min(2.0, max_w / max(pw, 1.0)))
                    bm = page.render(scale=scale)
                    try:
                        pil = bm.to_pil().convert("RGB")
                    finally:
                        bm.close()
                finally:
                    page.close()
            finally:
                doc.close()
    else:
        return None

    w, h = pil.size
    if w > max_w:
        scale = max_w / float(w)
        pil = pil.resize((max_w, max(1, int(h * scale))))
    return pil


def cover_thumbnail(path, max_w=240):
    """Return cached JPEG bytes for a book's cover thumbnail, or a rich typographic cover JPEG."""
    import os
    from PIL import Image, ImageDraw

    p = Path(path)
    if not p.is_file():
        return None
    try:
        stamp = f"{p.stat().st_mtime_ns}_{p.stat().st_size}"
    except OSError:
        stamp = "0"
    cache_key = hashlib.sha256(f"{p.resolve()}:{stamp}:{max_w}".encode("utf-8", errors="ignore")).hexdigest()[:20]
    cache_file = _thumbs_dir() / f"{cache_key}.jpg"
    if cache_file.is_file():
        try:
            return cache_file.read_bytes()
        except OSError:
            pass

    pil = None
    try:
        pil = _render_cover_pil(p, max_w=max_w)
    except Exception as exc:
        _LOG.debug("bookshelf.cover_thumbnail %s: %s", p, exc)

    if pil is None:
        h = int(max_w * 1.38)
        pil = Image.new("RGB", (max_w, h), (30, 39, 54))
        draw = ImageDraw.Draw(pil)
        draw.rectangle((12, 12, max_w - 12, h - 12), outline=(92, 114, 148), width=2)
        draw.rectangle((12, 12, 24, h - 12), fill=(52, 68, 94))
        ext_lbl = universal.file_ext(p).lstrip(".").upper() or "BOOK"
        draw.text((34, 34), ext_lbl, fill=(147, 197, 253))
        btitle = ebooks.book_stem(p)
        bauthor = ""
        try:
            bmeta = ebooks.read_metadata(p)
            btitle = bmeta.get("title") or btitle
            bauthor = bmeta.get("author") or ""
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("bookshelf.cover_thumbnail metadata %s: %s", p, exc)
        # Wrap title neatly across lines inside cover
        words = btitle.split()
        lines, cur_ln = [], ""
        for w_tok in words:
            cand = (cur_ln + " " + w_tok).strip()
            if len(cand) > 18 and cur_ln:
                lines.append(cur_ln)
                cur_ln = w_tok
            else:
                cur_ln = cand
            if len(lines) >= 4:
                break
        if cur_ln and len(lines) < 5:
            lines.append(cur_ln)
        y_pos = 78
        for ln in lines:
            draw.text((34, y_pos), ln[:22], fill=(241, 245, 249))
            y_pos += 20
        if bauthor:
            draw.text((34, h - 46), bauthor[:22], fill=(176, 190, 210))

    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=82, optimize=True)
    raw = buf.getvalue()
    try:
        part = cache_file.with_name(f"{cache_file.name}.{os.getpid()}.{threading.get_ident()}.part")
        part.write_bytes(raw)
        os.replace(part, cache_file)
    except OSError:
        pass
    return raw


def sibling_chapters(path):
    """Return natural-sorted previous and next readable books in the same folder."""
    p = Path(path)
    if not p.is_file():
        return {"prev": None, "next": None, "index": 0, "total": 0}
    parent = p.parent
    siblings = sorted(
        (
            e for e in parent.iterdir()
            if e.is_file() and not e.name.startswith(".") and universal.file_ext(e.name) in BOOK_EXTS
        ),
        key=lambda e: _natural_key(e.name),
    )
    resolved = p.resolve()
    idx = -1
    for i, s in enumerate(siblings):
        if s.resolve() == resolved:
            idx = i
            break
    if idx < 0:
        return {"prev": None, "next": None, "index": 0, "total": len(siblings)}
    return {
        "prev": str(siblings[idx - 1].resolve()) if idx > 0 else None,
        "next": str(siblings[idx + 1].resolve()) if idx + 1 < len(siblings) else None,
        "index": idx + 1,
        "total": len(siblings),
    }


_PROGRESS_LOCK = threading.Lock()
_MAX_PROGRESS_ENTRIES = 500


def _progress_path():
    return appdata.data_dir() / "reading-progress.json"


def _load_progress():
    p = _progress_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("bookshelf._load_progress: %s", exc)
        return {}


def _write_progress(data):
    import os

    p = _progress_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_name(f"{p.name}.{os.getpid()}.part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(part, p)


def save_progress(path, *, page=1, total=0, zoom="", rtl=False, spread=False,
                  chapter=None, ebook_pos=None, status=None, reading_seconds=0, percent=None):
    """Persist per-book reading position, view preferences, and reading status.

    ``percent`` is how far the reader has come: 0 at the start of the book and
    100 at its end, worked out from the pages unless it's given (Book View knows
    the place more finely)."""
    import time

    resolved = str(Path(path).resolve())
    page_n = max(1, int(page or 1))
    total_n = max(0, int(total or 0))
    if total_n > 0:
        page_n = min(page_n, total_n)
    if percent is None:
        # A single page doesn't tell opened from read, so it isn't called finished.
        percent = (page_n - 1) / (total_n - 1) * 100 if total_n > 1 else 0
    percent = min(100, max(0, round(float(percent))))
    with _PROGRESS_LOCK:
        data = _load_progress()
        prev = data.get(resolved) if isinstance(data.get(resolved), dict) else {}
        prev_secs = float(prev.get("reading_seconds") or 0)
        new_secs = round(prev_secs + max(0.0, float(reading_seconds or 0)), 1)
        resolved_status = str(status or "").strip().lower()
        if resolved_status not in ("unread", "reading", "finished"):
            resolved_status = "finished" if percent >= 98 else ("reading" if (total_n > 0 or percent > 0 or page_n > 1 or chapter) else "unread")
        entry = {
            "page": page_n,
            "total": total_n,
            "percent": percent,
            "zoom": str(zoom or "")[:32],
            "rtl": bool(rtl),
            "spread": bool(spread),
            "status": resolved_status,
            "reading_seconds": new_secs,
            "updated_at": round(time.time(), 2),
        }
        if chapter is not None:
            entry["chapter"] = max(0, int(chapter))
        elif "chapter" in prev:
            entry["chapter"] = prev["chapter"]
        if isinstance(ebook_pos, dict):
            entry["ebook_pos"] = {
                "chapter": max(0, int(ebook_pos.get("chapter") or 0)),
                "ratio": max(0.0, min(1.0, float(ebook_pos.get("ratio") or 0.0))),
            }
        elif "ebook_pos" in prev:
            entry["ebook_pos"] = prev["ebook_pos"]

        data[resolved] = entry
        if len(data) > _MAX_PROGRESS_ENTRIES:
            ordered = sorted(
                data.items(),
                key=lambda kv: float((kv[1] or {}).get("updated_at") or 0),
                reverse=True,
            )
            data = dict(ordered[:_MAX_PROGRESS_ENTRIES])
        try:
            _write_progress(data)
        except OSError as exc:
            _LOG.debug("bookshelf.save_progress: %s", exc)
    return entry


def set_status(book_id, status):
    """Explicitly mark a Bookshelf item as unread, reading, or finished by its 16-char book id."""
    import time

    st_val = str(status or "").strip().lower()
    if st_val not in ("unread", "reading", "finished"):
        raise core.PdfManagerError("status must be unread, reading, or finished")
    p = find_by_id(book_id)
    if p is None or not p.is_file():
        return None
    resolved = str(p.resolve())
    with _PROGRESS_LOCK:
        data = _load_progress()
        prev = dict(data.get(resolved) or {})
        total_n = max(0, int(prev.get("total") or 0))
        page_n = max(1, int(prev.get("page") or 1))
        if st_val == "finished":
            pct = 100
            if total_n > 0:
                page_n = total_n
        elif st_val == "unread":
            pct = 0
            page_n = 1
        else:
            pct = max(1, min(97, int(prev.get("percent") or 1)))
        prev.update({
            "page": page_n,
            "total": total_n,
            "percent": pct,
            "status": st_val,
            "updated_at": round(time.time(), 2),
        })
        data[resolved] = prev
        try:
            _write_progress(data)
        except OSError as exc:
            _LOG.debug("bookshelf.set_status: %s", exc)
    return prev


def get_progress(path):
    """Return saved reading progress dict for ``path``, or None."""
    if not path:
        return None
    resolved = str(Path(path).resolve())
    with _PROGRESS_LOCK:
        entry = _load_progress().get(resolved)
    return dict(entry) if isinstance(entry, dict) else None


def get_book_details(book_id):
    """Return full enriched metadata, TOC preview, reading status, and tags for a book."""
    p = find_by_id(book_id)
    if p is None or not p.is_file():
        return None
    resolved = str(p.resolve())
    ext_lower = universal.file_ext(p)
    st = p.stat()

    meta = ebooks.read_metadata(p)
    toc_preview = []
    if ext_lower in ebooks.EBOOK_EXTS:
        try:
            doc = ebooks.parse_ebook(p, load_assets=False, parse_chapters=True)
            meta = doc["metadata"]
            toc_preview = doc.get("toc") or []
            with _BOOKMETA_LOCK:
                cache = _load_bookmeta_cache()
                cache[resolved] = {"mtime_ns": int(st.st_mtime_ns), "size_bytes": int(st.st_size), "meta": meta}
                _save_bookmeta_cache(cache)
        except Exception as exc:
            _LOG.debug("bookshelf.get_book_details %s: %s", p, exc)

    prog = get_progress(p)
    with _META_LOCK:
        umeta = (_load_meta().get(resolved) or {})
    return {
        "id": _book_id(resolved),
        "path": resolved,
        "name": p.name,
        "stem": ebooks.book_stem(p.name),
        "ext": ext_lower.lstrip(".").upper(),
        "is_ebook": ext_lower in ebooks.EBOOK_EXTS,
        "size_bytes": int(st.st_size),
        "metadata": {**meta, "title": ebooks.real_title(meta.get("title"), ebooks.book_stem(p.name)), "author": ebooks.real_author(meta.get("author"))},
        "toc": toc_preview[:40],
        "favorite": bool(umeta.get("favorite")),
        "tags": list(umeta.get("tags") or ()),
        "progress": prog,
        "status": _book_status(prog),
    }


def clear_progress(book_id_or_path):
    """Remove a book from Continue Reading progress history by book id or path."""
    target = str(book_id_or_path or "").strip()
    if not target:
        return False
    removed = False
    with _PROGRESS_LOCK:
        data = _load_progress()
        keys_to_drop = [
            k for k in data
            if k == target or _book_id(k) == target
        ]
        for k in keys_to_drop:
            data.pop(k, None)
            removed = True
        if removed:
            try:
                _write_progress(data)
            except OSError as exc:
                _LOG.debug("bookshelf.clear_progress: %s", exc)
    return removed


def clear_all_progress():
    """Clear all Continue Reading progress entries and return how many were removed."""
    with _PROGRESS_LOCK:
        data = _load_progress()
        count = len(data)
        if count:
            try:
                _write_progress({})
            except OSError as exc:
                _LOG.debug("bookshelf.clear_all_progress: %s", exc)
    return count


def titles_of(paths):
    """{path: (title, author)} of these books (kept from the last time each was read)."""
    out, dirty = {}, False
    with _BOOKMETA_LOCK:
        cache = _load_bookmeta_cache()
        for raw in paths:
            p = Path(raw)
            try:
                st = p.stat()
            except OSError:
                continue
            meta, new = _cached_book_metadata(p, universal.file_ext(p), int(st.st_mtime_ns), int(st.st_size), cache)
            dirty = dirty or new
            out[raw] = (ebooks.real_title(meta.get("title"), ebooks.book_stem(p.name)), ebooks.real_author(meta.get("author")))
        if dirty:
            _save_bookmeta_cache(cache)
    return out


def list_recent_progress(limit=12, *, _prog_map=None):
    """Return up to ``limit`` recently read books that still exist on disk."""
    data = _prog_map if _prog_map is not None else _load_progress()
    ranked = sorted(
        data.items(),
        key=lambda kv: float((kv[1] or {}).get("updated_at") or 0),
        reverse=True,
    )
    out = []
    for raw_path, prog in ranked:
        if len(out) >= limit:
            break
        if not isinstance(prog, dict):
            continue
        p = Path(raw_path)
        ext_lower = universal.file_ext(p)
        if not p.is_file() or ext_lower not in BOOK_EXTS:
            continue
        out.append({
            "id": _book_id(raw_path),
            "path": raw_path,
            "name": p.name,
            "stem": ebooks.book_stem(p.name),
            "ext": ext_lower.lstrip(".").upper(),
            "folder": p.parent.name or str(p.parent),
            "progress": dict(prog),
        })
    return out


def _make_snippet(text, pos, length, radius=64):
    clean = " ".join(text.split())
    if not clean:
        return ("", "", "")
    # Re-locate inside whitespace-normalized string for clean UI rendering
    idx = clean.lower().find(text[pos:pos + length].lower())
    if idx < 0:
        idx = min(max(0, pos), max(0, len(clean) - 1))
    start = max(0, idx - radius)
    end = min(len(clean), idx + length + radius)
    before = ("…" if start > 0 else "") + clean[start:idx]
    match = clean[idx:idx + length]
    after = clean[idx + length:end] + ("…" if end < len(clean) else "")
    return (before, match, after)


def _search_pdf(path, query_lower, max_hits=3):
    from pypdf import PdfReader

    hits = []
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    return hits
            except Exception as exc:  # noqa: BLE001
                _LOG.debug("bookshelf._search_pdf decrypt %s: %s", path, exc)
                return hits
        for page_idx, page in enumerate(reader.pages, 1):
            try:
                txt = page.extract_text() or ""
            except Exception as exc:  # noqa: BLE001
                _LOG.debug("bookshelf._search_pdf page %s #%d: %s", path, page_idx, exc)
                continue
            pos = txt.lower().find(query_lower)
            if pos >= 0:
                before, match, after = _make_snippet(txt, pos, len(query_lower))
                hits.append({
                    "page": page_idx,
                    "before": before,
                    "match": match,
                    "after": after,
                })
                if len(hits) >= max_hits:
                    break
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("bookshelf._search_pdf %s: %s", path, exc)
    return hits


def _search_epub(path, query_lower, max_hits=3):
    hits = []
    try:
        book = ebooks.parse_epub(path, load_assets=False, parse_chapters=True)
        for chap_idx, ch in enumerate(book.get("chapters") or (), 1):
            txt = " ".join((b.get("text") or "") for b in (ch.get("blocks") or ()) if b.get("text"))
            pos = txt.lower().find(query_lower)
            if pos >= 0:
                before, match, after = _make_snippet(txt, pos, len(query_lower))
                hits.append({
                    "page": chap_idx,
                    "before": before,
                    "match": match,
                    "after": after,
                })
                if len(hits) >= max_hits:
                    break
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("bookshelf._search_epub %s: %s", path, exc)
    return hits


def _natural_sort_key_epub(name):
    return _natural_key(name)


def search_library(query, *, limit=50, max_per_book=3):
    """Offline full-text search across all PDFs and E-Books in configured Bookshelf folders
    backed by a persistent incremental SQLite FTS5 index."""
    from pdfmanager import library_index

    all_items = _all_items_cached(list_folders())
    res = library_index.search_fts(query, all_items, limit=limit, max_per_book=max_per_book)
    titles = {item["id"]: item["title"] for item in all_items}
    for hit in res.get("results") or ():
        hit.pop("excerpt", None)
        hit["title"] = titles.get(hit["id"], hit["stem"])
    return res


def ask_library(query, *, top_k=6, model=None):
    """Answer a question across all Bookshelf PDFs & E-Books with local-LLM citations."""
    from pdfmanager import library_index

    all_items = _all_items_cached(list_folders())
    res = library_index.ask_library(query, all_items, top_k=top_k, model=model)
    titles = {item["id"]: item["title"] for item in all_items}
    for source in res.get("citations") or ():
        source["title"] = titles.get(source["id"], source["stem"])
    return res


def index_status():
    """Return SQLite FTS5 library index statistics."""
    from pdfmanager import library_index

    return library_index.index_status()


def rebuild_index():
    """Force a fresh Bookshelf folder scan and incremental FTS5 index sync."""
    global _SCAN_KEY
    from pdfmanager import library_index

    with _CACHE_LOCK:
        _SCAN_KEY = None
    all_items = _all_items_cached(list_folders())
    sync_stats = library_index.sync_index(all_items)
    status = library_index.index_status()
    return {**status, "sync": sync_stats}


_META_LOCK = threading.Lock()

_AUTO_TAG_RULES = (
    ("Invoices & Receipts", (
        "invoice", "receipt", "subtotal", "total due", "amount due",
        "tax invoice", "bill to", "payment due", "purchase order", "order summary",
    )),
    ("Contracts & Legal", (
        "agreement", "hereinafter", "witnesseth", "indemnify", "indemnification",
        "governing law", "non-disclosure", "confidentiality agreement", "lease agreement",
        "terms and conditions", "parties hereto", "contract",
    )),
    ("Research Papers", (
        "abstract", "doi:", "arxiv", "methodology", "et al.", "bibliography",
        "literature review", "peer-reviewed", "proceedings of",
    )),
    ("Textbooks & Study", (
        "syllabus", "textbook", "workbook", "homework", "exercises",
        "lecture notes", "study guide", "practice exam", "chapter 1",
    )),
    ("Manuals & Specs", (
        "user manual", "datasheet", "specification", "installation guide",
        "troubleshooting", "quick start", "owner's manual", "reference manual",
    )),
    ("Reports & Finance", (
        "quarterly report", "annual report", "balance sheet", "income statement",
        "executive summary", "financial statement", "audit report", "cash flow",
    )),
    ("Manga / Comics", (
        "manga", "tankobon", "comic", "doujin", "vol.", "volume ", "ch.", "chapter ",
    )),
)


def _meta_path():
    return appdata.data_dir() / "bookshelf-meta.json"


def _load_meta():
    p = _meta_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("bookshelf._load_meta: %s", exc)
        return {}


def _write_meta(data):
    _atomic_write_json(_meta_path(), data)


def _clean_tags(tags):
    out = []
    seen = set()
    for raw in tags or ():
        t = " ".join(str(raw or "").strip().split())[:32]
        if not t:
            continue
        low = t.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(t)
        if len(out) >= 12:
            break
    return out


def toggle_favorite(book_id, favorite=None):
    """Toggle or set the favorite flag for a Bookshelf item by its 16-char book id."""
    p = find_by_id(book_id)
    if p is None or not p.is_file():
        return None
    key = str(p.resolve())
    with _META_LOCK:
        meta = _load_meta()
        entry = dict(meta.get(key) or {})
        new_val = (not bool(entry.get("favorite"))) if favorite is None else bool(favorite)
        entry["favorite"] = new_val
        tags = _clean_tags(entry.get("tags"))
        if tags:
            entry["tags"] = tags
        else:
            entry.pop("tags", None)
        if not entry.get("favorite") and not entry.get("tags"):
            meta.pop(key, None)
        else:
            meta[key] = entry
        try:
            _write_meta(meta)
        except OSError as exc:
            _LOG.debug("bookshelf.toggle_favorite: %s", exc)
    return {"id": book_id, "favorite": new_val, "tags": tags}


def set_tags(book_id, tags):
    """Set custom tags for a Bookshelf item by its 16-char book id."""
    p = find_by_id(book_id)
    if p is None or not p.is_file():
        return None
    key = str(p.resolve())
    cleaned = _clean_tags(tags)
    with _META_LOCK:
        meta = _load_meta()
        entry = dict(meta.get(key) or {})
        fav = bool(entry.get("favorite"))
        if cleaned:
            entry["tags"] = cleaned
        else:
            entry.pop("tags", None)
        if not fav and not cleaned:
            meta.pop(key, None)
        else:
            entry["favorite"] = fav
            meta[key] = entry
        try:
            _write_meta(meta)
        except OSError as exc:
            _LOG.debug("bookshelf.set_tags: %s", exc)
    return {"id": book_id, "favorite": fav, "tags": cleaned}


def suggest_tags_for_book(path):
    """Classify a single book offline using embedded metadata, subjects/genres, filename, and text."""
    p = Path(path)
    ext = universal.file_ext(p)
    tags = []
    if ext in (".cbz", ".cbr"):
        tags.append("Manga / Comics")
        if ext == ".cbz":
            try:
                bmeta = ebooks.read_metadata(p)
                tags.extend((bmeta.get("subjects") or ())[:2])
            except Exception as exc:  # noqa: BLE001
                _LOG.debug("bookshelf.suggest_tags cbz %s: %s", p, exc)
        return _clean_tags(tags)[:3]

    if ext in ebooks.EBOOK_EXTS:
        tags.append("E-Books")
        try:
            bmeta = ebooks.read_metadata(p)
            tags.extend((bmeta.get("subjects") or ())[:3])
        except Exception:
            bmeta = {}
    else:
        bmeta = {}

    haystack_parts = [
        ebooks.book_stem(p).replace("_", " ").replace("-", " "),
        p.parent.name,
        bmeta.get("title") or "",
        bmeta.get("description") or "",
        " ".join(bmeta.get("subjects") or ()),
    ]
    if ext == ".pdf":
        try:
            reader = core.open_pdf(p)
            for page in reader.pages[:2]:
                txt = (page.extract_text() or "").strip()
                if txt:
                    haystack_parts.append(txt[:1800])
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("bookshelf.suggest_tags_for_book %s: %s", p, exc)

    haystack = " ".join(haystack_parts).lower()
    for label, keywords in _AUTO_TAG_RULES:
        score = sum(1 for kw in keywords if kw in haystack)
        threshold = 1 if label in ("Invoices & Receipts", "Manga / Comics") else 2
        if score >= threshold:
            tags.append(label)
        elif score == 1 and any(kw in p.stem.lower() for kw in keywords):
            tags.append(label)

    return _clean_tags(tags)[:4]


def auto_tag_library(*, overwrite=False):
    """Run offline smart auto-categorization across all configured Bookshelf items."""
    all_items = _all_items_cached(list_folders())
    tagged_books = 0
    with _META_LOCK:
        meta = _load_meta()
        for it in all_items:
            key = it["path"]
            existing = dict(meta.get(key) or {})
            cur_tags = _clean_tags(existing.get("tags"))
            suggested = suggest_tags_for_book(key)
            if not suggested:
                continue
            merged = suggested if overwrite else _clean_tags([*cur_tags, *suggested])
            if merged != cur_tags:
                existing["tags"] = merged
                existing["favorite"] = bool(existing.get("favorite"))
                meta[key] = existing
                tagged_books += 1
        try:
            _write_meta(meta)
        except OSError as exc:
            _LOG.debug("bookshelf.auto_tag_library: %s", exc)
    return {
        "tagged_books": tagged_books,
        "total_books": len(all_items),
    }


