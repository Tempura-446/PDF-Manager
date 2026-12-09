# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Architecture & contract tests for Phase 2 refactoring (errors, engines, CLI, dispatch, GUI)."""

import ast
import os
from pathlib import Path

import pytest
from pypdf import PdfWriter
from reportlab.pdfgen import canvas

from pdfmanager import cli, core, engines
from pdfmanager.errors import (
    PdfCorruptError,
    PdfEngineError,
    PdfManagerError,
    PdfPasswordError,
    PdfResourceLimitError,
)
from pdfmanager.gui import Handler
from pdfmanager.server.common import UserError
from pdfmanager.server.operations.dispatch import FILE_OP_HANDLERS, _run_file_op

ROOT = Path(__file__).resolve().parent.parent


def _make_sample_pdf(path: Path, text: str = "Phase2 Architecture Sample") -> Path:
    c = canvas.Canvas(str(path), pagesize=(200, 300))
    c.drawString(20, 250, text)
    c.showPage()
    c.save()
    return path


def _make_encrypted_pdf(path: Path, password: str = "secret") -> Path:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=300)
    writer.encrypt(password)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _find_function_node(rel_path: str, func_name: str, class_name: str | None = None) -> ast.FunctionDef:
    tree = ast.parse((ROOT / rel_path).read_text(encoding="utf-8"))
    nodes = tree.body
    if class_name is not None:
        for node in nodes:
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                nodes = node.body
                break
    for node in nodes:
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            return node
    raise AssertionError(f"Function {func_name!r} not found in {rel_path}")


# --------------------------------------------------------------------------
# 1. Error hierarchy
# --------------------------------------------------------------------------


def test_error_hierarchy_subclasses():
    for exc_cls in (PdfPasswordError, PdfCorruptError, PdfEngineError, PdfResourceLimitError):
        assert issubclass(exc_cls, PdfManagerError)
        assert issubclass(exc_cls, core.PdfManagerError)


# --------------------------------------------------------------------------
# 2. Unified engine & atomic-write interfaces (pdfmanager/engines.py)
# --------------------------------------------------------------------------


def test_atomic_write_bytes_and_cleanup_on_failure(tmp_path):
    target = tmp_path / "out.bin"
    engines.atomic_write_bytes(target, b"initial")
    assert target.read_bytes() == b"initial"

    def _fail_write(fh):
        fh.write(b"partial")
        raise RuntimeError("disk full")

    with pytest.raises(RuntimeError, match="disk full"):
        engines.atomic_write_file(target, _fail_write, suffix=".part")

    assert target.read_bytes() == b"initial"
    assert [p.name for p in tmp_path.iterdir()] == ["out.bin"]


def test_atomic_write_rejects_directory_and_symlink(tmp_path):
    subdir = tmp_path / "folder"
    subdir.mkdir()
    with pytest.raises(PdfManagerError, match="folder"):
        engines.atomic_write_bytes(subdir, b"data")

    real_file = tmp_path / "real.txt"
    real_file.write_bytes(b"safe")
    link = tmp_path / "link.txt"
    try:
        os.symlink(real_file, link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        with pytest.raises(PdfManagerError, match="invalid target path"):
            engines.atomic_write_bytes(link, b"overwrite", reject_symlink=True)
        assert real_file.read_bytes() == b"safe"


def test_open_pypdf_raw_and_is_raw_readable(tmp_path):
    valid_pdf = _make_sample_pdf(tmp_path / "valid.pdf")
    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\ntruncated without trailer")
    enc_pdf = _make_encrypted_pdf(tmp_path / "encrypted.pdf", "pw123")

    reader = engines.open_pypdf(valid_pdf, raw=True)
    assert len(reader.pages) == 1
    assert engines.is_raw_pypdf_readable(valid_pdf) is True

    assert engines.is_raw_pypdf_readable(corrupt_pdf) is False
    with pytest.raises(PdfCorruptError):
        engines.open_pypdf(corrupt_pdf, raw=True)

    assert engines.is_raw_pypdf_readable(enc_pdf) is False
    with pytest.raises(PdfPasswordError):
        engines.open_pypdf(enc_pdf, raw=True)

    assert engines.is_raw_pypdf_readable(enc_pdf, password="pw123") is True
    unlocked = engines.open_pypdf(enc_pdf, password="pw123", raw=True)
    assert len(unlocked.pages) == 1


def test_open_qpdf_context_close_and_errors(tmp_path, monkeypatch):
    valid_pdf = _make_sample_pdf(tmp_path / "valid.pdf")
    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"not a pdf")
    enc_pdf = _make_encrypted_pdf(tmp_path / "encrypted.pdf", "pw123")

    closed = []
    orig_open_pikepdf = core.open_pikepdf

    def _tracked_open(path, password=None, **kwargs):
        pdf = orig_open_pikepdf(path, password, **kwargs)
        orig_close = pdf.close

        def _spy_close():
            closed.append(str(path))
            return orig_close()

        pdf.close = _spy_close
        return pdf

    monkeypatch.setattr(core, "open_pikepdf", _tracked_open)

    with engines.open_qpdf(valid_pdf) as pdf:
        assert len(pdf.pages) == 1
    assert closed == [str(valid_pdf)]

    with pytest.raises(PdfPasswordError):
        with engines.open_qpdf(enc_pdf):
            pass

    with engines.open_qpdf(enc_pdf, password="pw123") as pdf:
        assert len(pdf.pages) == 1
    assert len(closed) == 2

    with pytest.raises(PdfCorruptError):
        with engines.open_qpdf(corrupt_pdf):
            pass


def test_open_pdfium_render_text_limits_and_close(tmp_path, monkeypatch):
    valid_pdf = _make_sample_pdf(tmp_path / "valid.pdf", text="Hello Engine")
    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"broken-bytes")
    enc_pdf = _make_encrypted_pdf(tmp_path / "encrypted.pdf", "pw123")

    with engines.open_pdfium(valid_pdf) as doc:
        assert len(doc) == 1
        w, h = doc.page_size(0)
        assert w == pytest.approx(200.0)
        assert h == pytest.approx(300.0)
        assert "Hello" in doc.extract_page_text(0)

        img, _ = doc.render_page(0, dpi=72)
        assert img.width == pytest.approx(200, abs=2)
        assert img.height == pytest.approx(300, abs=2)

        capped_img, _ = doc.render_page(0, dpi=72, max_pixels=1200)
        assert capped_img.width * capped_img.height <= 1250
        assert capped_img.width < img.width

    closed = []
    import pypdfium2 as pdfium

    orig_pdf_doc = pdfium.PdfDocument

    def _tracked_pdfium(path_str, password=None):
        inner = orig_pdf_doc(path_str, password=password)
        orig_close = inner.close

        def _spy_close():
            closed.append(path_str)
            return orig_close()

        inner.close = _spy_close
        return inner

    monkeypatch.setattr(pdfium, "PdfDocument", _tracked_pdfium)
    with pytest.raises(RuntimeError, match="boom"):
        with engines.open_pdfium(valid_pdf):
            raise RuntimeError("boom")
    assert closed == [str(valid_pdf)]

    with pytest.raises(PdfEngineError):
        with engines.open_pdfium(corrupt_pdf):
            pass

    with pytest.raises(PdfPasswordError):
        with engines.open_pdfium(enc_pdf):
            pass


# --------------------------------------------------------------------------
# 3. CLI parsing vs execution separation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["policy", "show", "--json"],
        ["audit", "verify"],
        ["receipts", "a.pdf"],
        ["extract", "a.pdf", "-p", "-3"],
    ],
)
def test_cli_parse_args_without_execution(argv):
    args = cli.parse_args(argv)
    assert callable(getattr(args, "func", None))


def test_cli_commands_extra_exports_and_parser_size():
    expected_handlers = (
        "cmd_translate_manga_batch",
        "cmd_library_search",
        "cmd_library_ask",
        "cmd_redline",
        "cmd_audiobook",
        "cmd_study",
        "cmd_kb_bundle",
        "cmd_receipts",
        "cmd_profile",
        "cmd_audit",
        "cmd_policy",
    )
    for name in expected_handlers:
        fn = getattr(cli, name, None)
        assert callable(fn), f"missing CLI export: {name}"

    node = _find_function_node("pdfmanager/cli/parser.py", "build_parser")
    line_count = node.end_lineno - node.lineno + 1
    nested_cmds = [
        child.name
        for child in ast.walk(node)
        if isinstance(child, ast.FunctionDef) and child is not node and child.name.startswith("cmd_")
    ]
    assert line_count <= 80
    assert nested_cmds == []


# --------------------------------------------------------------------------
# 4. Dispatch & GUI Handler architecture invariants
# --------------------------------------------------------------------------


def test_dispatch_registry_and_function_size(tmp_path):
    assert len(FILE_OP_HANDLERS) == 67

    sample = _make_sample_pdf(tmp_path / "in.pdf")
    with pytest.raises(UserError, match="unknown operation"):
        _run_file_op("nonexistent-op-xyz", sample, tmp_path, {}, None, {})

    node = _find_function_node("pdfmanager/server/operations/dispatch.py", "_run_file_op")
    line_count = node.end_lineno - node.lineno + 1
    assert line_count <= 40


def test_gui_handler_route_tables_and_function_sizes():
    get_node = _find_function_node("pdfmanager/gui.py", "_do_get", class_name="Handler")
    post_node = _find_function_node("pdfmanager/gui.py", "do_POST", class_name="Handler")
    assert (get_node.end_lineno - get_node.lineno + 1) <= 60
    assert (post_node.end_lineno - post_node.lineno + 1) <= 70

    for route_map in (Handler._GET_EXACT_ROUTES, Handler._POST_EXACT_ROUTES):
        for route, method_name in route_map.items():
            assert callable(getattr(Handler, method_name, None)), f"missing {method_name} for {route}"

    for prefix_map in (Handler._GET_PREFIX_ROUTES, Handler._POST_PREFIX_ROUTES):
        for prefix, method_name in prefix_map:
            assert callable(getattr(Handler, method_name, None)), f"missing {method_name} for {prefix}"

    handled_get = {"/"} | set(Handler._GET_STATIC_ALIASES) | set(Handler._GET_EXACT_ROUTES)
    for path in Handler._LAN_GET_EXACT:
        assert path in handled_get or any(
            path.startswith(pre) for pre, _ in Handler._GET_PREFIX_ROUTES
        ), f"unrouted LAN GET path: {path}"

    handled_post = {"/api/bye", "/api/instance"} | set(Handler._POST_EXACT_ROUTES)
    for path in Handler._LAN_POST_EXACT:
        assert path in handled_post or any(
            path.startswith(pre) for pre, _ in Handler._POST_PREFIX_ROUTES
        ), f"unrouted LAN POST path: {path}"
