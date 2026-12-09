# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Sprint 1 regression tests: Weekly sweep fixes, update rollback, LTV/DSS offline revocation, and adversarial hardening."""

import datetime as dt
import hashlib
import io
import json
import math
from http import HTTPStatus
from pathlib import Path
import zipfile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NullObject
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdfmanager import certsign, core, dxf, ebooks, policy, relsign, risks, update
from pdfmanager.server import common as srv_common, companion_routes, ebook_routes, operations
from pdfmanager.server.operations import repair as op_repair


def _simple_pdf(path: Path, *, text: str | None = "Hello Sprint 1") -> Path:
    c = canvas.Canvas(str(path), pagesize=letter)
    if text:
        c.drawString(72, 720, text)
    else:
        c.rect(72, 600, 120, 80, stroke=1, fill=0)
    c.showPage()
    c.save()
    return path


def _make_pfx(path: Path, cn: str = "Sprint One Signer", password: str = "pw123"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, cn),
        x509.NameAttribute(NameOID.EMAIL_ADDRESS, "signer@example.test"),
    ])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=True, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(
        pkcs12.serialize_key_and_certificates(
            b"id", key, cert, None, serialization.BestAvailableEncryption(password.encode()),
        )
    )
    cer = path.with_suffix(".cer")
    cer.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path, cer


# ---------------------------------------------------------------------------
# 1. Weekly sweep regression fixes
# ---------------------------------------------------------------------------


def test_sweep_certsign_recursion_error_raises_pdf_manager_error(tmp_path, monkeypatch):
    pdf = _simple_pdf(tmp_path / "doc.pdf")
    pfx, _ = _make_pfx(tmp_path / "id.pfx")
    out = tmp_path / "signed.pdf"

    import pyhanko.sign.fields as ph_fields

    def _boom(*_args, **_kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(ph_fields, "enumerate_sig_fields", _boom)
    with pytest.raises(core.PdfManagerError, match="damaged|nesting|can't be"):
        certsign.sign(pdf, out, pfx, pfx_password="pw123")

    with pytest.raises(core.PdfManagerError, match="damaged|can't be checked"):
        certsign.verify(pdf)


def test_sweep_certsign_place_handles_null_cropbox(tmp_path):
    src = _simple_pdf(tmp_path / "base.pdf")
    reader = PdfReader(str(src))
    writer = PdfWriter()
    writer.append(reader)
    writer.pages[0][NameObject("/CropBox")] = NullObject()
    null_crop = tmp_path / "null_crop.pdf"
    with open(null_crop, "wb") as fh:
        writer.write(fh)

    page_no, box = certsign.place(null_crop, 1, position="bottom-right")
    assert page_no == 1
    assert len(box) == 4
    assert all(math.isfinite(v) for v in box)
    assert box[0] < box[2] and box[1] < box[3]

    # Damaged when both CropBox and MediaBox are NullObject
    writer.pages[0][NameObject("/MediaBox")] = NullObject()
    broken_box = tmp_path / "broken_box.pdf"
    with open(broken_box, "wb") as fh:
        writer.write(fh)
    with pytest.raises(core.PdfManagerError, match="damaged page box"):
        certsign.place(broken_box, 1)


def test_sweep_no_xref_repair_makesafe_and_compress(tmp_path):
    good = _simple_pdf(tmp_path / "good.pdf", text="Repair me cleanly")
    raw = good.read_bytes()
    xref_pos = raw.rfind(b"\nxref")
    assert xref_pos > 0
    broken_bytes = raw[:xref_pos] + b"\n%%EOF\n"
    no_xref = tmp_path / "raw_no_xref.pdf"
    no_xref.write_bytes(broken_bytes)

    assert op_repair._needs_mending(no_xref, None) is True

    safe_out = tmp_path / "safe.pdf"
    risks.make_safe(no_xref, safe_out)
    safe_reader = PdfReader(str(safe_out), strict=False)
    assert "/Size" in safe_reader.trailer
    assert len(safe_reader.pages) == 1

    comp_out = tmp_path / "comp.pdf"
    core.compress(no_xref, comp_out, keep_smaller=True)
    comp_reader = PdfReader(str(comp_out), strict=False)
    assert "/Size" in comp_reader.trailer
    assert len(comp_reader.pages) == 1


def test_sweep_to_md_textless_pdf_unlinks_empty_markdown(tmp_path):
    vector_only = _simple_pdf(tmp_path / "vector_only.pdf", text=None)
    notes = []
    with pytest.raises(srv_common.UserError, match="nothing was found to save"):
        operations.run_operation("to-md", [vector_only], {}, work=tmp_path, notes=notes)
    assert any("no text to export to Markdown" in n and "OCR" in n for n in notes)
    assert not list(tmp_path.glob("**/*.md"))


# ---------------------------------------------------------------------------
# 2. Update rollback, smoke check, and atomic standalone downloads
# ---------------------------------------------------------------------------


def test_update_backup_and_restore_roundtrip(tmp_path):
    site = tmp_path / "site"
    pkg = site / "pdfmanager"
    dist = site / "pdf_manager-3.0.0.dist-info"
    pkg.mkdir(parents=True)
    dist.mkdir(parents=True)
    (pkg / "__init__.py").write_text('__version__ = "3.0.0"\n', encoding="utf-8")
    (dist / "METADATA").write_text("Version: 3.0.0\n", encoding="utf-8")

    rb = tmp_path / "rb"
    backups = update._backup_installed([pkg, dist], rb)
    assert len(backups) == 2

    # Simulate broken overwrite during pip upgrade
    (pkg / "__init__.py").write_text("SYNTAX ERROR (((\n", encoding="utf-8")
    (pkg / "stray_new.py").write_text("x = 1\n", encoding="utf-8")
    dist.rename(site / "pdf_manager-3.9.9.dist-info")
    dist.mkdir()
    (dist / "METADATA").write_text("Version: 3.9.9\n", encoding="utf-8")

    restored = update._restore_installed(backups)
    assert restored == [pkg, dist]
    assert (pkg / "__init__.py").read_text(encoding="utf-8") == '__version__ = "3.0.0"\n'
    assert not (pkg / "stray_new.py").exists()
    assert (dist / "METADATA").read_text(encoding="utf-8") == "Version: 3.0.0\n"
    assert not list(site.glob(".*.broken-*"))


def test_update_install_rolls_back_on_pip_and_smoke_failure(tmp_path, monkeypatch):
    site = tmp_path / "site"
    pkg = site / "pdfmanager"
    dist = site / "pdf_manager-3.0.0.dist-info"
    pkg.mkdir(parents=True)
    dist.mkdir(parents=True)
    (pkg / "__init__.py").write_text('__version__ = "3.0.0"\n', encoding="utf-8")
    (dist / "METADATA").write_text("Version: 3.0.0\n", encoding="utf-8")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("ZPDF-9.9.9/pyproject.toml", "[project]\n")
    zip_bytes = zip_buf.getvalue()
    sha_bytes = f"{hashlib.sha256(zip_bytes).hexdigest()}  ZPDF-9.9.9.zip\n".encode()

    monkeypatch.setattr(relsign, "RELEASE_PUBLIC_KEY", "")
    monkeypatch.setattr(policy, "requires_signed_updates", lambda *_a, **_kw: False)
    monkeypatch.setattr(update, "how_installed", lambda: "pip")
    monkeypatch.setattr(update, "_follows_branch", lambda: False)
    monkeypatch.setattr(update, "_has_pywebview", lambda: False)
    monkeypatch.setattr(update, "_find_installed_artifacts", lambda _py=None: [pkg, dist])
    monkeypatch.setattr(
        update,
        "latest_version",
        lambda: ("9.9.9", {"zip": "https://example.test/z.zip", "sha256": "https://example.test/z.sha256", "sig": None}),
    )

    def fake_open(req):
        if "sha256" in req.full_url:
            return io.BytesIO(sha_bytes)
        return io.BytesIO(zip_bytes)

    monkeypatch.setattr(update, "_open", fake_open)

    # Case A: pip corrupts installed package and fails non-zero -> restored automatically
    def failing_pip(cmd, **_kw):
        (pkg / "__init__.py").write_text("corrupted\n", encoding="utf-8")
        return type("Proc", (), {"returncode": 1, "stdout": "", "stderr": "ERROR: broken wheel"})()

    monkeypatch.setattr(update.subprocess, "run", failing_pip)
    with pytest.raises(core.PdfManagerError, match="previous version restored"):
        update.install(python="py")
    assert (pkg / "__init__.py").read_text(encoding="utf-8") == '__version__ = "3.0.0"\n'

    # Case B: pip returns 0 with broken code, smoke check catches it -> restored automatically
    def silent_corrupt_pip(cmd, **_kw):
        (pkg / "__init__.py").write_text("broken = (\n", encoding="utf-8")
        return type("Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(update.subprocess, "run", silent_corrupt_pip)
    monkeypatch.setattr(update, "_smoke_check_install", lambda *_a, **_kw: (False, "SyntaxError"))
    with pytest.raises(core.PdfManagerError, match="failed verification.*previous version restored"):
        update.install(python="py")
    assert (pkg / "__init__.py").read_text(encoding="utf-8") == '__version__ = "3.0.0"\n'


def test_download_standalone_release_cleans_part_file_on_error(tmp_path, monkeypatch):
    payload = b"standalone installer zip content"
    sha = f"{hashlib.sha256(payload).hexdigest()}  ZPDF-9.9.9-windows.zip\n".encode()

    monkeypatch.setattr(relsign, "RELEASE_PUBLIC_KEY", "")
    monkeypatch.setattr(policy, "requires_signed_updates", lambda *_a, **_kw: False)
    monkeypatch.setattr(update, "release_asset_candidates", lambda _v, _p=None: ["ZPDF-9.9.9-windows.zip"])
    release_json = json.dumps({
        "tag_name": "v9.9.9",
        "assets": [
            {"name": "ZPDF-9.9.9-windows.zip", "url": "https://example.test/app.zip"},
            {"name": "ZPDF-9.9.9-windows.zip.sha256", "url": "https://example.test/app.zip.sha256"},
        ],
    }).encode("utf-8")

    def fake_open(req):
        if req.full_url.endswith("/releases/latest"):
            return io.BytesIO(release_json)
        return io.BytesIO(sha if "sha256" in req.full_url else payload)

    monkeypatch.setattr(update, "_open", fake_open)
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    monkeypatch.setattr(update.os, "replace", lambda *_a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        update.download_standalone_release(dest_dir=dl_dir, platform_name="win32")
    assert list(dl_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# 3. Offline /DSS revocation inspection & unambiguous reporting
# ---------------------------------------------------------------------------


def test_certsign_revocation_notes_non_ltv_and_ltv_dss(tmp_path, monkeypatch):
    src = _simple_pdf(tmp_path / "src.pdf")
    pfx, cer = _make_pfx(tmp_path / "id.pfx")
    signed = tmp_path / "signed.pdf"
    certsign.sign(src, signed, pfx, pfx_password="pw123")

    # Non-LTV signature keeps not_checked and explains offline limitation
    res = certsign.verify(signed, trusted=[cer])
    assert len(res) == 1
    assert res[0]["revocation_status"] == "not_checked"
    assert "offline" in res[0]["revocation_note"].lower()
    txt = certsign.report(res, signed.name)
    assert "Revocation:" in txt

    # When embedded /DSS supplies CRL/OCSP data and validation completes without soft fails -> valid
    from pyhanko.sign.validation.dss import DocumentSecurityStore
    from pyhanko_certvalidator import ValidationContext

    class _FakeDSS:
        crls = [b"fake-crl"]
        ocsps = []

        @staticmethod
        def as_validation_context(kwargs):
            return ValidationContext(
                trust_roots=kwargs["trust_roots"],
                allow_fetching=False,
                moment=kwargs.get("moment"),
                revocation_mode="soft-fail",
            )

    monkeypatch.setattr(DocumentSecurityStore, "read_dss", classmethod(lambda cls, _r: _FakeDSS()))
    res_dss = certsign.verify(signed, trusted=[cer])
    assert res_dss[0]["revocation_status"] == "valid"
    assert "LTV" in res_dss[0]["revocation_note"]

    # When validation reports revoked -> revoked + clear note
    import pyhanko.sign.validation as ph_val

    orig_validate = ph_val.validate_pdf_signature

    def _revoked_validate(*args, **kwargs):
        st = orig_validate(*args, **kwargs)
        object.__setattr__(st, "revocation_details", object())
        return st

    monkeypatch.setattr(ph_val, "validate_pdf_signature", _revoked_validate)
    res_rev = certsign.verify(signed, trusted=[cer])
    assert res_rev[0]["revocation_status"] == "revoked"
    assert "revoked" in res_rev[0]["revocation_note"].lower()


# ---------------------------------------------------------------------------
# 4. Adversarial security hardening (ebooks, ebook_routes, dxf, companion_routes)
# ---------------------------------------------------------------------------


def test_ebooks_xml_xxe_past_8kb_and_external_doctype_policy():
    padding = b"<!-- " + (b"A" * 10000) + b" -->\n"
    padded_xxe = (
        b'<?xml version="1.0"?>\n'
        + padding
        + b'<!DOCTYPE x [ <!ENTITY secret SYSTEM "file:///etc/passwd"> ]><FictionBook><p>&secret;</p></FictionBook>'
    )
    with pytest.raises(core.PdfManagerError, match="undefined entity"):
        ebooks._safe_xml_root(padded_xxe)

    external_only = b'<?xml version="1.0"?><!DOCTYPE FictionBook SYSTEM "file:///etc/passwd"><FictionBook><body/></FictionBook>'
    root = ebooks._safe_xml_root(external_only)
    assert ebooks._local_tag(root.tag) == "fictionbook"


def test_ebooks_sanitizer_blocks_obfuscated_schemes():
    ext = ebooks._RichXhtmlExtractor(base_dir="", asset_map={}, asset_url_prefix="/api/ebook/asset/tok/")
    malicious = (
        '<p><a href="java\tscript:alert(1)">bad1</a>'
        '<a href="  \x01vb\nscript:msgbox(1)">bad2</a>'
        '<img src="data:image/svg+xml;base64,PHN2Zy8+" alt="svg">'
        '<img src="data:\nimage/svg+xml,abc" alt="svg2">'
        '<img src="data:image/png;base64,AAAA" alt="png">'
        '<a href="https://example.org/ok">good</a></p>'
    )
    ext.feed(malicious)
    ext.close()
    out = "".join(ext.html_parts)
    assert "javascript:" not in out.lower()
    assert "vbscript:" not in out.lower()
    assert "image/svg" not in out.lower()
    assert "data:image/png;base64,AAAA" in out
    assert 'href="https://example.org/ok"' in out
    hrefs = [href for blk in ext.blocks for (_txt, _st, href) in blk.get("runs", []) if href]
    assert hrefs == ["https://example.org/ok"]


class _StubEbookHandler(ebook_routes.EbookRoutesMixin):
    def __init__(self):
        self.sent = []

    def _send(self, code, data=b"", content_type="application/json", headers=None):
        self.sent.append((code, data, content_type, headers or {}))
        return True

    def _error(self, code, msg):
        self.sent.append((code, msg.encode("utf-8"), "text/plain", {}))
        return False


def test_ebook_routes_asset_csp_and_annotations_hardening(tmp_path, monkeypatch):
    monkeypatch.setenv("ZPDF_DATA_DIR", str(tmp_path))
    token = "test_ebook_tok"
    with ebook_routes._EBOOK_CACHE_LOCK:
        ebook_routes._EBOOK_CACHE[token] = {
            "cover_bytes": b"\x89PNG\r\n\x1a\ncover",
            "cover_mime": "image/png",
            "assets": {
                "evil.svg": (b"<svg onload=alert(1)/>", "image/svg+xml"),
                "page.html": (b"<script>alert(1)</script>", "text/html"),
            },
            "bytes_size": 64,
        }
    try:
        h = _StubEbookHandler()
        h._ebook_asset(f"{token}/__cover__")
        code, _data, ctype, hdrs = h.sent[-1]
        assert code == HTTPStatus.OK and ctype == "image/png"
        assert hdrs.get("Content-Security-Policy") == "default-src 'none'; sandbox"
        assert "Content-Disposition" not in hdrs

        h._ebook_asset(f"{token}/evil.svg")
        code, _data, ctype, hdrs = h.sent[-1]
        assert code == HTTPStatus.OK and ctype == "application/octet-stream"
        assert hdrs.get("Content-Disposition") == "attachment"
        assert hdrs.get("X-Content-Type-Options") == "nosniff"
        assert hdrs.get("Content-Security-Policy") == "default-src 'none'; sandbox"

        # Annotations malformed & NaN inputs
        with pytest.raises(srv_common.UserError, match="invalid annotations"):
            h._ebook_annotations_save(b"{not-json")
        with pytest.raises(srv_common.UserError, match="invalid annotations"):
            h._ebook_annotations_save(b"[1, 2, 3]")

        payload = {
            "book_id": "book-sec-1",
            "highlights": [{"text": "Note", "chapter": "not-an-int"}],
            "bookmarks": [{"chapter": True, "ratio": float("nan"), "label": "BM"}],
        }
        h._ebook_annotations_save(json.dumps(payload, allow_nan=True).encode("utf-8"))
        saved = h.sent[-1][1]
        assert saved["highlights"][0]["chapter"] == 0
        assert saved["bookmarks"][0]["chapter"] == 0
        assert saved["bookmarks"][0]["ratio"] == 0.0
    finally:
        with ebook_routes._EBOOK_CACHE_LOCK:
            ebook_routes._EBOOK_CACHE.pop(token, None)


def test_dxf_geometry_caps_and_nonfinite_coordinates(monkeypatch):
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_line((0, 0), (10, 10))
    msp.add_line((float("nan"), 0), (5, 5))
    msp.add_circle((0, 0), radius=5)
    msp.add_circle((0, 0), radius=float("inf"))

    by_layer, bbox = dxf._collect_dxf_geometry(msp, doc, monochrome=False)
    assert bbox[0] <= 0 <= bbox[2]
    assert all(math.isfinite(v) for v in bbox)
    assert len(by_layer) >= 1

    monkeypatch.setattr(dxf, "MAX_RENDER_ENTITIES", 1)
    with pytest.raises(core.PdfManagerError, match="too many entities"):
        list(dxf._iter_render_entities(msp))


class _StubCompanionHandler(companion_routes.CompanionRoutesMixin):
    headers = {}

    def __init__(self):
        self.sent = []

    def _send(self, code, data=b"", content_type="application/json", headers=None):
        self.sent.append((code, data, content_type, headers or {}))
        return True


def test_companion_routes_sync_and_drop_adversarial(tmp_path, monkeypatch):
    monkeypatch.setenv("ZPDF_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(companion_routes, "MAX_SYNC_ITEMS", 5)

    h = _StubCompanionHandler()
    with pytest.raises(srv_common.UserError, match="invalid sync JSON"):
        h._companion_sync_post(b'["array-not-object"]')

    items = [
        {"title": f"Book {i}.pdf", "page": i, "total_pages": "NaN", "updated_at": i, "bookmarks": ["bad", 1]}
        for i in range(10)
    ]
    h._companion_sync_post(json.dumps({"items": items}).encode("utf-8"))
    resp = h.sent[-1][1]
    assert resp["ok"] is True
    assert len(resp["items"]) == 5

    # Reject excess multipart uploads (> MAX_DROP_FILES)
    monkeypatch.setattr(
        companion_routes,
        "_parse_multipart",
        lambda _ct, _body: ({}, [("file", f"p{i}.jpg", b"abc") for i in range(companion_routes.MAX_DROP_FILES + 1)]),
    )
    with pytest.raises(srv_common.UserError, match="too many files"):
        h._companion_drop(b"")

    # Reject symlink target in atomic writer
    real_file = tmp_path / "real.txt"
    real_file.write_bytes(b"real")
    sym = tmp_path / "link.pdf"
    try:
        sym.symlink_to(real_file)
    except (OSError, NotImplementedError):
        sym = None
    if sym is not None:
        with pytest.raises(srv_common.UserError, match="invalid target path"):
            companion_routes._write_bytes_atomic(sym, b"overwrite")
