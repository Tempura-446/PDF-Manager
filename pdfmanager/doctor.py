# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Self-diagnostic engine health report (zero network, zero telemetry).

Inspects every core and optional PDF, OCR, AI, TTS, CAD, and Office backend so
missing optional dependencies or partial model installs are reported clearly
instead of failing silently.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import platform
import shutil
import sys
from typing import Any

from pdfmanager import __version__


def _probe_module(mod_name: str, dist_name: str | None = None) -> dict[str, Any]:
    try:
        importlib.import_module(mod_name)
        ver = None
        try:
            ver = importlib.metadata.version(dist_name or mod_name)
        except importlib.metadata.PackageNotFoundError:
            ver = None
        return {"available": True, "version": ver}
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def _probe_binary(*names: str) -> dict[str, Any]:
    for name in names:
        found = shutil.which(name)
        if found:
            return {"available": True, "binary": name, "path": found}
    return {"available": False, "binary": names[0] if names else ""}


def health_report() -> dict[str, Any]:
    """Return a structured offline health report of all ZPDF engines and models."""
    core_engines = {
        "pypdf": _probe_module("pypdf"),
        "pypdfium2": _probe_module("pypdfium2"),
        "pillow": _probe_module("PIL", "Pillow"),
        "pikepdf": _probe_module("pikepdf"),
        "pymupdf": _probe_module("fitz", "PyMuPDF"),
    }

    ort_info = _probe_module("onnxruntime")
    if ort_info["available"]:
        try:
            import onnxruntime as ort

            ort_info["providers"] = list(ort.get_available_providers() or ())
        except Exception as exc:
            ort_info["providers_error"] = str(exc)

    optional_engines = {
        "rapidocr": _probe_module("rapidocr"),
        "onnxruntime": ort_info,
        "ctranslate2": _probe_module("ctranslate2"),
        "sentencepiece": _probe_module("sentencepiece"),
        "kokoro_onnx": _probe_module("kokoro_onnx"),
        "ezdxf": _probe_module("ezdxf"),
        "pyhanko": _probe_module("pyhanko"),
    }

    external_tools = {
        "tesseract": _probe_binary("tesseract"),
        "ghostscript": _probe_binary("gs", "gswin64c", "gswin32c"),
        "libreoffice": _probe_binary("soffice", "libreoffice"),
        "unrar": _probe_binary("unrar", "bsdtar", "7z"),
    }

    try:
        from pdfmanager import tts

        tts_info = tts.available_backends()
    except Exception as exc:
        tts_info = {"error": str(exc)}

    try:
        from pdfmanager import models_manager

        models = models_manager.list_models()
    except Exception as exc:
        models = [{"error": str(exc)}]

    core_ok = all(core_engines[k]["available"] for k in ("pypdf", "pypdfium2", "pillow"))
    return {
        "ok": core_ok,
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "core_engines": core_engines,
        "optional_engines": optional_engines,
        "external_tools": external_tools,
        "tts": tts_info,
        "models": models,
    }
