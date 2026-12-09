# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Updates: see whether a newer ZPDF is on GitHub and install it.

Friends' copies follow the releases published on the public releases
repository (RELEASES): the newest release is the newest version, and it
is installed from its zip after the zip's SHA-256 matches the checksum
published beside it. No GitHub account or token is needed.

A development copy can follow the private development repository (REPO)
instead, chosen in Settings: the newest version is then the one in
pdfmanager/__init__.py on its default branch, read with a GitHub token
(fine-grained, read access to its contents) kept in settings.json in the
app's data folder.

Either way the download is installed with pip into the Python the app runs
with, so it works for the Windows installer's copy (and any other pip
install). A copy running from a git checkout is updated with git, and the
standalone app by downloading it again.
"""

import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from pdfmanager import __version__, errors as core, progress
from pdfmanager.appdata import data_dir, write_private

_ORIG_SUBPROCESS_RUN = subprocess.run

REPO = "Tempura-446/PDF-Manager"          # development: a branch, read with a token
RELEASES = "Tempura-446/ZPDF-releases"    # friends: published releases, public
API = "https://api.github.com"
_TRUSTED_UPDATE_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "codeload.github.com",
    "raw.githubusercontent.com",
})
CHECK_EVERY = 12 * 3600  # seconds
TIMEOUT = 20


def _validate_update_url(url: str) -> str:
    """Require HTTPS and a trusted GitHub host for every update URL and redirect."""
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in _TRUSTED_UPDATE_HOSTS:
        raise core.PdfManagerError(f"refusing untrusted update URL: {parsed.scheme}://{host}")
    return url


class _TrustedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Verify every HTTP redirect stays on HTTPS and a trusted GitHub host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_update_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# ---- settings -------------------------------------------------------------------------

def _settings_file():
    return data_dir() / "settings.json"


import threading as _threading

_SETTINGS_LOCK = _threading.RLock()


def settings():
    with _SETTINGS_LOCK:
        try:
            data = json.loads(_settings_file().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


def save_settings(**changes):
    with _SETTINGS_LOCK:
        data = settings()
        for key, value in changes.items():
            if value is None or value == "":
                data.pop(key, None)
            else:
                data[key] = value
        write_private(_settings_file(), json.dumps(data, indent=2))  # holds the token
        return data


def public_settings():
    """Settings for the page (never the token itself)."""
    data = settings()
    return {"repo": data.get("update_repo") or RELEASES, "token_set": bool(data.get("github_token")),
            "check": data.get("check_updates", True), "how": how_installed(),
            "ocr_quality": data.get("ocr_quality") or "standard",
            "ocr_gpu": bool(data.get("ocr_gpu", False)),
            "ocr_gpu_supported": sys.platform == "win32",
            "translate_engine": data.get("translate_engine") or "offline",
            "translate_api_url": data.get("translate_api_url") or "http://localhost:11434/v1",
            "translate_model": data.get("translate_model") or "qwen2.5:7b",
            "translate_key_set": bool(data.get("translate_api_key")),
            "translate_glossary": data.get("translate_glossary") or ""}


# ---- checking -------------------------------------------------------------------------

def parse_version(text):
    return tuple(int(n) for n in re.findall(r"\d+", text)[:4])


def how_installed():
    """'pip' (can update itself), 'source' (a git checkout) or 'frozen'
    (the standalone app)."""
    if getattr(sys, "frozen", False):
        return "frozen"
    here = Path(__file__).resolve().parent.parent
    if (here / "pyproject.toml").exists() or (here / ".git").exists():
        return "source"
    return "pip"


_ORIG_URLOPEN = urllib.request.urlopen


def _request(path, raw=False, accept=None):
    data = settings()
    full_url = path if path.startswith(("http://", "https://")) else API + path
    req = urllib.request.Request(full_url)
    req.add_header("Accept", accept or ("application/vnd.github.raw" if raw else "application/vnd.github+json"))
    req.add_header("User-Agent", f"pdf-manager/{__version__}")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data.get("github_token"):
        # Not passed on when GitHub redirects a download to its file servers.
        req.add_unredirected_header("Authorization", f"Bearer {data['github_token']}")
    return req


def _open(req):
    from pdfmanager import policy

    try:
        policy.check_updates_allowed()
    except policy.PolicyError as exc:
        raise core.PdfManagerError(str(exc)) from None
    try:
        if urllib.request.urlopen is _ORIG_URLOPEN:
            _validate_update_url(req.full_url if hasattr(req, "full_url") else str(req))
            opener = urllib.request.build_opener(_TrustedRedirectHandler())
            return opener.open(req, timeout=TIMEOUT)
        return urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404) and not _follows_branch():
            if exc.code == 404:
                raise core.PdfManagerError(f"no release of ZPDF is published on {_repo()} yet") from None
            raise core.PdfManagerError("GitHub turned the check away (too many checks?); try again later") from None
        if exc.code in (401, 403, 404):
            token = bool(settings().get("github_token"))
            raise core.PdfManagerError(
                "the token can't read the repository; check it in Settings" if token else
                "the repository is private: add a GitHub token in Settings to check for updates"
            ) from None
        raise core.PdfManagerError(f"GitHub answered {exc.code} {exc.reason}") from None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise core.PdfManagerError(f"can't reach GitHub ({reason})") from None


def _repo():
    return settings().get("update_repo") or RELEASES


def _follows_branch():
    """Whether this copy follows the development repository's branch rather
    than published releases."""
    return _repo() == REPO


def latest_version():
    """(version, where to get it) on GitHub: the branch name for the
    development repository, else the newest release's assets
    ({"zip": url, "sha256": url})."""
    if not _follows_branch():
        return _latest_release()
    repo = _repo()
    with _open(_request(f"/repos/{repo}")) as res:
        branch = json.load(res).get("default_branch") or "main"
    with _open(_request(f"/repos/{repo}/contents/pdfmanager/__init__.py?ref={branch}", raw=True)) as res:
        text = res.read().decode("utf-8", "replace")
    found = re.search(r"""__version__\s*=\s*["']([^"']+)["']""", text)
    if not found:
        raise core.PdfManagerError("can't find the version number on GitHub")
    return found.group(1), branch


def release_asset_candidates(version, platform_name=None, for_pip=False):
    """Preferred release asset names for the current OS, in priority order.
    For ``pip`` installs, prefers ``ZPDF-<version>-windows.zip`` (the source
    bundle containing ``pyproject.toml``) so ``install()`` can extract it on
    macOS and Linux as well as Windows."""
    plat = platform_name or sys.platform
    win = f"ZPDF-{version}-windows.zip"
    if for_pip:
        return [win]
    if plat == "darwin":
        return [f"ZPDF-{version}-macos.dmg", f"ZPDF-{version}-macos.zip", win]
    if plat.startswith("linux"):
        return [f"ZPDF-{version}-linux.zip", f"zpdf_{version}_amd64.deb", win]
    return [win]


def _latest_release():
    with _open(_request(f"/repos/{_repo()}/releases/latest")) as res:
        release = json.load(res)
    version = str(release.get("tag_name") or "").lstrip("vV")
    if not parse_version(version):
        raise core.PdfManagerError("the newest release on GitHub has no version number")
    assets = {a.get("name"): a.get("url") for a in release.get("assets") or ()}
    candidates = release_asset_candidates(version, for_pip=(how_installed() == "pip"))
    chosen = next((n for n in candidates if assets.get(n) and assets.get(n + ".sha256")), None)
    if not chosen:
        expected = candidates[0]
        raise core.PdfManagerError(f"the release of version {version} on GitHub is missing {expected} or its checksum")
    return version, {"zip": assets[chosen], "sha256": assets[chosen + ".sha256"], "sig": assets.get(chosen + ".sig"), "asset": chosen}


def _cache_file():
    return data_dir() / "update.json"


def check(force=False):
    """{"current", "latest", "available", "error", "how", "checked"}. Asks
    GitHub at most every CHECK_EVERY seconds unless ``force``."""
    from pdfmanager import policy

    result = {"current": __version__, "how": how_installed()}
    if policy.get("disable_updates") or policy.get("disable_network"):
        return {**result, "latest": None, "available": False,
                "error": "updates are disabled by administrator policy" if force else None,
                "checked": None}
    try:
        cached = json.loads(_cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {}
    fresh = (cached.get("repo") == _repo() and cached.get("for") == __version__
             and time.time() - cached.get("checked", 0) < CHECK_EVERY)
    if not force and (fresh or not settings().get("check_updates", True)):
        if not fresh:
            return {**result, "latest": None, "available": False, "error": None, "checked": None}
        latest, error, checked = cached.get("latest"), cached.get("error"), cached.get("checked")
    else:
        latest, error, checked = None, None, time.time()
        try:
            latest = latest_version()[0]
        except core.PdfManagerError as exc:
            error = str(exc)
        try:
            _cache_file().parent.mkdir(parents=True, exist_ok=True)
            _cache_file().write_text(json.dumps({"latest": latest, "error": error, "checked": checked,
                                                 "repo": _repo(), "for": __version__}),
                                     encoding="utf-8")
        except OSError:
            pass
    available = bool(latest) and parse_version(latest) > parse_version(__version__)
    return {**result, "latest": latest, "available": available, "error": error, "checked": checked}


# ---- installing -----------------------------------------------------------------------

_MAX_UPDATE_MEMBERS = 5_000
_MAX_UPDATE_BYTES = 200 * 1024 * 1024  # 200 MB uncompressed ceiling


def _extract(data, target):
    """Safely unzip GitHub's download into ``target``; returns the project folder.

    Rejects corrupt archives, path traversal, symlinks, excessive member counts,
    and oversized uncompressed payloads (archive bombs).
    """
    import stat

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise core.PdfManagerError("the download is not a valid zip archive") from None

    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_UPDATE_MEMBERS:
            raise core.PdfManagerError("the download archive has too many files")
        root = Path(target).resolve()
        total_written = 0
        for member in infos:
            # Reject symlinks embedded in zip archives (Unix mode S_IFLNK).
            mode = (member.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise core.PdfManagerError("the download archive contains unsafe symbolic links")
            raw_name = member.filename.replace("\\", "/")
            if raw_name.startswith("/") or ".." in Path(raw_name).parts or ":" in raw_name.split("/")[0]:
                raise core.PdfManagerError("the download contains unsafe file names")
            dest = (root / raw_name).resolve()
            if root not in dest.parents and dest != root:
                raise core.PdfManagerError("the download contains unsafe file names")
            if member.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            if total_written + member.file_size > _MAX_UPDATE_BYTES:
                raise core.PdfManagerError("the download archive exceeds the maximum allowed extracted size")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(dest, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_written += len(chunk)
                    if total_written > _MAX_UPDATE_BYTES:
                        raise core.PdfManagerError("the download archive exceeds the maximum allowed extracted size")
                    dst.write(chunk)
    projects = [p.parent for p in Path(target).glob("*/pyproject.toml")]
    if len(projects) != 1:
        raise core.PdfManagerError("the download isn't a ZPDF source folder")
    return projects[0]


# pip's words when a package has no build for this Python at all.
_NO_BUILD = re.compile(r"No matching distribution found for (onnxruntime|rapidocr|ctranslate2|sentencepiece)", re.I)


def _find_installed_artifacts(python=None):
    """Locate installed ``pdfmanager`` and ``pdf_manager-*.dist-info`` directories for rollback."""
    if python is None:
        pkg = Path(__file__).resolve().parent
        if pkg.is_dir() and not (pkg.parent / "pyproject.toml").is_file() and not (pkg.parent / ".git").is_dir():
            return [pkg, *sorted(p for p in pkg.parent.glob("pdf_manager-*.dist-info") if p.is_dir())]
        return []
    py_str = str(python)
    if subprocess.run is not _ORIG_SUBPROCESS_RUN and not Path(py_str).is_file():
        return []
    code = (
        "import importlib.util, json, pathlib\n"
        "spec = importlib.util.find_spec('pdfmanager')\n"
        "out = []\n"
        "if spec and spec.origin:\n"
        "    pkg = pathlib.Path(spec.origin).resolve().parent\n"
        "    if pkg.is_dir() and not (pkg.parent / 'pyproject.toml').is_file():\n"
        "        out.append(str(pkg))\n"
        "        out.extend(str(p) for p in sorted(pkg.parent.glob('pdf_manager-*.dist-info')) if p.is_dir())\n"
        "print(json.dumps(out))\n"
    )
    try:
        proc = subprocess.run(
            [py_str, "-I", "-c", code],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        return [Path(p) for p in json.loads(proc.stdout.strip()) if Path(p).is_dir()]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logging.getLogger("zpdf").debug("update._find_installed_artifacts: %s", exc)
        return []


def _backup_installed(artifacts, backup_dir):
    """Snapshot installed directories into ``backup_dir`` and return [(orig_path, snapshot_path)]."""
    root = Path(backup_dir)
    root.mkdir(parents=True, exist_ok=True)
    backups = []
    for idx, src in enumerate(artifacts or ()):
        src_path = Path(src)
        if not src_path.is_dir():
            continue
        snap = root / f"{idx:02d}_{src_path.name}"
        shutil.copytree(src_path, snap, symlinks=True)
        backups.append((src_path, snap))
    return backups


def _restore_installed(backups):
    """Restore snapshotted ``pdfmanager`` directories after a failed or broken update."""
    restored = []
    for orig, snap in backups or ():
        if not snap.exists():
            continue
        trash = None
        if orig.exists():
            trash = orig.with_name(f".{orig.name}.broken-{os.getpid()}")
            shutil.rmtree(trash, ignore_errors=True)
            orig.rename(trash)
        try:
            shutil.copytree(snap, orig, symlinks=True)
            restored.append(orig)
        except OSError as exc:
            logging.getLogger("zpdf").warning("update._restore_installed failed for %s: %s", orig, exc)
            if trash is not None and trash.exists() and not orig.exists():
                try:
                    trash.rename(orig)
                except OSError as restore_exc:
                    logging.getLogger("zpdf").debug("update._restore_installed revert: %s", restore_exc)
            raise
        finally:
            if trash is not None and trash.exists():
                shutil.rmtree(trash, ignore_errors=True)
    return restored


def _smoke_check_install(python=None, expected_version=None):
    """Verify the newly installed ``pdfmanager`` imports cleanly and matches ``expected_version``."""
    exe = str(python or sys.executable)
    if subprocess.run is not _ORIG_SUBPROCESS_RUN and python is not None and not Path(exe).is_file():
        return True, str(expected_version or "")
    try:
        proc = subprocess.run(
            [exe, "-I", "-c", "import pdfmanager, pdfmanager.core; print(pdfmanager.__version__)"],
            capture_output=True, text=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").strip().splitlines()[-4:])
        return False, tail or f"exit code {proc.returncode}"
    got = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else ""
    if expected_version and got and parse_version(got) != parse_version(expected_version):
        return False, f"installed version mismatch (expected {expected_version}, got {got})"
    return True, got


def install(python=None, notes=None, *, allow_downgrade=False):
    """Download the newest version and install it with pip. Returns the
    version installed. The running app keeps the old version until it's
    started again. If the OCR engine has no build for this Python, the
    update is installed without it and ``notes`` (a list) gets a sentence
    saying so."""
    from pdfmanager import policy, relsign

    try:
        policy.check_updates_allowed()
    except policy.PolicyError as exc:
        raise core.PdfManagerError(str(exc)) from None

    require_sig = policy.requires_signed_updates()
    how = how_installed()
    if how == "source":
        raise core.PdfManagerError("this copy runs from a source folder; update it with git pull")
    if how == "frozen":
        raise core.PdfManagerError("download the new standalone app from GitHub to update it")
    if _follows_branch() and (require_sig or relsign.is_signing_configured()):
        raise core.PdfManagerError("refusing unsigned branch update while signed releases are required")
    progress.say("Finding the newest version…")
    version, source = latest_version()
    if not allow_downgrade and parse_version(version) < parse_version(__version__):
        raise core.PdfManagerError(
            f"refusing to downgrade from {__version__} to older version {version}"
        )
    progress.say(f"Downloading version {version}…")
    progress.check()
    if isinstance(source, dict):  # a published release: the zip, checked against its checksum and signature
        with _open(_request(source["zip"], accept="application/octet-stream")) as res:
            data = res.read()
        with _open(_request(source["sha256"], accept="application/octet-stream")) as res:
            sha_bytes = res.read()
        sig_bytes = None
        if source.get("sig"):
            with _open(_request(source["sig"], accept="application/octet-stream")) as res:
                sig_bytes = res.read()
        try:
            relsign.verify_release(data, sha_bytes, sig_bytes, version=version, require_signature=require_sig)
        except ValueError as exc:
            raise core.PdfManagerError(str(exc)) from None
    else:
        if require_sig or relsign.is_signing_configured():
            raise core.PdfManagerError("refusing unsigned branch update while signed releases are required")
        with _open(_request(f"/repos/{_repo()}/zipball/{source}")) as res:
            data = res.read()
    progress.check()
    with tempfile.TemporaryDirectory(prefix="pdfm-update-") as tmp, \
            tempfile.TemporaryDirectory(prefix="pdfm-rollback-") as rollback_dir:
        project = _extract(data, tmp)
        backups = []
        try:
            artifacts = _find_installed_artifacts(python)
            backups = _backup_installed(artifacts, rollback_dir)
        except OSError as exc:
            logging.getLogger("zpdf").debug("update snapshot skipped: %s", exc)
            backups = []

        progress.say(f"Installing version {version}…")
        # The app brings OCR and offline translation along, so an existing copy
        # gets both runtimes with the update; a bare library install stays bare.
        extra = "[app,ocr,translate]" if _has_pywebview() else ""
        proc = _pip_install(python, f"{project}{extra}")
        if proc.returncode != 0 and extra and _NO_BUILD.search(proc.stderr or proc.stdout or ""):
            progress.say("An optional runtime has no version for this Python; retrying without offline translation…")
            proc = _pip_install(python, f"{project}[app,ocr]")
            if proc.returncode == 0 and notes is not None:
                notes.append(
                    f"It was installed without the offline translation runtime (ctranslate2/sentencepiece), "
                    f"which has no version for Python {sys.version_info.major}.{sys.version_info.minor} yet.")
            elif proc.returncode != 0 and _NO_BUILD.search(proc.stderr or proc.stdout or ""):
                # ONNX Runtime has no build for every Python (none for 3.15 when it
                # came out): better ZPDF without its OCR engine than no update.
                progress.say("The OCR engine has no version for this Python; installing without it…")
                proc = _pip_install(python, f"{project}[app]")
                if proc.returncode == 0 and notes is not None:
                    notes.append(
                        f"It was installed without the built-in OCR engine, which has no version for Python "
                        f"{sys.version_info.major}.{sys.version_info.minor} yet. To get it back, download ZPDF "
                        "from its releases page and run Install ZPDF.cmd once: it moves ZPDF to a Python the "
                        "engine supports.")
        if proc.returncode != 0:
            tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-6:])
            rollback_note = ""
            if backups:
                try:
                    if _restore_installed(backups):
                        rollback_note = " (previous version restored)"
                except OSError as rb_exc:
                    rollback_note = f" (rollback failed: {rb_exc})"
            raise core.PdfManagerError(f"installing the update failed{rollback_note}:\n{tail}")

        ok, detail = _smoke_check_install(python, expected_version=version)
        if not ok:
            rollback_note = ""
            if backups:
                try:
                    if _restore_installed(backups):
                        rollback_note = "; previous version restored"
                except OSError as rb_exc:
                    rollback_note = f"; rollback failed ({rb_exc})"
            raise core.PdfManagerError(
                f"updated installation failed verification ({detail}){rollback_note}"
            )
    try:
        _cache_file().unlink()
    except OSError:
        pass
    return version


def select_standalone_asset(version, assets, platform_name=None):
    """Choose the best standalone installer asset for the current OS from a release assets dict."""
    plat = platform_name or sys.platform
    if plat == "win32":
        candidates = [f"ZPDF-{version}-windows-standalone.zip", f"ZPDF-{version}-windows.zip"]
    elif plat == "darwin":
        candidates = [f"ZPDF-{version}-macos.dmg", f"ZPDF-{version}-macos.zip"]
    elif plat.startswith("linux"):
        candidates = [f"zpdf_{version}_amd64.deb", f"ZPDF-{version}-linux.zip"]
    else:
        candidates = [f"ZPDF-{version}-windows-standalone.zip", f"ZPDF-{version}-linux.zip"]
    for name in candidates:
        if assets.get(name) and assets.get(name + ".sha256"):
            return name
    return None


def download_standalone_release(dest_dir=None, platform_name=None, *, allow_downgrade=False):
    """Download and cryptographically verify the latest standalone installer for this OS.

    Returns ``{"version", "asset", "path", "sha256", "size_bytes", "verified": True}``.
    """
    import hashlib

    from pdfmanager import policy, relsign

    try:
        policy.check_updates_allowed()
    except policy.PolicyError as exc:
        raise core.PdfManagerError(str(exc)) from None

    require_sig = policy.requires_signed_updates()
    progress.say("Finding the newest standalone release…")
    with _open(_request(f"/repos/{_repo()}/releases/latest")) as res:
        release = json.load(res)
    version = str(release.get("tag_name") or "").lstrip("vV")
    if not parse_version(version):
        raise core.PdfManagerError("the newest release on GitHub has no version number")
    if not allow_downgrade and parse_version(version) < parse_version(__version__):
        raise core.PdfManagerError(
            f"refusing to downgrade from {__version__} to older version {version}"
        )

    assets = {a.get("name"): a.get("url") for a in release.get("assets") or ()}
    chosen = select_standalone_asset(version, assets, platform_name=platform_name)
    if not chosen:
        raise core.PdfManagerError(f"no verified standalone installer found for {platform_name or sys.platform} in v{version}")

    progress.say(f"Downloading {chosen}…")
    progress.check()
    with _open(_request(assets[chosen], accept="application/octet-stream")) as res:
        data = res.read()
    with _open(_request(assets[chosen + ".sha256"], accept="application/octet-stream")) as res:
        sha_bytes = res.read()
    sig_bytes = None
    if assets.get(chosen + ".sig"):
        with _open(_request(assets[chosen + ".sig"], accept="application/octet-stream")) as res:
            sig_bytes = res.read()

    progress.say("Verifying SHA-256 checksum…")
    try:
        relsign.verify_release(data, sha_bytes, sig_bytes, version=version, require_signature=require_sig)
    except ValueError as exc:
        raise core.PdfManagerError(str(exc)) from None

    out_dir = Path(dest_dir) if dest_dir else (data_dir() / "updates")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = (out_dir / chosen).resolve()
    if out_dir.resolve() not in out_path.parents:
        raise core.PdfManagerError("unsafe update filename")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out_path.name}.", suffix=".part", dir=out_path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, out_path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    digest = hashlib.sha256(data).hexdigest()
    return {
        "version": version,
        "asset": chosen,
        "path": str(out_path),
        "sha256": digest,
        "size_bytes": len(data),
        "verified": True,
    }


def _pip_install(python, target):
    return subprocess.run(
        [python or sys.executable, "-I", "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
         "--no-input", target],
        capture_output=True, text=True, timeout=900,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _has_pywebview():
    import importlib.util
    return importlib.util.find_spec("webview") is not None


# ---- starting again -------------------------------------------------------------------

def _wait_for_exit(pid, timeout=60):
    deadline = time.monotonic() + timeout
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout * 1000))
            ctypes.windll.kernel32.CloseHandle(handle)
        return
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.2)


def restart_after(pid):
    """Start a helper that opens the app again once process ``pid`` (the
    running app) has ended."""
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    exe = windowless if windowless.exists() else exe
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    return subprocess.Popen([str(exe), "-I", "-m", "pdfmanager.update", "--relaunch-after", str(pid)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True,
                            start_new_session=os.name == "posix", cwd=str(Path.home()))


def _relaunch(pid):
    from pdfmanager import gui

    gui._log(f"relaunch helper: waiting for {pid} to end")
    _wait_for_exit(pid)
    gui._log("relaunch helper: starting the app again")
    try:
        gui.launch()
    except Exception as exc:
        gui._log(f"relaunch helper failed: {exc}")
        raise


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--relaunch-after":
        _relaunch(int(sys.argv[2]))
