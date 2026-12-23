# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Entry point for the standalone app built by build_app.py.

``"ZPDF" --self-test RESULT_FILE`` checks that the bundle is complete
(PDF reading and writing, rendering, compression, signing, tables, form
fields, the PDF/A check, OCR's built-in engine, the window library and the
built-in server)
without opening a window, writes "ok" or the error to RESULT_FILE and exits
with 0 or 1. The build workflow runs it on every build.
"""
import multiprocessing
import sys


def _multipart_upload(fields: dict[str, str], files: list[tuple[str, str, bytes]]) -> tuple[str, bytes]:
    boundary = "----ZpdfSelfTestBoundary7f3a"
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\n".encode("ascii")
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
    for field_name, filename, data in files:
        body += f"--{boundary}\r\n".encode("ascii")
        body += (
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode("utf-8")
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode("ascii")
    return f"multipart/form-data; boundary={boundary}", bytes(body)


def self_test(result_file, *, require_frozen_extras=True):
    import importlib
    import json
    import os
    import tempfile
    import traceback
    import urllib.error
    import urllib.request
    from pathlib import Path
    from threading import Thread

    try:
        from reportlab.pdfgen import canvas

        if require_frozen_extras:
            # The window library and its platform backend (WebView2 on Windows,
            # Cocoa on macOS, Qt/GTK on Linux) must be bundled. Qt needs no
            # display for this check.
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            importlib.import_module("webview.guilib").initialize()

        from pdfmanager import __version__, core, engines, gui, relsign

        assert relsign.is_signing_configured(), "embedded RELEASE_PUBLIC_KEY is missing"
        assert relsign.load_public_key() is not None, "could not load embedded Ed25519 public key"

        def pdfacheck_builtin(path):
            from pdfmanager import pdfacheck

            return pdfacheck.check(path, level="2b", engine="builtin")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / "test.pdf"
            c = canvas.Canvas(str(src))
            c.drawString(72, 720, "ZPDF self-test")
            c.showPage()
            c.save()

            # Unified engine & atomic-write layer
            with engines.open_qpdf(src) as qpdf:
                assert len(qpdf.pages) == 1
            with engines.open_pdfium(src) as fdoc:
                assert len(fdoc) == 1
                rendered, _ = fdoc.render_page(0, dpi=72)
                assert rendered.width > 0 and rendered.height > 0
                assert "ZPDF" in fdoc.extract_page_text(0)
            atomic_probe = engines.atomic_write_bytes(tmp_dir / "atomic.bin", b"zpdf-atomic")
            assert atomic_probe.read_bytes() == b"zpdf-atomic"

            info = gui.inspect_pdf(src)
            assert info["pages"] == 1 and info["thumb"], f"inspect failed: {info}"
            core.compress(src, tmp_dir / "small.pdf", level="high")
            # The scan compression engine (NumPy, and Pillow writing Group 4).
            from PIL import Image, ImageDraw

            sheet = Image.new("RGB", (1240, 1754), (250, 248, 240))
            draw = ImageDraw.Draw(sheet)
            for row in range(12):
                draw.text((120, 150 + row * 60), "ZPDF self-test: a scanned page of text", fill=(20, 20, 20))
                draw.line((120, 180 + row * 60, 900, 180 + row * 60), fill=(20, 20, 20), width=3)
            sheet.save(tmp_dir / "sheet.jpg", quality=85, dpi=(150, 150))
            scanned = core.images_to_pdf([tmp_dir / "sheet.jpg"], tmp_dir / "scan.pdf")
            sharp = []
            core.compress(scanned, tmp_dir / "scan-small.pdf", level="high", notes=sharp)
            assert sharp and b"/CCITTFaxDecode" in (tmp_dir / "scan-small.pdf").read_bytes(), \
                f"scan compression not used: {sharp}"
            # The built-in PDF/A engine, on that scan and on a page of a standard font
            # (embedded from Windows' own Arial).
            from pdfmanager import archive

            for name in ("scan-small.pdf", "test.pdf"):
                made, how = archive.to_pdfa(tmp_dir / name, tmp_dir / ("a-" + name), engine="builtin",
                                            with_engine=True)
                again = pdfacheck_builtin(made)
                assert how == "builtin" and again["passed"], f"PDF/A of {name} failed: {again['issues']}"
            core.convert_color(src, tmp_dir / "gray.pdf", "gray")
            # The libraries the later tools need: pyHanko (signing), pdfplumber
            # and openpyxl (PDF -> Excel), pikepdf (the PDF/A check), pypdfium2
            # and Pillow (finding form fields).
            importlib.import_module("pyhanko.sign.signers")
            importlib.import_module("pyhanko.sign.validation")
            from pdfmanager import certsign, formdetect, forms, pdfacheck, tables

            assert certsign and tables.find_tables(src) == [], "table finding failed"
            importlib.import_module("openpyxl").Workbook()
            form = tmp_dir / "form.pdf"
            c = canvas.Canvas(str(form))
            c.drawString(72, 700, "Name:")
            c.line(120, 698, 400, 698)
            c.rect(72, 650, 10, 10)
            c.drawString(88, 651, "I agree")
            c.save()
            found = formdetect.detect(form)
            assert len(found.get(1, [])) == 2, f"form fields not found: {found}"
            forms.add_fields(form, tmp_dir / "fillable.pdf", [{**f, "page": 1} for f in found[1]])
            checked = pdfacheck.check(src, engine="builtin")
            assert not checked["passed"] and checked["issues"], "PDF/A check failed"
            # 0.13.0: tagging for screen readers, PowerPoint and HTML, repair.
            from pdfmanager import accessibility, filetools, slides, webpage

            accessibility.autotag(src, tmp_dir / "tagged.pdf")
            assert accessibility.check(tmp_dir / "tagged.pdf"), "accessibility check failed"
            slides.pdf_to_pptx(src, tmp_dir / "test.pptx")
            webpage.pdf_to_html(src, tmp_dir / "test.html")
            filetools.repair(src, tmp_dir / "repaired.pdf")
            for name in ("test.pptx", "test.html", "repaired.pdf"):
                assert (tmp_dir / name).stat().st_size, f"{name} is empty"
            # 3.6.0: long files are shared out to more processes, which are this program again.
            from pdfmanager import workers

            size, answers = workers.over(2, "pdfmanager.redline:Reading", (str(src), None),
                                         lambda crew: (crew.size, list(crew.map("clauses", [[0], [0]]))))
            assert size == 2 and answers == [[["ZPDF self-test"]]] * 2, f"workers don't start: {size}, {answers}"

            if require_frozen_extras:
                # 0.14.0: OCR's built-in engine, with its models and ONNX Runtime's
                # libraries, reads a scan of the test text.
                from PIL import ImageFont

                picture = Image.new("L", (600, 200), 255)
                try:
                    font = ImageFont.truetype("DejaVuSans.ttf", 48)
                except OSError:
                    try:
                        font = ImageFont.load_default(size=48)
                    except TypeError:  # Pillow before 10.1 has only the one small size
                        font = ImageFont.load_default()
                ImageDraw.Draw(picture).text((40, 70), "ZPDF self-test", font=font, fill=0)
                picture.save(tmp_dir / "scan.png", dpi=(300, 300))
                scanned = core.images_to_pdf([tmp_dir / "scan.png"], tmp_dir / "scan.pdf")
                core.ocr(scanned, tmp_dir / "ocr.pdf", engine="builtin")
                assert "ZPDF" in core.extract_text(tmp_dir / "ocr.pdf"), "OCR read nothing from the scan"
                # Language models are fetched from the addresses in rapidocr's own
                # list, which must be in the bundle.
                from pdfmanager import ocr

                assert ocr._model_source("korean")[0].endswith(".onnx"), "rapidocr's model list is missing"
                # Offline translation runtime must be bundled and importable.
                importlib.import_module("ctranslate2")
                importlib.import_module("sentencepiece")

            # Live local GUI server contract verification (static assets + token + API round-trip)
            server, url = gui.make_server()
            Thread(target=server.serve_forever, daemon=True).start()
            base, token = url.split("/#token=")
            base_slash = base + "/"
            try:
                page = urllib.request.urlopen(base_slash).read()
                assert b"ZPDF" in page, "server did not serve the app page"
                # The reader and its bundled pdf.js must be in the bundle too.
                for asset in (
                    "static/reader.js", "static/pdfjs.js", "static/pages.js", "static/regions.js",
                    "static/bookmarks.js", "static/recipes.js", "static/files.js", "static/measure.js", "static/snap.js",
                    "static/linework.js", "static/dimensions.js", "static/bends.js",
                    "static/overlay.js", "static/tabstate.js", "static/readerkit.js", "static/measuring.js",
                    "static/textedit-ui.js", "static/annotate.js", "static/sign.js", "static/find.js",
                    "static/tabs.js", "static/layers.js", "static/markedit.js",
                    "static/pdfjs/build/pdf.min.mjs",
                    "static/pdfjs/build/pdf.sandbox.min.mjs", "static/pdfjs/wasm/quickjs-eval.wasm",
                    "static/pdfjs/build/pdf.worker.min.mjs", "static/pdfjs/web/pdf_viewer.mjs",
                ):
                    with urllib.request.urlopen(base_slash + asset) as asset_res:
                        assert asset_res.status == 200, f"missing {asset}"

                # Unauthenticated API call must be rejected with HTTP 403
                try:
                    urllib.request.urlopen(f"{base}/api/operations")
                    raise AssertionError("unauthenticated /api/operations unexpectedly succeeded")
                except urllib.error.HTTPError as exc:
                    assert exc.code == 403, f"expected 403 without token, got {exc.code}"

                # Authenticated read endpoints
                req_ops = urllib.request.Request(f"{base}/api/operations", headers={"X-Pdfm-Token": token})
                with urllib.request.urlopen(req_ops) as res:
                    ops_payload = json.loads(res.read().decode("utf-8"))
                assert ops_payload.get("version") == __version__ and ops_payload.get("operations")

                for ep in ("/api/health", "/api/policy"):
                    req_ep = urllib.request.Request(base + ep, headers={"X-Pdfm-Token": token})
                    with urllib.request.urlopen(req_ep) as res:
                        assert res.status == 200 and isinstance(json.loads(res.read().decode("utf-8")), dict)

                # Authenticated tool operation via /api/run
                ctype, body = _multipart_upload(
                    {"op": "rotate", "degrees": "90"},
                    [("files", "test.pdf", src.read_bytes())],
                )
                req_run = urllib.request.Request(
                    f"{base}/api/run",
                    data=body,
                    headers={"X-Pdfm-Token": token, "Content-Type": ctype},
                    method="POST",
                )
                with urllib.request.urlopen(req_run) as res:
                    rotated_bytes = res.read()
                assert res.status == 200 and rotated_bytes.startswith(b"%PDF-")
            finally:
                server.shutdown()
                server.server_close()

        Path(result_file).write_text("ok", encoding="utf-8")
        return 0
    except Exception:
        Path(result_file).write_text(traceback.format_exc(), encoding="utf-8")
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(sys.argv[2]))
    from pdfmanager.gui import main_app

    main_app()
