# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Cross-platform post-build integration verifier for ZPDF standalone bundles, .deb, .dmg, and .apk."""

from __future__ import annotations

import argparse
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def _resolve_single_path(path_or_glob: str | Path) -> Path:
    text = str(path_or_glob)
    candidate = Path(text)
    if candidate.exists():
        return candidate
    if any(ch in text for ch in "*?["):
        matches = sorted(Path().glob(text)) if not candidate.is_absolute() else sorted(candidate.parent.glob(candidate.name))
        if len(matches) == 1:
            return matches[0]
        if matches:
            return matches[0]
    raise FileNotFoundError(f"Artifact not found: {path_or_glob}")


def verify_sha256_file(artifact_path: str | Path, sha_path: str | Path | None = None) -> str:
    artifact = Path(artifact_path)
    if not artifact.is_file():
        raise FileNotFoundError(f"Missing artifact file: {artifact}")
    sha_file = Path(sha_path) if sha_path is not None else Path(str(artifact) + ".sha256")
    if not sha_file.is_file():
        raise FileNotFoundError(f"Missing SHA-256 sidecar file: {sha_file}")
    parts = sha_file.read_text(encoding="ascii").strip().split()
    if len(parts) < 2:
        raise ValueError(f"Invalid SHA-256 sidecar format in {sha_file}")
    expected_digest, recorded_name = parts[0].lower(), parts[-1]
    if recorded_name != artifact.name:
        raise AssertionError(f"SHA-256 sidecar filename mismatch: expected {artifact.name!r}, got {recorded_name!r}")
    actual_digest = hashlib.sha256(artifact.read_bytes()).hexdigest().lower()
    if actual_digest != expected_digest:
        raise AssertionError(f"SHA-256 mismatch for {artifact.name}: {actual_digest} != {expected_digest}")
    return actual_digest


def run_binary_self_test(exe_path: str | Path, timeout: int = 300) -> None:
    exe = Path(exe_path)
    if not exe.is_file():
        raise FileNotFoundError(f"Executable not found: {exe}")
    env = os.environ.copy()
    if sys.platform.startswith("linux"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory(prefix="zpdf-selftest-") as tmp:
        result_file = Path(tmp) / "selftest-result.txt"
        proc = subprocess.run(
            [str(exe), "--self-test", str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        result_text = result_file.read_text(encoding="utf-8", errors="replace").strip() if result_file.is_file() else ""
        if proc.returncode != 0 or result_text != "ok":
            raise AssertionError(
                f"Self-test failed for {exe} (rc={proc.returncode}, result={result_text!r})\n"
                f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
            )


def _check_zip_safety(zf: zipfile.ZipFile) -> list[str]:
    bad = zf.testzip()
    if bad is not None:
        raise AssertionError(f"Corrupt ZIP entry: {bad}")
    names = zf.namelist()
    for name in names:
        norm = name.replace("\\", "/")
        if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) or ".." in norm.split("/"):
            raise AssertionError(f"Unsafe ZIP member path: {name!r}")
    return names


def verify_zip_bundle(zip_path: str | Path, exe_rel: str, *, timeout: int = 300) -> None:
    archive = Path(zip_path)
    if not archive.is_file():
        raise FileNotFoundError(f"Zip bundle not found: {archive}")
    with zipfile.ZipFile(archive, "r") as zf:
        _check_zip_safety(zf)
    with tempfile.TemporaryDirectory(prefix="ZPDF Build Test ") as tmp:
        extract_dir = Path(tmp)
        if sys.platform == "darwin" and shutil.which("ditto"):
            subprocess.run(["ditto", "-x", "-k", str(archive), str(extract_dir)], check=True)
        else:
            with zipfile.ZipFile(archive, "r") as zf:
                zf.extractall(extract_dir)
        exe = extract_dir / exe_rel
        if not exe.is_file():
            raise AssertionError(f"Expected binary {exe_rel!r} missing after extracting {archive.name}")
        if os.name != "nt":
            exe.chmod(exe.stat().st_mode | 0o755)
        run_binary_self_test(exe, timeout=timeout)


def verify_linux_deb(
    deb_path: str | Path,
    *,
    expected_version: str | None = None,
    verify_sha: bool = True,
    run_self_test: bool = True,
    timeout: int = 300,
) -> None:
    deb = Path(deb_path)
    if verify_sha:
        verify_sha256_file(deb)
    info = subprocess.run(["dpkg-deb", "--info", str(deb)], capture_output=True, text=True, check=True).stdout
    if not re.search(r"^\s*Package:\s*zpdf\s*$", info, re.M):
        raise AssertionError(f"Expected Package: zpdf in dpkg-deb --info:\n{info}")
    if expected_version and not re.search(rf"^\s*Version:\s*{re.escape(expected_version)}\s*$", info, re.M):
        raise AssertionError(f"Expected Version: {expected_version} in dpkg-deb --info:\n{info}")

    contents = subprocess.run(["dpkg-deb", "--contents", str(deb)], capture_output=True, text=True, check=True).stdout
    for required in (
        "./usr/bin/zpdf",
        "./opt/zpdf/ZPDF",
        "./usr/share/applications/zpdf.desktop",
        "./usr/share/icons/hicolor/256x256/apps/zpdf.png",
    ):
        if required not in contents:
            raise AssertionError(f"Missing expected .deb entry {required!r}")

    with tempfile.TemporaryDirectory(prefix="zpdf-deb-extract-") as tmp:
        root = Path(tmp)
        subprocess.run(["dpkg-deb", "-x", str(deb), str(root)], check=True)
        wrapper = root / "usr" / "bin" / "zpdf"
        desktop = root / "usr" / "share" / "applications" / "zpdf.desktop"
        binary = root / "opt" / "zpdf" / "ZPDF"
        if not wrapper.is_file() or not (wrapper.stat().st_mode & 0o111):
            raise AssertionError(f"Wrapper script {wrapper} missing or not executable")
        if "exec /opt/zpdf/ZPDF" not in wrapper.read_text(encoding="utf-8"):
            raise AssertionError("Unexpected /usr/bin/zpdf wrapper content")
        if "Exec=/usr/bin/zpdf" not in desktop.read_text(encoding="utf-8"):
            raise AssertionError("zpdf.desktop missing Exec=/usr/bin/zpdf")
        if run_self_test:
            run_binary_self_test(binary, timeout=timeout)


def verify_macos_bundle(
    app_bundle: str | Path,
    *,
    expected_version: str | None = None,
    run_self_test: bool = True,
    timeout: int = 300,
) -> None:
    bundle = Path(app_bundle)
    plist_path = bundle / "Contents" / "Info.plist"
    if not plist_path.is_file():
        raise AssertionError(f"Missing Info.plist in {bundle}")
    plist_data = plistlib.loads(plist_path.read_bytes())
    short_ver = str(plist_data.get("CFBundleShortVersionString") or "")
    if expected_version and short_ver != expected_version:
        raise AssertionError(f"Info.plist version mismatch: {short_ver!r} != {expected_version!r}")
    doc_types = plist_data.get("CFBundleDocumentTypes") or []
    has_pdf_type = any(
        "com.adobe.pdf" in (entry.get("LSItemContentTypes") or [])
        or "pdf" in [e.lower() for e in (entry.get("CFBundleTypeExtensions") or [])]
        for entry in doc_types
        if isinstance(entry, dict)
    )
    if not has_pdf_type:
        raise AssertionError("Info.plist CFBundleDocumentTypes does not register PDF document types")
    binary = bundle / "Contents" / "MacOS" / "ZPDF"
    if not binary.is_file() or (os.name != "nt" and not (binary.stat().st_mode & 0o111)):
        raise AssertionError(f"macOS bundle binary missing or not executable: {binary}")
    if run_self_test:
        run_binary_self_test(binary, timeout=timeout)


def verify_macos_dmg(
    dmg_path: str | Path,
    *,
    expected_version: str | None = None,
    verify_sha: bool = True,
    timeout: int = 300,
) -> None:
    dmg = Path(dmg_path)
    if verify_sha:
        verify_sha256_file(dmg)
    attach = subprocess.run(
        ["hdiutil", "attach", "-nobrowse", "-readonly", "-plist", str(dmg)],
        capture_output=True,
        check=True,
    )
    info = plistlib.loads(attach.stdout)
    mount_point = None
    for entity in info.get("system-entities", []):
        if isinstance(entity, dict) and entity.get("mount-point"):
            mount_point = entity["mount-point"]
            break
    if not mount_point:
        raise AssertionError(f"Failed to locate mount-point from hdiutil output for {dmg}")
    try:
        mnt = Path(mount_point)
        if not (mnt / "Applications").is_symlink():
            raise AssertionError("DMG missing /Applications symlink")
        if not (mnt / "README-Unsigned-macOS.txt").is_file():
            raise AssertionError("DMG missing README-Unsigned-macOS.txt")
        verify_macos_bundle(mnt / "ZPDF.app", expected_version=expected_version, run_self_test=True, timeout=timeout)
    finally:
        subprocess.run(["hdiutil", "detach", mount_point, "-force"], check=False)


def verify_android_apk(apk_path: str | Path, *, verify_sha: bool = True, min_bytes: int = 100_000) -> None:
    apk = Path(apk_path)
    if verify_sha:
        verify_sha256_file(apk)
    size = apk.stat().st_size
    if size < min_bytes:
        raise AssertionError(f"Android APK too small ({size} bytes < {min_bytes}): {apk}")
    with zipfile.ZipFile(apk, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise AssertionError(f"Corrupt APK zip entry: {bad}")
        names = set(zf.namelist())
    for required in ("AndroidManifest.xml", "resources.arsc"):
        if required not in names:
            raise AssertionError(f"APK missing required entry {required!r}")
    if not any(re.fullmatch(r"classes\d*\.dex", name) for name in names):
        raise AssertionError("APK missing classes*.dex bytecode")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify built ZPDF packages for a target platform.")
    sub = parser.add_subparsers(dest="platform", required=True)

    win_p = sub.add_parser("windows", help="verify ZPDF-windows.zip")
    win_p.add_argument("--zip", required=True)
    win_p.add_argument("--exe-rel", default="ZPDF/ZPDF.exe")
    win_p.add_argument("--timeout", type=int, default=300)

    lin_p = sub.add_parser("linux", help="verify ZPDF-linux.zip and/or .deb")
    lin_p.add_argument("--zip")
    lin_p.add_argument("--deb")
    lin_p.add_argument("--expected-version")
    lin_p.add_argument("--timeout", type=int, default=300)

    mac_p = sub.add_parser("macos", help="verify ZPDF-macos.zip and/or .dmg")
    mac_p.add_argument("--zip")
    mac_p.add_argument("--dmg")
    mac_p.add_argument("--expected-version")
    mac_p.add_argument("--timeout", type=int, default=300)

    and_p = sub.add_parser("android", help="verify Android APK and .sha256")
    and_p.add_argument("--apk", required=True)
    and_p.add_argument("--min-bytes", type=int, default=100_000)

    args = parser.parse_args(argv)
    if args.platform == "windows":
        verify_zip_bundle(_resolve_single_path(args.zip), args.exe_rel, timeout=args.timeout)
    elif args.platform == "linux":
        if args.zip:
            verify_zip_bundle(_resolve_single_path(args.zip), "ZPDF/ZPDF", timeout=args.timeout)
        if args.deb:
            verify_linux_deb(
                _resolve_single_path(args.deb),
                expected_version=args.expected_version,
                timeout=args.timeout,
            )
    elif args.platform == "macos":
        if args.zip:
            verify_zip_bundle(_resolve_single_path(args.zip), "ZPDF.app/Contents/MacOS/ZPDF", timeout=args.timeout)
        if args.dmg:
            verify_macos_dmg(
                _resolve_single_path(args.dmg),
                expected_version=args.expected_version,
                timeout=args.timeout,
            )
    elif args.platform == "android":
        verify_android_apk(_resolve_single_path(args.apk), min_bytes=args.min_bytes)
    print(f"Verified {args.platform} build artifact(s) successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
