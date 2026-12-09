# Security Policy & Threat Model — ZPDF

ZPDF is a **100% offline-first** PDF suite for Desktop (Windows, macOS, Linux) and Android. By design, your documents never leave your device unless you explicitly opt in to local Wi-Fi Companion mode (`--lan`) or configure your own external translation endpoint.

## Threat Model & Hardened Surfaces

### 1. Local HTTP Server & Opt-In LAN Companion (`pdfmanager/gui.py`, `pdfmanager/server/common.py`, `pdfmanager/lan_beacon.py`)
- **Loopback-only by default**: ZPDF binds to `127.0.0.1` with a random ephemeral port and a per-session 256-bit `X-Pdfm-Token` (`secrets.token_urlsafe(32)`).
- **Strict `Host` + Port Binding**: Every request checks the `Host` header against the exact bound port and rejects public domains, multicast, and malformed hosts (preventing DNS rebinding).
- **Loopback-Only Privilege Separation**: When opt-in LAN Companion mode (`--lan`) is enabled, non-loopback peers on Wi-Fi are restricted to companion/reader routes (`/`, `/mobile-drop`, `/api/companion/*`, `/api/file/*`, `/api/render/*`, `/api/search/fast`, etc.). Privileged Desktop routes (`/api/settings`, `/api/library/folder`, `/api/watch/*`, `/api/folder`, `/api/save/*`, `/api/update/*`, `/api/shellmenu`, `/api/quit`, `/api/instance`) return `403 Forbidden` to non-loopback clients even if they hold the session token.
- **No `Host` Header Reflection**: Pairing URLs and QR codes (`/api/companion/info`, `/api/companion/qr`) are generated exclusively from the server's detected LAN IP and bound port.
- **Hardened UDP Discovery Beacon**: `LanDiscoveryBeacon` never transmits auth tokens over UDP, drops packets from non-private/public IPs, enforces per-IP (3/sec) and global (20/sec) rate limits, and survives Windows `WSAECONNRESET` (10054) ICMP resets. Android discovery uses only the UDP packet's source IP (`resp.address.hostAddress`) and validates it is a private LAN address.
- **Filesystem & Upload Containment**: Bookshelf scanning rejects symlinks that resolve outside the configured library folder. Multipart uploads enforce a maximum part cap (`MAX_MULTIPART_PARTS = 250`), and Bookshelf companion downloads stream in 64 KB chunks.

### 2. Local WebViews (`pywebview` & Android `WebView`) & QR Pairing
- **Strict CSP & Anti-Clickjacking**: Both `/` and `/mobile-drop` serve `Content-Security-Policy` with `object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` and `X-Frame-Options: DENY`.
- **PDF Link Confirmation**: External URLs inside PDFs (including push-button actions) route through a user confirmation prompt and only allow `http:`/`https:`.
- **Android WebView Confinement**:
  - `allowFileAccess = false` and `allowContentAccess = false`.
  - In-WebView navigation is strictly pinned to the active paired Desktop's exact `scheme://host:port` origin (`PairedComputersStore.isSameOrigin`).
  - External `Intent.ACTION_VIEW` launches from WebView navigation and download listeners are restricted to `http`/`https` schemes.
  - Base64 PDF injection (`deliverPdfIntentToWebView`) verifies `webView.url` matches the active paired PC origin before evaluating JavaScript.
- **Anti-Hijack QR & Deep-Link Pairing**:
  - `PairedComputersStore.parsePairingPayload()` and `probeAndConnect()` strictly require private LAN/loopback/`.local` hosts, blocking public internet URLs.
  - `zpdf://pair` deep links always present an explicit user confirmation dialog showing the computer name and LAN address before pairing.
- **Scoped `FileProvider`**: `file_paths.xml` exposes only explicit subdirectories (`updates/`, `pro_scans/`, `camera_scans/`, `scans/`, `desktop_sync/`) — never root `cacheDir` or `filesDir`.

### 3. Installers & Auto-Updaters
- **Cryptographic SHA-256 + Ed25519 Verification**: Both Desktop (`pdfmanager/relsign.py` + `pdfmanager/update.py`) and Android (`Ed25519Verifier.kt` + `UpdateChecker.kt`) verify downloaded release artifacts against their published `.sha256` checksums and verify checksum signatures (`zpdf-ed25519-v1`, domain-separated `zpdf-release-v1\n`) using an embedded Ed25519 SPKI public key before installation or handoff.
- **Policy-Enforced Signed Updates**: Enterprise deployments can set `require_signed_updates: true` via `pdfmanager/policy.py`, which enforces signature verification across all updater and standalone download paths (including blocking unsigned branch updates) and fails closed if no release public key is configured.
- **Transactional Rollback & Atomic Staging**: Desktop `pip` updates snapshot installed `pdfmanager` and `pdf_manager-*.dist-info` artifacts beforehand, run a post-install import/version smoke check (`_smoke_check_install`), and restore the previous version automatically if installation or verification fails. Standalone release downloads stage to a temporary `.part` file before atomic `os.replace()`.
- **HTTPS + GitHub Host Allowlist (Including Redirects)**: Both Desktop and Android updaters enforce `https://` and a strict GitHub host allowlist (`api.github.com`, `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`) on the initial request and every HTTP redirect.
- **Windows Installer Hardening**:
  - `Install ZPDF.cmd` invokes `"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"` by absolute system path (preventing CWD binary hijacking).
  - `packaging/windows/install.ps1` downloads the Python installer into a newly created per-run random temp directory (`(New-Guid).Guid`, compatible with PowerShell Constrained Language Mode), verifies its Python Software Foundation Authenticode signature, and removes the temp directory in a `finally` block.

### 4. Digital Signatures & Revocation Limitations (`pdfmanager/certsign.py`)
- **100% Offline Verification**: ZPDF validates PDF signatures completely offline (`allow_fetching=False`) and never contacts external OCSP responders or CRL distribution points during document inspection, preventing third-party tracking of opened documents.
- **LTV `/DSS` Support & Clear Limitations**: When a signed PDF embeds Long-Term Validation (LTV) CRL or OCSP responses inside its Document Security Store (`/DSS`), `certsign.py` evaluates revocation offline against those embedded records (`revocation_status = "valid"` or `"revoked"`). When no sufficient offline revocation evidence is embedded, ZPDF keeps `revocation_status = "not_checked"` and surfaces an explicit `revocation_note` (`Revocation:` line in reports) explaining that live OCSP/CRL revocation was not checked offline.

### 5. Dependency Updates, Static Analysis & Vulnerability Triage
- **Automated Dependency Tracking**: Dependabot (`.github/dependabot.yml`) checks `pip`, `github-actions`, and Android `gradle` (`/mobile/android`) ecosystems weekly with grouped minor/patch pull requests.
- **Continuous Vulnerability & Lint Scanning**: `.github/workflows/audit.yml` runs `pip-audit` weekly against `requirements.txt` and platform builds; `.github/workflows/tests.yml` enforces Ruff static checks, Mypy type checking (`[tool.mypy]`), and Node JS syntax validation (`node --check`) on every push and pull request.
- **Triage SLA**: Critical/high advisories affecting shipped runtime components or release integrity are triaged immediately and patched in the next hotfix release; medium/low advisories are batched in the next scheduled milestone. See [`docs/DEPENDENCY_POLICY.md`](docs/DEPENDENCY_POLICY.md) and [`docs/API.md`](docs/API.md) for full policies and API security boundaries.

## Automated Security Verification

Security controls are continuously verified in CI via [`tests/test_security_audit.py`](tests/test_security_audit.py), [`tests/test_stage_b_security.py`](tests/test_stage_b_security.py), [`tests/test_relsign.py`](tests/test_relsign.py), [`tests/test_phase1_security_and_sweep.py`](tests/test_phase1_security_and_sweep.py), [`tests/test_privacy.py`](tests/test_privacy.py), and [`tests/test_code_quality.py`](tests/test_code_quality.py).

## Reporting a Vulnerability

If you discover a security issue in ZPDF, please open a private security advisory on GitHub (`Tempura-446/PDF-Manager` → Security → Report a vulnerability) with reproduction steps.
