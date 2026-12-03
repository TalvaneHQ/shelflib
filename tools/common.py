"""Shared helpers for ShelfLib tooling: safe loading and text rules."""
from __future__ import annotations

import re
import tomllib
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_RECORD_BYTES = 16 * 1024


def load_config(root: Path = ROOT) -> dict:
    with open(root / "shelflib.toml", "rb") as fh:
        return tomllib.load(fh)


class SafeNoAliasLoader(yaml.SafeLoader):
    """yaml.SafeLoader that also refuses anchors/aliases and duplicate keys.

    SafeLoader already refuses to build Python objects, so no code can run. Refusing
    aliases blocks "billion laughs" style memory bombs, and refusing duplicate keys stops a
    record from hiding a second value for the same field.
    """

    def compose_node(self, parent, index):  # noqa: D401
        if self.check_event(yaml.events.AliasEvent):
            event = self.peek_event()
            raise yaml.constructor.ConstructorError(
                None, None, "YAML aliases (*name) are not allowed", event.start_mark
            )
        event = self.peek_event()
        if getattr(event, "anchor", None):
            raise yaml.constructor.ConstructorError(
                None, None, "YAML anchors (&name) are not allowed", event.start_mark
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def load_yaml(path: Path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=SafeNoAliasLoader)  # noqa: S506


# Characters that can make text look different from what it is (Trojan Source style),
# or break layouts and parsers in consuming apps.
_INVISIBLE = {
    "​", "‌", "‍", "‎", "‏",
    "‪", "‫", "‬", "‭", "‮",
    "⁠", "⁦", "⁧", "⁨", "⁩", "﻿",
}

# Patterns that mean something to a browser, a template engine or a spreadsheet.
_DANGEROUS = [
    (re.compile(r"[<>]"), "angle brackets are not allowed (no HTML)"),
    (re.compile(r"(?i)\b(javascript|vbscript|data)\s*:"), "script or data URLs are not allowed"),
    (re.compile(r"\{\{|\}\}|\{%|%\}|\$\{"), "template syntax is not allowed"),
    (re.compile(r"(?i)&#?[a-z0-9]+;"), "HTML entities are not allowed"),
]
# Leading characters that make spreadsheet apps treat a cell as a formula.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def text_problems(value: str) -> list[str]:
    """Return reasons why a piece of contributor text is unsafe. Empty list means OK."""
    problems = []
    if unicodedata.normalize("NFC", value) != value:
        problems.append("text must be Unicode NFC normalised")
    for ch in value:
        if ch in _INVISIBLE:
            problems.append(f"invisible or direction-changing character U+{ord(ch):04X}")
            break
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf", "Co", "Cs") and ch != "\n":
            problems.append(f"control or format character U+{ord(ch):04X}")
            break
    if "\n" in value:
        problems.append("line breaks are not allowed")
    if value != value.strip():
        problems.append("leading or trailing spaces")
    if value.startswith(_FORMULA_START):
        problems.append("text may not start with = + - @ (spreadsheet formula)")
    for pattern, reason in _DANGEROUS:
        if pattern.search(value):
            problems.append(reason)
    return problems


def iter_strings(obj, path=""):
    """Yield (path, string) for every string anywhere inside obj."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from iter_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_strings(v, f"{path}[{i}]")


def normalise_for_search(text: str) -> str:
    """Lowercase, strip accents, keep letters and digits. Must match the packages."""
    decomposed = unicodedata.normalize("NFKD", text)
    no_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = re.sub(r"[^0-9a-z]+", " ", no_marks.casefold())
    return " ".join(cleaned.split())


# ---------- barcodes ----------
GTIN_LENGTHS = {8: "EAN-8", 12: "UPC-A", 13: "EAN-13", 14: "GTIN-14"}


def gtin_check_digit_ok(code: str) -> bool:
    """GS1 mod-10 check: weights 3,1,3,1... from the right, excluding the check digit."""
    if not code.isascii() or not code.isdigit() or len(code) not in GTIN_LENGTHS:
        return False
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def gtin14(code: str) -> str:
    """The canonical 14-digit form. EAN-8, UPC-A and EAN-13 are left-padded with zeros."""
    return code.zfill(14)


def barcode_forms(code: str) -> list[str]:
    """Every form a scanner may report for this barcode: as printed, and zero-padded to 12,
    13 and 14 digits. A UPC-A, for example, is often read as 13 digits with a leading 0."""
    forms = {code}
    for length in (12, 13, 14):
        if len(code) <= length:
            forms.add(code.zfill(length))
    return sorted(forms, key=len)


# ---------- imported text ----------
def clean_text(value, limit: int = 160) -> str | None:
    """Make outside text safe to store. Same rules as `_clean` in shelflib/_online.py."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value)
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs") else c for c in text)
    text = re.sub(r"[<>]", "", text)
    text = " ".join(text.split()).lstrip("=+-@ ")
    return text[:limit].rstrip() or None


_SIZE_RE = re.compile(r"([0-9]+(?:[.,][0-9]+)?) ?(g|kg|ml|cl|l)", re.IGNORECASE)


def parse_size(text: str) -> dict | None:
    """Turn "500 ml" into {"amount": 500, "unit": "ml"}. Only one number and one unit."""
    m = _SIZE_RE.fullmatch(text) if isinstance(text, str) else None
    if not m:
        return None
    amount = float(m.group(1).replace(",", "."))
    if not 0 < amount <= 100000:
        return None
    if amount == int(amount):
        amount = int(amount)
    return {"amount": amount, "unit": m.group(2).lower()}
