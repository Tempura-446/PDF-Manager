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
from http.client import HTTPException as _HttpException
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from pdfmanager import __version__, errors as core, progress
from pdfmanager.appdata import data_dir, write_private

_LOG = logging.getLogger("zpdf")
_ORIG_SUBPROCESS_RUN = subprocess.run

REPO = "Tempura-446/PDF-Manager"          # development: a branch, read with a token
RELEASES = "Tempura-446/ZPDF-releases"    # friends: published releases, public
API = "https://api.github.com"
_TRUSTED_UPDATE_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "objects-origin.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "codeload.github.com",
    "raw.githubusercontent.com",
})
CHECK_EVERY = 12 * 3600  # seconds
ERROR_RETRY_AFTER = 300  # retry failed checks after 5 minutes, not 12 hours
TIMEOUT = 20
_MAX_JSON_BYTES = 4 * 1024 * 1024
_MAX_ASSET_BYTES = 900 * 1024 * 1024
_LAST_UPDATE_STATUS: dict[str, object] = {
    "ssl_mode": "unknown",
    "proxy": "none",
    "transport": "none",
    "http_code": None,
    "error": None,
}
_STATUS_LOCK = threading.Lock()


def _record_status(**fields: object) -> None:
    with _STATUS_LOCK:
        _LAST_UPDATE_STATUS.update(fields)


def _validate_update_url(url: str) -> str:
    """Require HTTPS and a trusted GitHub host for every update URL and redirect."""
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    host = (parsed.hostname or "").rstrip(".").lower()
    if parsed.scheme.lower() != "https" or host not in _TRUSTED_UPDATE_HOSTS:
        raise core.PdfManagerError(f"refusing untrusted update URL: {parsed.scheme}://{host}")
    return url


class _TrustedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Verify every HTTP redirect stays on HTTPS and a trusted GitHub host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_update_url(resolved)
        redirected = super().redirect_request(req, fp, code, msg, headers, resolved)
        if redirected is not None:
            new_host = (urllib.parse.urlsplit(redirected.full_url).hostname or "").rstrip(".").lower()
            if new_host != "api.github.com":
                redirected.headers.pop("X-github-api-version", None)
                redirected.headers.pop("X-GitHub-Api-Version", None)
                redirected.unredirected_hdrs.pop("X-github-api-version", None)
                redirected.unredirected_hdrs.pop("X-GitHub-Api-Version", None)
                redirected.headers.pop("Authorization", None)
                redirected.unredirected_hdrs.pop("Authorization", None)
        return redirected


# ---- settings -------------------------------------------------------------------------

def _settings_file():
    return data_dir() / "settings.json"


_SETTINGS_LOCK = threading.RLock()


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
        invalidate = False
        for key, value in changes.items():
            if key in ("update_repo", "github_token"):
                invalidate = True
            if value is None or value == "":
                data.pop(key, None)
            else:
                data[key] = value
        write_private(_settings_file(), json.dumps(data, indent=2))  # holds the token
        if invalidate:
            try:
                _cache_file().unlink()
            except OSError:
                pass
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


class _NotModified(Exception):
    """Raised internally when a conditional request returns HTTP 304."""

    def __init__(self, headers=None):
        super().__init__("Not Modified")
        self.headers = headers


def _ssl_context(*, strict_x509: bool = True, prefer_truststore: bool = True) -> tuple[ssl.SSLContext, str]:
    """Build an HTTPS SSLContext preferring OS trust stores (truststore), then certifi/system CAs."""
    mode = "system"
    ctx = None
    if prefer_truststore:
        try:
            import truststore
            ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            mode = "truststore"
        except Exception as exc:  # noqa: BLE001 - optional runtime dep; fall back to certifi/system
            _LOG.debug("update._ssl_context truststore unavailable: %s", exc)
            ctx = None
    if ctx is None:
        ctx = ssl.create_default_context()
        try:
            import certifi
            cafile = certifi.where()
            if cafile and Path(cafile).is_file():
                ctx.load_verify_locations(cafile=cafile)
                mode = "certifi"
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("update._ssl_context certifi fallback unavailable: %s", exc)
        if os.name == "posix":
            for ca_path in (
                "/etc/ssl/certs/ca-certificates.crt",
                "/etc/pki/tls/certs/ca-bundle.crt",
                "/etc/ssl/cert.pem",
            ):
                if Path(ca_path).is_file():
                    try:
                        ctx.load_verify_locations(cafile=ca_path)
                        if mode == "system":
                            mode = "system-bundle"
                        break
                    except (OSError, ssl.SSLError):
                        continue
    if not strict_x509 and hasattr(ssl, "VERIFY_X509_STRICT"):
        try:
            ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
            mode = f"{mode}+relaxed-x509"
        except (AttributeError, NotImplementedError, ValueError):
            pass
    return ctx, mode


def _windows_proxy_for_url(url: str) -> dict[str, str]:
    """Resolve PAC/WPAD auto-proxy settings via WinHTTP when static proxies are unset on Windows."""
    if sys.platform != "win32":
        return {}
    if urllib.request.getproxies().get("https"):
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        class _WINHTTP_CURRENT_USER_IE_PROXY_CONFIG(ctypes.Structure):
            _fields_ = [
                ("fAutoDetect", wintypes.BOOL),
                ("lpszAutoConfigUrl", ctypes.c_void_p),
                ("lpszProxy", ctypes.c_void_p),
                ("lpszProxyBypass", ctypes.c_void_p),
            ]

        class _WINHTTP_AUTOPROXY_OPTIONS(ctypes.Structure):
            _fields_ = [
                ("dwFlags", wintypes.DWORD),
                ("dwAutoDetectFlags", wintypes.DWORD),
                ("lpszAutoConfigUrl", wintypes.LPCWSTR),
                ("lpvReserved", ctypes.c_void_p),
                ("dwReserved", wintypes.DWORD),
                ("fAutoLogonIfChallenged", wintypes.BOOL),
            ]

        class _WINHTTP_PROXY_INFO(ctypes.Structure):
            _fields_ = [
                ("dwAccessType", wintypes.DWORD),
                ("lpszProxy", ctypes.c_void_p),
                ("lpszProxyBypass", ctypes.c_void_p),
            ]

        winhttp = ctypes.windll.winhttp
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p
        winhttp.WinHttpOpen.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        winhttp.WinHttpOpen.restype = ctypes.c_void_p
        winhttp.WinHttpCloseHandle.argtypes = [ctypes.c_void_p]
        winhttp.WinHttpCloseHandle.restype = wintypes.BOOL
        winhttp.WinHttpGetIEProxyConfigForCurrentUser.argtypes = [ctypes.c_void_p]
        winhttp.WinHttpGetIEProxyConfigForCurrentUser.restype = wintypes.BOOL
        winhttp.WinHttpGetProxyForUrl.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
        winhttp.WinHttpGetProxyForUrl.restype = wintypes.BOOL

        ie_cfg = _WINHTTP_CURRENT_USER_IE_PROXY_CONFIG()
        proxy_str = ""
        session = None
        try:
            if not winhttp.WinHttpGetIEProxyConfigForCurrentUser(ctypes.byref(ie_cfg)):
                return {}
            if ie_cfg.lpszProxy:
                proxy_str = ctypes.wstring_at(ie_cfg.lpszProxy)
            elif ie_cfg.fAutoDetect or ie_cfg.lpszAutoConfigUrl:
                session = winhttp.WinHttpOpen("ZPDF/1.0", 0, None, None, 0)
                if session:
                    opts = _WINHTTP_AUTOPROXY_OPTIONS()
                    flags = 0
                    if ie_cfg.fAutoDetect:
                        flags |= 0x00000001  # WINHTTP_AUTOPROXY_AUTO_DETECT
                        opts.dwAutoDetectFlags = 0x00000001 | 0x00000002  # DHCP | DNS_A
                    if ie_cfg.lpszAutoConfigUrl:
                        flags |= 0x00000002  # WINHTTP_AUTOPROXY_CONFIG_URL
                        opts.lpszAutoConfigUrl = ctypes.wstring_at(ie_cfg.lpszAutoConfigUrl)
                    opts.dwFlags = flags
                    opts.fAutoLogonIfChallenged = True
                    pinfo = _WINHTTP_PROXY_INFO()
                    try:
                        if winhttp.WinHttpGetProxyForUrl(session, str(url), ctypes.byref(opts), ctypes.byref(pinfo)):
                            if pinfo.lpszProxy:
                                proxy_str = ctypes.wstring_at(pinfo.lpszProxy)
                    finally:
                        for addr in (pinfo.lpszProxy, pinfo.lpszProxyBypass):
                            if addr:
                                kernel32.GlobalFree(addr)
        finally:
            if session:
                winhttp.WinHttpCloseHandle(session)
            for addr in (ie_cfg.lpszAutoConfigUrl, ie_cfg.lpszProxy, ie_cfg.lpszProxyBypass):
                if addr:
                    kernel32.GlobalFree(addr)

        for raw_entry in re.split(r"[;\s,]+", proxy_str):
            entry = raw_entry.strip()
            if not entry or entry.upper() in ("DIRECT", "PROXY"):
                continue
            if "=" in entry:
                scheme, _, target = entry.partition("=")
                if scheme.lower() not in ("https", "http"):
                    continue
                entry = target.strip()
            if not entry:
                continue
            if "://" not in entry:
                entry = f"http://{entry}"
            return {"https": entry, "http": entry}
        return {}
    except Exception as exc:  # noqa: BLE001 - optional WinHTTP probe
        _LOG.debug("update._windows_proxy_for_url: %s", exc)
        return {}


def _request(path, raw=False, accept=None, etag=None):
    data = settings()
    full_url = path if path.startswith(("http://", "https://")) else API + path
    parsed = urllib.parse.urlsplit(full_url)
    host = (parsed.hostname or "").rstrip(".").lower()
    is_api = host == "api.github.com"
    req = urllib.request.Request(full_url)
    req.add_header("Accept", accept or ("application/vnd.github.raw" if raw else ("application/vnd.github+json" if is_api else "*/*")))
    req.add_header("User-Agent", f"pdf-manager/{__version__}")
    if is_api:
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if etag:
        req.add_header("If-None-Match", etag)
    if data.get("github_token") and _repo().lower() != RELEASES.lower():
        # Not passed on when GitHub redirects a download to its file servers,
        # and never sent to public releases even if a stale dev token is stored.
        req.add_unredirected_header("Authorization", f"Bearer {data['github_token']}")
    return req


def _http_error_to_update_error(exc: urllib.error.HTTPError) -> core.PdfManagerError:
    if exc.code in (401, 403, 404) and not _follows_branch():
        if exc.code == 404:
            return core.PdfManagerError(f"no release of ZPDF is published on {_repo()} yet")
        return core.PdfManagerError("GitHub turned the check away (too many checks?); try again later")
    if exc.code in (401, 403, 404):
        token = bool(settings().get("github_token"))
        return core.PdfManagerError(
            "the token can't read the repository; check it in Settings" if token else
            "the repository is private: add a GitHub token in Settings to check for updates"
        )
    return core.PdfManagerError(f"GitHub answered {exc.code} {exc.reason}")


def _is_strict_x509_error(exc: BaseException) -> bool:
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLCertVerificationError):
            msg = str(cur).lower()
            if "strict" in msg or "authority key identifier" in msg or "basic constraints" in msg or "certificate verify failed" in msg:
                return True
        cur = getattr(cur, "reason", None) or cur.__cause__ or cur.__context__
    return False


def _open(req):
    from pdfmanager import policy

    try:
        policy.check_updates_allowed()
        policy.check_network_allowed("looking for updates")  # (an update folder needs none)
    except policy.PolicyError as exc:
        raise core.PdfManagerError(str(exc)) from None

    full_url = req.full_url if hasattr(req, "full_url") else str(req)
    has_inm = any(k.lower() == "if-none-match" for k in getattr(req, "headers", {}))

    if urllib.request.urlopen is not _ORIG_URLOPEN:
        try:
            _record_status(transport="mock", error=None, http_code=None)
            return urllib.request.urlopen(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and has_inm:
                raise _NotModified(getattr(exc, "headers", None)) from None
            err = _http_error_to_update_error(exc)
            _record_status(http_code=exc.code, error=str(err))
            raise err from None
        except (urllib.error.URLError, OSError, _HttpException) as exc:
            reason = getattr(exc, "reason", exc)
            err = core.PdfManagerError(f"can't reach GitHub ({reason})")
            _record_status(error=str(err))
            raise err from None

    _validate_update_url(full_url)
    strict_x509 = True
    prefer_truststore = True
    proxy_map: dict[str, str] | None = None
    last_exc: Exception | None = None

    for attempt in range(4):
        ctx, ssl_mode = _ssl_context(strict_x509=strict_x509, prefer_truststore=prefer_truststore)
        handlers: list[urllib.request.BaseHandler] = [
            _TrustedRedirectHandler(),
            urllib.request.HTTPSHandler(context=ctx),
        ]
        if proxy_map:
            handlers.append(urllib.request.ProxyHandler(proxy_map))
        opener = urllib.request.build_opener(*handlers)
        try:
            res = opener.open(req, timeout=TIMEOUT)
            _record_status(
                ssl_mode=ssl_mode,
                proxy=(proxy_map.get("https", "direct") if proxy_map else ("env" if urllib.request.getproxies().get("https") else "direct")),
                transport="https-direct" if not proxy_map else "https-winhttp-proxy",
                http_code=getattr(res, "status", None),
                error=None,
            )
            return res
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and has_inm:
                _record_status(ssl_mode=ssl_mode, http_code=304, error=None)
                raise _NotModified(getattr(exc, "headers", None)) from None
            if exc.code >= 500 and attempt == 0:
                last_exc = exc
                time.sleep(0.5)
                continue
            err = _http_error_to_update_error(exc)
            _record_status(ssl_mode=ssl_mode, http_code=exc.code, error=str(err))
            _LOG.warning("update._open HTTP %s for %s: %s", exc.code, full_url, err)
            raise err from None
        except (urllib.error.URLError, OSError, _HttpException) as exc:
            last_exc = exc
            if _is_strict_x509_error(exc):
                if prefer_truststore and ssl_mode.startswith("truststore"):
                    _LOG.warning("update._open truststore TLS verify failed (%s); falling back to certifi with relaxed strict flag", exc)
                    prefer_truststore = False
                    strict_x509 = False
                    continue
                if strict_x509:
                    _LOG.warning("update._open strict X509 failed (%s); retrying with relaxed strict flag", exc)
                    strict_x509 = False
                    continue
            if sys.platform == "win32" and proxy_map is None:
                found_proxy = _windows_proxy_for_url(full_url)
                if found_proxy:
                    _LOG.info("update._open retrying via Windows WinHTTP proxy %s", found_proxy.get("https"))
                    proxy_map = found_proxy
                    continue
            if attempt == 0:
                time.sleep(0.5)
                continue
            break

    reason = getattr(last_exc, "reason", last_exc)
    err = core.PdfManagerError(f"can't reach GitHub ({reason})")
    _record_status(error=str(err))
    _LOG.warning("update._open network failure for %s: %s", full_url, reason)
    raise err from None


def _repo():
    raw = str(settings().get("update_repo") or "").strip()
    if not raw:
        return RELEASES
    if raw.lower().startswith(("https://github.com/", "http://github.com/")):
        raw = urllib.parse.urlsplit(raw).path
    raw = raw.strip().strip("/")
    if raw.lower().endswith(".git"):
        raw = raw[:-4]
    parts = [p for p in raw.split("/") if p]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return raw or RELEASES


class _InFolder(str):
    """The path of a release file in the administrator's update folder, where
    there's otherwise its address on GitHub."""


def _update_folder():
    """The folder updates come from instead of GitHub, when an administrator
    has set one ("Offline update channel folder"), else ""."""
    from pdfmanager import policy

    return str(policy.get("offline_update_dir") or "").strip()


def _source():
    """Where updates come from, to tell a remembered answer apart."""
    return _update_folder() or _repo()


def _latest_in_folder(folder):
    """(version, {file name: path}, None) of the newest release in ``folder``:
    the files of a release as they are on GitHub, each with its .sha256."""
    from pdfmanager import policy

    if not os.path.isdir(folder):
        raise core.PdfManagerError(f"the update folder your administrator set can't be reached: {folder}")
    versions = {}
    for item in policy.offline_update_candidates():
        found = re.match(r"(?i)zpdf[-_](\d+(?:\.\d+)+)", item["name"])
        if found and item["sha256_path"]:
            assets = versions.setdefault(found[1], {})
            assets[item["name"]] = _InFolder(item["path"])
            assets[item["name"] + ".sha256"] = _InFolder(item["sha256_path"])
            if os.path.isfile(item["path"] + ".sig"):
                assets[item["name"] + ".sig"] = _InFolder(item["path"] + ".sig")
    if not versions:
        raise core.PdfManagerError(f"there's no release of ZPDF with its .sha256 file in the update folder your "
                                   f"administrator set ({folder})")
    version = max(versions, key=parse_version)
    return version, versions[version], None


def _read_release_file(path, max_bytes, label):
    try:
        with open(path, "rb") as fh:
            data = fh.read(max_bytes + 1)
    except OSError as exc:
        raise core.PdfManagerError(f"{label} can't be read from the update folder ({exc.strerror or exc})") from None
    if len(data) > max_bytes:
        raise core.PdfManagerError(f"{label} exceeds maximum allowed download size")
    return data


def _follows_branch():
    """Whether this copy follows the development repository's branch rather
    than published releases."""
    return not _update_folder() and _repo().lower() == REPO.lower()


def _read_json(res):
    raw = res.read(_MAX_JSON_BYTES + 1)
    if len(raw) > _MAX_JSON_BYTES:
        raise core.PdfManagerError("unexpectedly large response from GitHub")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise core.PdfManagerError(f"unexpected response from GitHub ({exc})") from None


def _write_cache_atomic(payload: dict) -> None:
    path = _cache_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".update-", suffix=".tmp", dir=str(path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp_path, path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    except OSError:
        pass


def latest_version():
    """(version, where to get it) on GitHub: the branch name for the
    development repository, else the newest release's assets
    ({"zip": url, "sha256": url})."""
    if not _follows_branch():
        return _latest_release()
    repo = _repo()
    with _open(_request(f"/repos/{repo}")) as res:
        branch = _read_json(res).get("default_branch") or "main"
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


def _pick_release_asset(version, assets):
    how = how_installed()
    if how == "frozen":
        chosen = select_standalone_asset(version, assets)
        if not chosen:
            raise core.PdfManagerError(f"no verified standalone installer found for {sys.platform} in v{version}")
        return chosen
    candidates = release_asset_candidates(version, for_pip=(how == "pip"))
    chosen = next((n for n in candidates if assets.get(n) and assets.get(n + ".sha256")), None)
    if not chosen:
        expected = candidates[0]
        raise core.PdfManagerError(f"the release of version {version} is missing {expected} or its checksum")
    return chosen


def _latest_release_web(repo: str):
    """Fetch latest release version and asset download URLs via github.com without using API quota."""
    latest_url = f"https://github.com/{repo}/releases/latest"
    with _open(_request(latest_url, accept="text/html,application/xhtml+xml")) as res:
        final_url = res.geturl() if hasattr(res, "geturl") else ""
        html = res.read(_MAX_JSON_BYTES).decode("utf-8", "replace")
    m = re.search(r"/releases/tag/([^/?#]+)", final_url or "")
    if not m:
        m = re.search(r"""href=["'][^"']*?/releases/tag/([^"/?#]+)["']""", html)
    if not m:
        raise core.PdfManagerError("can't find the newest release tag on GitHub")
    tag = urllib.parse.unquote(m.group(1)).strip()
    version = tag.lstrip("vV")
    if not parse_version(version):
        raise core.PdfManagerError("the newest release on GitHub has no version number")
    expanded_url = f"https://github.com/{repo}/releases/expanded_assets/{urllib.parse.quote(tag, safe='')}"
    with _open(_request(expanded_url, accept="text/html,application/xhtml+xml")) as res:
        expanded_html = res.read(_MAX_JSON_BYTES).decode("utf-8", "replace")
    assets = {}
    for href in re.findall(r"""href=["']([^"']*?/releases/download/[^"']+)["']""", expanded_html, re.I):
        resolved = urllib.parse.urljoin("https://github.com", href)
        try:
            _validate_update_url(resolved)
        except core.PdfManagerError:
            continue
        name = urllib.parse.unquote(urllib.parse.urlsplit(resolved).path.rsplit("/", 1)[-1])
        if name and name not in assets:
            assets[name] = resolved
    if not assets:
        raise core.PdfManagerError(f"no downloadable assets found for {tag} on GitHub")
    _record_status(transport="github-web-fallback", error=None)
    return version, assets, None


def _fetch_latest_release():
    """Return ``(version, assets_dict, etag)`` using GitHub API with ETag support and web fallback,
    or from the administrator's update folder when there is one."""
    folder = _update_folder()
    if folder:
        return _latest_in_folder(folder)
    repo = _repo()
    cached = _read_cache()
    cached_etag = cached.get("etag") if (
        str(cached.get("repo") or "").lower() == repo.lower()
        and isinstance(cached.get("release_data"), dict)
        and cached["release_data"].get("version")
        and isinstance(cached["release_data"].get("assets"), dict)
    ) else None

    try:
        with _open(_request(f"/repos/{repo}/releases/latest", etag=cached_etag)) as res:
            release = _read_json(res)
            headers = getattr(res, "headers", None)
            new_etag = (headers.get("ETag") or headers.get("etag")) if headers else None
        version = str(release.get("tag_name") or "").lstrip("vV")
        if not parse_version(version):
            raise core.PdfManagerError("the newest release on GitHub has no version number")
        assets = {
            a.get("name"): (a.get("browser_download_url") or a.get("url"))
            for a in release.get("assets") or ()
            if a.get("name")
        }
        return version, assets, new_etag
    except _NotModified as nm:
        rel = cached["release_data"]
        headers = getattr(nm, "headers", None)
        new_etag = ((headers.get("ETag") or headers.get("etag")) if headers else None) or cached_etag
        return rel["version"], rel["assets"], new_etag
    except core.PdfManagerError as primary_exc:
        if "no release of ZPDF is published" in str(primary_exc):
            raise
        try:
            return _latest_release_web(repo)
        except Exception:  # noqa: BLE001 - preserve primary API error when fallback cannot complete
            raise primary_exc from None


def _latest_release():
    version, assets, new_etag = _fetch_latest_release()
    chosen = _pick_release_asset(version, assets)
    return version, {
        "zip": assets[chosen],
        "sha256": assets[chosen + ".sha256"],
        "sig": assets.get(chosen + ".sig"),
        "asset": chosen,
        "_etag": new_etag,
        "_raw_assets": assets,
    }


def _cache_file():
    return data_dir() / "update.json"


def _read_cache() -> dict:
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check(force=False):
    """{"current", "latest", "available", "error", "how", "checked"}. Asks
    GitHub at most every CHECK_EVERY seconds (retrying transient errors after
    ERROR_RETRY_AFTER seconds) unless ``force``."""
    from pdfmanager import policy

    result = {"current": __version__, "how": how_installed(), "from_folder": bool(_update_folder())}
    if policy.get("disable_updates") or (policy.get("disable_network") and not _update_folder()):
        return {**result, "latest": None, "available": False,
                "error": "updates are disabled by administrator policy" if force else None,
                "checked": None}
    cached = _read_cache()
    age = time.time() - cached.get("checked", 0)
    ttl = ERROR_RETRY_AFTER if cached.get("error") else CHECK_EVERY
    fresh = (str(cached.get("repo") or "").lower() == _source().lower()
             and cached.get("for") == __version__
             and 0 <= age < ttl)
    if not force and (fresh or not settings().get("check_updates", True)):
        if not fresh:
            return {**result, "latest": None, "available": False, "error": None, "checked": None}
        latest, error, checked = cached.get("latest"), cached.get("error"), cached.get("checked")
    else:
        latest, error, checked = None, None, time.time()
        new_etag = cached.get("etag") if str(cached.get("repo") or "").lower() == _repo().lower() else None
        release_data = cached.get("release_data") if str(cached.get("repo") or "").lower() == _repo().lower() else None
        try:
            ver, src = latest_version()
            latest = ver
            if isinstance(src, dict) and "_raw_assets" in src:
                release_data = {"version": ver, "assets": src["_raw_assets"]}
                if src.get("_etag"):
                    new_etag = src["_etag"]
        except core.PdfManagerError as exc:
            error = str(exc)
        cache_payload = {
            "latest": latest,
            "error": error,
            "checked": checked,
            "repo": _source(),
            "for": __version__,
        }
        if new_etag:
            cache_payload["etag"] = new_etag
        if isinstance(release_data, dict):
            cache_payload["release_data"] = release_data
        _write_cache_atomic(cache_payload)
    available = bool(latest) and parse_version(latest) > parse_version(__version__)
    return {**result, "latest": latest, "available": available, "error": error, "checked": checked}


def diagnostics_summary() -> str:
    """Return a sanitized summary of updater SSL, proxy, and last error state (never tokens)."""
    with _STATUS_LOCK:
        snap = dict(_LAST_UPDATE_STATUS)
    try:
        import truststore as _ts
        has_ts = _ts is not None
    except Exception:  # noqa: BLE001
        has_ts = False
    try:
        import certifi as _cf
        has_cf = _cf is not None
    except Exception:  # noqa: BLE001
        has_cf = False
    err = snap.get("error") or "none"
    return (
        f"ssl={snap.get('ssl_mode', 'unknown')} "
        f"proxy={snap.get('proxy', 'none')} "
        f"transport={snap.get('transport', 'none')} "
        f"truststore={has_ts} certifi={has_cf} "
        f"last_error={err}"
    )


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
_NO_BUILD = re.compile(
    r"(?:No matching distribution found for|Failed building wheel for|ERROR:\s*Could not build wheels for)\s*[^\n]*?(onnxruntime|rapidocr|ctranslate2|sentencepiece)",
    re.I,
)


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


def _download_bytes(path_or_url: str, *, accept: str = "application/octet-stream",
                    max_bytes: int = _MAX_ASSET_BYTES, label: str = "update") -> bytes:
    """Stream an HTTPS response in 256 KB chunks with progress/cancel checks and size limits."""
    if isinstance(path_or_url, _InFolder):
        return _read_release_file(path_or_url, max_bytes, label)
    chunk_size = 256 * 1024
    last_err: Exception | None = None
    for attempt in range(2):
        buf = bytearray()
        try:
            with _open(_request(path_or_url, accept=accept)) as res:
                headers = getattr(res, "headers", None)
                raw_len = headers.get("Content-Length") if headers else None
                total = 0
                if raw_len:
                    try:
                        total = int(raw_len)
                    except (TypeError, ValueError):
                        total = 0
                if total > max_bytes:
                    raise core.PdfManagerError(f"{label} exceeds maximum allowed download size")
                last_pct = -10
                while True:
                    progress.check()
                    chunk = res.read(chunk_size)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise core.PdfManagerError(f"{label} exceeds maximum allowed download size")
                    if total > 0:
                        pct = min(99, int((len(buf) * 100) / total))
                        if pct >= last_pct + 10:
                            last_pct = pct
                            progress.say(f"Downloading {label}… {pct}%")
            return bytes(buf)
        except core.PdfManagerError:
            raise
        except (_HttpException, OSError, urllib.error.URLError) as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(0.5)
                continue
    raise core.PdfManagerError(f"downloading {label} was interrupted ({last_err})")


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
        asset_label = source.get("asset") or f"version {version}"
        data = _download_bytes(source["zip"], accept="application/octet-stream", label=asset_label)
        sha_bytes = _download_bytes(source["sha256"], accept="application/octet-stream",
                                    max_bytes=1024 * 1024, label="checksum")
        sig_bytes = None
        if source.get("sig"):
            sig_bytes = _download_bytes(source["sig"], accept="application/octet-stream",
                                        max_bytes=64 * 1024, label="signature")
        try:
            relsign.verify_release(data, sha_bytes, sig_bytes, version=version, require_signature=require_sig)
        except ValueError as exc:
            raise core.PdfManagerError(str(exc)) from None
    else:
        if require_sig or relsign.is_signing_configured():
            raise core.PdfManagerError("refusing unsigned branch update while signed releases are required")
        data = _download_bytes(f"/repos/{_repo()}/zipball/{source}", accept="application/vnd.github+json",
                               label=f"version {version}")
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
    version, assets, _etag = _fetch_latest_release()
    if not allow_downgrade and parse_version(version) < parse_version(__version__):
        raise core.PdfManagerError(
            f"refusing to downgrade from {__version__} to older version {version}"
        )

    chosen = select_standalone_asset(version, assets, platform_name=platform_name)
    if not chosen:
        raise core.PdfManagerError(f"no verified standalone installer found for {platform_name or sys.platform} in v{version}")

    progress.say(f"Downloading {chosen}…")
    progress.check()
    data = _download_bytes(assets[chosen], accept="application/octet-stream", label=chosen)
    sha_bytes = _download_bytes(assets[chosen + ".sha256"], accept="application/octet-stream",
                                max_bytes=1024 * 1024, label="checksum")
    sig_bytes = None
    if assets.get(chosen + ".sig"):
        sig_bytes = _download_bytes(assets[chosen + ".sig"], accept="application/octet-stream",
                                    max_bytes=64 * 1024, label="signature")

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
    from pdfmanager import engines

    engines.atomic_write_bytes(out_path, data, suffix=".part", replace_fn=os.replace)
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
    cmd = [python or sys.executable, "-I", "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
           "--no-input"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if subprocess.run is _ORIG_SUBPROCESS_RUN:
        proc = subprocess.run([*cmd, "--use-feature=truststore", target],
                              capture_output=True, text=True, timeout=900, creationflags=flags)
        out = (proc.stderr or proc.stdout or "").lower()
        if proc.returncode == 0 or ("truststore" not in out and "no such option" not in out):
            return proc
    return subprocess.run([*cmd, target], capture_output=True, text=True, timeout=900, creationflags=flags)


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
