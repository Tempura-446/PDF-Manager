# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Phase 4 engineering governance tests: Mypy typing, docs parity, security policies, and perf gates."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pdfmanager.errors import (
    PdfCorruptError,
    PdfEngineError,
    PdfManagerError,
    PdfPasswordError,
    PdfResourceLimitError,
)

ROOT = Path(__file__).resolve().parent.parent


def _load_benchmark():
    import importlib.util

    spec = importlib.util.spec_from_file_location("zpdf_benchmark", ROOT / "packaging" / "benchmark.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_mypy_passes_on_configured_targets():
    mypy_exe = shutil.which("mypy")
    if mypy_exe is None:
        pytest.skip("mypy not installed")
    proc = subprocess.run([mypy_exe], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"mypy failed:\n{proc.stdout}\n{proc.stderr}"


def test_api_documentation_covers_public_contracts():
    api_doc = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    for cls in (
        PdfManagerError,
        PdfPasswordError,
        PdfCorruptError,
        PdfEngineError,
        PdfResourceLimitError,
    ):
        assert cls.__name__ in api_doc, f"Missing error class in docs/API.md: {cls.__name__}"

    for symbol in (
        "open_pdf",
        "open_pypdf",
        "is_raw_pypdf_readable",
        "open_qpdf",
        "open_pdfium",
        "PdfiumDocument",
        "atomic_write_file",
        "atomic_write_bytes",
        "parse_args",
        "dispatch_command",
        "FILE_OP_HANDLERS",
        "FileOpContext",
        "gui_hook",
        "X-Pdfm-Token",
        "/api/run",
        "/api/health",
        "/api/policy",
        "/api/audit",
        "/api/render/page",
        "/api/companion/info",
    ):
        assert symbol in api_doc, f"Missing API symbol/route in docs/API.md: {symbol}"


def test_dependency_and_security_policies_and_ci_wiring():
    dep_doc = (ROOT / "docs" / "DEPENDENCY_POLICY.md").read_text(encoding="utf-8")
    sec_doc = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    sr_doc = (ROOT / "docs" / "SCREEN_READER_TESTING.md").read_text(encoding="utf-8")

    for term in ("Dependabot", "pip-audit", "CodeQL", "Critical", "High", "Medium", "48 hours", "7 days"):
        assert term in dep_doc
    assert "docs/DEPENDENCY_POLICY.md" in sec_doc
    assert "docs/API.md" in sec_doc
    for sr in ("NVDA", "VoiceOver", "Orca"):
        assert sr in sr_doc

    assert (ROOT / ".github" / "dependabot.yml").is_file()
    assert (ROOT / ".github" / "workflows" / "codeql.yml").is_file()
    audit_yml = (ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")
    assert "pip_audit" in audit_yml and "pip-audit.json" in audit_yml

    yaml = pytest.importorskip("yaml")
    tests_wf = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
    jobs = tests_wf["jobs"]
    lint_cmd = "\n".join(str(s.get("run") or "") for s in jobs["lint"]["steps"])
    assert "ruff check" in lint_cmd and "mypy" in lint_cmd
    browser_cmd = "\n".join(str(s.get("run") or "") for s in jobs["browser-e2e"]["steps"])
    assert "test_screen_reader_a11y.py" in browser_cmd
    perf_cmd = "\n".join(str(s.get("run") or "") for s in jobs["perf-thresholds"]["steps"])
    assert "packaging/benchmark.py" in perf_cmd and "packaging/perf_thresholds.json" in perf_cmd


def test_benchmark_threshold_logic_and_live_regression_gate():
    benchmark = _load_benchmark()
    limits = benchmark.load_thresholds(ROOT / "packaging" / "perf_thresholds.json")
    assert "compare:10" in limits

    passing_report = {
        "results": [
            {"workload": "compare", "pages": 10, "median_s": 2.0, "pages_per_s": 5.0, "peak_py_mb": 11.0, "rss_mb": 95.0}
        ]
    }
    assert benchmark.check_thresholds(passing_report, limits) == []

    slow_report = {
        "results": [
            {"workload": "compare", "pages": 10, "median_s": 12.0, "pages_per_s": 0.8, "peak_py_mb": 128.0, "rss_mb": 300.0}
        ]
    }
    violations = benchmark.check_thresholds(slow_report, limits)
    assert len(violations) == 4
    assert any("median_s" in v for v in violations)
    assert any("pages_per_s" in v for v in violations)
    assert any("peak_py_mb" in v for v in violations)
    assert any("rss_mb" in v for v in violations)

    # Multiplier relaxes time/throughput limits cleanly
    relaxed = benchmark.check_thresholds(
        {"results": [{"workload": "compare", "pages": 10, "median_s": 7.5, "pages_per_s": 1.3, "peak_py_mb": 10.0, "rss_mb": 90.0}]},
        limits,
        multiplier=1.5,
    )
    assert relaxed == []

    # Live smoke check on fast subset against committed thresholds
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "packaging" / "benchmark.py"),
            "--pages",
            "10",
            "--workloads",
            "compare",
            "library_index",
            "--repeats",
            "3",  # (the middle one counts: a machine's single hiccup is no regression)
            "--thresholds",
            str(ROOT / "packaging" / "perf_thresholds.json"),
            "--threshold-multiplier",
            "1.5",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"Live threshold benchmark failed:\n{proc.stdout}\n{proc.stderr}"
