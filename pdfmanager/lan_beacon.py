# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Zero-config local Wi-Fi discovery responder for ZPDF Desktop <-> Android Companion.

When ZPDF Desktop runs in opt-in LAN Companion mode (``lan=True``), this tiny
background UDP responder listens on port 48765 and replies to ``ZPDF_DISCOVER_V1``
broadcast probes with the desktop's hostname, LAN IP, HTTP port, and version.
It never transmits the session auth token over unencrypted UDP.
"""

from __future__ import annotations

import json
import logging
import socket
import threading

from pdfmanager import __version__

DISCOVERY_PORT = 48765
PROBE_MAGIC = b"ZPDF_DISCOVER_V1"
_LOG = logging.getLogger("zpdf.lan_beacon")


class LanDiscoveryBeacon:
    """Daemon UDP responder so ZPDF Android discovers ZPDF Desktop on Wi-Fi in <500ms."""

    def __init__(self, http_port: int, lan_ip: str = "", port: int = DISCOVERY_PORT):
        self.http_port = int(http_port)
        self.lan_ip = str(lan_ip or "")
        self.port = int(port)
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def payload_bytes(self) -> bytes:
        return json.dumps(
            {
                "service": "zpdf",
                "name": socket.gethostname() or "ZPDF Desktop",
                "ip": self.lan_ip,
                "port": self.http_port,
                "version": __version__,
            },
            separators=(",", ":"),
        ).encode("utf-8")

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(0.5)
            sock.bind(("", self.port))
            self._sock = sock
        except OSError as exc:
            _LOG.debug("lan_beacon bind(%d) skipped: %s", self.port, exc)
            return False

        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="zpdf-lan-beacon",
            daemon=True,
        )
        self._thread.start()
        return True

    def _loop(self) -> None:
        sock = self._sock
        if sock is None:
            return
        reply = self.payload_bytes()
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.strip() == PROBE_MAGIC:
                try:
                    sock.sendto(reply, addr)
                except OSError:
                    continue

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
