"""Opt-in lookup of barcodes ShelfLib does not know yet, in Open Food Facts and its sister
projects (Open Beauty Facts, Open Products Facts).

Nothing here runs unless your code calls lookup_online(). What comes back is NOT ShelfLib
data: it belongs to the Open Food Facts contributors, under the Open Database License
(ODbL), and product photos under CC BY-SA. If you show or store it, credit the source. Each
result carries the attribution text and links for that.

Safety, because the answer comes from outside:
- The barcode must be digits with a correct check digit before any request is made, so
  nothing the user typed can change the URL.
- Only three fixed HTTPS hosts are ever contacted. Redirects are refused.
- Answers are capped at 1 MB, parsed as JSON only, and only four fields are kept.
- Text is cleaned: control and invisible characters removed, angle brackets removed,
  spreadsheet-formula starts removed, length capped. Image links are kept only if they
  point at the projects' own image hosts over HTTPS.
"""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass

SOURCES = {
    "food": ("Open Food Facts", "world.openfoodfacts.org"),
    "beauty": ("Open Beauty Facts", "world.openbeautyfacts.org"),
    "products": ("Open Products Facts", "world.openproductsfacts.org"),
}
_IMAGE_HOSTS = {
    "images.openfoodfacts.org", "static.openfoodfacts.org",
    "images.openbeautyfacts.org", "static.openbeautyfacts.org",
    "images.openproductsfacts.org", "static.openproductsfacts.org",
}
_MAX_BYTES = 1_000_000
_FIELDS = "code,product_name,brands,quantity,image_front_url"


class OnlineLookupError(Exception):
    """No source could be reached (network down, timeout, unexpected answer)."""


@dataclass(frozen=True)
class OnlineProduct:
    barcode: str
    name: str
    brand: str | None
    quantity: str | None
    image_url: str | None
    source: str
    source_url: str
    license: str = "ODbL-1.0"
    image_license: str = "CC-BY-SA-3.0"

    @property
    def attribution(self) -> str:
        """Text to show wherever you display or store this result."""
        return f"Product data from {self.source} ({self.source_url}), available under the Open Database License."


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401
        raise OnlineLookupError("the source tried to redirect; refused")


_opener = urllib.request.build_opener(_NoRedirect)


def _clean(value, limit: int = 160) -> str | None:
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value)
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs") else c for c in text)
    text = re.sub(r"[<>]", "", text)
    text = " ".join(text.split()).lstrip("=+-@ ")
    return text[:limit] or None


def _image(value) -> str | None:
    if not isinstance(value, str) or len(value) > 400:
        return None
    m = re.fullmatch(r"https://([a-z0-9.-]+)/[A-Za-z0-9/._-]+\.(?:jpg|jpeg|png|webp)", value)
    return value if m and m.group(1) in _IMAGE_HOSTS else None


def _check_digit_ok(code: str) -> bool:
    digits = [int(c) for c in code]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    return (10 - total % 10) % 10 == digits[-1]


def lookup_online(barcode: str, *, timeout: float = 5.0,
                  sources: tuple[str, ...] = ("food", "beauty", "products"),
                  user_agent: str = "ShelfLib/0.1 (+https://github.com/TalvaneHQ/shelflib)",
                  ) -> OnlineProduct | None:
    """Ask Open Food Facts (and its sister projects) about a barcode. Opt-in, needs internet.

    Returns None if no source knows the barcode. Raises ValueError if barcode is not a valid
    EAN-8, UPC-A, EAN-13 or GTIN-14, and OnlineLookupError if no source could be reached.
    Set user_agent to your app's name and a contact, as Open Food Facts asks.
    """
    code = re.sub(r"[\s-]", "", str(barcode))
    if not (code.isascii() and code.isdigit() and len(code) in (8, 12, 13, 14) and _check_digit_ok(code)):
        raise ValueError(f"not a valid barcode: {barcode!r}")
    unknown = [s for s in sources if s not in SOURCES]
    if unknown:
        raise ValueError(f"unknown sources {unknown}; choose from {sorted(SOURCES)}")

    reached = False
    for key in sources:
        label, host = SOURCES[key]
        url = f"https://{host}/api/v2/product/{code}.json?fields={_FIELDS}"
        req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
        try:
            with _opener.open(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
                raw = resp.read(_MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                reached = True
                continue
            continue
        except (urllib.error.URLError, TimeoutError, OSError, OnlineLookupError):
            continue
        reached = True
        if len(raw) > _MAX_BYTES:
            continue
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        product = data.get("product") if isinstance(data, dict) and data.get("status") == 1 else None
        if not isinstance(product, dict):
            continue
        name = _clean(product.get("product_name"))
        if not name:
            continue
        return OnlineProduct(
            barcode=code,
            name=name,
            brand=_clean(product.get("brands"), 80),
            quantity=_clean(product.get("quantity"), 40),
            image_url=_image(product.get("image_front_url")),
            source=label,
            source_url=f"https://{host}/product/{code}",
        )
    if not reached:
        raise OnlineLookupError("could not reach any source")
    return None
