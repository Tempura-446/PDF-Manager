# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""rapidocr >= 3.9 ships PP-OCRv6 Small inside its wheel as the default Standard
model, so ZPDF's "PP-OCRv6 Small" pack is built in: never downloaded again,
never removable."""

import sys
import types

import pytest

from pdfmanager import models_manager, ocr
from pdfmanager.ocr import models as ocr_models


def _fake_rapidocr(tmp_path, monkeypatch, with_v6_small):
    pkg = tmp_path / "rapidocr"
    (pkg / "models").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    if with_v6_small:
        (pkg / "models" / "PP-OCRv6_det_small.onnx").write_bytes(b"det")
        (pkg / "models" / "PP-OCRv6_rec_small.onnx").write_bytes(b"rec")
    mod = types.ModuleType("rapidocr")
    mod.__file__ = str(pkg / "__init__.py")
    monkeypatch.setitem(sys.modules, "rapidocr", mod)


@pytest.fixture
def no_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "models_dir", lambda: tmp_path / "ocr-models")
    calls = []
    monkeypatch.setattr(ocr, "_fetch", lambda url, target: calls.append(url))
    return calls


def test_bundled_standard_v6_detects_rapidocr_wheel_models(tmp_path, monkeypatch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    assert ocr_models.bundled_standard_v6() is True


def test_bundled_standard_v6_false_without_wheel_models(tmp_path, monkeypatch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=False)
    assert ocr_models.bundled_standard_v6() is False


def test_v6_small_pack_reported_built_in_when_bundled(tmp_path, monkeypatch, no_fetch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    small = {m["id"]: m for m in models_manager.list_models()}["ppocr_v6_small"]
    assert small["installed"] is True
    assert small["builtin"] is True


def test_v6_small_download_is_a_no_op_when_bundled(tmp_path, monkeypatch, no_fetch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    models_manager.download_model("ppocr_v6_small")
    assert no_fetch == []
    assert not (tmp_path / "ocr-models" / "v6_small_det.onnx").exists()


def test_v6_small_delete_frees_nothing_when_bundled(tmp_path, monkeypatch, no_fetch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    res = models_manager.delete_model("ppocr_v6_small")
    assert res["freed_bytes"] == 0
    small = {m["id"]: m for m in res["models"]}["ppocr_v6_small"]
    assert small["installed"] is True


def test_other_packs_are_not_marked_built_in(tmp_path, monkeypatch, no_fetch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    by_id = {m["id"]: m for m in models_manager.list_models()}
    assert by_id["ppocr_v6_tiny"]["builtin"] is False
    assert by_id["ppocr_v6"]["builtin"] is False


def _packs(tmp_path, *tiers):
    base = tmp_path / "ocr-models"
    base.mkdir(exist_ok=True)
    for tier in tiers:
        for kind in ("det", "rec"):
            (base / f"v6_{tier}_{kind}.onnx").write_bytes(b"x" * 1000)
    return base


@pytest.mark.parametrize("bundled, installed, used", [
    (True, ("small", "tiny"), "tiny"),    # (Small was downloaded before it was built in)
    (True, ("small",), None),             # the engine's own
    (True, ("tiny",), "tiny"),
    (True, (), None),
    (False, ("small", "tiny"), "tiny"),
    (False, ("small",), "small"),
])
def test_tiny_is_used_once_installed(tmp_path, monkeypatch, no_fetch, bundled, installed, used):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=bundled)
    _packs(tmp_path, *installed)
    found = ocr_models._installed_standard_v6()
    assert (found and found[0]) == used


def test_an_old_download_of_a_built_in_pack_can_be_removed(tmp_path, monkeypatch, no_fetch):
    _fake_rapidocr(tmp_path, monkeypatch, with_v6_small=True)
    base = _packs(tmp_path, "small", "tiny")
    small = {m["id"]: m for m in models_manager.list_models()}["ppocr_v6_small"]
    assert small["builtin"] is True and small["size_bytes"] == 2000
    res = models_manager.delete_model("ppocr_v6_small")
    small = {m["id"]: m for m in res["models"]}["ppocr_v6_small"]
    assert res["freed_bytes"] == 2000 and small["installed"] is True and small["size_bytes"] == 0
    assert sorted(p.name for p in base.iterdir()) == ["v6_tiny_det.onnx", "v6_tiny_rec.onnx"]
