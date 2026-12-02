"""ShelfLib: an open catalogue of shop products, with barcodes and freely reusable pack photos.

    >>> import shelflib
    >>> shelflib.search("indo")[0].brand
    'Indomie'
    >>> shelflib.lookup("6154000000000")        # a scanned barcode, or None

The data ships inside the package. Everything except lookup_online() works offline, reads
nothing outside the package and never runs code from the data. lookup_online() is opt-in:
it is the only function that touches the network, and only when you call it.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources

from ._online import OnlineLookupError, OnlineProduct, lookup_online

__all__ = [
    "Barcode", "Image", "OnlineLookupError", "OnlineProduct", "Product", "Size",
    "all_products", "categories", "check_digit_ok", "get", "lookup", "lookup_online", "meta",
    "search",
]
__version__ = "0.1.0"

_GTIN_TYPES = {8: "EAN-8", 12: "UPC-A", 13: "EAN-13", 14: "GTIN-14"}


@dataclass(frozen=True)
class Image:
    kind: str
    license: str
    credit: str
    urls: dict[str, str]
    alt: str | None = None
    source_url: str | None = None

    @property
    def thumb(self) -> str:
        return self.urls["thumb"]

    @property
    def medium(self) -> str:
        return self.urls["medium"]

    @property
    def large(self) -> str:
        return self.urls["large"]


@dataclass(frozen=True)
class Size:
    amount: float
    unit: str

    def __str__(self) -> str:
        n = float(self.amount)
        return f"{int(n) if n.is_integer() else f'{n:g}'} {self.unit}"


@dataclass(frozen=True)
class Barcode:
    code: str      # as printed on the pack
    type: str      # EAN-8, UPC-A, EAN-13 or GTIN-14
    gtin14: str    # zero-padded to 14 digits; use this to compare barcodes


@dataclass(frozen=True)
class Product:
    slug: str
    name: str
    category: str
    brand: str | None = None
    manufacturer: str | None = None
    size: Size | None = None
    pack_count: int | None = None
    barcodes: tuple[Barcode, ...] = ()
    aliases: tuple[str, ...] = ()
    sold_in: tuple[str, ...] = ()
    description: str = ""
    tags: tuple[str, ...] = ()
    images: tuple[Image, ...] = ()
    verified: bool = False
    _search: tuple[str, ...] = field(default=(), repr=False, compare=False)

    @property
    def image(self) -> Image | None:
        """The main image (front of the pack), or None if there is none yet."""
        return self.images[0] if self.images else None

    @property
    def size_label(self) -> str:
        """"70 g", "50 cl", "6 x 33 cl", or "" when the size is not recorded."""
        if not self.size:
            return ""
        return f"{self.pack_count} x {self.size}" if self.pack_count else str(self.size)


def _normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    no_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", no_marks.casefold()).split())


def _digits(value: str) -> str | None:
    """The barcode digits from a scan or typed text: spaces and dashes removed, ASCII only."""
    text = re.sub(r"[\s-]", "", str(value))
    return text if text.isascii() and text.isdigit() else None


def check_digit_ok(barcode: str) -> bool:
    """True if barcode is an EAN-8, UPC-A, EAN-13 or GTIN-14 with a correct check digit."""
    code = _digits(barcode)
    if not code or len(code) not in _GTIN_TYPES:
        return False
    digits = [int(c) for c in code]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    return (10 - total % 10) % 10 == digits[-1]


@lru_cache(maxsize=1)
def _bundle() -> dict:
    raw = resources.files("shelflib").joinpath("data/products.json").read_text(encoding="utf-8")
    return json.loads(raw)


@lru_cache(maxsize=1)
def _products() -> dict[str, Product]:
    out = {}
    for rec in _bundle()["products"]:
        aliases = tuple(a["name"] for a in rec.get("aliases", []))
        names = [rec["name"], *aliases]
        if rec.get("brand") and _normalise(rec["brand"]) not in _normalise(rec["name"]):
            names.append(rec["brand"])
        out[rec["slug"]] = Product(
            slug=rec["slug"],
            name=rec["name"],
            category=rec["category"],
            brand=rec.get("brand"),
            manufacturer=rec.get("manufacturer"),
            size=Size(**rec["size"]) if rec.get("size") else None,
            pack_count=rec.get("pack_count"),
            barcodes=tuple(Barcode(**b) for b in rec.get("barcodes", [])),
            aliases=aliases,
            sold_in=tuple(rec.get("sold_in", [])),
            description=rec.get("description", ""),
            tags=tuple(rec.get("tags", [])),
            images=tuple(Image(**img) for img in rec.get("images", [])),
            verified=rec.get("verified", False),
            _search=tuple(_normalise(n) for n in names),
        )
    return out


@lru_cache(maxsize=1)
def _by_gtin14() -> dict[str, Product]:
    return {b.gtin14: p for p in _products().values() for b in p.barcodes}


def all_products() -> list[Product]:
    """Every product, sorted by name."""
    return sorted(_products().values(), key=lambda p: p.name)


def get(slug: str) -> Product | None:
    """One product by slug. Returns None if not found."""
    return _products().get(slug)


def lookup(barcode: str) -> Product | None:
    """The product with this barcode, as scanned or typed. Works offline.

    Accepts any form a scanner reports (a UPC-A as 12 or 13 digits, for example). Returns
    None if the barcode is not valid or ShelfLib does not know it yet; for the second case
    you can try lookup_online().
    """
    code = _digits(barcode)
    if not code or not check_digit_ok(code):
        return None
    return _by_gtin14().get(code.zfill(14))


def categories() -> list[dict]:
    """Departments: [{"slug", "name", "group"}], in shelf order."""
    return [dict(c) for c in _bundle()["categories"]]


def meta() -> dict:
    return dict(_bundle()["meta"])


def _score(query: str, words: list[str], term: str, is_name: bool) -> int:
    bonus = 5 if is_name else 0
    if term == query:
        return 100 + bonus
    if term.startswith(query):
        return 80 + bonus
    term_words = term.split()
    if all(any(tw.startswith(qw) for tw in term_words) for qw in words):
        return 60 + bonus
    if query in term:
        return 30 + bonus
    return 0


def search(query: str, limit: int = 10, *, category: str | None = None,
           country: str | None = None) -> list[Product]:
    """Find products by name, other name, brand or barcode digits.

    search("indo")            ->  [Indomie Instant Noodles Chicken Flavour, ...]
    search("615400")          ->  products whose barcode starts with those digits
    """
    pool = [
        p for p in _products().values()
        if (not category or p.category == category)
        and (not country or not p.sold_in or country.upper() in p.sold_in)
    ]
    digits = _digits(query)
    if digits and len(digits) >= 3:
        hits = []
        for p in pool:
            forms = [b.code for b in p.barcodes] + [b.gtin14 for b in p.barcodes]
            if any(f == digits or f.lstrip("0") == digits.lstrip("0") for f in forms):
                hits.append((0, p.name, p))
            elif any(f.startswith(digits) for f in forms):
                hits.append((1, p.name, p))
        hits.sort(key=lambda t: (t[0], t[1]))
        return [p for _, _, p in hits[: max(0, limit)]]

    q = _normalise(query)
    if not q:
        return []
    words = q.split()
    scored = []
    for p in pool:
        best = max(_score(q, words, term, i == 0) for i, term in enumerate(p._search))
        if best:
            scored.append((-best, p.name, p))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [p for _, _, p in scored[: max(0, limit)]]
