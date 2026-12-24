# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Archiving and privacy: flatten forms and comments into the page, remove
hidden data, and convert to PDF/A for long-term archiving."""

import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

from pdfmanager import core, looks

# Annotation flags (PDF 32000-1, 12.5.3).
HIDDEN, NO_VIEW = 2, 32


# --------------------------------------------------------------------------
# Flatten
# --------------------------------------------------------------------------

def _appearance(annot):
    """The normal appearance stream of an annotation, or None."""
    ap = annot.get("/AP")
    if ap is None:
        return None
    ap_obj = ap.get_object()
    if not isinstance(ap_obj, DictionaryObject):
        return None
    normal = ap_obj.get("/N")
    if normal is None:
        return None
    normal = normal.get_object()
    if not isinstance(normal, DictionaryObject):
        return None
    if "/BBox" not in normal:  # a dictionary of states, e.g. a check box's /On and /Off
        state = annot.get("/AS")
        if state is None or state not in normal:
            return None
        sub = normal.get(state)
        normal = sub.get_object() if sub is not None else None
        if not isinstance(normal, DictionaryObject) or "/BBox" not in normal:
            return None
    return normal


def _placement(form, rect):
    """Matrix that maps the appearance's (transformed) bounding box onto the
    annotation rectangle (PDF 32000-1, 12.5.5)."""
    x0, y0, x1, y1 = (float(v) for v in form["/BBox"])
    a, b, c, d, e, f = (float(v) for v in form.get("/Matrix", [1, 0, 0, 1, 0, 0]))
    corners = [(a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
    bx0, by0 = min(p[0] for p in corners), min(p[1] for p in corners)
    bx1, by1 = max(p[0] for p in corners), max(p[1] for p in corners)
    rx0, ry0, rx1, ry1 = (float(v) for v in rect)
    rx0, rx1 = sorted((rx0, rx1))
    ry0, ry1 = sorted((ry0, ry1))
    sx = (rx1 - rx0) / (bx1 - bx0) if bx1 > bx0 else 1
    sy = (ry1 - ry0) / (by1 - by0) if by1 > by0 else 1
    return sx, 0, 0, sy, rx0 - bx0 * sx, ry0 - by0 * sy


def _text_values(reader, all_fields):
    """{field name: value} of the filled-in text fields, or with
    ``all_fields`` False only of those whose widget has nothing to draw."""
    from pdfmanager.forms import _field_of, _inherited, _qualified_name

    values = {}
    for page in reader.pages:
        for ref in page.get("/Annots") or []:
            annot = ref.get_object()
            if not isinstance(annot, DictionaryObject) or annot.get("/Subtype") != "/Widget":
                continue
            value = _inherited(annot, "/V")
            if _inherited(annot, "/FT") == "/Tx" and value and (all_fields or _appearance(annot) is None):
                values[_qualified_name(_field_of(annot))] = value
    return values


def _flatten_page(writer, page, forms, comments, number):
    """Draw the chosen annotations into the page content and remove them.
    Returns the ids of removed widget annotations."""
    annots = page.get("/Annots")
    if annots is None:
        return set()
    keep, drawn, removed_widgets = ArrayObject(), [], set()
    for ref in annots.get_object():
        annot = ref.get_object()
        if not isinstance(annot, DictionaryObject):
            continue  # a null or missing annotation: viewers skip it too
        subtype = annot.get("/Subtype")
        if subtype == "/Widget":
            if not forms:
                keep.append(ref)
                continue
            removed_widgets.add(getattr(ref, "idnum", id(annot)))
        elif subtype in ("/Link",) or not comments:
            keep.append(ref)
            continue
        if subtype == "/Popup":
            continue  # the pop-up note window of a comment; nothing to draw
        flags = int(annot.get("/F", 0))
        if flags & (HIDDEN | NO_VIEW):
            continue
        form = _appearance(annot)
        if form is None or "/Rect" not in annot:
            # Readers draw notes, shapes and highlights without an appearance
            # stream themselves; there is nothing to burn in, so keep them.
            if subtype != "/Widget":
                keep.append(ref)
            continue
        drawn.append((form, _placement(form, annot["/Rect"])))
    if not drawn and len(keep) == len(annots.get_object()):
        return removed_widgets
    if drawn:
        resources = page.get("/Resources")
        resources = resources.get_object() if resources is not None else DictionaryObject()
        page[NameObject("/Resources")] = resources
        xobjects = resources.get("/XObject")
        xobjects = xobjects.get_object() if xobjects is not None else DictionaryObject()
        resources[NameObject("/XObject")] = xobjects
        ops = [b"Q"]  # the page's own drawing is wrapped in q ... Q first
        for k, (form, (a, b, c, d, e, f)) in enumerate(drawn):
            name = f"/PdfmFlat{number}_{k}"
            suffix = 1
            while NameObject(name) in xobjects:
                name = f"/PdfmFlat{number}_{k}_{suffix}"
                suffix += 1
            xobjects[NameObject(name)] = form.indirect_reference or writer._add_object(form)
            ops.append(f"q {a:.6f} {b:.6f} {c:.6f} {d:.6f} {e:.4f} {f:.4f} cm {name} Do Q".encode())
        before, after = DecodedStreamObject(), DecodedStreamObject()
        before.set_data(b"q\n")
        after.set_data(b"\n" + b"\n".join(ops) + b"\n")
        streams = ArrayObject([writer._add_object(before)])
        existing = page.get("/Contents")
        if existing is not None:
            existing_obj = existing.get_object()
            streams.extend(existing_obj if isinstance(existing_obj, ArrayObject) else [existing])
        streams.append(writer._add_object(after))
        page[NameObject("/Contents")] = streams
    if keep:
        page[NameObject("/Annots")] = keep
    else:
        del page["/Annots"]
    return removed_widgets


@looks.kept("Flattening", lost_only=True)
def flatten(path, output, forms=True, comments=True, password=None):
    """Make form fields and/or comments (highlights, notes, drawings,
    stamps) part of the page, so they look the same everywhere and can no
    longer be changed. Links keep working."""
    from pdfmanager import progress

    reader = core.open_pdf(path, password)
    writer = core.clone_document(reader)
    if forms and "/AcroForm" in writer._root_object:
        # Give filled-in text fields an appearance first; some programs only
        # store the value and leave drawing it to the viewer. Fields that
        # have one keep it: pypdf's replacement would lose the border,
        # background and text placement the file's producer drew.
        try:
            acroform = writer._root_object["/AcroForm"].get_object()
            stale = bool(acroform.get("/NeedAppearances"))  # the viewer was to redraw them all
            writer.set_need_appearances_writer(False)
            values = _text_values(reader, all_fields=stale)
            if values:
                writer.update_page_form_field_values(None, values, auto_regenerate=False)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("archive.flatten: %s", _exc)  # keep whatever appearances the file has
    total = len(writer.pages)
    for number, page in enumerate(writer.pages):
        progress.report(number, total, "page")
        _flatten_page(writer, page, forms, comments, number)
    if forms:
        for key in ("/AcroForm",):
            if key in writer._root_object:
                del writer._root_object[key]
    return core._write(writer, output)


# --------------------------------------------------------------------------
# Remove hidden data
# --------------------------------------------------------------------------

def _drop(obj, *keys):
    removed = 0
    for key in keys:
        if key in obj:
            del obj[key]
            removed += 1
    return removed


SCRIPT_ACTIONS = ("/JavaScript", "/Launch")


def _drop_scripts(holder, key, seen=None):
    """Remove the action at ``holder[key]`` if it runs a script or a
    program, or any such action chained to a harmless one there through
    /Next. Returns how many were removed."""
    action = holder[key] if isinstance(holder, ArrayObject) else holder.get(key)
    action = action.get_object() if action is not None else None
    if not isinstance(action, DictionaryObject):
        return 0
    if action.get("/S") in SCRIPT_ACTIONS:
        del holder[key]
        return 1
    seen = set() if seen is None else seen
    if id(action) in seen:  # a chain that loops back on itself
        return 0
    seen.add(id(action))
    chained = action.get("/Next")
    chained = chained.get_object() if chained is not None else None
    if isinstance(chained, ArrayObject):
        return sum(_drop_scripts(chained, i, seen) for i in range(len(chained) - 1, -1, -1))
    return _drop_scripts(action, "/Next", seen)


def _walk(start, *keys):
    """Every dictionary in a tree of bookmarks or form fields, once each,
    from ``start`` (a dictionary or an array of them) along ``keys``."""
    pending, seen = [start], set()
    while pending:
        item = pending.pop()
        item = item.get_object() if item is not None else None
        if isinstance(item, ArrayObject):
            pending.extend(item)
            continue
        if not isinstance(item, DictionaryObject) or id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        pending.extend(item.get(key) for key in keys)


@looks.kept("Removing hidden data", unless=lambda counts, _: counts["comments"] or counts["attachments"])
def sanitize(path, output, metadata=True, javascript=True, attachments=True, comments=False,
             password=None):
    """Remove hidden data. Returns a dict counting what was removed:
    metadata (document info and XMP), JavaScript and launch actions,
    embedded files, optionally comments (annotations other than links
    and form fields), and, always, pages kept in the file that no reader
    shows (counted as "pages")."""
    reader = core.open_pdf(path, password)
    writer = core.clone_document(reader)
    root = writer._root_object
    counts = {"metadata": 0, "javascript": 0, "attachments": 0, "comments": 0,
              "pages": core.drop_unseen_pages(writer)}

    if metadata:
        info = writer._info.get_object() if writer._info is not None else None
        if info is not None:
            counts["metadata"] += len([k for k in list(info) if k != "/Producer"])
            for key in list(info):
                del info[key]
        counts["metadata"] += _drop(root, "/Metadata", "/PieceInfo")
        for page in writer.pages:
            counts["metadata"] += _drop(page, "/Metadata", "/PieceInfo", "/Thumb")

    names = root.get("/Names")
    names = names.get_object() if names is not None else None
    if javascript:
        if names is not None:
            counts["javascript"] += _drop(names, "/JavaScript")
        counts["javascript"] += _drop_scripts(root, "/OpenAction")
        counts["javascript"] += _drop(root, "/AA")
        acroform = root.get("/AcroForm")
        if acroform is not None:
            acroform = acroform.get_object()
            _drop(acroform, "/XFA", "/CO")  # XFA forms can carry scripts; /CO orders calculations
            # Calculate, format and validate scripts sit on the fields, not
            # on their widgets on the pages.
            for field in _walk(acroform.get("/Fields"), "/Kids"):
                counts["javascript"] += _drop(field, "/AA")
        for item in _walk(root.get("/Outlines"), "/First", "/Next"):
            counts["javascript"] += _drop_scripts(item, "/A")
    if attachments:
        if names is not None:
            counts["attachments"] += _drop(names, "/EmbeddedFiles")
        counts["attachments"] += _drop(root, "/AF", "/Collection")
        for item in writer._objects:  # with a page, a picture, a comment...
            if isinstance(item, DictionaryObject):
                counts["attachments"] += _drop(item, "/AF")

    for page in writer.pages:
        if javascript:
            counts["javascript"] += _drop(page, "/AA")
        annots = page.get("/Annots")
        if annots is None:
            continue
        keep = ArrayObject()
        for ref in annots.get_object():
            annot = ref.get_object()
            if not isinstance(annot, DictionaryObject):
                continue  # a null or missing annotation: viewers skip it too
            subtype = annot.get("/Subtype")
            if attachments and subtype == "/FileAttachment":
                counts["attachments"] += 1
                continue
            if comments and subtype not in ("/Link", "/Widget"):
                counts["comments"] += 1
                continue
            if javascript:
                counts["javascript"] += _drop_scripts(annot, "/A")
                counts["javascript"] += _drop(annot, "/AA")
            keep.append(ref)
        if keep:
            page[NameObject("/Annots")] = keep
        else:
            del page["/Annots"]
    if names is not None and not names:
        del root["/Names"]
    if metadata:
        writer._info = None
        writer.add_metadata({"/Producer": "ZPDF"})
    core._write(writer, output)
    return counts


# --------------------------------------------------------------------------
# PDF/A
# --------------------------------------------------------------------------

PDFA_LEVELS = ("1", "2", "3")


def _version_key(exe):
    """gs10.05.1 comes after gs9.56.1 (as numbers, not as text), and the
    64-bit program before the 32-bit one."""
    numbers = tuple(int(n) for n in re.findall(r"\d+", exe.parent.parent.name))
    return numbers, "64" in exe.name


def find_ghostscript():
    r"""The Ghostscript program: on the PATH or, on Windows, the newest in
    Program Files\gs\gs<version>\bin (where its installer puts it, also when
    installed with winget), or where the registry says it is."""
    for name in ("gs", "gswin64c", "gswin32c"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        from pdfmanager import winprograms

        found = []
        for base in winprograms.program_dirs():
            found += (base / "gs").glob("gs*/bin/gswin*c.exe")
        for dll in winprograms.registry_subkey_values(r"SOFTWARE\GPL Ghostscript", "GS_DLL"):
            found += Path(str(dll)).parent.glob("gswin*c.exe")  # next to bin\gsdll64.dll
        found = [exe for exe in found if exe.is_file()]
        if found:
            return str(max(found, key=_version_key))
    return None


def _s15(value):
    return struct.pack(">i", round(value * 65536))


def srgb_v2_profile():
    """An sRGB colour profile in ICC version 2 (what PDF/A-1 needs): the
    sRGB primaries adapted to D50 and its tone curve as a table."""
    def tag_xyz(x, y, z):
        return b"XYZ " + bytes(4) + _s15(x) + _s15(y) + _s15(z)

    def pad(data):
        return data + bytes(-len(data) % 4)

    curve = []
    for i in range(1024):
        v = i / 1023
        linear = v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        curve.append(round(linear * 65535))
    trc = b"curv" + bytes(4) + struct.pack(">I", len(curve)) + struct.pack(f">{len(curve)}H", *curve)
    text = b"sRGB (ZPDF, ICC v2)"
    desc = (b"desc" + bytes(4) + struct.pack(">I", len(text) + 1) + text + b"\0"
            + bytes(4) + bytes(4)          # no Unicode description
            + bytes(2) + bytes(1) + bytes(67))  # no Macintosh one
    cprt = b"text" + bytes(4) + b"No copyright, use freely\0"
    tags = [(b"desc", desc), (b"cprt", cprt), (b"wtpt", tag_xyz(0.9642, 1.0, 0.8249)),
            (b"rXYZ", tag_xyz(0.4361, 0.2225, 0.0139)), (b"gXYZ", tag_xyz(0.3851, 0.7169, 0.0971)),
            (b"bXYZ", tag_xyz(0.1431, 0.0606, 0.7141)), (b"rTRC", trc), (b"gTRC", trc),
            (b"bTRC", trc)]
    table_size = 4 + 12 * len(tags)
    offset, table, body, placed = 128 + table_size, b"", b"", {}
    for sig, data in tags:
        if id(data) not in placed:  # the three curves share one table
            placed[id(data)] = offset + len(body)
            body += pad(data)
        table += sig + struct.pack(">II", placed[id(data)], len(data))
    size = 128 + table_size + len(body)
    header = (struct.pack(">I", size) + bytes(4) + bytes([2, 0x10, 0, 0]) + b"mntr" + b"RGB "
              + b"XYZ " + bytes(12) + b"acsp" + bytes(4) + bytes(4) + bytes(4) + bytes(4)
              + bytes(8) + struct.pack(">I", 0) + _s15(0.9642) + _s15(1.0) + _s15(0.8249)
              + bytes(4) + bytes(44))
    assert len(header) == 128
    return header + struct.pack(">I", len(tags)) + table + body


def _ps_text(text):
    """``text`` as a PostScript hex string holding a PDF text string
    (UTF-16 with a byte-order mark), so any character survives."""
    return "<" + ("\ufeff" + text).encode("utf-16-be").hex() + ">"


PDFA_ENGINES = ("auto", "builtin", "ghostscript")


@looks.kept("Converting to PDF/A")
def to_pdfa(path, output, level="2", password=None, engine="auto", notes=None, with_engine=False):
    """Convert to PDF/A-1b, -2b (default) or -3b for long-term archiving:
    fonts embedded, colours tied to an sRGB profile, no encryption or
    scripts.

    ``engine``: "builtin" is ZPDF's own (pdfafix.py), which puts right what
    the standard asks for and leaves the pages as they are; "ghostscript"
    rewrites the whole file with Ghostscript; "auto" uses ZPDF's own and
    turns to Ghostscript, when it's installed, for a file ZPDF can't put
    right alone. ``notes`` (a list) is told what was done. Returns the
    output, or with ``with_engine`` (output, the engine used)."""
    if str(level) not in PDFA_LEVELS:
        raise core.PdfManagerError("PDF/A level must be 1, 2 or 3")
    if engine not in PDFA_ENGINES:
        raise core.PdfManagerError(f"engine must be one of {', '.join(PDFA_ENGINES)}")
    used = "ghostscript"
    if engine == "ghostscript":
        _ghostscript_pdfa(path, output, level, password)
    else:
        from pdfmanager import pdfafix

        try:
            pdfafix.convert(path, output, level=str(level), password=password, notes=notes)
            used = "builtin"
        except core.PdfManagerError as exc:
            if not isinstance(exc, pdfafix.CannotConvert):
                raise  # a damaged or locked file: Ghostscript wouldn't do better
            if engine == "builtin" or not find_ghostscript():
                more = ("" if engine == "builtin" else
                        ". Ghostscript (free, https://ghostscript.com/releases/gsdnld.html) can "
                        "convert files like this: install it and try again")
                raise core.PdfManagerError(f"can't be made PDF/A-{level}b: {exc}{more}") from None
            _ghostscript_pdfa(path, output, level, password)
            if notes is not None:
                notes.append("converted with Ghostscript (ZPDF alone couldn't: "
                             f"{'; '.join(exc.reasons[:2])})")
    return (Path(output), used) if with_engine else Path(output)


def _ghostscript_pdfa(path, output, level="2", password=None):
    """PDF/A by having Ghostscript write the file again."""
    gs = find_ghostscript()
    if not gs:
        raise core.PdfManagerError(
            "PDF/A with Ghostscript needs the Ghostscript program, which isn't installed on this "
            "computer: install it (free, https://ghostscript.com/releases/gsdnld.html), or let ZPDF "
            "convert the file itself")
    from PIL import ImageCms

    output = Path(output)
    with tempfile.TemporaryDirectory(prefix="pdfm-pdfa-") as tmp:
        tmp = Path(tmp)
        source = tmp / "in.pdf"
        reader = core.open_pdf(path, password)
        if reader.is_encrypted:
            core.decrypt(path, source, password or "")
        else:
            shutil.copyfile(path, source)
        # Scripts and attachments aren't allowed in PDF/A-1 and -2.
        sanitize(source, source, metadata=False, javascript=True,
                 attachments=str(level) != "3")
        # The sRGB profile goes into the PostScript as hex strings (a string
        # holds at most 64 KB) rather than by file name: Ghostscript reads
        # names as UTF-8, and the temp folder is under the user's name,
        # which can be in any alphabet.
        # PDF/A-1 (PDF 1.4) takes version 2 profiles only; Pillow makes version 4.
        icc = (srgb_v2_profile() if str(level) == "1" else
               ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()).hex()
        chunks = [icc[i:i + 60000] for i in range(0, len(icc), 60000)]
        title = (reader.metadata or {}).get("/Title") or output.stem
        definition = tmp / "pdfa_def.ps"
        definition.write_text(
            "%!\n"
            f"[ /Title {_ps_text(str(title))} /DOCINFO pdfmark\n"
            "[/_objdef {icc_PDFA} /type /stream /OBJ pdfmark\n"
            "[{icc_PDFA} <</N 3>> /PUT pdfmark\n"
            + "".join(f"[{{icc_PDFA}} <{chunk}> /PUT pdfmark\n" for chunk in chunks)
            + "[/_objdef {OutputIntent_PDFA} /type /dict /OBJ pdfmark\n"
            "[{OutputIntent_PDFA} <</Type /OutputIntent /S /GTS_PDFA1 "
            "/DestOutputProfile {icc_PDFA} /OutputConditionIdentifier (sRGB)>> /PUT pdfmark\n"
            "[{Catalog} <</OutputIntents [ {OutputIntent_PDFA} ]>> /PUT pdfmark\n",
            encoding="ascii")
        result = tmp / "out.pdf"
        command = [gs, "-dSAFER", f"-dPDFA={level}", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-dNOOUTERSAVE",
                   "-dPDFACompatibilityPolicy=1", "-sColorConversionStrategy=RGB",
                   "-sProcessColorModel=DeviceRGB", "-sDEVICE=pdfwrite",
                   f"--permit-file-read={tmp.as_posix()}/", f"-sOutputFile={result}",
                   str(definition), str(source)]
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=600,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise core.PdfManagerError(f"Ghostscript failed: {exc}") from None
        if run.returncode or not result.exists():
            detail = (run.stderr or run.stdout).strip().splitlines()[-3:]
            raise core.PdfManagerError("Ghostscript could not convert the file: "
                                       + " ".join(detail))
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(result), str(output))
    return output


def pdfa_level(path):
    """The PDF/A part claimed in a file's XMP metadata ("2B", ...), or None."""
    reader = core.open_pdf(path)
    xmp = reader.xmp_metadata
    if xmp is None:
        return None
    raw = xmp.stream.get_data().decode("utf-8", "replace")
    import re

    part = re.search(r"pdfaid:part(?:>|=[\"'])\s*(\d)", raw)
    conf = re.search(r"pdfaid:conformance(?:>|=[\"'])\s*([ABUabu])", raw)
    return (part.group(1) + (conf.group(1).upper() if conf else "")) if part else None
