# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""ZPDF v3.0.0 milestone regression suite covering all 5 release tracks."""

import importlib.util
import re
from pathlib import Path

from reportlab.pdfgen import canvas

import pdfmanager
from pdfmanager import appdata, bookshelf, gui, library_index, turborender
from pdfmanager.server import common

ROOT = Path(__file__).resolve().parents[1]


def _make_pdf(path: Path, token: str = "ZPDF_MILESTONE_TOKEN") -> Path:
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for page_idx in (1, 2):
        c.setFont("Helvetica", 12)
        c.drawString(72, 720, f"ZPDF v3.0.0 page {page_idx}: {token}")
        c.showPage()
    c.save()
    return path


def test_track1_android_print_modularization_and_ci():
    java_dir = ROOT / "mobile" / "android" / "app" / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"
    expected_kt = (
        "PdfPrintDocumentAdapter.kt",
        "AppSettingsSheet.kt",
        "DesktopHubSheet.kt",
        "OfflineToolsSheet.kt",
        "ReaderAdapters.kt",
        "ReaderSheets.kt",
        "ReaderTtsController.kt",
        "OfflinePdfActivity.kt",
        "MainActivity.kt",
    )
    for name in expected_kt:
        assert (java_dir / name).is_file(), f"Missing Android Kotlin module: {name}"

    print_icon = ROOT / "mobile" / "android" / "app" / "src" / "main" / "res" / "drawable" / "ic_zpdf_print.xml"
    assert print_icon.is_file(), "Missing ic_zpdf_print.xml drawable"

    test_dir = ROOT / "mobile" / "android" / "app" / "src" / "test" / "java" / "com" / "tempura446" / "zpdf"
    expected_tests = (
        "CompanionSyncTest.kt",
        "DocumentEngineAndToolsTest.kt",
        "DocumentScannerEngineTest.kt",
        "PairedComputersStoreTest.kt",
        "RecentDocsStoreTest.kt",
        "UpdateCheckerTest.kt",
    )
    for name in expected_tests:
        assert (test_dir / name).is_file(), f"Missing Android unit test file: {name}"

    gradle = (ROOT / "mobile" / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    m_vc = re.search(r"versionCode\s*=\s*(\d+)\b", gradle)
    assert m_vc and int(m_vc.group(1)) >= 3000, "Expected versionCode >= 3000 in build.gradle.kts"
    m_vn = re.search(r'versionName\s*=\s*"([^"]+)"', gradle)
    assert m_vn and m_vn.group(1) == pdfmanager.__version__, (
        f'Expected versionName == "{pdfmanager.__version__}" in build.gradle.kts'
    )

    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "android-unit-tests:" in workflow
    assert "browser-e2e:" in workflow


def test_track2_desktop_ui_tokens_startup_bg_and_grouped_menu(monkeypatch):
    monkeypatch.setattr(gui, "_os_prefers_dark", lambda: False)
    assert gui._startup_background_color() == "#e9ebee"
    monkeypatch.setattr(gui, "_os_prefers_dark", lambda: True)
    assert gui._startup_background_color() == "#0f1114"

    reader_js = (ROOT / "pdfmanager" / "static" / "reader.js").read_text(encoding="utf-8")
    for header in ("View", "Pages and forms", "Check and compare", "Read and translate", "Export"):
        assert f'["{header}", "' in reader_js, f"Missing menu group header {header!r} in reader.js"

    for css_name in ("app.css", "reader.css"):
        css = (ROOT / "pdfmanager" / "static" / css_name).read_text(encoding="utf-8")
        assert ":focus-visible" in css, f"Missing :focus-visible rule in {css_name}"
        if css_name == "reader.css":
            assert "@media (min-width: 761px) and (max-width: 980px)" in css, (
                f"Missing tablet responsive breakpoint in {css_name}"
            )
        else:
            assert "@media (max-width: 960px)" in css, (
                f"Missing tablet responsive breakpoint in {css_name}"
            )


def test_track3_js_and_python_modularization():
    static_dir = ROOT / "pdfmanager" / "static"
    for js_mod in (
        "reader-preflight.js",
        "reader-tools.js",
        "reader-tts.js",
        "reader-turbo.js",
        "bookshelf-ui.js",
    ):
        assert (static_dir / js_mod).is_file(), f"Missing extracted JS module {js_mod}"

    server_dir = ROOT / "pdfmanager" / "server"
    for py_mod in (
        "library_routes.py",
        "companion_routes.py",
        "turbo_routes.py",
        "ai_study_routes.py",
    ):
        assert (server_dir / py_mod).is_file(), f"Missing extracted route mixin {py_mod}"

    reader_lines = len((static_dir / "reader.js").read_text(encoding="utf-8").splitlines())
    routes_lines = len((server_dir / "reader_routes.py").read_text(encoding="utf-8").splitlines())
    assert reader_lines < 1600, f"reader.js too large: {reader_lines} lines"
    assert routes_lines < 900, f"reader_routes.py too large: {routes_lines} lines"

    gui_html = (ROOT / "pdfmanager" / "gui.html").read_text(encoding="utf-8")
    pos_shelf = gui_html.index("/static/bookshelf-ui.js")
    pos_tools = gui_html.index("/static/tools.js")
    assert pos_shelf < pos_tools, "bookshelf-ui.js must load before tools.js in gui.html"


def test_track4_bookshelf_library_index_wal_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    bookshelf._invalidate_cache()
    try:
        lib_dir = tmp_path / "library"
        lib_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = _make_pdf(lib_dir / "milestone_guide.pdf")

        bookshelf.add_folder(str(lib_dir))
        res = bookshelf.scan_library()
        assert "total_items" in res and res["total_items"] >= 1
        assert res["items"], "Expected indexed item from scan_library()"
        assert "mtime_ns" in res["items"][0]

        library_index.sync_index(res["items"])
        conn = library_index._connect()
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            assert str(mode).lower() == "wal"
            pages_map_count = conn.execute("SELECT COUNT(*) FROM pages_map").fetchone()[0]
            assert pages_map_count >= 2
        finally:
            conn.close()

        hits = library_index.search_fts("ZPDF_MILESTONE_TOKEN", res["items"])
        assert hits, "Expected FTS5 search hit for ZPDF_MILESTONE_TOKEN"

        pdf_path.unlink()
        library_index.sync_index([])
        conn = library_index._connect()
        try:
            assert conn.execute("SELECT COUNT(*) FROM pages_map").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM pages_fts").fetchone()[0] == 0
        finally:
            conn.close()
    finally:
        bookshelf._invalidate_cache()


def test_track4_http_gzip_and_memory_lifecycle():
    assert common._accepts_gzip("") is False
    assert common._accepts_gzip("gzip") is True
    assert common._accepts_gzip("br, gzip;q=0.5") is True
    assert common._accepts_gzip("gzip;q=0") is False
    assert common._accepts_gzip("gzip;q=0.000") is False
    assert common._accepts_gzip("*;q=0") is False
    assert common._accepts_gzip("*") is True
    assert common._accepts_gzip("deflate, *;q=0.1") is True
    assert common._accepts_gzip("gzip;q=0, *;q=1") is False

    static_dir = ROOT / "pdfmanager" / "static"
    tabstate = (static_dir / "tabstate.js").read_text(encoding="utf-8")
    assert "UNDO_MAX_BYTES" in tabstate
    assert "closed(" in tabstate

    shelf_ui = (static_dir / "bookshelf-ui.js").read_text(encoding="utf-8")
    assert "MAX_THUMB_CACHE" in shelf_ui
    assert "IntersectionObserver" in shelf_ui

    assert callable(getattr(turborender, "_ensure_idle_trimmer", None))

    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'zpdf = "pdfmanager.cli:main"' in pyproject


def test_track5_version_and_benchmarks():
    ver_tuple = tuple(int(p) for p in pdfmanager.__version__.split(".")[:3])
    assert ver_tuple >= (3, 0, 0), f"Expected ZPDF version >= 3.0.0, got {pdfmanager.__version__}"

    bench_path = ROOT / "packaging" / "benchmark.py"
    spec = importlib.util.spec_from_file_location("zpdf_benchmark_v300", bench_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "library_index" in mod.ALL_WORKLOADS
    assert "turbo_render" in mod.ALL_WORKLOADS
