# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Zero-config local Wi-Fi discovery responder for ZPDF Desktop <-> Android Companion.

When ZPDF Desktop runs in opt-in LAN Companion mode (``lan=True``), this tiny
background UDP responder listens on port 48765 and replies to ``ZPDF_DISCOVER_V1``
broadcast probes with the desktop's hostname, LAN IP, HTTP port, and version.
It never transmits the session auth token over unencrypted UDP.
"""

from __future__ import annotations

from collections import deque
import ipaddress
import json
import logging
import socket
import threading
import time

from pdfmanager import __version__

DISCOVERY_PORT = 48765
PROBE_MAGIC = b"ZPDF_DISCOVER_V1"
_RATE_WINDOW_S = 1.0
_PER_IP_MAX_REPLIES = 3
_GLOBAL_MAX_REPLIES = 20
_MAX_TRACKED_IPS = 256
_LOG = logging.getLogger("zpdf.lan_beacon")


def _is_private_lan_ip(ip_str: str) -> bool:
    """Return True only for loopback, RFC-1918 private, or link-local IP addresses."""
    try:
        ip = ipaddress.ip_address((ip_str or "").strip())
    except ValueError:
        return False
    if ip.is_multicast or ip.is_unspecified:
        return False
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local)


class LanDiscoveryBeacon:
    """Daemon UDP responder so ZPDF Android discovers ZPDF Desktop on Wi-Fi in <500ms."""

    def __init__(self, http_port: int, lan_ip: str = "", port: int = DISCOVERY_PORT):
        self.http_port = int(http_port)
        self.lan_ip = str(lan_ip or "")
        self.port = int(port)
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._global_hits: deque[float] = deque()
        self._ip_hits: dict[str, deque[float]] = {}

    def _allow_reply(self, src_ip: str, now: float | None = None) -> bool:
        """Enforce private-LAN source IP and per-IP + global rate limits."""
        if not _is_private_lan_ip(src_ip):
            return False
        t = time.monotonic() if now is None else float(now)
        cutoff = t - _RATE_WINDOW_S
        while self._global_hits and self._global_hits[0] < cutoff:
            self._global_hits.popleft()
        if len(self._global_hits) >= _GLOBAL_MAX_REPLIES:
            return False
        if src_ip not in self._ip_hits and len(self._ip_hits) >= _MAX_TRACKED_IPS:
            # Evict stale entries first to prevent unbounded memory growth.
            stale = [k for k, dq in self._ip_hits.items() if not dq or dq[-1] < cutoff]
            for k in stale:
                self._ip_hits.pop(k, None)
            if len(self._ip_hits) >= _MAX_TRACKED_IPS:
                self._ip_hits.pop(next(iter(self._ip_hits)), None)
        bucket = self._ip_hits.setdefault(src_ip, deque())
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= _PER_IP_MAX_REPLIES:
            return False
        bucket.append(t)
        self._global_hits.append(t)
        return True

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
            except ConnectionResetError:
                # Windows raises WSAECONNRESET (10054) when an earlier UDP reply
                # hits a closed peer port; keep the beacon alive.
                continue
            except OSError as exc:
                if getattr(exc, "winerror", None) == 10054 or getattr(exc, "errno", None) == 10054:
                    continue
                break
            if data.strip() == PROBE_MAGIC and self._allow_reply(addr[0]):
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
