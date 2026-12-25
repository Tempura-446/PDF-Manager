# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Unified offline AI model manager for OCR and Manga AI packs.

Reports installation status and disk usage, downloads models on demand, and
removes cached weights cleanly from disk.
"""

import logging
from pathlib import Path

from pdfmanager import core

_LOG = logging.getLogger("zpdf")
_PACK_LOCKS = {}

_PACK_DEFS = (
    {
        "id": "ppocr_v6",
        "name": "Best accuracy for reading scans",
        "category": "OCR",
        "description": "Reads 50 languages, slower and most accurate. Used when Reading accuracy is Best. (PP-OCRv6 Medium)",
        "approx_mb": 139,
    },
    {
        "id": "ppocr_v6_small",
        "name": "Standard reading of scans",
        "category": "OCR",
        "description": "Reads 50 languages. Built in, nothing to download. (PP-OCRv6 Small)",
        "approx_mb": 16,
    },
    {
        "id": "ppocr_v6_tiny",
        "name": "Fastest reading of scans",
        "category": "OCR",
        "description": "About 2.4× faster than Standard on pages in Latin letters, but much less accurate on Chinese and Japanese. Once installed, Standard uses it. (PP-OCRv6 Tiny)",
        "approx_mb": 4,
    },
    {
        "id": "manga_detector",
        "name": "Manga: finding speech bubbles",
        "category": "Manga AI",
        "description": "Finds speech bubbles, shouts and words outside bubbles. (RT-DETR v2)",
        "approx_mb": 11,
    },
    {
        "id": "manga_ocr",
        "name": "Manga: reading the words",
        "category": "Manga AI",
        "description": "Reads Japanese, Chinese and English bubbles, handwriting and sound effects. (Baberu OCR v1.2)",
        "approx_mb": 122,
    },
    {
        "id": "manga_inpaint",
        "name": "Manga: cleaning the picture",
        "category": "Manga AI",
        "description": "Takes the old words off the drawing before the new ones go on. (LaMa)",
        "approx_mb": 60,
    },
    {
        "id": "kokoro_tts",
        "name": "Natural voices for reading aloud",
        "category": "Audiobook",
        "description": "English, Japanese and Chinese voices, for Read aloud and audiobooks. (Kokoro-82M)",
        "approx_mb": 115,
    },
)

_MANGA_MAP = {
    "manga_detector": "detector",
    "manga_ocr": "ocr",
    "manga_inpaint": "inpaint",
}

_OCR_V6_TIERS = {
    "ppocr_v6": "medium",
    "ppocr_v6_small": "small",
    "ppocr_v6_tiny": "tiny",
}


def _ppocr_v6_paths():
    from pdfmanager import ocr

    base = Path(ocr.models_dir())
    v6 = [base / "best_v6_det.onnx", base / "best_v6_rec.onnx"]
    if all(p.is_file() and p.stat().st_size > 0 for p in v6):
        return v6
    v5 = [base / "best_det.onnx", base / "best_rec.onnx"]
    if all(p.is_file() and p.stat().st_size > 0 for p in v5):
        return v5
    return v6


def _ppocr_v6_tier_paths(tier):
    if tier == "medium":
        return _ppocr_v6_paths()
    from pdfmanager import ocr

    base = Path(ocr.models_dir())
    return [base / f"v6_{tier}_det.onnx", base / f"v6_{tier}_rec.onnx"]


def _is_builtin(pack_id):
    """Whether ``pack_id`` ships inside an installed engine (PP-OCRv6 Small in
    rapidocr >= 3.9), so it is always available and never downloaded or removed."""
    if pack_id != "ppocr_v6_small":
        return False
    from pdfmanager.ocr import models as ocr_models

    return ocr_models.bundled_standard_v6()


def _pack_paths(pack_id):
    if pack_id in _OCR_V6_TIERS:
        return _ppocr_v6_tier_paths(_OCR_V6_TIERS[pack_id])
    if pack_id in _MANGA_MAP:
        from pdfmanager.translate import manga_ai

        return list(manga_ai._component_paths(_MANGA_MAP[pack_id]))
    if pack_id == "kokoro_tts":
        from pdfmanager import tts

        return list(tts._kokoro_paths())
    raise core.PdfManagerError(f"unknown AI model pack: {pack_id!r}")


def _dir_or_files_size(paths):
    total = 0
    for p in paths:
        path = Path(p)
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                pass
    return total


def list_models():
    """Return status dicts for all manageable offline AI model packs."""
    out = []
    for spec in _PACK_DEFS:
        pid = spec["id"]
        paths = _pack_paths(pid)
        builtin = _is_builtin(pid)
        installed = builtin or (bool(paths) and all(Path(p).is_file() and Path(p).stat().st_size > 0 for p in paths))
        # (Of a pack that is built in now: what an older ZPDF had downloaded, no longer used.)
        size_bytes = _dir_or_files_size(paths) if installed else 0
        out.append({
            **spec,
            "installed": installed,
            "builtin": builtin,
            "size_bytes": size_bytes,
        })
    return out


def download_model(pack_id):
    """Download the requested offline AI model pack and return its updated status."""
    import threading

    lock = _PACK_LOCKS.setdefault(pack_id, threading.Lock())
    with lock:
        if _is_builtin(pack_id):
            pass  # shipped inside the OCR engine itself; nothing to fetch
        elif pack_id == "ppocr_v6":
            from pdfmanager.ocr import models as ocr_models

            ocr_models._best_model("det")
            ocr_models._best_model("rec")
            ocr_models.reset()
        elif pack_id in _OCR_V6_TIERS:
            from pdfmanager.ocr import models as ocr_models

            tier = _OCR_V6_TIERS[pack_id]
            ocr_models._v6_tier_model("det", tier=tier)
            ocr_models._v6_tier_model("rec", tier=tier)
            ocr_models.reset()
        elif pack_id in _MANGA_MAP:
            from pdfmanager.translate import manga_ai

            comp = _MANGA_MAP[pack_id]
            manga_ai.ensure_manga_ai(components=(comp,), download=True)
            manga_ai.reset(comp)
        elif pack_id == "kokoro_tts":
            from pdfmanager import i18n, tts

            dest_dir = tts._kokoro_paths()[0].parent
            dest_dir.mkdir(parents=True, exist_ok=True)
            for fname, url in tts.KOKORO_FILES:
                i18n._http_download_to_file(url, dest_dir / fname, progress_label=f"Downloading {fname}")
            tts.reset()
        else:
            raise core.PdfManagerError(f"unknown AI model pack: {pack_id!r}")
    return {"downloaded": pack_id, "models": list_models()}


def delete_model(pack_id):
    """Delete cached ONNX weights for ``pack_id`` and return freed bytes + updated list."""
    paths = list(_pack_paths(pack_id))  # (of a built-in pack: an old download of it)
    # Release open ONNX Runtime sessions BEFORE unlinking so RAM is freed and
    # Windows does not hit PermissionError on mapped model files.
    if pack_id in _MANGA_MAP:
        try:
            from pdfmanager.translate import manga_ai

            manga_ai.reset(_MANGA_MAP[pack_id])
            if pack_id == "manga_ocr":
                legacy_root = manga_ai.manga_ai_dir() / "ocr"
                for legacy_name in ("encoder_model.onnx", "decoder_model.onnx", "vocab.txt", "vision_fp16.onnx"):
                    cand = legacy_root / legacy_name
                    if cand not in paths:
                        paths.append(cand)
        except Exception as exc:
            _LOG.debug("models_manager.reset manga_ai: %s", exc)
    elif pack_id in _OCR_V6_TIERS:
        try:
            from pdfmanager import ocr
            from pdfmanager.ocr import models as ocr_models

            ocr_models.reset()
            if pack_id == "ppocr_v6":
                base = Path(ocr.models_dir())
                for extra in ("best_v6_det.onnx", "best_v6_rec.onnx", "best_det.onnx", "best_rec.onnx"):
                    cand = base / extra
                    if cand not in paths:
                        paths.append(cand)
        except Exception as exc:
            _LOG.debug("models_manager.reset ocr: %s", exc)
    elif pack_id == "kokoro_tts":
        try:
            from pdfmanager import tts

            tts.reset()
        except Exception as exc:
            _LOG.debug("models_manager.reset tts: %s", exc)
    freed = 0
    for p in paths:
        path = Path(p)
        if path.is_file():
            try:
                freed += path.stat().st_size
                path.unlink()
            except OSError as exc:
                _LOG.debug("models_manager.delete_model %s: %s", path, exc)
    return {"deleted": pack_id, "freed_bytes": freed, "models": list_models()}
