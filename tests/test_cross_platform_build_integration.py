# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Phase 3 item 15: Cross-platform integration tests for real application build packaging and self-tests."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import types
import zipfile
from pathlib import Path

import pytest

from pdfmanager import __version__

ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_stub_exe(path: Path, *, ok: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if ok:
        script = "#!/bin/sh\nprintf 'ok' > \"$2\"\nexit 0\n"
    else:
        script = "#!/bin/sh\nprintf 'self-test failed' > \"$2\"\nexit 1\n"
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def _patch_windows_stub_runner(monkeypatch, verifier) -> None:
    def _fake_run(cmd, **_kwargs):
        stub = Path(cmd[0]).read_text(encoding="utf-8", errors="replace")
        out_file = Path(cmd[2])
        if "printf 'ok'" in stub:
            out_file.write_text("ok", encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        out_file.write_text("self-test failed", encoding="utf-8")
        return types.SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(verifier.subprocess, "run", _fake_run)


def test_launcher_self_test_end_to_end_live_http_and_engines(tmp_path):
    launcher = _load_module("zpdf_launcher_test", "packaging/launcher.py")
    out = tmp_path / "selftest.txt"
    rc = launcher.self_test(out, require_frozen_extras=False)
    assert out.read_text(encoding="utf-8") == "ok", out.read_text(encoding="utf-8")
    assert rc == 0


def test_linux_deb_and_zip_integration_with_real_dpkg_deb(tmp_path):
    if shutil.which("dpkg-deb") is None:
        pytest.skip("dpkg-deb not available")
    build_linux = _load_module("zpdf_build_linux_test", "packaging/build_linux.py")
    verifier = _load_module("zpdf_verify_build_test", "tests/e2e/verify_app_build.py")

    app_dir = tmp_path / "dist" / "ZPDF"
    _make_stub_exe(app_dir / "ZPDF", ok=True)
    (app_dir / "dummy.txt").write_text("bundled asset", encoding="utf-8")

    out_dir = tmp_path / "out"
    deb_path, sha_path = build_linux.build_deb(app_dir, out_dir, version=__version__)
    verifier.verify_linux_deb(deb_path, expected_version=__version__, verify_sha=True, run_self_test=True)

    # Archive as ZPDF-linux.zip and verify extraction into space-containing path
    zip_base = shutil.make_archive(str(out_dir / "ZPDF-linux"), "zip", tmp_path / "dist", "ZPDF")
    verifier.verify_zip_bundle(zip_base, "ZPDF/ZPDF")

    # Tampered SHA-256 sidecar must fail closed
    sha_path.write_text("0" * 64 + f"  {deb_path.name}\n", encoding="ascii")
    with pytest.raises(AssertionError, match="SHA-256 mismatch"):
        verifier.verify_sha256_file(deb_path, sha_path)


def test_windows_zip_bundle_verification_and_failure_propagation(tmp_path, monkeypatch):
    verifier = _load_module("zpdf_verify_win_test", "tests/e2e/verify_app_build.py")
    if os.name == "nt":
        _patch_windows_stub_runner(monkeypatch, verifier)

    ok_dir = tmp_path / "win_ok" / "ZPDF"
    _make_stub_exe(ok_dir / "ZPDF.exe", ok=True)
    ok_zip = shutil.make_archive(str(tmp_path / "ZPDF-windows-ok"), "zip", tmp_path / "win_ok", "ZPDF")
    verifier.verify_zip_bundle(ok_zip, "ZPDF/ZPDF.exe")

    bad_dir = tmp_path / "win_bad" / "ZPDF"
    _make_stub_exe(bad_dir / "ZPDF.exe", ok=False)
    bad_zip = shutil.make_archive(str(tmp_path / "ZPDF-windows-bad"), "zip", tmp_path / "win_bad", "ZPDF")
    with pytest.raises(AssertionError, match="Self-test failed"):
        verifier.verify_zip_bundle(bad_zip, "ZPDF/ZPDF.exe")


def test_macos_bundle_staging_and_info_plist_verification(tmp_path, monkeypatch):
    build_macos = _load_module("zpdf_build_macos_test", "packaging/build_macos.py")
    verifier = _load_module("zpdf_verify_mac_test", "tests/e2e/verify_app_build.py")
    if os.name == "nt":
        _patch_windows_stub_runner(monkeypatch, verifier)

    app_src = tmp_path / "ZPDF.app"
    _make_stub_exe(app_src / "Contents" / "MacOS" / "ZPDF", ok=True)
    stage_dir = tmp_path / "dmg_stage"
    staged, ver = build_macos.stage_dmg(app_src, stage_dir, version=__version__)
    assert ver == __version__
    if os.name != "nt":
        assert (staged / "Applications").is_symlink()
    assert (staged / "README-Unsigned-macOS.txt").is_file()

    verifier.verify_macos_bundle(staged / "ZPDF.app", expected_version=__version__, run_self_test=True)


def test_android_apk_verification_and_tamper_rejection(tmp_path):
    verifier = _load_module("zpdf_verify_and_test", "tests/e2e/verify_app_build.py")

    apk_path = tmp_path / f"ZPDF-{__version__}-android.apk"
    with zipfile.ZipFile(apk_path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("AndroidManifest.xml", b"manifest")
        zf.writestr("resources.arsc", b"resources")
        zf.writestr("classes.dex", b"dex\n039\x00" + b"\x00" * 1024)
        zf.writestr("assets/payload.bin", b"A" * 120_000)

    import hashlib

    digest = hashlib.sha256(apk_path.read_bytes()).hexdigest()
    sha_path = tmp_path / (apk_path.name + ".sha256")
    sha_path.write_text(f"{digest}  {apk_path.name}\n", encoding="ascii")
    verifier.verify_android_apk(apk_path)

    # Missing classes.dex rejected
    bad_dex_apk = tmp_path / "missing_dex.apk"
    with zipfile.ZipFile(bad_dex_apk, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("AndroidManifest.xml", b"manifest")
        zf.writestr("resources.arsc", b"resources")
        zf.writestr("assets/payload.bin", b"A" * 120_000)
    with pytest.raises(AssertionError, match="classes\\*.dex"):
        verifier.verify_android_apk(bad_dex_apk, verify_sha=False)

    # Corrupt ZIP bytes rejected
    corrupt_apk = tmp_path / "corrupt.apk"
    corrupt_apk.write_bytes(b"NOT-A-ZIP" * 20_000)
    with pytest.raises(zipfile.BadZipFile):
        verifier.verify_android_apk(corrupt_apk, verify_sha=False)


def test_build_app_workflow_wires_cross_platform_verifiers():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "build-app.yml").read_text(encoding="utf-8"))
    build_commands = "\n".join(str(s.get("run") or "") for s in wf["jobs"]["build"]["steps"])
    android_commands = "\n".join(str(s.get("run") or "") for s in wf["jobs"]["android"]["steps"])

    assert "verify_app_build.py windows --zip dist/ZPDF-windows.zip" in build_commands
    assert "verify_app_build.py linux --zip dist/ZPDF-linux.zip --deb dist/zpdf_*.deb" in build_commands
    assert "verify_app_build.py macos --zip dist/ZPDF-macos.zip --dmg dist/ZPDF-*-macos.dmg" in build_commands
    assert "verify_app_build.py android --apk dist/ZPDF-*-android.apk" in android_commands


ANDROID = ROOT / "mobile" / "android" / "app"


def test_the_finished_android_app_is_started_before_it_is_published():
    """3.2.0 to 3.5.0 ended at launch: R8 had taken out what ML Kit starts by name, which
    neither unit tests nor a look into the .apk show."""
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "build-app.yml").read_text(encoding="utf-8"))
    commands = [str(s.get("run") or "") for s in wf["jobs"]["android"]["steps"]]
    started = next(k for k, run in enumerate(commands) if "android_launch.py" in run)
    published = next(k for k, run in enumerate(commands) if '"release", "upload"' in run)
    assert "--apk 'dist/ZPDF-*-android.apk'" in commands[started] and started < published


def test_the_android_app_opens_without_ml_kit_or_a_web_view():
    rules = (ANDROID / "proguard-rules.pro").read_text(encoding="utf-8")
    assert "-keep class * implements com.google.firebase.components.ComponentRegistrar { <init>(); }" in rules
    manifest = (ANDROID / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    provider = manifest.partition('android:name="com.google.mlkit.common.internal.MlKitInitProvider"')[2].partition("/>")[0]
    assert 'tools:node="remove"' in provider and 'android:name=".ZpdfApp"' in manifest
    code = ANDROID / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"
    start = (code / "ZpdfApp.kt").read_text(encoding="utf-8")
    assert start.index("try {") < start.index("MlKit.initialize(this)") < start.index("catch (e: Throwable)")
    main = (code / "MainActivity.kt").read_text(encoding="utf-8")
    created = main.partition("override fun onCreate(")[2].partition("\n    }\n")[0]
    assert "WebView(this)" not in created and "WebView(this)" in main


def _launch_check():
    spec = importlib.util.spec_from_file_location("android_launch", ROOT / "tests" / "e2e" / "android_launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_launch_check_presses_what_the_app_calls_its_buttons():
    """In 3.8.0 the buttons got everyday names, and the check still looked for the old ones."""
    check = _launch_check()
    texts = check.app_texts()
    assert set(texts) == set(check.PRESSED) and all(texts.values())
    code = "".join(p.read_text(encoding="utf-8") for p in (ANDROID / "src" / "main" / "java").rglob("*.kt"))
    assert not [name for name in texts if not re.search(rf"R\.string\.{name}\b", code)]
    steps = (ROOT / "tests" / "e2e" / "android_launch.py").read_text(encoding="utf-8").partition("\ndef check(")[2]
    assert set(re.findall(r'phone\.tap\(texts\["(\w+)"\]', steps)) == set(texts)
    assert steps.count("phone.tap(") == len(texts)  # (none by words written there)


@pytest.mark.parametrize("log, wrong", [
    ("I zpdf: all is well\n", False),
    ("E AndroidRuntime: FATAL EXCEPTION: main\nE AndroidRuntime: Process: com.tempura446.zpdf, PID: 9\n", True),
    ("E AndroidRuntime: FATAL EXCEPTION: main\nE AndroidRuntime: Process: com.android.other, PID: 9\n", False),
    ("W ComponentDiscovery: Invalid component registrar.\n", True),
])
def test_the_launch_check_sees_a_crash_and_missing_parts(log, wrong):
    phone = _launch_check().Phone("adb")
    phone.run = lambda *args, **options: log
    assert bool(phone.crash()) is wrong
