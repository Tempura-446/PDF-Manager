# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The network addresses that go with this computer's own name."""

from __future__ import annotations

import socket
import threading

_lock = threading.Lock()
_asking: threading.Thread | None = None


def addresses(wait: float = 1.0) -> list[str]:
    """The IPv4 addresses the system knows for this computer's name, or [].

    Usually that's there at once. But where nobody on the network knows the
    name, some systems (Macs above all) look for it for half a minute, so
    this waits only ``wait`` seconds, and not at all while an earlier
    question is still open."""
    global _asking
    found: list[str] = []

    def ask() -> None:
        try:
            found.extend([str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)])
        except (OSError, UnicodeError):
            pass

    with _lock:
        if _asking is not None and _asking.is_alive():
            return []
        _asking = threading.Thread(target=ask, name="own-name", daemon=True)
        _asking.start()
        _asking.join(wait)
        return [] if _asking.is_alive() else found
