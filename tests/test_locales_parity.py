# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Localization parity and format-specifier safety checks for Desktop & Android."""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP_LOCALES = ROOT / "pdfmanager" / "locales"
ANDROID_RES = ROOT / "mobile" / "android" / "app" / "src" / "main" / "res"

# Desktop JS/Python interpolation placeholders like {count}, {name}, {0}
_BRACE_PH = re.compile(r"\{([A-Za-z0-9_]+)\}")

# Java/Android Formatter placeholders like %s, %d, %.1f, %1$s, %2$d (excluding %%)
_JAVA_FMT = re.compile(r"%(?:(\d+)\$)?[-#+ 0,(]*(?:\d+)?(?:\.\d+)?([a-zA-Z])")


def _java_specs(text: str) -> list[tuple[int, str]]:
    """Extract normalized (position, conversion) tuples from an Android string."""
    cleaned = text.replace("%%", "")
    out: list[tuple[int, str]] = []
    implicit_pos = 0
    for m in _JAVA_FMT.finditer(cleaned):
        pos_s, conv = m.group(1), m.group(2)
        if pos_s is not None:
            pos = int(pos_s)
        else:
            implicit_pos += 1
            pos = implicit_pos
        out.append((pos, conv))
    return sorted(out)


def test_desktop_locale_keys_and_placeholders():
    en_path = DESKTOP_LOCALES / "en.json"
    en = json.loads(en_path.read_text(encoding="utf-8"))
    en_keys = set(en)
    locale_files = sorted(DESKTOP_LOCALES.glob("*.json"))
    assert len(locale_files) >= 5
    for path in locale_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert set(data) == en_keys, (
            f"{path.name}: missing={sorted(en_keys - set(data))}, "
            f"extra={sorted(set(data) - en_keys)}"
        )
        for key, en_val in en.items():
            val = data[key]
            assert isinstance(val, str) and val.strip(), f"{path.name}[{key!r}] is empty"
            en_ph = sorted(_BRACE_PH.findall(en_val))
            got_ph = sorted(_BRACE_PH.findall(val))
            assert got_ph == en_ph, (
                f"{path.name}[{key!r}] placeholders {got_ph} != en {en_ph}"
            )


def _android_strings(xml_path: Path) -> dict[str, str]:
    root = ET.parse(xml_path).getroot()
    out: dict[str, str] = {}
    for el in root.findall("string"):
        name = el.attrib.get("name")
        if name:
            out[name] = "".join(el.itertext())
    return out


def test_android_locale_keys_and_format_specifiers():
    base_path = ANDROID_RES / "values" / "strings.xml"
    assert base_path.is_file()
    base = _android_strings(base_path)
    base_keys = set(base)
    locale_files = sorted(ANDROID_RES.glob("values-*/strings.xml"))
    assert len(locale_files) >= 4
    for path in locale_files:
        data = _android_strings(path)
        assert set(data) == base_keys, (
            f"{path.parent.name}/strings.xml: missing={sorted(base_keys - set(data))}, "
            f"extra={sorted(set(data) - base_keys)}"
        )
        for key, en_val in base.items():
            val = data[key]
            assert val.strip(), f"{path.parent.name}/strings.xml[{key!r}] is empty"
            en_specs = _java_specs(en_val)
            got_specs = _java_specs(val)
            assert got_specs == en_specs, (
                f"{path.parent.name}/strings.xml[{key!r}] format specs "
                f"{got_specs} != en {en_specs} (en={en_val!r}, got={val!r})"
            )
