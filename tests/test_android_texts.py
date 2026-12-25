# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The Android app's texts: the same ones in every language, and none left in the code."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "mobile/android/app/src/main"
KOTLIN = {p.name: p.read_text(encoding="utf-8") for p in (MAIN / "java/com/tempura446/zpdf").glob("*.kt")}
LANGUAGES = {"en": "values", "de": "values-de", "es": "values-es", "fr": "values-fr", "zh-Hans": "values-b+zh+Hans"}


def texts(folder):
    out = {}
    for el in ET.parse(MAIN / "res" / folder / "strings.xml").getroot():
        if el.tag == "plurals":
            out[el.get("name")] = {item.get("quantity"): item.text for item in el}
        else:
            out[el.get("name")] = {"": el.text}
    return out


ALL = {tag: texts(folder) for tag, folder in LANGUAGES.items()}


def places(text):
    """What gets filled in: {'1$s', '2$d'}."""
    found = set(re.findall(r"%(\d\$[sd])", text))
    assert not re.sub(r"%\d\$[sd]|%%", "", text).count("%"), text
    return found


def test_every_language_has_every_text_with_the_same_places():
    english = ALL["en"]
    for tag, there in ALL.items():
        assert there.keys() == english.keys(), tag
        for name, forms in there.items():
            wanted = places(english[name].get("") or english[name]["other"])
            if "" not in forms:
                assert set(forms) == ({"other"} if tag == "zh-Hans" else {"one", "other"}), (tag, name)
            for quantity, text in forms.items():
                assert text and text.strip(), (tag, name)
                # "one page" may do without its number, but nothing may ask for more than there is
                assert places(text) == wanted or (quantity == "one" and places(text) <= wanted), (tag, name, text)


def test_a_percent_sign_is_doubled_only_where_something_is_filled_in():
    for tag, there in ALL.items():
        for name, forms in there.items():
            for text in forms.values():
                assert "%%" not in text or places(text), (tag, name)


def test_french_keeps_its_spaces_together():
    for name, forms in ALL["fr"].items():
        for text in forms.values():
            assert not re.search(r"[ ](?:[:;?!»]|%%)|«[ ]", text), (name, text)


def test_settings_and_android_offer_the_same_languages():
    offered = re.findall(r'^\s+"([\w-]+)" to "', KOTLIN["AppLook.kt"], re.M)
    config = re.findall(r'<locale android:name="([\w-]+)"', (MAIN / "res/xml/locales_config.xml").read_text(encoding="utf-8"))
    assert offered == config == list(LANGUAGES)
    manifest = (MAIN / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "@xml/locales_config" in manifest and "autoStoreLocales" in manifest


def test_every_text_is_used_and_none_is_missing():
    used = set(re.findall(r"R\.(?:string|plurals)\.(\w+)", "\n".join(KOTLIN.values())))
    assert used == ALL["en"].keys()


def test_no_words_are_fixed_in_the_code():
    """Whatever is shown comes from res/values; names such as "PDF" and "ZPDF" are the same everywhere."""
    shown = re.compile(
        r'(?:\btext = |\bhint = |contentDescription = |setText\(|setTitle\(|setMessage\(|Button\(|makeText\([^,"]+, )"((?:[^"\\]|\\.)*)"'
    )
    for name, code in KOTLIN.items():
        for text in shown.findall(code):
            words = re.sub(r"\$\{[^}]*\}|\$\w+|https?://\S+|ZPDF|PDF|TXT", "", text)
            assert not re.search(r"[A-Za-z]{2,}", words), (name, text)
