# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Single-file operation dispatcher, operation registry, and domain tool helpers."""

from dataclasses import dataclass
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from pdfmanager import filefacts, privacy  # noqa: F401 - kept for callers inspecting dispatch deps
from pdfmanager.server.common import UserError, _bool, _num, _pages, _safe_name
from pdfmanager.server.operations._deps import (
    accessibility, archive, certcrypt, certsign, comments, core, filetools,
    formdetect, forms, layers, ocr, office, outline, pdfacheck, protection,
    recipes, redact, risks, scan,
)
from pdfmanager.server.operations.catalog import SUFFIX
from pdfmanager.server.operations.repair import _protect  # noqa: F401 - kept for backwards re-export

SUFFIX["pdfa-check"] = "pdfa-check"
SUFFIX.update({"attach": "attached", "labels": "labelled", "repair": "repaired"})  # file tools
SUFFIX["comments"] = "comments"
SUFFIX["flatten-layers"] = "flat"
SUFFIX["to-excel"] = "tables"
SUFFIX["sec-profile"] = "protected"
SUFFIX["pdf-to-epub"] = "ebook"
SUFFIX["ebook-to-pdf"] = "typeset"
SUFFIX.update({"tag": "tagged", "access-check": "accessibility"})  # -- accessibility --


@dataclass
class FileOpContext:
    """Execution context passed to registered single-file operation handlers."""

    op: str
    src: Path
    out_dir: Path
    out: Path
    opts: dict
    password: str | None
    extra_files: dict
    notes: list


FileOpHandler = Callable[[FileOpContext], list[Path] | None]
FILE_OP_HANDLERS: dict[str, FileOpHandler] = {}


def _register_op(*names: str):
    """Register a single-file operation handler under one or more ``op`` IDs."""
    def decorator(fn: FileOpHandler) -> FileOpHandler:
        for name in names:
            FILE_OP_HANDLERS[name] = fn
        return fn
    return decorator


# --------------------------------------------------------------------------
# Registered operation handlers
# --------------------------------------------------------------------------


@_register_op("extract", "delete", "reorder", "reverse")
def _op_page_selection(ctx: FileOpContext):
    if ctx.op == "extract":
        core.select_pages(ctx.src, ctx.out, ctx.opts["pages"], ctx.password)
    elif ctx.op == "delete":
        core.delete_pages(ctx.src, ctx.out, ctx.opts["pages"], ctx.password)
    elif ctx.op == "reorder":
        core.select_pages(ctx.src, ctx.out, ctx.opts["order"], ctx.password)
    else:
        core.reverse(ctx.src, ctx.out, ctx.password)


@_register_op("rotate")
def _op_rotate(ctx: FileOpContext):
    core.rotate(ctx.src, ctx.out, _num(ctx.opts.get("degrees"), int, 90), _pages(ctx.opts), ctx.password)


@_register_op("resize")
def _op_resize(ctx: FileOpContext):
    size = ctx.opts.get("size") or "a4"
    kwargs = {}
    if size == "scale":
        kwargs["scale"] = _num(ctx.opts.get("scale"), float, 1.0)
    else:
        kwargs["size"] = ctx.opts.get("custom") if size == "custom" else size
        if not kwargs["size"]:
            raise UserError("enter a custom size such as 210x297mm")
    core.resize(
        ctx.src, ctx.out, fit=ctx.opts.get("fit") or "fit", pages=_pages(ctx.opts),
        auto_orient=_bool(ctx.opts.get("auto_orient", True)), password=ctx.password, **kwargs,
    )


@_register_op("crop")
def _op_crop(ctx: FileOpContext):
    mm = [_num(ctx.opts.get(k), float, 0) * core.POINTS_PER_MM for k in ("left", "bottom", "right", "top")]
    pages = _pages(ctx.opts)
    if not _bool(ctx.opts.get("remove")):
        core.crop(ctx.src, ctx.out, mm, pages, ctx.password)
    else:
        from pdfmanager import crop, pageranges

        total = len(core.open_pdf(ctx.src, ctx.password).pages)
        _, left = crop.crop_and_remove(
            lambda cropped: core.crop(ctx.src, cropped, mm, pages, ctx.password), ctx.out,
            sorted({n + 1 for n in pageranges.parse_page_ranges(pages, total)}) if pages else None)
        ctx.notes.append(f"{ctx.src.name}: " + (crop.left_words(left) or "what was cut off is no longer in the file"))


@_register_op("nup")
def _op_nup(ctx: FileOpContext):
    core.n_up(ctx.src, ctx.out, _num(ctx.opts.get("per_sheet"), int, 2), ctx.opts.get("size") or "a4", ctx.password)


@_register_op("insert-blank")
def _op_insert_blank(ctx: FileOpContext):
    after, at_start = _pages(ctx.opts, "after"), _bool(ctx.opts.get("at_start"))
    if not after and not at_start:
        raise UserError("click the pages to put blank pages after, or type them")
    core.insert_blank_pages(
        ctx.src, ctx.out, after, _num(ctx.opts.get("count"), int, 1),
        at_start=at_start, password=ctx.password,
    )


@_register_op("booklet")
def _op_booklet(ctx: FileOpContext):
    core.booklet(
        ctx.src,
        ctx.out,
        ctx.opts.get("size") or None,
        ctx.password,
        binding=ctx.opts.get("binding") or "ltr",
        signature_pages=_num(ctx.opts.get("signature"), int, 0),
        creep_mm=_num(ctx.opts.get("creep_mm"), float, 0.0),
    )
    sheets = len(core.open_pdf(ctx.out).pages) // 2
    ctx.notes.append(
        f"{ctx.src.name}: {sheets} sheet{'s' if sheets != 1 else ''} of paper. Print on "
        "both sides, flipping on the short edge, then fold in the middle."
    )


@_register_op("autocrop")
def _op_autocrop(ctx: FileOpContext):
    report = core.trim_margins(
        ctx.src, ctx.out, padding=_num(ctx.opts.get("padding"), float, 3.5) * core.POINTS_PER_MM,
        same=_bool(ctx.opts.get("same")), pages=_pages(ctx.opts), password=ctx.password,
    )
    if report["blank"]:
        many = len(report["blank"]) > 1
        ctx.notes.append(
            f"{ctx.src.name}: page{'s' if many else ''} {_pages_list(report['blank'])} "
            f"{'are' if many else 'is'} blank and {'were' if many else 'was'} "
            f"left as {'they are' if many else 'it is'}"
        )


@_register_op("compress")
def _op_compress(ctx: FileOpContext):
    raw_target = str(ctx.opts.get("target_mb") or "").strip()
    try:
        target_mb = float(raw_target) if raw_target else None
    except ValueError:
        raise UserError("target file size must be a positive number in MB") from None
    stats: dict[str, Any] = {}
    core.compress(
        ctx.src, ctx.out, level=ctx.opts.get("level") or "medium", password=ctx.password,
        sharp_scans=_bool(ctx.opts.get("sharp_scans", True)), notes=ctx.notes,
        target_mb=target_mb, stats=stats,
    )
    if target_mb is not None and stats.get("original_bytes"):
        ctx.notes.append(
            f"{ctx.src.name}: {core._fmt_bytes(stats['original_bytes'])} → "
            f"{core._fmt_bytes(stats['output_bytes'])} (-{stats['saved_pct']:.1f}%)"
        )


@_register_op("color")
def _op_color(ctx: FileOpContext):
    icc = ctx.extra_files.get("icc")
    core.convert_color(ctx.src, ctx.out, ctx.opts.get("to") or "gray", icc, ctx.password)


@_register_op("ocr")
def _op_ocr(ctx: FileOpContext):
    report: dict[str, Any] = {}
    core.ocr(
        ctx.src, ctx.out, language=ctx.opts.get("language") or "eng",
        force=_bool(ctx.opts.get("force")), deskew=_bool(ctx.opts.get("deskew")),
        password=ctx.password, engine=ctx.opts.get("engine") or "auto",
        rotate=_bool(ctx.opts.get("rotate", True)),
        quality=ctx.opts.get("quality") or None, report=report,
    )
    ctx.notes.extend(ocr.format_report(report))


@_register_op("clean")
def _op_clean(ctx: FileOpContext):
    auto_rotate = _bool(ctx.opts.get("auto_rotate"))
    if auto_rotate and not (scan.find_tesseract() or ocr.builtin_available()):
        raise UserError("turning pages upright needs the built-in OCR engine or the "
                        "Tesseract program; install one (see the OCR tool) or untick that option")
    report = scan.clean(
        ctx.src, ctx.out, remove_blank=_bool(ctx.opts.get("remove_blank", True)),
        sensitivity=ctx.opts.get("sensitivity") or "medium",
        auto_rotate=auto_rotate, password=ctx.password,
    )
    ctx.notes.append(_clean_note(ctx.src.name, report))


@_register_op("bookmarks")
def _op_bookmarks(ctx: FileOpContext):
    mode = ctx.opts.get("mode") or "edit"
    if mode == "detect":
        items = outline.detect_headings(ctx.src, ctx.password)
        ctx.notes.append(
            f"{ctx.src.name}: {len(items)} bookmark{'s' if len(items) != 1 else ''} created from headings"
            if items else f"{ctx.src.name}: no headings found (is it a scan? run OCR first)"
        )
    elif mode == "clear":
        items = []
    else:
        try:
            items = json.loads(ctx.opts.get("outline") or "[]")
        except ValueError:
            raise UserError("the bookmark list is damaged; reload the file") from None
    outline.set_outline(ctx.src, ctx.out, items, ctx.password)


@_register_op("redact")
def _op_redact(ctx: FileOpContext):
    terms, patterns, boxes = _redact_request(ctx.opts)
    if not (terms or patterns or boxes):
        raise UserError("enter words to black out, tick a kind of number, or draw boxes on the pages")
    # -- true redaction --
    method = ctx.opts.get("method") or "remove"
    if method not in redact.METHODS:
        raise UserError("choose how to redact: remove what's under the boxes, or pictures")
    # -- end of true redaction --
    reason_code = (ctx.opts.get("reason_code") or "").strip() or None
    found = redact.redact(
        ctx.src, ctx.out, terms=terms, patterns=patterns, boxes=boxes,
        case_sensitive=_bool(ctx.opts.get("case_sensitive")),
        whole_words=_bool(ctx.opts.get("whole_words")), password=ctx.password,
        method=method, reason_code=reason_code, clean=_bool(ctx.opts.get("clean_hidden")),
    )
    ctx.notes.append(
        f"{ctx.src.name}: " + (
            f"blacked out {sum(found.values())} area{'s' if sum(found.values()) != 1 else ''} "
            f"on page{'s' if len(found) != 1 else ''} {_pages_list(list(found))}"
            if found else redact.unseen_words(found) or "nothing matched, so nothing was blacked out"
        ) + _redact_extra(found)
    )
    if getattr(found, "cleaned", None):
        ctx.notes.append(redact.cleaned_words(found.cleaned))
    if getattr(found, "proof", None) and (found or found.cleaned or not found.proof["clean"]):
        ctx.notes.append(redact.proof_words(found.proof))
    if _bool(ctx.opts.get("export_log")):
        log_out = ctx.out_dir / f"{ctx.src.stem}_redaction_log.json"
        redact.export_redaction_log(found, log_out, fmt="json")
        return [ctx.out, log_out]


@_register_op("sec-profile")
def _op_sec_profile(ctx: FileOpContext):
    from pdfmanager import secprofiles

    prof_name = ctx.opts.get("profile") or "Confidential"
    res = secprofiles.apply_profile(
        ctx.src, ctx.out, prof_name,
        password=ctx.password,
        user_password=(ctx.opts.get("user_password") or "").strip() or None,
        owner_password=(ctx.opts.get("owner_password") or "").strip() or None,
    )
    ctx.notes.append(f"{ctx.src.name}: applied {res['profile']} ({', '.join(res['steps']) or 'no changes'})")


@_register_op("recipe")
def _op_recipe(ctx: FileOpContext):
    try:
        steps = json.loads(ctx.opts.get("steps") or "[]")
    except ValueError:
        raise UserError("the recipe is damaged; build it again") from None
    if not steps:
        raise UserError("add at least one step to the recipe")
    name = re.sub(r"[^\w-]+", "-", (ctx.opts.get("recipe_name") or "").strip()).strip("-").lower()
    if name:
        ctx.out = ctx.out_dir / f"{ctx.src.stem}_{name}.pdf"
    recipes.run(steps, ctx.src, ctx.out, ctx.password, ctx.notes, state=ctx.opts.setdefault("_state", {}))


@_register_op("form")
def _op_form(ctx: FileOpContext):
    try:
        raw = json.loads(ctx.opts.get("fields") or "{}")
        fields = [{**f, "page": int(page)} for page, found in raw.items() for f in found]
    except (ValueError, TypeError, AttributeError):
        raise UserError("the fields drawn on the pages are damaged; draw them again") from None
    try:
        edits = json.loads(ctx.opts.get("edits") or "[]")
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            raise ValueError
    except ValueError:
        raise UserError("the changes to the form's fields are damaged; make them again") from None
    name, edited = ctx.src.name, None
    src = ctx.src
    if edits:
        # The form's own fields first; new ones are then added to the result.
        edited = ctx.out.with_name(ctx.out.stem + ".fields-edited.pdf")
        done = forms.edit_fields(src, edited, edits, password=ctx.password)
        bits = [
            f"changed {done['changed']}" if done["changed"] else "",
            f"deleted {done['deleted']}" if done["deleted"] else "",
        ]
        ctx.notes.append(f"{name}: {' and '.join(b for b in bits if b) or 'changed none'} of the form's own fields")
        ctx.notes.extend(done["notes"])
        src = edited
    try:
        _form_op(src, ctx.out, fields, ctx.opts, ctx.password, ctx.notes, name, bool(edits))
    finally:
        if edited is not None and edited != ctx.out:
            edited.unlink(missing_ok=True)


@_register_op("headers")
def _op_headers(ctx: FileOpContext):
    # Bates numbers continue from file to file: the next number is kept
    # in the options between files.
    first = _num(ctx.opts.get("_bates_next"), int, None)
    if first is None:
        first = _num(ctx.opts.get("bates_start"), int, 1)
    ctx.opts["_bates_next"] = core.headers_footers(
        ctx.src, ctx.out, {spot: ctx.opts.get(spot) or "" for spot in core.HEADER_SPOTS},
        font_size=_num(ctx.opts.get("font_size"), float, 9),
        margin_mm=_num(ctx.opts.get("margin"), float, 10), pages=_pages(ctx.opts),
        bates_prefix=ctx.opts.get("bates_prefix") or "", bates_start=first,
        bates_digits=_num(ctx.opts.get("bates_digits"), int, 6), password=ctx.password,
    )


@_register_op("flatten")
def _op_flatten(ctx: FileOpContext):
    with_fields = _bool(ctx.opts.get("forms", True))
    with_comments = _bool(ctx.opts.get("comments", True))
    if not with_fields and not with_comments:
        raise UserError("choose form fields, comments or both")
    archive.flatten(ctx.src, ctx.out, forms=with_fields, comments=with_comments, password=ctx.password)


@_register_op("flatten-layers")
def _op_flatten_layers(ctx: FileOpContext):
    hidden = layers.hidden_names(ctx.src, ctx.opts.get("hide"), ctx.opts.get("show"), ctx.password)
    result = layers.flatten_layers(ctx.src, ctx.out, hidden=hidden, password=ctx.password)
    if result["removed"]:
        ctx.notes.append(
            f"{ctx.src.name}: removed the hidden layer{'s' if len(result['removed']) > 1 else ''} "
            + ", ".join(result["removed"]) + "."
        )


@_register_op("sanitize")
def _op_sanitize(ctx: FileOpContext):
    counts = archive.sanitize(
        ctx.src, ctx.out,
        **{k: _bool(ctx.opts.get(k, d)) for k, d in
           (("metadata", True), ("javascript", True), ("attachments", True), ("comments", False))},
        password=ctx.password,
    )
    found = [
        f"{n} {label}"
        for key, label in (("metadata", "document details"),
                           ("javascript", "scripts/actions"),
                           ("attachments", "attachments"),
                           ("comments", "comments"),
                           ("pages", "pages that no reader shows"))
        if (n := counts[key])
    ]
    ctx.notes.append(f"{ctx.src.name}: removed " + (", ".join(found) if found else "nothing (none found)"))


@_register_op("encrypt-cert", "decrypt-cert", "upgrade-protection", "makesafe")
def _op_security_misc(ctx: FileOpContext):
    if ctx.op == "encrypt-cert":
        chosen = ctx.extra_files.get("certificates[]") or (
            [ctx.extra_files["certificates"]] if ctx.extra_files.get("certificates") else []
        )
        if not chosen:
            raise UserError("choose the certificates of the people who may open it (.cer files), "
                            "and yours to open it yourself")
        names = certcrypt.encrypt_for(
            ctx.src, ctx.out, chosen, password=ctx.password, id_password=ctx.opts.get("id_password") or None,
        )
        ctx.notes.append(
            f"{ctx.src.name}: protected for {', '.join(names)}. Only their Digital IDs open it: there's no password."
        )
    elif ctx.op == "decrypt-cert":
        if not ctx.extra_files.get("pfx"):
            raise UserError("choose your Digital ID: a .pfx or .p12 file")
        ctx.notes.append(
            f"{ctx.src.name}: " + certcrypt.open_with_id(
                ctx.src, ctx.out, ctx.extra_files["pfx"], ctx.opts.get("pfx_password") or None,
            )
        )
    elif ctx.op == "upgrade-protection":
        ctx.notes.append(f"{ctx.src.name}: {protection.upgrade(ctx.src, ctx.out, ctx.password)}")
    else:
        removed = risks.make_safe(ctx.src, ctx.out, password=ctx.password)
        ctx.notes.append(f"{ctx.src.name}: took out {risks.summary(removed)}")
        if sum(removed.values()) and risks.signed(ctx.src, ctx.password):
            ctx.notes.append(risks.SIGNED_NOTE)
        left = [r for r in risks.check(ctx.out, ctx.password)["risks"]]
        ctx.notes.extend(f"Still there: {r['detail']}" for r in left)


@_register_op("sign-cert", "verify-sig")
def _op_signatures(ctx: FileOpContext):
    if ctx.op == "sign-cert":
        result = _sign_cert_op(ctx.src, ctx.out, ctx.opts, ctx.password, ctx.extra_files)
        ctx.notes.append(
            f"{ctx.src.name}: signed by {result['signer']}"
            + (f" on page {result['page']}" if result["visible"] else " (invisible signature)")
            + (", with a timestamp" if result["timestamp"] else "")
        )
        return
    found = certsign.verify(
        ctx.src, ctx.password, [ctx.extra_files["trust"]] if ctx.extra_files.get("trust") else None,
    )
    fmt = (ctx.opts.get("report_format") or "txt").strip().lower()
    if fmt == "xml":
        ctx.out = ctx.out.with_suffix(".xml")
        certsign.export_validation_xml(found, ctx.out, ctx.src.name)
    elif fmt == "pdf":
        ctx.out = ctx.out.with_suffix(".pdf")
        certsign.export_validation_pdf(found, ctx.out, ctx.src.name)
    else:
        ctx.out = ctx.out.with_suffix(".txt")
        ctx.out.write_text(certsign.report(found, ctx.src.name), encoding="utf-8")
    ctx.notes.extend(
        [f"{ctx.src.name}: no digital signatures"] if not found else
        [f"{ctx.src.name}, {e['field']}: {e['summary']}" + (f" {e['lasting']}" if e.get("lasting") else "")
         for e in found]
    )


@_register_op("pdfa-check", "pdfa", "tag", "access-check")
def _op_compliance_and_access(ctx: FileOpContext):
    if ctx.op == "pdfa-check":
        ctx.out = ctx.out.with_suffix(".txt")
        result = pdfacheck.check(
            ctx.src, level=ctx.opts.get("level") or None, password=ctx.password, engine=ctx.opts.get("engine") or "auto",
        )
        ctx.out.write_text(pdfacheck.report(result, ctx.src.name), encoding="utf-8")
        ctx.notes.append(f"{ctx.src.name}: {pdfacheck.summary(result)}")
    elif ctx.op == "tag":
        result = accessibility.autotag(
            ctx.src, ctx.out, password=ctx.password,
            lang=(ctx.opts.get("lang") or "").strip() or None,
            title=(ctx.opts.get("title") or "").strip() or None,
            force=_bool(ctx.opts.get("force")),
        )
        ctx.notes.append(f"{ctx.src.name}: {accessibility.tag_summary(result)}")
    elif ctx.op == "access-check":
        ctx.out = ctx.out.with_suffix(".txt")
        result = accessibility.check(ctx.src, password=ctx.password)
        ctx.out.write_text(accessibility.report(result, ctx.src.name), encoding="utf-8")
        ctx.notes.append(f"{ctx.src.name}: {accessibility.summary(result)}")
    else:
        level = ctx.opts.get("level") or "2"
        engine = str(ctx.opts.get("engine") or "auto").strip().lower()
        if engine not in ("auto", "builtin", "ghostscript"):
            raise UserError(f"unknown PDF/A converter {engine!r}")
        archive.to_pdfa(ctx.src, ctx.out, level=level, engine=engine, password=ctx.password, notes=ctx.notes)
        try:
            checked = pdfacheck.check(ctx.out, level=f"{level}b", engine="builtin")
            ctx.notes.append(f"{ctx.src.name}: checked: {pdfacheck.summary(checked)}")
        except Exception as _exc:  # the check is extra; the file is made either way
            logging.getLogger("zpdf").debug("dispatch._run_file_op: %s", _exc)


@_register_op("watermark", "number", "metadata")
def _op_stamps_and_meta(ctx: FileOpContext):
    if ctx.op == "watermark":
        core.watermark(
            ctx.src, ctx.out, text=ctx.opts.get("text") or "CONFIDENTIAL",
            opacity=_num(ctx.opts.get("opacity"), float, 0.15),
            font_size=_num(ctx.opts.get("font_size"), float, 60),
            angle=_num(ctx.opts.get("angle"), float, 45),
            below=_bool(ctx.opts.get("below")), pages=_pages(ctx.opts), password=ctx.password,
        )
    elif ctx.op == "number":
        core.number_pages(
            ctx.src, ctx.out, fmt=ctx.opts.get("format") or "{n} / {total}",
            position=ctx.opts.get("position") or "bottom-center",
            font_size=_num(ctx.opts.get("font_size"), float, 10),
            start=_num(ctx.opts.get("start"), int, 1), password=ctx.password,
        )
    else:
        fields = {k: ctx.opts.get(k) or None for k in ("title", "author", "subject", "keywords")}
        core.set_metadata(ctx.src, ctx.out, ctx.password, **fields)


@_register_op("encrypt", "decrypt")
def _op_password_protection(ctx: FileOpContext):
    if ctx.op == "encrypt":
        perms = filetools.permissions(
            ctx.opts.get("printing") or "high", ctx.opts.get("changes") or "any", _bool(ctx.opts.get("copy", True)),
        )
        limited = filetools.restricts(perms)
        if not ctx.opts.get("new_password") and not limited:
            raise UserError("enter a password to open it, or choose what to limit")
        core.encrypt(
            ctx.src, ctx.out, ctx.opts.get("new_password") or "", ctx.opts.get("owner_password") or None,
            password=ctx.password, permissions=perms if limited else None,
        )
        ctx.notes.append(
            f"{ctx.out.name}: " + ("opens with its password" if ctx.opts.get("new_password") else "anyone can open it")
            + (f"; {filetools.describe(perms)}" if limited else "")
        )
    else:
        if not ctx.password:
            if not core.open_pdf(ctx.src).is_encrypted:
                raise UserError(f"{ctx.src.name} has no password or restrictions to remove")
            raise UserError("enter the PDF's current password")
        core.decrypt(ctx.src, ctx.out, ctx.password)


@_register_op("comments")
def _op_comments(ctx: FileOpContext):
    mode = ctx.opts.get("mode") or "summary"
    if mode == "import":
        if not ctx.extra_files.get("xfdf"):
            raise UserError("choose the comments file (.xfdf) to add")
        added, skipped = comments.import_xfdf(ctx.src, ctx.extra_files["xfdf"], ctx.out, ctx.password)
        ctx.notes.append(
            f"{ctx.src.name}: added {added} comment{'s' if added != 1 else ''}"
            + (f" (couldn't add: {', '.join(skipped)})" if skipped else "")
        )
        return
    if mode == "export":
        ctx.out = ctx.out.with_name(f"{ctx.src.stem}.xfdf")
        n = comments.export_xfdf(ctx.src, ctx.out, ctx.password)
    else:
        found = comments.filter_comments(
            comments.collect(ctx.src, ctx.password),
            author=(ctx.opts.get("author") or "").strip() or None,
            kind=(ctx.opts.get("kind") or "").strip() or None,
        )
        n = comments.count(found)
        if mode == "markdown":
            group_by = ctx.opts.get("group_by") or "page"
            if group_by not in comments.GROUP_MODES:
                raise UserError(f"unknown grouping {group_by!r}")
            ctx.out = ctx.out.with_name(f"{ctx.src.stem}_comments.md")
            comments.to_markdown(found, ctx.out, title=ctx.src.name, group_by=group_by)
        elif mode == "csv":
            ctx.out = ctx.out.with_name(f"{ctx.src.stem}_comments.csv")
            comments.to_csv(found, ctx.out)
        else:
            comments.summary_pdf(found, ctx.out, ctx.src.name)
    ctx.notes.append(f"{ctx.src.name}: {n} comment{'s' if n != 1 else ''}")


@_register_op("fill-many")
def _op_fill_many(ctx: FileOpContext):
    if not ctx.extra_files.get("data"):
        raise UserError("choose a spreadsheet or data file (.csv, .xlsx, .json)")
    made = forms.fill_many(
        ctx.src, ctx.extra_files["data"], ctx.out_dir / f"{ctx.src.stem}_filled",
        name_column=(ctx.opts.get("name_column") or "").strip() or None, password=ctx.password,
    )
    ctx.notes.append(f"{ctx.src.name}: filled {len(made)} cop{'y' if len(made) == 1 else 'ies'}")
    return made


@_register_op("attach", "labels", "repair")
def _op_file_tools(ctx: FileOpContext):
    if ctx.op == "attach":
        added, removed = filetools.attach(
            ctx.src, ctx.out, ctx.extra_files.get("attach[]") or [],
            remove=[n for n in (ctx.opts.get("remove") or "").split(",")],
            remove_all=_bool(ctx.opts.get("remove_all")), password=ctx.password,
        )
        now = [a["name"] for a in filetools.attachments(ctx.out)]
        ctx.notes.append(
            f"{ctx.src.name}: " + "; ".join(
                bit for bit in (f"attached {', '.join(added)}" if added else "",
                                f"removed {', '.join(removed)}" if removed else "") if bit
            ) + (f" (now attached: {', '.join(now)})" if now else " (no attached files now)")
        )
    elif ctx.op == "labels":
        if _bool(ctx.opts.get("clear")):
            labels = []
        elif (ctx.opts.get("custom") or "").strip():
            labels = filetools.parse_labels(ctx.opts["custom"])
        else:
            roman = _num(ctx.opts.get("roman"), int, 0)
            rest = (ctx.opts.get("style") or "1", ctx.opts.get("prefix") or "", _num(ctx.opts.get("start"), int, 1))
            labels = ([(1, "i", "", 1)] if roman else []) + [(roman + 1, *rest)]
            total = len(core.open_pdf(ctx.src, ctx.password).pages)
            labels = [lab for lab in labels if lab[0] <= total]
        filetools.set_page_labels(ctx.src, ctx.out, labels, ctx.password)
        shown = filetools.page_labels(ctx.out)
        ctx.notes.append(
            f"{ctx.src.name}: " + (
                "page labels removed" if not shown else
                "pages labelled " + ", ".join(shown[:6]) + ("…" if len(shown) > 6 else "")
            )
        )
    else:
        report = filetools.repair(ctx.src, ctx.out, linearize=_bool(ctx.opts.get("linearize", True)), password=ctx.password)
        fixed = len(report["warnings"])
        ctx.notes.append(
            f"{ctx.src.name}: " + (f"mended {fixed} problem{'s' if fixed != 1 else ''}" if fixed else "no damage found")
            + ("; optimized for fast web view" if report["linearized"] else "")
        )


@_register_op("split", "media", "to-images")
def _op_split_and_extract(ctx: FileOpContext):
    if ctx.op == "split":
        by = ctx.opts.get("by", "ranges")
        folder = ctx.out_dir / f"{ctx.src.stem}_split"
        if by == "bookmarks":
            return core.split(ctx.src, folder, bookmarks=_num(ctx.opts.get("level"), int, 1), password=ctx.password)
        if by == "size":
            mb = _num(ctx.opts.get("max_mb"), float, 10)
            if mb <= 0:
                raise UserError("the largest file size must be more than 0 MB")
            split_notes: list[str] = []
            files = core.split(ctx.src, folder, max_size=int(mb * 1_000_000), password=ctx.password, notes=split_notes)
            ctx.notes.extend(f"{ctx.src.name}: {note}" for note in split_notes)
            return files
        ranges = [r for r in re.split(r"[;\s]+", ctx.opts.get("ranges") or "") if r] if by == "ranges" else []
        return core.split(
            ctx.src, folder, every=None if ranges else _num(ctx.opts.get("every"), int, 1),
            ranges=ranges or None, password=ctx.password,
        )
    if ctx.op == "media":
        images = _bool(ctx.opts.get("images", True))
        attachments = _bool(ctx.opts.get("attachments", True))
        if not images and not attachments:
            raise UserError("choose pictures, attached files or both")
        found = core.extract_media(
            ctx.src, ctx.out_dir / f"{ctx.src.stem}_media", images, attachments,
            _num(ctx.opts.get("min_size"), int, 16), ctx.password,
        )
        ctx.notes.append(
            f"{ctx.src.name}: {len(found['images'])} picture{'s' if len(found['images']) != 1 else ''}, "
            f"{len(found['attachments'])} attached file{'s' if len(found['attachments']) != 1 else ''}"
        )
        can_run = [Path(p).name for p in found["attachments"] if risks.runnable(Path(p).name)]
        if can_run:
            ctx.notes.append(
                f"Careful: {', '.join(can_run[:5])}{'…' if len(can_run) > 5 else ''} can run on your computer. "
                f"Open {'it' if len(can_run) == 1 else 'them'} only if you trust who sent this PDF."
            )
        return found["images"] + found["attachments"]
    img_fmt = str(ctx.opts.get("format") or "png").strip().lower()
    if img_fmt == "jpeg":
        img_fmt = "jpg"
    if img_fmt not in ("png", "jpg", "webp", "tiff", "tif", "bmp"):
        raise UserError(f"unsupported image format {img_fmt!r}")
    return core.pdf_to_images(
        ctx.src, ctx.out_dir / f"{ctx.src.stem}_images",
        _num(ctx.opts.get("dpi"), int, 150), img_fmt, _pages(ctx.opts), ctx.password,
    )


@_register_op("pdf-to-cbz", "pdf-to-epub", "ebook-to-pdf")
def _op_ebooks_and_comics(ctx: FileOpContext):
    if ctx.op == "pdf-to-cbz":
        from pdfmanager import cbz

        ctx.out = ctx.out_dir / f"{ctx.src.stem}.cbz"
        manga_rtl = _bool(ctx.opts.get("manga_rtl"))
        res = cbz.pdf_to_cbz(
            ctx.src, ctx.out, password=ctx.password,
            dpi=_num(ctx.opts.get("dpi"), float, 150.0),
            image_format=ctx.opts.get("format") or "webp",
            quality=max(50, min(100, _num(ctx.opts.get("quality"), int, 88))),
            comic_info={"Title": ctx.src.stem, "Manga": "YesAndRightToLeft" if manga_rtl else "No"},
        )
        ctx.notes.append(f"{ctx.src.name}: exported {res['pages']} page(s) to CBZ ({res['format']}).")
    elif ctx.op == "pdf-to-epub":
        from pdfmanager import epub

        ctx.out = ctx.out_dir / f"{ctx.src.stem}.epub"
        res = epub.pdf_to_epub(
            ctx.src, ctx.out, password=ctx.password, pages=_pages(ctx.opts),
            title=(ctx.opts.get("title") or "").strip() or None,
            author=(ctx.opts.get("author") or "").strip() or None,
            language=(ctx.opts.get("language") or "en").strip() or "en",
            include_cover=_bool(ctx.opts.get("include_cover", True)),
            extract_images=_bool(ctx.opts.get("extract_images", True)),
            split_chapters=_bool(ctx.opts.get("split_chapters", True)),
        )
        ctx.notes.append(f"{ctx.src.name}: exported {res['chapters']} chapter(s), {res['images']} image(s) to EPUB 3.3.")
    else:
        from pdfmanager import ebooks

        stem = ebooks.book_stem(ctx.src.name) or ctx.src.stem
        preset = str(ctx.opts.get("preset") or "trade_6x9").strip().lower()
        ctx.out = ctx.out_dir / f"{stem}_{preset}.pdf"
        res = ebooks.ebook_to_pdf(
            ctx.src, ctx.out, preset=preset,
            font_family=str(ctx.opts.get("font_family") or "serif").strip().lower(),
            font_size=_num(ctx.opts.get("font_size"), float, 11.0),
            justify=_bool(ctx.opts.get("justify", True)),
            running_headers=_bool(ctx.opts.get("running_headers", True)),
            page_numbers=_bool(ctx.opts.get("page_numbers", True)),
            include_cover=_bool(ctx.opts.get("include_cover", True)),
        )
        ctx.notes.append(f"{ctx.src.name}: typeset {res['pages']} page(s) across {res['chapters']} chapter(s) ({preset}).")


@_register_op("text", "to-word", "to-excel", "quantities", "to-pptx", "to-html", "to-md", "from-office", "web")
def _op_office_and_exports(ctx: FileOpContext):
    if ctx.op == "text":
        ctx.out = ctx.out.with_suffix(".txt")
        if not core.extract_text(ctx.src, ctx.out, _pages(ctx.opts), ctx.password).strip():
            # Not an empty text file: said, and (with other files) left out.
            ctx.out.unlink()
            ctx.notes.append(
                f"{ctx.src.name} has no text to copy: its pages are pictures or drawings. "
                "If they are scans, Make searchable (OCR) reads the text first"
            )
            return []
    elif ctx.op == "to-word":
        ctx.out = ctx.out_dir / f"{ctx.src.stem}.docx"
        said = len(ctx.notes)
        _, engine = office.pdf_to_word(ctx.src, ctx.out, ctx.opts.get("engine") or "auto", ctx.password, notes=ctx.notes)
        if engine == "basic" and (ctx.opts.get("engine") or "auto") == "auto" and len(ctx.notes) == said:
            ctx.notes.append(f"{ctx.src.name} is a scan with recognised text, so its text was converted "
                             "without its layout.")
    elif ctx.op == "to-excel":
        return _to_excel(ctx.src, ctx.out_dir, ctx.opts, ctx.password, ctx.notes)
    elif ctx.op == "quantities":
        from pdfmanager import quantities

        found = quantities.schedule(ctx.src, ctx.password)
        ctx.notes.append(f"{ctx.src.name}: {quantities.said(found)}")
        if not found["items"]:
            return []
        if (ctx.opts.get("format") or "xlsx") == "csv":
            return [quantities.write_csv(found, ctx.out_dir / f"{ctx.src.stem} quantities.csv")]
        return [quantities.write_xlsx(found, ctx.out_dir / f"{ctx.src.stem} quantities.xlsx", ctx.src.name)]
    elif ctx.op == "to-pptx":
        from pdfmanager import slides

        mode = ctx.opts.get("mode") or "editable"
        if mode not in slides.MODES:
            raise UserError(f"unknown kind of slides {mode!r}")
        ctx.out = ctx.out_dir / f"{ctx.src.stem}.pptx"
        made = slides.pdf_to_pptx(ctx.src, ctx.out, ctx.password, _pages(ctx.opts), mode=mode)
        ctx.notes.append(f"{ctx.src.name}: {made['slides']} slide{'s' if made['slides'] != 1 else ''}")
    elif ctx.op == "to-html":
        from pdfmanager import webpage

        mode = ctx.opts.get("mode") or "flowing"
        if mode not in webpage.MODES:
            raise UserError(f"unknown layout {mode!r}")
        ctx.out = ctx.out_dir / f"{ctx.src.stem}.html"
        webpage.pdf_to_html(ctx.src, ctx.out, ctx.password, _pages(ctx.opts), mode=mode)
    elif ctx.op == "to-md":
        return _op_to_md(ctx)
    elif ctx.op == "from-office":
        ctx.out = ctx.out_dir / f"{ctx.src.stem}.pdf"
        _, program = office.office_to_pdf(ctx.src, ctx.out)
        ctx.notes.append(f"{ctx.src.name}: converted with {program}")
    else:
        ctx.out = ctx.out_dir / f"{ctx.src.stem}.pdf"
        _, program = office.html_to_pdf(ctx.src, ctx.out)
        ctx.notes.append(f"{ctx.src.name}: printed with {program}")


def _op_to_md(ctx: FileOpContext):
    from pdfmanager import markdown_export

    ctx.out = ctx.out_dir / f"{ctx.src.stem}.md"
    made = markdown_export.pdf_to_markdown(
        ctx.src, ctx.out, password=ctx.password, pages=_pages(ctx.opts),
        extract_images=_bool(ctx.opts.get("images")),
        page_breaks=_bool(ctx.opts.get("page_breaks")),
        front_matter=_bool(ctx.opts.get("front_matter")),
    )
    summary = f"{made['pages']} page{'s' if made['pages'] != 1 else ''}"
    if made["tables"]:
        summary += f", {made['tables']} table{'s' if made['tables'] != 1 else ''}"
    if made["images"]:
        summary += f", {made['images']} image{'s' if made['images'] != 1 else ''}"
    if made["textless"] and not made.get("images") and not ctx.out.read_text(encoding="utf-8").strip():
        ctx.out.unlink(missing_ok=True)
        ctx.notes.append(
            f"{ctx.src.name} has no text to export to Markdown: its pages are pictures or drawings. "
            "If they are scans, Make searchable (OCR) reads the text first"
        )
        return []
    ctx.notes.append(f"{ctx.src.name}: {summary}")
    if made.get("assets_dir") and made.get("images"):
        assets_dir = Path(made["assets_dir"])
        if assets_dir.is_dir():
            return [ctx.out, *(p for p in sorted(assets_dir.iterdir()) if p.is_file())]


@_register_op("translate", "manga-batch", "audiobook", "study", "kb-bundle")
def _op_translate_and_study(ctx: FileOpContext):
    if ctx.op == "translate":
        from pdfmanager import translate

        source_lang = ctx.opts.get("source_lang") or "auto"
        target_lang = ctx.opts.get("target_lang") or "es"
        mode = ctx.opts.get("mode") or "side-by-side"
        if mode not in translate.MODES:
            raise UserError(f"unknown translation layout {mode!r}")
        ext = ".txt" if mode == "text" else ".pdf"
        safe_lang = _safe_name(re.sub(r"[^A-Za-z0-9_-]+", "-", str(target_lang)).strip("-") or "out")
        ctx.out = ctx.out_dir / f"{ctx.src.stem}_{safe_lang}{ext}"
        made = translate.translate_pdf(
            ctx.src, ctx.out, source_lang, target_lang, mode=mode, password=ctx.password,
            pages=str(ctx.opts.get("pages") or "").strip() or None,
            auto_ocr=_bool(ctx.opts.get("auto_ocr", False)),
            manga_ai=_bool(ctx.opts.get("manga_ai", False)),
        )
        eff_src = made.get("src_lang") or source_lang
        src_note = f"auto→{eff_src}" if source_lang == "auto" else eff_src
        empty = int(made.get("empty_pages") or 0)
        extra = []
        if made.get("ocr_applied"):
            extra.append("OCR applied")
        if empty >= int(made.get("pages") or 0) and empty > 0:
            extra.append("no selectable text found — enable Auto-OCR or run Make searchable (OCR) first")
        elif empty > 0:
            extra.append(f"{empty} image-only page{'s' if empty != 1 else ''} kept as-is")
        extra_note = ("; " + "; ".join(extra)) if extra else ""
        ctx.notes.append(
            f"{ctx.src.name}: translated {made['pages']} page{'s' if made['pages'] != 1 else ''} "
            f"({src_note} → {target_lang}, {made['mode']}{extra_note})"
        )
    elif ctx.op == "manga-batch":
        from pdfmanager import cbz

        source_lang = ctx.opts.get("source_lang") or "ja"
        target_lang = ctx.opts.get("target_lang") or "en"
        export_format = (ctx.opts.get("export_format") or "cbz").strip().lower()
        res = cbz.translate_manga_batch(
            [ctx.src], ctx.out_dir, src_lang=source_lang, dst_lang=target_lang,
            export_format=export_format, manga_ai=_bool(ctx.opts.get("manga_ai", True)), password=ctx.password,
        )
        if res["failed"]:
            err = (res["chapters"][0].get("error") if res["chapters"] else None) or "translation failed"
            raise UserError(f"{ctx.src.name}: {err}")
        ctx.notes.append(
            f"{ctx.src.name}: translated {res['total_pages']} manga page{'s' if res['total_pages'] != 1 else ''} "
            f"({source_lang} → {target_lang}, .{res['export_format']})"
        )
        return [Path(p) for p in res["outputs"]]
    elif ctx.op == "audiobook":
        from pdfmanager import tts

        ctx.out = ctx.out_dir / f"{ctx.src.stem}.wav"
        res = tts.export_audiobook(
            ctx.src, ctx.out, pages=str(ctx.opts.get("pages") or "").strip() or None,
            voice=str(ctx.opts.get("voice") or "af_heart"), speed=_num(ctx.opts.get("speed"), float, 1.0), password=ctx.password,
        )
        ctx.notes.append(f"{ctx.src.name}: exported {res['pages']} page(s) ({res['duration_sec']}s audio, {res['backend']})")
    elif ctx.op == "study":
        from pdfmanager import study

        raw_fmt = str(ctx.opts.get("format") or "tsv").strip().lower()
        fmt = {"tsv": "tsv", "csv": "csv", "md": "md", "pdf": "pdf"}.get(raw_fmt, "tsv")
        ext = {"tsv": ".tsv", "csv": ".csv", "md": ".md", "pdf": ".pdf"}[fmt]
        ctx.out = ctx.out_dir / (ctx.src.stem + "_study" + ext)
        deck = study.export_study(
            ctx.src, ctx.out, fmt=fmt, pages=str(ctx.opts.get("pages") or "").strip() or None,
            password=ctx.password, max_cards=max(5, min(200, _num(ctx.opts.get("max_cards"), int, 40))),
            use_ai=_bool(ctx.opts.get("use_ai", False)),
        )
        ctx.notes.append(f"{ctx.src.name}: generated {len(deck['cards'])} study card(s) ({deck['highlights_used']} highlight(s), .{fmt})")
    else:
        from pdfmanager import markdown_export

        style = "notion" if str(ctx.opts.get("style") or "").lower() == "notion" else "obsidian"
        ctx.out = ctx.out_dir / f"{ctx.src.stem}_{style}_bundle.zip"
        st = markdown_export.export_knowledge_bundle(
            ctx.src, ctx.out, password=ctx.password, pages=str(ctx.opts.get("pages") or "").strip() or None,
            include_images=_bool(ctx.opts.get("include_images", True)),
            include_notes=_bool(ctx.opts.get("include_notes", True)), style=style,
        )
        ctx.notes.append(f"{ctx.src.name}: exported {style} bundle ({st.get('images', 0)} figure(s), {st.get('notes', 0)} note(s))")


@_register_op("to-dxf", "from-drawing", "sheet-sets")
def _op_cad_and_sheets(ctx: FileOpContext):
    if ctx.op == "to-dxf":
        from pdfmanager import dxf, pageranges

        ctx.out = ctx.out_dir / f"{ctx.src.stem}.dxf"
        pages = _pages(ctx.opts)
        if pages:
            total = len(core.open_pdf(ctx.src, ctx.password).pages)
            pages = [i + 1 for i in pageranges.parse_page_ranges(pages, total)]
        made = dxf.pdf_to_dxf(ctx.src, ctx.out, pages=pages, scale=(ctx.opts.get("scale") or "").strip() or None, password=ctx.password)
        ctx.notes.append(f"{ctx.src.name}: {made['entities']} entities ({made['units']})")
    elif ctx.op == "from-drawing":
        from pdfmanager import dxf

        ctx.out = ctx.out_dir / f"{ctx.src.stem}.pdf"
        made = dxf.drawing_to_pdf(
            ctx.src, ctx.out,
            layout=(ctx.opts.get("layout") or "Model").strip() or "Model",
            paper=(ctx.opts.get("paper") or "A3").strip() or "A3",
            scale=(ctx.opts.get("scale") or "fit").strip() or "fit",
            monochrome=_bool(ctx.opts.get("monochrome")),
        )
        ctx.notes.append(f"{ctx.src.name}: {len(made['layers'])} layers, {made['paper']}, {made['scale']}")
    else:
        from pdfmanager import sheetsets

        action = (ctx.opts.get("action") or "split").strip()
        if action == "split":
            made = sheetsets.split_sheets(ctx.src, ctx.out_dir, password=ctx.password)
            ctx.notes.append(f"{ctx.src.name}: split into {len(made)} sheet{'s' if len(made) != 1 else ''}")
            return [m["output"] for m in made]
        if action == "name":
            ctx.out = ctx.out_dir / f"{ctx.src.stem}_named.pdf"
            made = sheetsets.name_pages(ctx.src, ctx.out, password=ctx.password)
            ctx.notes.append(f"{ctx.src.name}: labelled {len(made['sheets'])} pages")
        elif action == "link":
            ctx.out = ctx.out_dir / f"{ctx.src.stem}_linked.pdf"
            made = sheetsets.link_sheets(ctx.src, ctx.out, password=ctx.password)
            ctx.notes.append(f"{ctx.src.name}: added {made['links']} cross-sheet link{'s' if made['links'] != 1 else ''}")
        else:
            raise UserError(f"unknown sheet-set action {action!r}")


# --------------------------------------------------------------------------
# Dispatch entrypoint
# --------------------------------------------------------------------------


def _run_file_op(op, src, out_dir, opts, password, extra_files, notes=None):
    """Run a single-input operation. Returns a list of output paths.
    Messages for the user (e.g. which pages were removed) go in ``notes``."""
    handler = FILE_OP_HANDLERS.get(op)
    if handler is None:
        raise UserError(f"unknown operation {op!r}")
    ctx = FileOpContext(
        op=op,
        src=src,
        out_dir=out_dir,
        out=out_dir / f"{src.stem}_{SUFFIX.get(op, op)}.pdf",
        opts=opts,
        password=password,
        extra_files=extra_files,
        notes=[] if notes is None else notes,
    )
    result = handler(ctx)
    return [ctx.out] if result is None else result


def _form_op(src, out, fields, opts, password, notes, name, edited):
    """Add the drawn (and found) fields to ``src``. ``edited``: ``src`` is
    the file with its own fields already changed, which is a result even
    with nothing to add."""
    if _bool(opts.get("detect")):
        found = formdetect.detect(src, password)
        drawn = [(f["page"], f["rect"]) for f in fields]
        fields = fields + [{**f, "page": page} for page, items in found.items() for f in items
                           if not any(p == page and formdetect.overlap(f["rect"], r) > 0.3
                                      for p, r in drawn)]
    if not fields:
        if edited:
            shutil.copyfile(src, out)
            return
        raise UserError("no fields: use Find fields, or drag where people should type, "
                        "tick or sign" if not _bool(opts.get("detect")) else
                        "no fields were found in this file: it needs lines, boxes or tick "
                        "boxes to fill in (draw the fields instead)")
    if _bool(opts.get("required")):
        fields = [{**f, "required": f.get("type") in ("text", "multiline")} for f in fields]
    names = forms.add_fields(src, out, fields, border=_bool(opts.get("border")),
                             font_size=_num(opts.get("font_size"), float, 0),
                             password=password)
    notes.append(f"{name}: added {len(names)} field{'s' if len(names) != 1 else ''} "
                 f"({', '.join(names[:8])}{'…' if len(names) > 8 else ''})")


def _sign_cert_op(src, out, opts, password, extra_files):
    """The Sign with a digital ID tool on one PDF."""
    pfx = extra_files.get("pfx")
    if not pfx:
        raise UserError("choose your digital ID: a .pfx or .p12 file")
    page = box = None
    if (opts.get("appearance") or "visible") == "visible":
        page, box = certsign.place(src, opts.get("page") or "last",
                                   opts.get("position") or "bottom-right",
                                   opts.get("size") or "medium", password)
    return certsign.sign(src, out, pfx, opts.get("pfx_password") or None, page=page, box=box,
                         reason=(opts.get("reason") or "").strip() or None,
                         location=(opts.get("location") or "").strip() or None,
                         timestamp_url=(opts.get("timestamp_url") or "").strip() or None,
                         password=password,
                         pades_level=(opts.get("pades_level") or "B-B").strip(),
                         certify=(opts.get("certify") or "").strip() or None,
                         lock_fields=(opts.get("lock_fields") or "").strip() or None)


def _to_excel(src, out_dir, opts, password, notes):
    """PDF → Excel: a workbook, or a CSV file per table (in a folder, so the
    download is a ZIP). A file without tables gets a note instead of
    stopping the other files of the batch."""
    from pdfmanager import tables

    layout = opts.get("layout") or "sheet-per-table"
    if layout not in tables.LAYOUTS:
        raise UserError(f"unknown layout {layout!r}")
    auto_ocr = _bool(opts.get("auto_ocr", True))
    try:
        if (opts.get("format") or "xlsx") == "csv":
            made = tables.to_csv(src, out_dir / f"{src.stem}_tables", password, _pages(opts),
                                 auto_ocr=auto_ocr)
            outputs = made["files"]
        else:
            made = tables.to_excel(src, out_dir / f"{src.stem}.xlsx", password, _pages(opts),
                                   mode=layout, auto_ocr=auto_ocr)
            outputs = [made["output"]]
    except tables.NoTablesFound as exc:
        notes.append(f"{src.name}: {exc}")
        return []
    notes.append(f"{src.name}: {made['tables']} table{'s' if made['tables'] != 1 else ''}")
    return outputs


def _redact_request(opts):
    """(terms, patterns, boxes) from the Redact tool's options. Boxes come
    from the page editor as {"1": [[x0, y0, x1, y1], ...]} (1-based pages)."""
    terms = [t.strip() for t in re.split(r"[,;\n]", opts.get("terms") or "") if t.strip()]
    patterns = [redact.PRESETS[k] for k in redact.PRESETS if _bool(opts.get(k))]
    custom_rx = (opts.get("regex") or "").strip()
    if custom_rx:
        patterns.append(custom_rx)
    try:
        raw = json.loads(opts.get("boxes") or "{}")
        boxes = {int(page) - 1: [tuple(float(v) for v in box) for box in found]
                 for page, found in raw.items() if found}
    except (ValueError, TypeError, AttributeError):
        raise UserError("the boxes drawn on the pages are damaged; draw them again") from None
    return terms, patterns, boxes


# -- true redaction --
def _redact_extra(report):
    """What the notes add to "blacked out N areas": pages that became
    pictures although the content was to be removed, bookmarks, and pages
    in the file that nobody sees."""
    pictures = getattr(report, "pictures", {})
    bits = []
    if pictures:
        reasons = sorted(set(pictures.values()))
        bits.append(f"page{'s' if len(pictures) != 1 else ''} {_pages_list(list(pictures))} "
                    f"became {'a picture' if len(pictures) == 1 else 'pictures'} "
                    f"({'; '.join(reasons)})")
    if getattr(report, "bookmarks", 0):
        n = report.bookmarks
        bits.append(f"blacked out the words in {n} bookmark{'s' if n != 1 else ''}")
    if getattr(report, "unseen", 0):
        n = report.unseen
        bits.append(f"left out {n} page{'s' if n != 1 else ''} in the file that no reader shows")
    return "".join("; " + b for b in bits)


def _redact_boxes(raw):
    """{0-based page: [(x0, y0, x1, y1)]} from {"1": [[x0, y0, x1, y1]]}."""
    try:
        raw = json.loads(raw or "{}")
        boxes = {int(page) - 1: [tuple(float(v) for v in box) for box in found]
                 for page, found in raw.items() if found}
    except (ValueError, TypeError, AttributeError):
        raise UserError("the boxes drawn on the pages are damaged; draw them again") from None
    if any(len(box) != 4 for found in boxes.values() for box in found):
        raise UserError("the boxes drawn on the pages are damaged; draw them again")
    return boxes
# -- end of true redaction --


def _pages_list(numbers):
    return ", ".join(map(str, numbers)) if len(numbers) <= 12 else f"{len(numbers)} pages"


def _clean_note(name, report):
    removed, rotated = report["removed"], report["rotated"]
    bits = []
    if removed:
        bits.append(f"removed blank page{'s' if len(removed) > 1 else ''} {_pages_list(removed)}")
    if rotated:
        bits.append(f"turned page{'s' if len(rotated) > 1 else ''} {_pages_list(list(rotated))}")
    return f"{name}: " + ("; ".join(bits) if bits else "nothing needed changing")
