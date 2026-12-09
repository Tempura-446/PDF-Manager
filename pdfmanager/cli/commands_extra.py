# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Enterprise, library, AI study, redline, audiobook, and translation CLI command handlers."""

import json
import sys
from pathlib import Path


def cmd_translate_manga_batch(a):
    from pdfmanager import cbz

    out_dir = a.output or str(Path(a.inputs[0]).resolve().parent / f"translated-{a.to_lang}")
    res = cbz.translate_manga_batch(
        a.inputs,
        out_dir,
        src_lang=a.from_lang,
        dst_lang=a.to_lang,
        export_format=a.format,
        manga_ai=not a.no_ai,
        password=a.password,
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"Translated {res['succeeded']}/{res['succeeded'] + res['failed']} chapter(s) "
            f"({res['total_pages']} pages) → {out_dir}"
        )
    return 0 if res["succeeded"] > 0 else 1


def cmd_library_search(a):
    from pdfmanager import bookshelf

    res = bookshelf.search_library(a.query, limit=a.limit)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for hit in res["results"]:
            print(f"{hit['stem']} ({hit['ext']} p.{hit['page']}): {hit['before']}{hit['match']}{hit['after']}")
        if not res["results"]:
            print(f"No matches found across {res['scanned_books']} book(s).")
    return 0


def cmd_library_ask(a):
    from pdfmanager import bookshelf

    res = bookshelf.ask_library(a.question, top_k=a.top_k, model=a.model)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(res["answer"])
        if res["citations"]:
            print("\nSources:")
            for c in res["citations"]:
                print(f"  [{c['num']}] {c['stem']} ({c['ext']} p.{c['page']})")
    return 0


def cmd_redline(a):
    from pdfmanager import redline

    report = redline.compute_redline(a.old, a.new, password=a.password)
    ai_text = redline.explain_redline_ai(report).get("explanation") if a.explain else None
    if a.output:
        out = Path(a.output)
        fmt = a.format or out.suffix.lstrip(".").lower() or "pdf"
        if fmt == "md":
            out.write_text(redline.export_redline_markdown(report, ai_summary=ai_text), encoding="utf-8")
        elif fmt == "html":
            out.write_text(redline.export_redline_html(report, ai_summary=ai_text), encoding="utf-8")
        else:
            redline.export_redline_pdf(report, out, ai_summary=ai_text)
    if a.json:
        payload = dict(report)
        if ai_text is not None:
            payload["ai_summary"] = ai_text
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        s = report["summary"]
        print(
            f"Redline: {s['total_changes']} change(s) "
            f"({s['modified']} modified, {s['added']} added, {s['removed']} removed, {s['material']} material)"
        )
        if ai_text:
            print("\n" + ai_text)
    return 0


def cmd_audiobook(a):
    from pdfmanager import tts

    out = Path(a.output) if a.output else Path(a.input).with_suffix(".wav")
    res = tts.export_audiobook(
        a.input,
        out,
        pages=a.pages,
        voice=a.voice,
        speed=a.speed,
        password=a.password,
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Exported {res['pages']} page(s) ({res['duration_sec']}s, {res['backend']}) → {res['output']}")
    return 0


def cmd_study(a):
    from pdfmanager import study

    fmt = (a.format or (Path(a.output).suffix.lstrip(".").lower() if a.output else "tsv") or "tsv").lower()
    if fmt not in ("tsv", "csv", "md", "pdf"):
        fmt = "tsv"
    out = Path(a.output) if a.output else Path(a.input).with_name(f"{Path(a.input).stem}_study.{fmt}")
    deck = study.export_study(
        a.input,
        out,
        fmt=fmt,
        pages=a.pages,
        password=a.password,
        max_cards=a.max_cards,
        use_ai=bool(a.ai),
    )
    if a.json:
        print(json.dumps({**deck, "output": str(out)}, indent=2, ensure_ascii=False))
    else:
        print(f"Generated {len(deck['cards'])} study card(s) ({deck['highlights_used']} highlight(s)) → {out}")
    return 0


def cmd_kb_bundle(a):
    from pdfmanager import markdown_export

    out = Path(a.output) if a.output else Path(a.input).with_name(f"{Path(a.input).stem}_{a.style}_bundle.zip")
    st = markdown_export.export_knowledge_bundle(
        a.input,
        out,
        password=a.password,
        pages=a.pages,
        include_images=not a.no_images,
        include_notes=not a.no_notes,
        style=a.style,
    )
    if a.json:
        print(json.dumps(st, indent=2, ensure_ascii=False))
    else:
        print(f"Exported {a.style} bundle ({st.get('images', 0)} figure(s), {st.get('notes', 0)} note(s)) → {out}")
    return 0


def cmd_receipts(a):
    from pdfmanager import receipts

    fmt = (a.format or (Path(a.output).suffix.lstrip(".").lower() if a.output else "xlsx") or "xlsx").lower()
    fmt = "csv" if fmt == "csv" else "xlsx"
    out = Path(a.output) if a.output else Path(f"receipts_ledger.{fmt}")
    res = receipts.export_receipts(
        a.inputs,
        out,
        fmt=fmt,
        password=a.password,
        use_ai=bool(a.ai),
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        totals_str = ", ".join(f"{cur} {amt:,.2f}" for cur, amt in res["totals_by_currency"].items()) or "no totals"
        print(f"Extracted {res['count']} receipt(s)/invoice(s) ({totals_str}) → {out}")
    return 0


def cmd_profile(a):
    from pdfmanager import secprofiles

    if a.profile_cmd == "list":
        for prof in secprofiles.list_profiles():
            kind = "built-in" if prof.get("builtin") else "custom"
            desc = prof.get("description") or ""
            print(f"{prof['name']} ({kind})" + (f" — {desc}" if desc else ""))
        return 0
    if a.profile_cmd == "apply":
        res = secprofiles.apply_profile(
            a.input,
            a.output,
            a.name,
            password=a.password,
            user_password=a.user_password,
            owner_password=a.owner_password,
        )
        print(f"-> {res['output']}  (profile {res['profile']}: {', '.join(res['steps']) or 'no changes'})")
        return 0
    if a.profile_cmd == "export":
        out = secprofiles.export_profile(a.name, a.output)
        print(f"-> {out}")
        return 0
    if a.profile_cmd == "import":
        prof = secprofiles.import_profile(a.file)
        print(f"imported security profile {prof['name']!r}")
        return 0
    return 1


def cmd_audit(a):
    from pdfmanager import auditlog

    if a.audit_cmd == "show":
        entries = auditlog.read_entries(action=a.action, limit=a.limit)
        if a.json:
            print(json.dumps(entries, indent=2, ensure_ascii=False))
        else:
            for e in entries:
                print(
                    f"{e.get('timestamp')}  {e.get('action')}  {e.get('status')}  "
                    f"{e.get('actor')}  {e.get('target') or '-'}"
                )
        return 0
    if a.audit_cmd == "verify":
        res = auditlog.verify_chain()
        if res["valid"]:
            print(f"audit log verified OK ({res['count']} entries)")
            return 0
        print(
            f"audit log integrity FAILED ({len(res['errors'])} error(s) in {res['count']} entries):",
            file=sys.stderr,
        )
        for err in res["errors"]:
            print(f"  line {err['line']}: {err['reason']}", file=sys.stderr)
        return 2
    if a.audit_cmd == "export":
        out = auditlog.export_entries(a.output, fmt=a.format, action=a.action)
        print(f"-> {out}")
        return 0
    return 1


def cmd_policy(a):
    from pdfmanager import policy

    snap = policy.snapshot()
    if a.json:
        print(json.dumps(snap, indent=2, ensure_ascii=False))
    else:
        for key, info in snap.items():
            lock_tag = " [locked]" if info["locked"] else ""
            print(f"{key}: {info['value']!r}{lock_tag}")
    return 0
