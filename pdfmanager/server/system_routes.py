# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""System, companion discovery, update, settings, stamps, folder, and job-wrapper HTTP route handlers."""

import json
import os
import socket
import threading
import urllib.parse
from http import HTTPStatus
from pathlib import Path

from pdfmanager import __version__, applog, filefacts, privacy, update
from pdfmanager.server.common import (
    _json_object, EXPECTED_ERRORS, MAX_UPLOAD, UserError, _bool, _page_csp, _parse_multipart,
    _thread_stacks, gui_hook, lazy_module,
)
from pdfmanager.server.operations import OPERATIONS, preview_operation, run_folder_operation
from pdfmanager.server.scan_watch_routes import _settings_for_page, _shell_menu_available

certcrypt = lazy_module("pdfmanager.certcrypt")
protection = lazy_module("pdfmanager.protection")
recipes = lazy_module("pdfmanager.recipes")


class SystemRoutesMixin:
    """Route handlers and adapters decoupling Handler dispatch from subsystem processing."""

    # -- Shared GET / POST helpers -----------------------------------------

    def _query_params(self):
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _drain_small_body(self):
        try:
            unread = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            unread = 0
        if 0 < unread <= 1_000_000:
            self.rfile.read(unread)

    def _read_post_body(self, max_bytes=MAX_UPLOAD):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._error(HTTPStatus.BAD_REQUEST, "invalid Content-Length")
            return None
        if length < 0:
            self._error(HTTPStatus.BAD_REQUEST, "invalid Content-Length")
            return None
        if length > max_bytes:
            self._error(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                f"upload too large ({max_bytes // 2**20} MB max)" if max_bytes >= 2**20 else "too large",
            )
            return None
        return self.rfile.read(length)

    # -- GET endpoint handlers ---------------------------------------------

    def _get_operations(self):
        return self._send(HTTPStatus.OK, {"operations": OPERATIONS, "version": __version__})

    def _get_recipes(self):
        rec_mod = gui_hook("recipes", recipes)
        return self._send(
            HTTPStatus.OK,
            {"recipes": list(rec_mod.load_all().values()), "step_ops": list(rec_mod.STEP_OPS)},
        )

    def _get_job(self, rest):
        return self._job(f"/api/job/{rest}", "GET")

    def _get_facts(self, file_id):
        target = self.opened.get(file_id) if self.opened is not None else None
        if target is None or not target.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "that file is no longer available")
        facts_mod = gui_hook("filefacts", filefacts)
        found = facts_mod.remembered(target)
        made_by = self._query_params().get("made_by", [None])[0]
        return self._send(HTTPStatus.OK, {**found, "suggestions": facts_mod.suggestions(found, made_by)})

    def _get_companion_payload(self):
        port = self.app_server.phones_port() if self.app_server else self.server.server_address[1]
        lan_on = bool(getattr(self, "lan_enabled", False))
        # Never reflect an untrusted Host header into pairing URLs / QR codes.
        detect_ip = gui_hook("_detect_lan_ip", lambda: None)
        lan_ip = detect_ip() if lan_on else ""
        if not lan_ip:
            port = self.server.server_address[1]
        host = f"{lan_ip}:{port}" if lan_ip else f"127.0.0.1:{port}"
        pc_name = socket.gethostname().strip() or "ZPDF Desktop"
        name_q = urllib.parse.quote(pc_name, safe="")
        mobile_drop_url = f"http://{host}/mobile-drop#token={self.token}&name={name_q}"
        return {
            "lan_enabled": lan_on,
            "on_network": bool(lan_ip),
            "name": pc_name,
            "url": f"http://{host}/#token={self.token}",
            "mobile_drop_url": mobile_drop_url,
            "qr_url": "/api/companion/qr",
            "version": __version__,
            "pwa_manifest": "/manifest.webmanifest",
        }

    def _post_companion_allow(self, body):
        """Turn "Allow phones on this Wi-Fi" on or off (only from this computer:
        not among the addresses a phone may use)."""
        try:
            self.app_server.allow_phones(bool(_json_object(body).get("on")))
        except OSError as exc:
            raise UserError(f"phones can't be allowed: this computer won't let ZPDF be reached on the network ({exc.strerror or exc})") from None
        return self._send(HTTPStatus.OK, self._get_companion_payload())

    def _get_companion_info(self):
        return self._send(HTTPStatus.OK, self._get_companion_payload())

    def _get_companion_qr(self):
        from pdfmanager import qrcode_svg

        payload = self._get_companion_payload()
        svg = qrcode_svg.make_qr_svg(payload["mobile_drop_url"])
        return self._send(HTTPStatus.OK, svg.encode("utf-8"), "image/svg+xml; charset=utf-8", {"Cache-Control": "no-store"})

    def _get_scan(self, what):
        try:
            return self._scan_get(what)
        except EXPECTED_ERRORS as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    def _get_watch_news(self):
        query = urllib.parse.parse_qs(self.path.partition("?")[2])
        try:
            after = int(query.get("after", ["0"])[0])
        except ValueError:
            after = 0
        news, last = self.watcher.news_after(after)
        # A result can be opened in the reader from its toast.
        news = [
            {**item, "id": self.opened.add(item["result"]) if item["result"] and Path(item["result"]).is_file() else None}
            for item in news
        ]
        return self._send(HTTPStatus.OK, {"news": news, "last": last})

    def _get_shellmenu(self):
        from pdfmanager import winsetup

        available = gui_hook("_shell_menu_available", _shell_menu_available)()
        return self._send(HTTPStatus.OK, {"available": available, "on": available and winsetup.context_menu_registered()})

    def _get_settings(self):
        fn = gui_hook("_settings_for_page", _settings_for_page)
        return self._send(HTTPStatus.OK, fn(type(self).instance_mode))

    def _get_models_status(self):
        from pdfmanager import models_manager

        return self._send(HTTPStatus.OK, {"models": models_manager.list_models()})

    def _get_library_list(self):
        qs = self._query_params()
        q = qs.get("q", [""])[0]
        tag = qs.get("tag", [""])[0]
        fav = qs.get("favorite", [""])[0].lower() in ("1", "true", "yes")
        fmt = qs.get("fmt", [""])[0]
        status = qs.get("status", [""])[0]
        sort = qs.get("sort", ["natural"])[0]
        return self._library_list(query=q, tag=tag, favorite_only=fav, fmt=fmt, status=status, sort=sort)

    def _get_library_progress(self):
        fid = self._query_params().get("file_id", [""])[0]
        return self._library_progress_get(file_id=fid)

    def _get_library_search(self):
        qs = self._query_params()
        return self._library_search(query=qs.get("q", [""])[0], limit=qs.get("limit", ["50"])[0])

    def _get_ebook_annotations(self):
        bid = self._query_params().get("book_id", [""])[0]
        return self._ebook_annotations_get(bid)

    def _get_turbo_render_page(self):
        qs = self._query_params()
        return self._turbo_render_page(
            file_id=qs.get("id", [""])[0],
            page=qs.get("page", ["1"])[0],
            dpi=qs.get("dpi", ["144"])[0],
            fmt=qs.get("fmt", ["webp"])[0],
            rotation=qs.get("rotation", ["0"])[0],
            prefetch=qs.get("prefetch", ["1"])[0],
            clip=qs.get("clip", [""])[0],
        )

    def _get_turbo_render_text(self):
        qs = self._query_params()
        return self._turbo_render_text(
            file_id=qs.get("id", [""])[0],
            page=qs.get("page", ["1"])[0],
            q=qs.get("q", [""])[0],
            rotation=qs.get("rotation", ["0"])[0],
        )

    def _get_turbo_render_find(self):
        qs = self._query_params()
        return self._turbo_render_find(
            file_id=qs.get("id", [""])[0],
            page=qs.get("page", ["1"])[0],
            q=qs.get("q", [""])[0],
            direction=qs.get("dir", ["1"])[0],
        )

    def _get_stamps(self):
        from pdfmanager import stamps

        return self._send(HTTPStatus.OK, {"stamps": stamps.saved(), "most": stamps.MOST})

    def _get_update(self):
        upd = gui_hook("update", update)
        return self._send(HTTPStatus.OK, {**upd.check(), "can_restart": self._can_restart()})

    def _get_diagnostics(self):
        log_mod = gui_hook("applog", applog)
        return self._send(HTTPStatus.OK, log_mod.diagnostics(), "text/plain; charset=utf-8")

    def _get_health(self):
        from pdfmanager import doctor

        return self._send(HTTPStatus.OK, doctor.health_report())

    def _get_licence(self):
        from pdfmanager import notices

        return self._send(HTTPStatus.OK, notices.licence_text(), "text/plain; charset=utf-8")

    def _get_notices(self):
        from pdfmanager import notices

        return self._send(HTTPStatus.OK, notices.third_party_notices(), "text/plain; charset=utf-8")

    def _get_audit(self):
        from pdfmanager import auditlog

        return self._send(
            HTTPStatus.OK,
            {"entries": auditlog.read_entries(limit=100), "integrity": auditlog.verify_chain()},
        )

    def _get_policy(self):
        from pdfmanager import policy

        return self._send(HTTPStatus.OK, {"policies": policy.snapshot()})

    def _get_debug_stacks(self):
        if not os.environ.get("PDFM_LOG"):
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        return self._send(HTTPStatus.OK, _thread_stacks(), "text/plain; charset=utf-8")

    def _serve_root_page(self):
        loader = gui_hook("_load_gui_html", lambda: "")
        return self._send(
            HTTPStatus.OK,
            loader(),
            "text/html; charset=utf-8",
            {"Content-Security-Policy": _page_csp(self.allow_eval), "X-Frame-Options": "DENY"},
        )

    # -- POST endpoint handlers --------------------------------------------

    def _post_ping(self, _body):
        return self._send(HTTPStatus.OK, {"ok": True})

    def _post_preview(self, body):
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        op = fields.pop("op", "")
        password = fields.pop("password", "") or None
        preview_fn = gui_hook("preview_operation", preview_operation)
        png = preview_fn(op, uploads[0][2], uploads[0][1], fields, password)
        return self._send(HTTPStatus.OK, png, "image/png")

    def _post_layers_save(self, body):
        return self._layers_change("save", body)

    def _post_layers_flatten(self, body):
        return self._layers_change("flatten", body)

    def _post_unsave(self, body):
        return self._unsave(_json_object(body))

    def _post_reveal(self, body):
        return self._reveal(_json_object(body))

    def _post_password_strength(self, body):
        data = _json_object(body)
        prot_mod = gui_hook("protection", protection)
        return self._send(HTTPStatus.OK, prot_mod.strength(str(data.get("password") or "")[:500]))

    def _post_library_index_rebuild(self, _body):
        return self._library_index_rebuild()

    def _post_comments_summary(self, body):
        return self._comments("summary", body)

    def _post_comments_markdown(self, body):
        return self._comments("markdown", body)

    def _post_comments_export(self, body):
        return self._comments("export", body)

    def _post_comments_import(self, body):
        return self._comments("import", body)

    def _post_models_download(self, body):
        from pdfmanager import models_manager

        pack_id = str(_json_object(body).get("id") or "").strip()
        return self._job_or_now(lambda: {"json": models_manager.download_model(pack_id)})

    def _post_models_delete(self, body):
        from pdfmanager import models_manager

        pack_id = str(_json_object(body).get("id") or "").strip()
        return self._send(HTTPStatus.OK, models_manager.delete_model(pack_id))

    def _post_stamps(self, body):
        from pdfmanager import stamps

        return self._send(HTTPStatus.OK, {"stamps": stamps.save(_json_object(body).get("stamps")), "most": stamps.MOST})

    def _post_quit(self, _body):
        behind = type(self).background
        if behind is None:
            raise UserError("close the window to quit ZPDF")
        threading.Timer(0.4, behind.quit).start()
        return self._send(HTTPStatus.OK, {"quitting": True})

    def _post_history_clear(self, _body):
        priv_mod = gui_hook("privacy", privacy)
        settings_fn = gui_hook("_settings_for_page", _settings_for_page)
        return self._send(HTTPStatus.OK, {"cleared": priv_mod.clear_history(), **settings_fn(type(self).instance_mode)})

    def _post_watch_add(self, body):
        data = _json_object(body)
        do = {"recipe": data["recipe"]} if data.get("recipe") else {"tool": data.get("tool")}
        self.watcher.add(
            data.get("folder"), do, data.get("results") or "done",
            data.get("originals") or "keep", images=_bool(data.get("images")),
            batch=_bool(data.get("batch")), auto_file=_bool(data.get("auto_file")),
        )
        return self._watch_list()

    def _post_watch_pause(self, body):
        data = _json_object(body)
        self.watcher.set_paused(str(data.get("id")), data.get("paused"))
        return self._watch_list()

    def _post_watch_remove(self, body):
        data = _json_object(body)
        self.watcher.remove(str(data.get("id")))
        return self._watch_list()

    def _post_shellmenu(self, body):
        from pdfmanager import winsetup

        if not gui_hook("_shell_menu_available", _shell_menu_available)():
            raise UserError("the right-click menu is only for ZPDF installed on Windows with its installer")
        on = winsetup.set_context_menu(bool(_json_object(body).get("on")))
        return self._send(HTTPStatus.OK, {"available": True, "on": on})

    def _post_update_check(self, _body):
        upd = gui_hook("update", update)
        return self._send(HTTPStatus.OK, {**upd.check(force=True), "can_restart": self._can_restart()})

    def _post_update_install(self, _body):
        upd = gui_hook("update", update)

        def _install_job():
            notes = []
            return {"json": {"version": upd.install(notes=notes), "note": " ".join(notes)}}

        return self._job_or_now(_install_job)

    def _post_update_download_standalone(self, _body):
        upd = gui_hook("update", update)
        return self._job_or_now(lambda: {"json": upd.download_standalone_release()})

    def _post_update_restart(self, _body):
        return self._restart()

    def _post_recipes_save(self, body):
        rec_mod = gui_hook("recipes", recipes)
        data = _json_object(body)
        saved = rec_mod.save(data.get("name"), data.get("steps"))
        return self._send(HTTPStatus.OK, {"recipe": saved, "recipes": list(rec_mod.load_all().values())})

    def _post_recipes_delete(self, body):
        rec_mod = gui_hook("recipes", recipes)
        rec_mod.delete(_json_object(body).get("name"))
        return self._send(HTTPStatus.OK, {"recipes": list(rec_mod.load_all().values())})

    def _post_folder(self, body):
        data = _json_object(body)
        folder_fn = gui_hook("run_folder_operation", run_folder_operation)

        def folder_job():
            result = folder_fn(data.get("op"), data.get("options") or {}, bool(data.get("apply")))
            # Search results can be opened in the reader.
            for match in result.get("matches", []):
                match["id"] = self.opened.add(match["path"])
            return {"json": result}

        return self._job_or_now(folder_job)

    def _post_logs_open(self, _body):
        gui_hook("applog", applog).open_folder()
        return self._send(HTTPStatus.OK, {"ok": True})

    def _post_recent_forget(self, body):
        data = _json_object(body)
        recent_cls = gui_hook("RecentFiles", None)
        if recent_cls is None:
            from pdfmanager.server.common import RecentFiles as recent_cls
        removed = recent_cls.forget(data.get("path") if not data.get("all") else None)
        return self._send(HTTPStatus.OK, {"ok": True, "removed": removed})

    def _post_recent_failed(self, body):
        data = _json_object(body)
        target = self.opened.get(str(data.get("id", ""))) if self.opened is not None else None
        if target is None:
            raise UserError("that file is no longer available")
        # (A file protected for particular people isn't one that failed: it opens with a Digital ID.)
        if not certcrypt.is_for_people(target):
            recent_cls = gui_hook("RecentFiles", None)
            if recent_cls is None:
                from pdfmanager.server.common import RecentFiles as recent_cls
            recent_cls.failed(target)
        return self._send(HTTPStatus.OK, {"ok": True})

    def _post_recent_restore(self, body):
        items = _json_object(body).get("items")
        recent_cls = gui_hook("RecentFiles", None)
        if recent_cls is None:
            from pdfmanager.server.common import RecentFiles as recent_cls
        recent_cls.restore(items if isinstance(items, list) else [])
        return self._send(HTTPStatus.OK, {"ok": True})

    def _post_job(self, rest, _body):
        return self._job(f"/api/job/{rest}", "POST")
