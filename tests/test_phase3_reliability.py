# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Phase 3 reliability tests (items 12 & 13): unseen PDF structures, malformed/corrupt inputs, and fuzzing."""

from __future__ import annotations

import io
import random
import zlib
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from pdfmanager import archive, certsign, core, dxf, ebooks, engines, filetools, gui, layers, redact, universal


def _raw_pdf(objects, root=1, trailer_extra="", *, header=b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n", fix_xref=True):
    out = bytearray(header)
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        raw_body = body.encode("latin-1") if isinstance(body, str) else body
        out += f"{number} 0 obj\n".encode("ascii") + raw_body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for off in offsets:
        out += f"{off if fix_xref else 999999:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {root} 0 R {trailer_extra}>>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(out)


def _stream_obj(dictionary: str, data: bytes) -> bytes:
    return f"<< {dictionary} /Length {len(data)} >>\nstream\n".encode("ascii") + data + b"\nendstream"


def _simple_page_objs(text: str = "Hello World"):
    return [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
        "/Contents 4 0 R >>",
        _stream_obj("", f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET".encode("ascii")),
    ]


# --------------------------------------------------------------------------
# Item 12: Regression tests for previously unseen PDF structures
# --------------------------------------------------------------------------


def test_unseen_pdf15_objstm_and_xref_stream(tmp_path):
    raw_src = tmp_path / "base.pdf"
    c = canvas.Canvas(str(raw_src))
    for i in range(3):
        c.drawString(72, 720, f"Compressed Stream Page {i + 1}")
        c.showPage()
    c.save()

    objstm_pdf = tmp_path / "objstm.pdf"
    with pikepdf.open(raw_src) as pdf:
        pdf.save(
            objstm_pdf,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            min_version="1.5",
            compress_streams=True,
        )

    raw_bytes = objstm_pdf.read_bytes()
    assert b"/ObjStm" in raw_bytes or b"/XRef" in raw_bytes

    info = core.info(objstm_pdf)
    assert info["pages"] == 3
    text = core.extract_text(objstm_pdf)
    assert "Compressed Stream Page 1" in text and "Compressed Stream Page 3" in text

    reader = engines.open_pypdf(objstm_pdf, raw=True)
    assert len(reader.pages) == 3
    with engines.open_qpdf(objstm_pdf) as qpdf:
        assert len(qpdf.pages) == 3
    with engines.open_pdfium(objstm_pdf) as doc:
        assert len(doc) == 3
        img, _ = doc.render_page(0, dpi=72)
        assert img.width > 0 and img.height > 0

    rot_out = tmp_path / "objstm_rot.pdf"
    core.rotate(objstm_pdf, rot_out, 90)
    assert core.info(rot_out)["pages"] == 3

    comp_out = tmp_path / "objstm_comp.pdf"
    core.compress(objstm_pdf, comp_out, level="medium")
    assert comp_out.is_file()

    rep_out = tmp_path / "objstm_rep.pdf"
    filetools.repair(objstm_pdf, rep_out)
    assert core.info(rep_out)["pages"] == 3

    inspected = gui.inspect_pdf(objstm_pdf)
    assert inspected["pages"] == 3 and inspected["thumb"]


def test_unseen_incremental_updates_prev_chain(tmp_path):
    v1_bytes = _raw_pdf(_simple_page_objs("Revision One Text"))
    xref1 = v1_bytes.rfind(b"xref\n")

    buf = bytearray(v1_bytes)
    off2 = len(buf)
    buf += b"2 0 obj\n<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>\nendobj\n"
    off5 = len(buf)
    buf += (
        b"5 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
        b"/Contents 6 0 R >>\nendobj\n"
    )
    off6 = len(buf)
    buf += b"6 0 obj\n" + _stream_obj("", b"BT /F1 18 Tf 72 700 Td (Revision Two Added Page) Tj ET") + b"\nendobj\n"

    xref2 = len(buf)
    buf += b"xref\n"
    buf += f"2 1\n{off2:010d} 00000 n \n".encode("ascii")
    buf += f"5 2\n{off5:010d} 00000 n \n{off6:010d} 00000 n \n".encode("ascii")
    buf += f"trailer\n<< /Size 7 /Root 1 0 R /Prev {xref1} >>\nstartxref\n{xref2}\n%%EOF\n".encode("ascii")

    inc_pdf = tmp_path / "incremental.pdf"
    inc_pdf.write_bytes(bytes(buf))
    raw_bytes = inc_pdf.read_bytes()
    assert raw_bytes.count(b"%%EOF") == 2 and b"/Prev" in raw_bytes

    assert core.info(inc_pdf)["pages"] == 2
    txt = core.extract_text(inc_pdf)
    assert "Revision One Text" in txt and "Revision Two Added Page" in txt

    sel = tmp_path / "page2.pdf"
    core.select_pages(inc_pdf, sel, "2")
    assert core.info(sel)["pages"] == 1
    assert "Revision Two Added Page" in core.extract_text(sel)

    comp = tmp_path / "inc_comp.pdf"
    core.compress(inc_pdf, comp, level="low")
    assert core.info(comp)["pages"] == 2

    rep = tmp_path / "inc_rep.pdf"
    filetools.repair(inc_pdf, rep)
    assert core.info(rep)["pages"] == 2


def test_unseen_inherited_pages_tree_attributes(tmp_path):
    inherited = _raw_pdf([
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Pages /Parent 2 0 R /Kids [4 0 R] /Count 1 /MediaBox [0 0 500 700] /Rotate 90 "
        "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>",
        "<< /Type /Page /Parent 3 0 R /Contents 5 0 R >>",
        _stream_obj("", b"BT /F1 16 Tf 50 600 Td (Inherited Node Page) Tj ET"),
    ])
    src = tmp_path / "inherited.pdf"
    src.write_bytes(inherited)

    info = core.info(src)
    assert info["pages"] == 1
    assert core.rotate(src, tmp_path / "rot.pdf", 90)
    assert core.resize(src, tmp_path / "a4.pdf", size="a4")
    assert core.crop(src, tmp_path / "crop.pdf", [10, 10, 10, 10])
    assert core.select_pages(src, tmp_path / "sel.pdf", "1")
    assert core.n_up(src, tmp_path / "nup.pdf", per_sheet=2)
    inspected = gui.inspect_pdf(src)
    assert inspected["pages"] == 1 and inspected["thumb"]
    with engines.open_pdfium(src) as doc:
        w, h = doc.page_size(0)
        assert w > 0 and h > 0
        assert "Inherited Node Page" in doc.extract_page_text(0)


def test_unseen_array_contents_streams(tmp_path):
    multi_contents = _raw_pdf([
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
        "/Contents [4 0 R 5 0 R] >>",
        _stream_obj("", b"BT /F1 18 Tf 72 720 Td (Alpha Segment) Tj ET"),
        _stream_obj("", b"BT /F1 18 Tf 72 680 Td (Omega Segment) Tj ET"),
    ])
    src = tmp_path / "array_contents.pdf"
    src.write_bytes(multi_contents)

    txt = core.extract_text(src)
    assert "Alpha Segment" in txt and "Omega Segment" in txt

    core.watermark(src, tmp_path / "wm.pdf", text="DRAFT")
    core.number_pages(src, tmp_path / "num.pdf")
    core.headers_footers(src, tmp_path / "hf.pdf", {"top_left": "Header"})
    red_out = tmp_path / "red.pdf"
    redact.redact(src, red_out, terms=["Alpha"])
    assert "Alpha Segment" not in core.extract_text(red_out)
    with engines.open_pdfium(src) as doc:
        img, _ = doc.render_page(0, dpi=72)
        assert img.width > 0 and img.height > 0


def test_unseen_offset_mediabox_userunit_and_disjoint_cropbox(tmp_path):
    weird_boxes = _raw_pdf([
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [-100 -50 500 700] /CropBox [900 900 1000 1000] /UserUnit 2.0 "
        "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
        "/Contents 4 0 R >>",
        _stream_obj("", b"BT /F1 18 Tf 10 200 Td (Negative Origin Text) Tj ET"),
    ])
    src = tmp_path / "weird_boxes.pdf"
    src.write_bytes(weird_boxes)

    assert core.info(src)["pages"] == 1
    assert core.rotate(src, tmp_path / "rot.pdf", 90)
    assert core.crop(src, tmp_path / "crop.pdf", [5, 5, 5, 5])
    assert core.resize(src, tmp_path / "resize.pdf", size="letter")
    trim_res = core.trim_margins(src, tmp_path / "trim.pdf")
    assert "trimmed" in trim_res

    with engines.open_pdfium(src) as doc:
        w, h = doc.page_size(0)
        assert w > 0 and h > 0
        img, _ = doc.render_page(0, dpi=72)
        assert img.width > 0 and img.height > 0

    inspected = gui.inspect_pdf(src)
    assert inspected["pages"] == 1 and inspected["thumb"]


def test_unseen_pdf20_ocg_layers_form_xobject_and_attachment(tmp_path):
    pdf20 = tmp_path / "pdf20_ocg.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(612, 792))
        page = pdf.pages[0]
        font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)
        ocg = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.OCG, Name=pikepdf.String("CAD Layer 1")))
        pdf.Root.OCProperties = pikepdf.Dictionary(
            OCGs=pikepdf.Array([ocg]),
            D=pikepdf.Dictionary(BaseState=pikepdf.Name.ON, Order=pikepdf.Array([ocg])),
        )
        form = pdf.make_indirect(
            pikepdf.Stream(
                pdf,
                b"BT /F1 16 Tf 20 50 Td (Form XObject Content) Tj ET",
                Type=pikepdf.Name.XObject,
                Subtype=pikepdf.Name.Form,
                BBox=pikepdf.Array([0, 0, 300, 100]),
                Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
            )
        )
        page.Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(F1=font),
            Properties=pikepdf.Dictionary(L1=ocg),
            XObject=pikepdf.Dictionary(Fm1=form),
        )
        page.Contents = pdf.make_stream(b"/OC /L1 BDC /Fm1 Do EMC")
        pdf.attachments["readme.txt"] = b"PDF 2.0 specification note"
        pdf.save(pdf20, force_version="2.0")

    assert pdf20.read_bytes().startswith(b"%PDF-2.0")
    assert core.info(pdf20)["pages"] == 1
    assert "Form XObject Content" in core.extract_text(pdf20)

    layer_info = layers.info(pdf20)
    assert len(layer_info["layers"]) == 1
    assert layer_info["layers"][0]["name"] == "CAD Layer 1"

    comp = tmp_path / "pdf20_comp.pdf"
    core.compress(pdf20, comp, level="medium")
    rep = tmp_path / "pdf20_rep.pdf"
    filetools.repair(pdf20, rep)
    san = tmp_path / "pdf20_san.pdf"
    archive.sanitize(pdf20, san)
    with pikepdf.open(san) as cleaned:
        assert len(cleaned.attachments) == 0

    assert gui.inspect_pdf(pdf20)["pages"] == 1


def test_unseen_null_annots_and_info_pointing_to_catalog(tmp_path):
    hostile_refs = _raw_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /CropBox null /Annots [null] "
            "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
            "/Contents 4 0 R >>",
            _stream_obj("", b"BT /F1 18 Tf 72 700 Td (Null Annot Page) Tj ET"),
        ],
        trailer_extra="/Info 1 0 R ",
    )
    src = tmp_path / "null_refs.pdf"
    src.write_bytes(hostile_refs)

    rot = tmp_path / "rot.pdf"
    core.rotate(src, rot, 90)
    assert core.info(rot)["pages"] == 1

    meta_out = tmp_path / "meta.pdf"
    core.set_metadata(src, meta_out, title="Own Info Dict")
    assert core.info(meta_out)["title"] == "Own Info Dict"
    assert core.info(meta_out)["pages"] == 1

    comp = tmp_path / "comp.pdf"
    core.compress(src, comp, level="low")
    assert core.info(comp)["pages"] == 1

    page_num, box = certsign.place(src, 1)
    assert page_num == 1 and len(box) == 4
    assert gui.inspect_pdf(src)["pages"] == 1


# --------------------------------------------------------------------------
# Item 13: Expanded malformed-document & corrupted-file testing + fuzzing
# --------------------------------------------------------------------------


def _build_malformed_pdf_cases() -> dict[str, bytes]:
    valid = _raw_pdf(_simple_page_objs("Baseline Valid"))
    xref_pos = valid.rfind(b"xref\n")
    startxref_pos = valid.rfind(b"startxref\n")

    deep_arr = ("[" * 400 + "]" * 400).encode("ascii")
    deep_dict_open = b"/A << " * 250 + b"/K 1" + b" >>" * 250

    return {
        "truncated_header_short": b"%PDF-1.",
        "truncated_mid_obj": b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog",
        "truncated_mid_stream": b"%PDF-1.7\n1 0 obj\n<< /Length 20 >>\nstream\nabcdef",
        "truncated_mid_xref": valid[: xref_pos + 18],
        "truncated_before_eof": valid[:startxref_pos],
        "leading_junk_before_header": b"JUNK\x00\xff\r\n" * 8 + valid,
        "trailing_garbage_after_eof": valid + b"\nGARBAGE\x00\xfe\xff" * 32,
        "trailer_size_negative": valid.replace(b"/Size 5", b"/Size -5"),
        "trailer_size_huge": valid.replace(b"/Size 5", b"/Size 999999999"),
        "missing_root_ref": _raw_pdf(_simple_page_objs(), root=99),
        "root_points_to_stream": _raw_pdf(_simple_page_objs(), root=4),
        "pages_points_to_page": _raw_pdf([
            "<< /Type /Catalog /Pages 3 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        ]),
        "negative_count": _raw_pdf([
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count -3 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        ]),
        "missing_kids": _raw_pdf([
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Count 1 >>",
        ]),
        "self_prev_loop": _raw_pdf(_simple_page_objs(), trailer_extra=f"/Prev {xref_pos} "),
        "deep_array_nesting": _raw_pdf([
            b"<< /Type /Catalog /Pages 2 0 R /Extra " + deep_arr + b" >>",
            *_simple_page_objs()[1:],
        ]),
        "deep_dict_nesting": _raw_pdf([
            b"<< /Type /Catalog /Pages 2 0 R " + deep_dict_open + b" >>",
            *_simple_page_objs()[1:],
        ]),
        "multi_filter_bad_chain": _raw_pdf(_simple_page_objs()[:3] + [
            _stream_obj("/Filter [/FlateDecode /ASCII85Decode]", b"\x78\x9cINVALID-FILTER-DATA"),
        ]),
        "bad_asciihex_stream": _raw_pdf(_simple_page_objs()[:3] + [
            _stream_obj("/Filter /ASCIIHexDecode", b"ZZZZ-NOT-HEX!>"),
        ]),
        "bad_lzw_stream": _raw_pdf(_simple_page_objs()[:3] + [
            _stream_obj("/Filter /LZWDecode", b"\xff\x00\xfe\x01NOT-LZW-DATA"),
        ]),
        "high_ratio_zero_flate": _raw_pdf(_simple_page_objs()[:3] + [
            _stream_obj("/Filter /FlateDecode", zlib.compress(b"\x00" * 512_000)),
        ]),
        "missing_mediabox": valid.replace(b"/MediaBox", b"/M9diaBox"),
    }


MALFORMED_CASES = _build_malformed_pdf_cases()


def _call_expected(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except gui.EXPECTED_ERRORS:
        return


@pytest.mark.parametrize("name", sorted(MALFORMED_CASES))
def test_malformed_pdf_corpus_never_raises_unhandled_exceptions(tmp_path, name):
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(MALFORMED_CASES[name])

    _call_expected(core.info, path)
    _call_expected(core.extract_text, path)
    _call_expected(engines.open_pypdf, path, raw=True)

    def _qpdf():
        with engines.open_qpdf(path) as pdf:
            _ = len(pdf.pages)

    def _pdfium():
        with engines.open_pdfium(path) as doc:
            if len(doc):
                doc.render_page(0, dpi=50)

    _call_expected(_qpdf)
    _call_expected(_pdfium)
    _call_expected(filetools.repair, path, tmp_path / "repaired.pdf")
    _call_expected(gui.inspect_pdf, path)
    _call_expected(core.compress, path, tmp_path / "compressed.pdf", level="low")


def test_corrupted_non_pdf_formats_handled_cleanly(tmp_path):
    for ext in (".epub", ".cbz", ".docx"):
        bad = tmp_path / f"broken{ext}"
        bad.write_bytes(b"PK\x03\x04truncated-zip-payload")
        res = universal.to_pdf_bytes_cached(bad)
        assert isinstance(res, gui.EXPECTED_ERRORS) or (isinstance(res, bytes) and res.startswith(b"%PDF"))

    for suffix, payload in (
        ("unclosed", b"<?xml version='1.0'?><FictionBook><body><p>unclosed"),
        ("nulbytes", b"<?xml version='1.0'?><FictionBook>\x00<body></body></FictionBook>"),
        ("deepxml", b"<a>" * 1200 + b"text" + b"</a>" * 1200),
    ):
        fb2 = tmp_path / f"{suffix}.fb2"
        fb2.write_bytes(payload)
        res = universal.to_pdf_bytes_cached(fb2)
        assert isinstance(res, Exception)
        with pytest.raises(gui.EXPECTED_ERRORS):
            ebooks.fb2_to_pdf(fb2, tmp_path / f"{suffix}.pdf")

    img_samples = {
        ".png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRbroken",
        ".jpg": b"\xff\xd8\xff\xe0truncated-jpeg",
        ".tiff": b"II*\x00\x08\x00\x00\x00broken-ifd",
    }
    for ext, data in img_samples.items():
        img = tmp_path / f"broken{ext}"
        img.write_bytes(data)
        with pytest.raises(core.PdfManagerError):
            core.images_to_pdf([img], tmp_path / f"out{ext}.pdf")
        res = universal.to_pdf_bytes_cached(img)
        assert isinstance(res, core.PdfManagerError)

    # Also verify Pillow never raises unhandled errors when attempting to open corrupted bytes directly
    with pytest.raises(OSError):
        Image.open(io.BytesIO(img_samples[".png"])).load()

    bad_dxf = tmp_path / "broken.dxf"
    bad_dxf.write_bytes(b"\x00\xffNOT_A_VALID_DXF_SECTION\nEOF\n")
    with pytest.raises(core.PdfManagerError):
        dxf.drawing_to_pdf(bad_dxf, tmp_path / "dxf_out.pdf")


def test_deterministic_byte_mutation_fuzzer_never_crashes(tmp_path):
    seed_pdf = tmp_path / "seed.pdf"
    c = canvas.Canvas(str(seed_pdf))
    c.drawString(72, 720, "Fuzz Seed Page")
    c.showPage()
    c.save()
    base = bytearray(seed_pdf.read_bytes())

    rng = random.Random(3112026)
    for case_idx in range(25):
        mutated = bytearray(base)
        for _ in range(rng.randint(1, 6)):
            op = rng.randrange(3)
            if op == 0 and mutated:
                pos = rng.randrange(len(mutated))
                mutated[pos] = rng.randrange(256)
            elif op == 1 and len(mutated) > 20:
                a = rng.randrange(len(mutated) - 10)
                b = min(len(mutated), a + rng.randrange(1, 40))
                del mutated[a:b]
            else:
                pos = rng.randrange(len(mutated) + 1)
                mutated[pos:pos] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 16)))

        fpath = tmp_path / f"fuzz_{case_idx:02d}.pdf"
        fpath.write_bytes(bytes(mutated))
        _call_expected(core.info, fpath)
        _call_expected(core.extract_text, fpath)
        _call_expected(engines.open_pypdf, fpath, raw=True)

        def _open_q():
            with engines.open_qpdf(fpath) as pdf:
                _ = len(pdf.pages)

        def _open_fium():
            with engines.open_pdfium(fpath) as doc:
                if len(doc):
                    doc.render_page(0, dpi=50)

        _call_expected(_open_q)
        _call_expected(_open_fium)
        _call_expected(filetools.repair, fpath, tmp_path / f"rep_{case_idx:02d}.pdf")
        _call_expected(gui.inspect_pdf, fpath)
