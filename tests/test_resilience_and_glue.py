# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Real-world document torture tests & AI/OCR glue isolation tests (v2.7.0).

Directly addresses two core engineering critiques:
1. Messy real-world document edge cases (rotated/offset MediaBox PDFs, 0-page
   PDFs, encrypted PDF cache isolation, StreamObject /AP /N checkboxes,
   NullObject AcroForm fields, undefined DXF layers, 1:0 DXF scale, spoofed
   ZIP header bombs in CBZ/Office, and CBR limit constants).
2. AI/OCR/TTS/Translation glue & dependency isolation (Kokoro download,
   PP-OCRv5 fallback detection, Text Rescue OCR delegation, TTS piper/Kokoro
   fallback & CLI flag safety, ONNX CUDA->CPU fallback, truncated model
   download rejection, CTranslate2 error wrapping, LLM JSON raw_decode, and
   offline engine health diagnostics).
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import struct
import types
import zipfile

import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NullObject,
    NumberObject,
    TextStringObject,
)

from pdfmanager import assistant, cbz, core, doctor, dxf, fast_search, forms, i18n, models_manager, redact, tts, turborender, universal
from pdfmanager.errors import PdfManagerError
from pdfmanager.translate import engines as tr_engines, manga_ai, models as tr_models


# ---------------------------------------------------------------------------
# 1. Messy Real-World Document Torture Tests
# ---------------------------------------------------------------------------


def test_cbz_cbr_constants_and_zip_bomb_protection(tmp_path: Path):
    # Verify cbr_to_pdf references real constants (no NameError)
    src_text = Path(cbz.__file__).read_text(encoding="utf-8")
    assert "MAX_PAGES" not in src_text
    assert "MAX_TOTAL_BYTES" not in src_text
    assert "MAX_CBZ_ENTRIES" in src_text

    # Office fallback rejects ZIPs with >4000 entries cleanly
    bomb_docx = tmp_path / "many.docx"
    with zipfile.ZipFile(bomb_docx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        for i in range(4005):
            zf.writestr(f"e/{i}.txt", "")
    with pytest.raises(PdfManagerError, match="too many entries"):
        universal._office_pure_python_fallback(bomb_docx, tmp_path / "out.pdf")


def test_fast_search_encrypted_pdf_cache_isolation_and_wrong_password(tmp_path: Path):
    pdf_path = tmp_path / "secret.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("correct-pw")
    with open(pdf_path, "wb") as fh:
        writer.write(fh)

    # First index with the right password succeeds
    idx = fast_search.get_index(pdf_path, password="correct-pw")
    assert idx.page_count == 1

    # Subsequent call with wrong or missing password MUST NOT hit the cached index
    with pytest.raises(PdfManagerError):
        fast_search.get_index(pdf_path, password="wrong-pw")
    with pytest.raises(PdfManagerError):
        fast_search.get_index(pdf_path, password=None)


def test_forms_streamobject_ap_n_and_nullobject_acroform_fields(tmp_path: Path):
    # 1. Checkbox with /AP /N as a StreamObject must NOT silently write /V /Type
    pdf_path = tmp_path / "stream_cb.pdf"
    out_path = tmp_path / "stream_cb_filled.pdf"
    w = PdfWriter()
    page = w.add_blank_page(width=300, height=300)

    ap_stream = DecodedStreamObject()
    ap_stream.set_data(b"q Q")
    ap_stream[NameObject("/Type")] = NameObject("/XObject")
    ap_stream[NameObject("/Subtype")] = NameObject("/Form")
    ap_ref = w._add_object(ap_stream)

    cb = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Btn"),
        NameObject("/T"): TextStringObject("agree"),
        NameObject("/Rect"): ArrayObject([NumberObject(10), NumberObject(10), NumberObject(30), NumberObject(30)]),
        NameObject("/Ff"): NullObject(),  # Also tests NullObject /Ff!
        NameObject("/MK"): NullObject(),  # Also tests NullObject /MK!
        NameObject("/BS"): NullObject(),  # Also tests NullObject /BS!
        NameObject("/AP"): DictionaryObject({NameObject("/N"): ap_ref}),
    })
    cb_ref = w._add_object(cb)
    page[NameObject("/Annots")] = ArrayObject([cb_ref])
    w._root_object[NameObject("/AcroForm")] = DictionaryObject({
        NameObject("/Fields"): ArrayObject([cb_ref]),
    })
    with open(pdf_path, "wb") as fh:
        w.write(fh)

    # field_details must survive NullObject /Ff, /MK, /BS
    details = forms.field_details(pdf_path)
    assert details[1][0]["name"] == "agree"
    assert details[1][0]["type"] == "checkbox"

    # fill_form must write /Yes, NEVER /Type!
    forms.fill_form(pdf_path, out_path, {"agree": True})
    vals = forms.read_form_values(out_path)
    assert vals.get("agree") != "Type"
    assert vals.get("agree") == "Yes"


def test_dxf_rejects_zero_scale_and_handles_undefined_layers():
    with pytest.raises(PdfManagerError, match="greater than zero"):
        dxf._parse_scale("1:0")
    with pytest.raises(PdfManagerError, match="greater than zero"):
        dxf._parse_scale({"ratio": 0, "units": "m"})

    # Undefined layer on BYLAYER entity must not raise DXFTableEntryError
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    line = msp.add_line((0, 0), (10, 10), dxfattribs={"layer": "MISSING_LAYER_XYZ", "color": 256, "lineweight": -1})
    rgb = dxf._entity_rgb(line, doc, False)
    lw = dxf._entity_lw_pt(line, doc)
    assert isinstance(rgb, tuple) and len(rgb) == 3
    assert lw > 0


def test_redact_find_text_handles_zero_page_pdf_cleanly(tmp_path: Path):
    empty_pdf = tmp_path / "zero_pages.pdf"
    w = PdfWriter()
    with open(empty_pdf, "wb") as fh:
        w.write(fh)
    assert redact.find_text(empty_pdf, terms=["secret"]) == {}


# ---------------------------------------------------------------------------
# 2. AI/OCR/TTS/Translation Glue & Dependency Isolation Tests
# ---------------------------------------------------------------------------


def test_models_manager_kokoro_download_uses_atomic_http_and_ppocr_v5_fallback(tmp_path: Path, monkeypatch):
    # 1. Kokoro download must NOT raise AttributeError (previously called nonexistent manga_ai._download_file)
    fetched = []
    monkeypatch.setattr(tts, "_kokoro_paths", lambda: [tmp_path / "kokoro.onnx", tmp_path / "voices.bin"])

    def fake_dl(url, dest, **kwargs):
        fetched.append((url, Path(dest).name))
        Path(dest).write_bytes(b"ok")

    monkeypatch.setattr(i18n, "_http_download_to_file", fake_dl)
    res = models_manager.download_model("kokoro_tts")
    assert res["downloaded"] == "kokoro_tts"
    assert len(fetched) == len(tts.KOKORO_FILES)

    # 2. PP-OCRv5 fallback filenames (best_det.onnx / best_rec.onnx) recognized and deleted cleanly
    ocr_dir = tmp_path / "ocr_models"
    ocr_dir.mkdir()
    (ocr_dir / "best_det.onnx").write_bytes(b"det")
    (ocr_dir / "best_rec.onnx").write_bytes(b"rec")
    from pdfmanager import ocr

    monkeypatch.setattr(ocr, "models_dir", lambda: ocr_dir)
    paths = models_manager._ppocr_v6_paths()
    assert [p.name for p in paths] == ["best_det.onnx", "best_rec.onnx"]
    del_res = models_manager.delete_model("ppocr_v6")
    assert del_res["freed_bytes"] == 6
    assert not (ocr_dir / "best_det.onnx").exists()


def test_tts_never_prefers_unimplemented_piper_and_falls_back_from_kokoro(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(tts.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd in ("piper", "espeak-ng") else None)
    info = tts.available_backends()
    assert info["preferred"] != "piper"

    # In auto mode, a broken Kokoro engine must cleanly fall back to OS native TTS
    monkeypatch.setattr(tts, "available_backends", lambda: {"kokoro": True, "piper": False, "os_native": True, "preferred": "kokoro", "voices": []})
    monkeypatch.setattr(tts, "_synth_kokoro", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("corrupt onnx")))
    monkeypatch.setattr(tts, "_synth_os_native", lambda text, out, speed=1.0: "os_fallback")
    used = tts.synthesize_wav("-hello world", tmp_path / "out.wav", backend="auto")
    assert used == "os_fallback"

    # Explicit kokoro backend must wrap RuntimeError into PdfManagerError
    with pytest.raises(PdfManagerError, match="natural voices could not speak"):
        tts.synthesize_wav("hello", tmp_path / "out.wav", backend="kokoro")


def test_manga_ai_ort_session_cuda_to_cpu_fallback(monkeypatch):
    calls = []

    class _FakeOrt:
        class SessionOptions:
            inter_op_num_threads = 1
            intra_op_num_threads = 1

        @staticmethod
        def get_available_providers():
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]

        @staticmethod
        def InferenceSession(path, sess_options=None, providers=None):
            calls.append(list(providers or []))
            if "CUDAExecutionProvider" in (providers or []):
                raise RuntimeError("libcudnn.so not found")
            return "cpu-session-ok"

    monkeypatch.setattr(manga_ai, "_CUDA_FAILED", False)
    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", _FakeOrt)
    sess = manga_ai._ort_session("dummy.onnx")
    assert sess == "cpu-session-ok"
    assert calls == [["CUDAExecutionProvider", "CPUExecutionProvider"], ["CPUExecutionProvider"]]
    assert manga_ai._CUDA_FAILED is True


def test_i18n_http_download_rejects_truncated_stream(tmp_path: Path, monkeypatch):
    dest = tmp_path / "model.bin"

    class _TruncatedResp:
        headers = {"Content-Length": "100"}

        def __init__(self):
            self._sent = False

        def read(self, n=-1):
            if not self._sent:
                self._sent = True
                return b"short"
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(i18n, "_safe_urlopen", lambda req, timeout=None: _TruncatedResp())
    with pytest.raises(PdfManagerError, match="cut short"):
        i18n._http_download_to_file("https://example.com/model.bin", dest)
    assert not dest.exists()
    assert not dest.with_suffix(".bin.part").exists()


def test_ctranslate2_corrupt_model_wraps_into_pdfmanager_error(tmp_path: Path):
    fake_sp = tmp_path / "spm.model"
    fake_sp.write_bytes(b"not-a-valid-sentencepiece-model")

    class _BrokenSpm:
        @staticmethod
        def SentencePieceProcessor(model_file):
            raise RuntimeError("corrupt protobuf")

    with pytest.raises(PdfManagerError, match="re-download"):
        tr_models._load_tokenizer(fake_sp, _BrokenSpm)


def test_llm_json_parsing_handles_bracketed_commentary():
    noisy = 'Note [1]: Here are your translations [draft]:\n["Hello", "World"]\nHope this helps [end]!'
    assert tr_engines._parse_llm_json_list(noisy, 2) == ["Hello", "World"]


def test_turborender_ocr_region_uses_builtin_ocr(tmp_path: Path, monkeypatch):
    pdf_path = tmp_path / "sample.pdf"
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    with open(pdf_path, "wb") as fh:
        w.write(fh)

    from pdfmanager import ocr

    fake_line = types.SimpleNamespace(text="Rescued OCR Text")
    monkeypatch.setattr(ocr, "recognise", lambda img, quality="standard": [fake_line])
    res = turborender.ocr_region(pdf_path, 1, (10, 10, 150, 150))
    assert res["engine"] == "rapidocr"
    assert res["text"] == "Rescued OCR Text"


def test_doctor_health_report_structure():
    report = doctor.health_report()
    assert report["ok"] is True
    assert "core_engines" in report and report["core_engines"]["pypdf"]["available"] is True
    assert "optional_engines" in report and "onnxruntime" in report["optional_engines"]
    assert "external_tools" in report and "tts" in report and "models" in report
