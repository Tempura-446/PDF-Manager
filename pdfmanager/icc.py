# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Colour profiles inside a PDF: what one says it is, and one of version 4
(those of phone pictures and Mac screenshots, "Display P3") said in version 2,
the only one PDF/A-1 allows."""

import struct

STEPS = 1024  # of a tone curve written as a table


def about(data):
    """(version, kind of device, colour space) of a profile, or None when it isn't one."""
    if len(data) < 132 or data[36:40] != b"acsp":
        return None
    return data[8], data[12:16].decode("latin-1").strip(), data[16:20].decode("latin-1").strip()


def version_2(data):
    """A version 4 profile that consists of primaries and tone curves as a
    version 2 one for the same colours; None for one with tables of colours."""
    count = struct.unpack(">I", data[128:132])[0]
    tags = {}
    for at in range(132, 132 + 12 * min(count, 100), 12):
        name, start, size = struct.unpack(">4sII", data[at:at + 12])
        tags[name] = data[start:start + size]
    space = data[16:20]
    needed = {b"RGB ": {b"rXYZ", b"gXYZ", b"bXYZ", b"rTRC", b"gTRC", b"bTRC"}, b"GRAY": {b"kTRC"}}.get(space)
    if data[12:16] not in (b"mntr", b"scnr", b"prtr") or needed is None or not needed <= set(tags) \
            or any(name[:3] in (b"A2B", b"B2A", b"D2B", b"B2D") for name in tags):
        return None
    title = _text(tags.get(b"desc", b"")) or "Colour profile"
    ascii_title = title.encode("ascii", "replace")[:200]
    new = {b"desc": b"desc" + bytes(4) + struct.pack(">I", len(ascii_title) + 1) + ascii_title + b"\0" + bytes(78),
           b"cprt": b"text" + bytes(4) + _text(tags.get(b"cprt", b"")).encode("ascii", "replace") + b"\0",
           b"wtpt": tags.get(b"wtpt", b"XYZ " + bytes(4) + data[68:80])}
    if b"chad" in tags:
        new[b"chad"] = tags[b"chad"]
    for name in sorted(needed):
        new[name] = _curve(tags[name]) if name.endswith(b"TRC") else tags[name]
        if new[name] is None:
            return None
    table, body, placed, start = b"", b"", {}, 132 + 12 * len(new)
    for name, value in new.items():
        if value not in placed:  # (equal curves share one table)
            placed[value] = start + len(body)
            body += value + bytes(-len(value) % 4)
        table += name + struct.pack(">II", placed[value], len(value))
    header = bytearray(data[:128])
    header[0:4] = struct.pack(">I", start + len(body))
    header[8:12] = bytes([2, 0x40, 0, 0])
    header[84:100] = bytes(16)  # the checksum, which version 2 doesn't have
    return bytes(header) + struct.pack(">I", len(new)) + table + body


def _text(value):
    if value[:4] == b"mluc" and len(value) >= 28:
        size, start = struct.unpack(">II", value[20:28])
        return value[start:start + size].decode("utf-16-be", "replace").strip("\0 ")
    if value[:4] == b"desc" and len(value) >= 12:
        return value[12:12 + struct.unpack(">I", value[8:12])[0]].decode("latin-1").strip("\0 ")
    return value[8:].decode("latin-1").strip("\0 ") if value[:4] == b"text" else ""


def _curve(value):
    """A tone curve as version 2 has it; a formula becomes a table."""
    if value[:4] == b"curv":
        return value
    lengths = {0: 1, 1: 3, 2: 4, 3: 5, 4: 7}
    kind = struct.unpack(">H", value[8:10])[0] if value[:4] == b"para" and len(value) >= 12 else None
    if kind not in lengths or len(value) < 12 + 4 * lengths[kind]:
        return None
    g, a, b, c, d, e, f = [n / 65536 for n in struct.unpack(f">{lengths[kind]}i", value[12:12 + 4 * lengths[kind]])] \
        + [0] * (7 - lengths[kind])

    def light(x):
        if kind == 0:
            return x ** g
        if kind in (1, 2):  # (in 2, c is added on both sides)
            return (a * x + b) ** g + c if a and x >= -b / a else c
        return (a * x + b) ** g + e if x >= d else c * x + f

    steps = [round(65535 * min(1, max(0, light(i / (STEPS - 1))))) for i in range(STEPS)]
    return b"curv" + bytes(4) + struct.pack(f">I{STEPS}H", STEPS, *steps)
