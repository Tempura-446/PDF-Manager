# Dependency Update & Vulnerability Scanning Policy

This policy defines how ZPDF (`pdf-manager`) tracks, pins, audits, and remediates third-party dependencies across Python, GitHub Actions, and Android builds.

---

## 1. Automated Dependency Updates (Dependabot)

`.github/dependabot.yml` monitors all ecosystems every Monday:

| Ecosystem | Scope | Update Grouping | PR Limit |
|---|---|---|---:|
| `pip` | `/` (`pyproject.toml`, `requirements.txt`) | Minor + patch updates grouped into `python-minor-and-patch`; major releases opened individually | 5 |
| `github-actions` | `/` (`.github/workflows/*.yml`) | All workflow action updates grouped into `actions` | 3 |
| `gradle` | `/mobile/android` | Minor + patch updates grouped into `android-minor-and-patch`; major releases opened individually | 3 |

Every Dependabot PR must pass the full CI matrix (`tests.yml`: Ruff, Mypy, JS syntax, Python unit suites across Linux/macOS/Windows, Android JVM tests, Browser E2E, and Performance Thresholds) before merge.

---

## 2. Dependency Pinning & Reproducibility

- **`pyproject.toml`**: Declares minimum compatible version floors for core PDF, imaging, cryptography, table, CAD, and optional OCR/translation/desktop extras (`dev` includes `pytest`, `ruff`, and `mypy`).
- **`packaging/windows/requirements-lock.txt`**: Exact hash/version lockfile maintained via `.github/workflows/lock.yml` for reproducible standalone Windows Python installations.
- **No Unaudited Network Fetches at Runtime**: Optional offline OCR models, language packs, and updates use HTTPS GitHub allowlists and SHA-256 + Ed25519 verification (`pdfmanager/relsign.py`).

---

## 3. Continuous Vulnerability & Static Scanning

| Check | Trigger | Tooling | Workflow |
|---|---|---|---|
| **Python Package Advisories** | Weekly (Mon 05:41 UTC), manual dispatch, and PRs/pushes touching dependency manifests | `pip-audit` against PyPA Advisory Database & OSV on `ubuntu-latest` and `windows-latest` (`-e ".[all]"` + Windows lockfile), uploading JSON audit reports (`pip-audit.json`, 30-day retention) | `.github/workflows/audit.yml` |
| **SAST & Semantic Security** | Weekly and push/PR to `main` | GitHub CodeQL (`python`, `javascript`, `java-kotlin`) | `.github/workflows/codeql.yml` |
| **Lint, Type & Syntax Gates** | Every push and pull request | `ruff check`, `mypy` (`[tool.mypy]`), `node --check` | `.github/workflows/tests.yml` |
| **Third-Party Attribution** | Every release build & test suite | `pdfmanager/notices.py` (`THIRD-PARTY-NOTICES.txt` check) | `packaging/release.py` |

Run locally before preparing a release:

```bash
pip install -e ".[dev,test]"
ruff check pdfmanager tests packaging
mypy
pip-audit --progress-spinner off --desc on --skip-editable
```

---

## 4. Vulnerability Triage & Remediation SLAs

| Severity | Scope | Remediation Target |
|---|---|---|
| **Critical** | Exploitable vulnerability in a shipped runtime dependency, PDF parser, LAN HTTP server, or release/signing path | Patch & cut hotfix within **48 hours** |
| **High** | Vulnerability in default/optional shipped dependencies with plausible trigger paths | Remediate within **7 days** |
| **Medium** | Defense-in-depth issue or optional/dev-only dependency with constrained exposure | Remediate within **30 days** (or next minor release) |
| **Low / Informational** | Non-exploitable build/dev tooling findings | Review during next scheduled maintenance batch |

### Exception / Waiver Process
If no upstream fix exists for a reported advisory:
1. Document the affected package, CVE/GHSA ID, reachability analysis in ZPDF, and compensating controls in an issue or `SECURITY.md` note.
2. Any temporary ignore flag must be time-boxed with a 30-day review expiry and removed as soon as a patched version is published.

---

See also: [SECURITY.md](../SECURITY.md) | [docs/API.md](API.md)
