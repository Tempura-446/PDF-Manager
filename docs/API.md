# ZPDF / PDF-Manager — Architecture & Public API Reference

This document describes ZPDF's public Python modules, CLI interfaces, local HTTP/LAN API, and operation registry conventions.

---

## 1. Error Hierarchy (`pdfmanager.errors`)

All domain and user-facing failures inherit from `PdfManagerError` (zero internal dependencies, re-exported at `pdfmanager.core.PdfManagerError`):

| Exception Class | Base | When Raised |
|---|---|---|
| `PdfManagerError` | `Exception` | Base class for all user-facing PDF processing, validation, and tool errors. |
| `PdfPasswordError` | `PdfManagerError` | Encrypted PDF requires a password, password is wrong, or PDF uses certificate encryption (`forpeople`). |
| `PdfCorruptError` | `PdfManagerError` | Truncated file, missing `/Size` trailer, unrecoverable xref/page-tree corruption, or unreadable decoded streams. |
| `PdfEngineError` | `PdfManagerError` | Underlying engine (`pypdfium2`, `qpdf`, `pypdf`) failure during page loading, text extraction, or rendering. |
| `PdfResourceLimitError` | `PdfManagerError` | Resource safety ceiling exceeded (render pixel budget, nested objects, pages, or archive limits). |

---

## 2. Unified Engine & Atomic I/O Boundary (`pdfmanager.engines`)

`pdfmanager.engines` provides the strictly layered, resource-managed interface over `pypdf`, `pikepdf` (qpdf), `pypdfium2`, and atomic writes (`pdfmanager.core` re-exports these symbols for compatibility):

- **`open_pdf(path, password=None)`** — Opens a PDF with `pypdf.PdfReader`, handles owner/user passwords cleanly, validates `len(reader.pages)` eagerly, and falls back to `_mended(path, password)` via qpdf on broken trailers/xrefs. Raises `PdfPasswordError` or `PdfCorruptError`.
- **`open_pypdf(path, password=None, *, raw=False)`** — Opens with `pypdf.PdfReader`. With `raw=False`, delegates to `open_pdf`; with `raw=True`, inspects raw trailers strictly without qpdf reconstruction.
- **`is_raw_pypdf_readable(path, password=None) -> bool`** — Returns `True` iff raw `open_pypdf(..., raw=True)` succeeds.
- **`open_pikepdf(path, password=None, **kwargs)`** & **`keep_size(pdf)`** — Opens with `pikepdf` without emitting spurious password warnings on unencrypted files.
- **`open_qpdf(path, password=None, **kwargs)`** — Context manager opening a `pikepdf.Pdf`, closing it cleanly on exit, and mapping `pikepdf.PasswordError`/`pikepdf.PdfError` to `PdfPasswordError`/`PdfCorruptError`.
- **`open_pdfium(path, password=None)`** -> **`PdfiumDocument`** — Thread-locked (`PDFIUM_LOCK`) context manager over `pypdfium2.PdfDocument`:
  - `len(doc)` -> page count
  - `doc.page_size(index) -> (width, height)`
  - `doc.render_page(index, dpi=150.0, *, max_pixels=None) -> (PIL.Image, scale)` (clamps via `render_scale` & `MAX_RENDER_PIXELS`, normalizes broken crop boxes via `show_whole_page`)
  - `doc.extract_page_text(index) -> str`
- **`atomic_write_file(target, write_fn, *, suffix=".part", reject_symlink=False, replace_fn=os.replace) -> Path`** and **`atomic_write_bytes(target, data, ...)`** — Write to a sibling temporary file and atomically swap via `os.replace`, unlinking temp artifacts on any error or cancellation.

```python
from pdfmanager import engines

with engines.open_pdfium("input.pdf") as doc:
    image, scale = doc.render_page(0, dpi=150, max_pixels=4_000_000)

with engines.open_qpdf("input.pdf") as pdf:
    page_count = len(pdf.pages)

engines.atomic_write_bytes("out.bin", b"data", reject_symlink=True)
```

---

## 3. Core Python Library Modules

- **`pdfmanager.core`** (`io`, `geometry`, `pages`, `security`, `stamp`, `convert`) — `info`, `extract_text`, `select_pages`, `delete_pages`, `merge`, `split`, `interleave`, `reverse`, `rotate`, `resize`, `crop`, `trim_margins`, `n_up`, `booklet`, `insert_blank_pages`, `compress`, `convert_color`, `encrypt`, `decrypt`, `pack`, `set_metadata`, `watermark`, `number_pages`, `headers_footers`, `extract_media`, `images_to_pdf`, `pdf_to_images`, `ocr`, `batch_run`.
- **`pdfmanager.filetools`** — `repair`, `attachments`, `labels`.
- **`pdfmanager.archive`** — `to_pdfa`, `sanitize`.
- **`pdfmanager.redact`** — `find`, `redact` (content-stream `"remove"` and raster `"image"` modes with verification proof).
- **`pdfmanager.certsign`** — `place`, `sign`, `verify` (offline signature & LTV `/DSS` verification without live network fetches).
- **`pdfmanager.layers`** — `info`, `save_visibility`, `flatten_layers`, `hidden_names`.
- **`pdfmanager.ebooks`** & **`pdfmanager.universal`** — Offline EPUB, FB2/FB2.zip, MOBI, CBZ/CBR, Markdown, CSV, JSON, HTML, RTF, DOCX/XLSX/PPTX/ODT, DXF, and image-to-PDF pipelines (`to_pdf_bytes_cached`).
- **`pdfmanager.relsign`**, **`pdfmanager.policy`**, **`pdfmanager.auditlog`** — Ed25519 release signing/verification, enterprise policy enforcement (`policy.snapshot()`, `policy.requires_signed_updates()`), and hash-chained local audit logging.

---

## 4. CLI Separation & Entrypoints (`pdfmanager.cli`)

The CLI separates pure argument parsing from side-effecting execution:

- **`pdfmanager.cli.build_parser()`** — Constructs the root `argparse.ArgumentParser` across modular domain subcommand groups (`_register_page_commands`, `_register_edit_and_security_commands`, `_register_convert_and_study_commands`, `_register_workflow_and_enterprise_commands`).
- **`pdfmanager.cli.parse_args(argv=None) -> argparse.Namespace`** — Parses `argv` (applying `_leading_dash_ranges`) without invoking any command handler.
- **`pdfmanager.cli.dispatch_command(args) -> int`** — Executes `args.func(args)` with uniform exception formatting.
- **`pdfmanager.cli.main(argv=None) -> int`** — Console entrypoint (`pdfm` / `zpdf` / `python -m pdfmanager`).

| Exit Code / Env Variable | Meaning |
|---|---|
| Exit `0` | Success |
| Exit `1` | User/document error (`PdfManagerError`, `PageRangeError`, `OSError`, `ValueError`, `KeyError`) |
| Exit `130` | Interrupted / cancelled (`progress.Cancelled`, `KeyboardInterrupt`) |
| `PDFM_PASSWORD` | Password used for encrypted input PDFs without prompting |
| `PDFM_PFX_PASSWORD` | Digital ID (`.pfx`/`.p12`) password for `sign-cert` |
| `PDFM_LOG` | Enables debug stack dump endpoint (`/api/debug/stacks`) and detailed logging |
| `PDFM_WINDOW` | Forces UI window mode (`desktop`, `app-window`, or `browser`) |

---

## 5. Local HTTP & LAN Companion API (`pdfmanager.gui`)

`pdfmanager.gui.Handler` composes `SystemRoutesMixin`, `ReaderRoutesMixin`, `FormRoutesMixin`, `ToolRoutesMixin`, and `ScanWatchRoutesMixin` using declarative route maps (`_GET_EXACT_ROUTES`, `_GET_PREFIX_ROUTES`, `_POST_EXACT_ROUTES`, `_POST_PREFIX_ROUTES`):

- **Authentication**: Requests (other than `/`, `/static/*`, `/manifest.webmanifest`, `/sw.js`, `/mobile-drop`, `/api/bye`, `/api/instance`) require header `X-Pdfm-Token: <token>` (or `#token=` fragment bootstrap in UI).
- **Host & LAN Privilege Separation**: Every request validates `Host` against the bound port and rejects non-local/public hosts. Under `--lan`, non-loopback peers are limited strictly to `_LAN_GET_EXACT`, `_LAN_GET_PREFIXES`, `_LAN_POST_EXACT`, and `_LAN_POST_PREFIXES`; desktop administration endpoints return `403 Forbidden`.
- **Async execution**: Include `X-Pdfm-Async: 1` on `POST /api/run` or background jobs and poll `GET /api/job/<id>`, stream SSE events via `GET /api/events`, fetch result via `GET /api/job/<id>/result`, or cancel via `POST /api/job/<id>/cancel`.

| Category | Representative Endpoints |
|---|---|
| **System, Health & Governance** | `GET /api/operations`, `GET /api/health`, `GET /api/policy`, `GET /api/audit`, `GET /api/settings`, `POST /api/settings`, `GET /api/diagnostics`, `GET /api/update`, `POST /api/update/check`, `POST /api/update/install`, `POST /api/update/download-standalone` |
| **Tools & Jobs** | `POST /api/run` (multipart fields + `op`, `files`, `ids`, `password`), `POST /api/preview`, `POST /api/inspect`, `POST /api/facts`, `POST /api/folder`, `GET /api/job/<id>`, `POST /api/job/<id>/...` |
| **Reader & Turbo Render** | `GET /api/file/<id>` (supports HTTP `Range`), `GET /api/render/page`, `GET /api/render/text`, `GET /api/render/find`, `POST /api/search/fast`, `POST /api/crop`, `POST /api/pages/arrange`, `POST /api/save/<id>` |
| **Editing, Forms, Layers & Redaction** | `POST /api/text/edit`, `POST /api/text/fonts`, `POST /api/text/runs`, `POST /api/form/*`, `POST /api/layers`, `POST /api/layers/save`, `POST /api/layers/flatten`, `POST /api/redact/find` (`terms`, `patterns`, `whole_words`; `words`: what was blacked out, to find it elsewhere), `POST /api/redact/apply`, `POST /api/redact/clean` (takes the words out of the hidden places `apply` reports), `POST /api/sign/cert`, `POST /api/sign/verify` |
| **LAN Companion** | `GET /api/companion/info`, `GET /api/companion/qr`, `GET /api/companion/files`, `GET /api/companion/library`, `GET /api/companion/library/download`, `GET /api/companion/sync`, `POST /api/companion/drop`, `POST /api/companion/sync` |
| **Library, E-Books, OCR & Translate** | `GET /api/library`, `POST /api/library/*`, `POST /api/epub/open`, `POST /api/cbz/open`, `GET /api/ebook/asset/<id>`, `POST /api/ebook/*`, `POST /api/ocr/*`, `POST /api/translate/*`, `POST /api/convert/universal` |

---

## 6. Operation Registry & Extension Hooks (`pdfmanager.server.operations`)

- **`FILE_OP_HANDLERS`** (`pdfmanager/server/operations/dispatch.py`): Maps all single-file tool IDs (`67` registered operations) to handlers taking `FileOpContext(op, src, out_dir, out, opts, password, extra_files, notes)`. New single-file tools register via `@_register_op("<op-id>")`.
- **`OPERATIONS`** (`pdfmanager/server/operations/catalog.py`): Declarative UI schema exported to the frontend over `GET /api/operations`.
- **`gui_hook(name, default)`** (`pdfmanager/server/common.py`): Resolves attributes dynamically against `pdfmanager.gui` when present, allowing clean test monkeypatching without circular imports inside route mixins.
