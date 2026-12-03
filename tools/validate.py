"""Validate every record and image in data/. Run on every pull request.

Usage: python tools/validate.py [repo_root]

Exits non-zero and prints every problem if anything is wrong. Nothing in data/ is ever
executed; this script only reads it, with limits on size, shape and content.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from jsonschema import Draft202012Validator
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    MAX_RECORD_BYTES,
    ROOT,
    SLUG_RE,
    gtin14,
    gtin_check_digit_ok,
    iter_strings,
    load_yaml,
    normalise_for_search,
    text_problems,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_SIDE = 8000
MIN_IMAGE_SIDE = 400
Image.MAX_IMAGE_PIXELS = 40_000_000  # Pillow raises on anything bigger (decompression bombs)

# Magic bytes for the only formats we accept. SVG, GIF, HEIC, etc. are refused.
_MAGIC = {
    "jpeg": [b"\xff\xd8\xff"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "webp": [b"RIFF"],
}
_EXT_FORMAT = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
_PIL_FORMAT = {"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}

# Every ISO 3166-1 alpha-2 country code. Products from anywhere are welcome.
COUNTRY_CODES = set(
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ "
    "BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM "
    "DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS "
    "GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN "
    "KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ "
    "MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM "
    "PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV "
    "SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI "
    "VN VU WF WS YE YT ZA ZM ZW".split()
)


def _check_url(url: str) -> list[str]:
    problems = []
    try:
        parts = urlsplit(url)
    except ValueError:
        return ["source_url is not a valid URL"]
    if parts.scheme != "https":
        problems.append("source_url must start with https://")
    if not parts.hostname:
        problems.append("source_url has no host")
    if parts.username or parts.password:
        problems.append("source_url must not contain a username or password")
    if any(c.isspace() for c in url):
        problems.append("source_url must not contain spaces")
    return problems


def _check_image(path: Path, min_side: int = MIN_IMAGE_SIDE,
                 formats: tuple[str, ...] = ("jpeg", "png", "webp")) -> list[str]:
    problems = []
    if path.is_symlink():
        return ["image must be a real file, not a symlink"]
    if not path.is_file():
        return ["image file not found"]
    size = path.stat().st_size
    if size > MAX_IMAGE_BYTES:
        return [f"image is {size // 1024} KB; the limit is {MAX_IMAGE_BYTES // 1024} KB"]
    expected = _EXT_FORMAT.get(path.suffix.lower())
    head = path.read_bytes()[:16]
    if expected is None or expected not in formats or not any(head.startswith(m) for m in _MAGIC[expected]):
        return ["file contents do not match its extension (only real JPEG, PNG or WebP)"]
    if expected == "webp" and head[8:12] != b"WEBP":
        return ["file contents do not match its extension (only real JPEG, PNG or WebP)"]
    try:
        with Image.open(path) as im:
            if im.format != _PIL_FORMAT[expected]:
                problems.append(f"image decodes as {im.format}, not {_PIL_FORMAT[expected]}")
            w, h = im.size
            im.verify()
        with Image.open(path) as im:
            im.load()  # verify() does not decode pixels; load() does
    except Image.DecompressionBombError:
        return ["image has too many pixels"]
    except Exception as exc:  # noqa: BLE001 - any decode failure is a rejection
        return [f"image could not be decoded: {type(exc).__name__}"]
    if max(w, h) > MAX_IMAGE_SIDE:
        problems.append(f"image is {w}x{h}; longest side must be at most {MAX_IMAGE_SIDE}px")
    if min(w, h) < min_side:
        problems.append(f"image is {w}x{h}; shortest side must be at least {min_side}px")
    return problems


def barcode_problems(code: str) -> list[str]:
    """Reasons a barcode cannot be accepted. The schema has already checked digits and length."""
    if not gtin_check_digit_ok(code):
        return ["the last digit does not match (check digit). Copy the number from the pack again."]
    if set(code) == {"0"}:
        return ["a barcode of only zeros is not real"]
    # GTIN-13 numbers starting with 2 (and UPC-A starting with 2) are for in-store use only:
    # weighed goods, shop labels. They mean different things in different shops.
    if (len(code) == 13 and code[0] == "2") or (len(code) == 12 and code[0] == "2"):
        return ["barcodes starting with 2 are in-store labels, not product barcodes"]
    return []


def validate_repo(root: Path = ROOT) -> tuple[list[str], list[str], dict]:
    """Return (errors, warnings, records_by_slug)."""
    errors: list[str] = []
    warnings: list[str] = []
    records: dict[str, dict] = {}

    schema = json.loads((root / "schema" / "product.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    categories = load_yaml(root / "data" / "categories.yaml") or {}

    products_dir = root / "data" / "products"
    images_dir = root / "data" / "images"

    barcode_owner: dict[str, str] = {}

    for key, value in categories.items():
        if not (SLUG_RE.match(str(key)) and isinstance(value, dict) and set(value) == {"name", "group"}
                and all(isinstance(v, str) and 2 <= len(v) <= 60 for v in value.values())):
            errors.append(f"data/categories.yaml: {key!r} must be a slug with a name and a group")

    # 1. Nothing unexpected anywhere under data/.
    allowed_top = {products_dir, images_dir, root / "data" / "categories.yaml"}
    for p in sorted((root / "data").rglob("*")):
        rel = p.relative_to(root)
        if p.is_symlink():
            errors.append(f"{rel}: symlinks are not allowed in data/")
            continue
        if p.parent == root / "data" and p not in allowed_top:
            errors.append(f"{rel}: unexpected file or folder in data/")
        if p.is_file() and p.name.startswith("."):
            errors.append(f"{rel}: hidden files are not allowed")

    # 2. Each record.
    for path in sorted(products_dir.iterdir()):
        rel = path.relative_to(root)
        if path.is_dir() or path.suffix != ".yaml":
            errors.append(f"{rel}: data/products may only contain .yaml files")
            continue
        slug = path.stem
        if not SLUG_RE.match(slug) or len(slug) > 60:
            errors.append(f"{rel}: file name must be lowercase-words-with-dashes, max 60 characters")
            continue
        if slug == "external":
            errors.append(f"{rel}: the slug 'external' is reserved: its images would go into "
                          "images/external/, where the imported photos are published")
            continue
        if path.stat().st_size > MAX_RECORD_BYTES:
            errors.append(f"{rel}: file is larger than {MAX_RECORD_BYTES} bytes")
            continue
        try:
            rec = load_yaml(path)
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            errors.append(f"{rel}: could not be read: {exc}".splitlines()[0])
            continue
        if not isinstance(rec, dict):
            errors.append(f"{rel}: must be a mapping of fields")
            continue

        schema_errors = sorted(validator.iter_errors(rec), key=lambda e: list(e.path))
        for err in schema_errors:
            where = ".".join(str(x) for x in err.path) or "(record)"
            errors.append(f"{rel}: {where}: {err.message}")
        if schema_errors:
            continue

        for where, value in iter_strings(rec):
            for problem in text_problems(value):
                errors.append(f"{rel}: {where}: {problem}")

        if rec["category"] not in categories:
            errors.append(f"{rel}: category {rec['category']!r} is not in data/categories.yaml")
        for code in rec.get("sold_in", []):
            if code not in COUNTRY_CODES:
                errors.append(f"{rel}: sold_in: {code!r} is not a known country code")
        for i, code in enumerate(rec.get("barcodes", [])):
            for problem in barcode_problems(code):
                errors.append(f"{rel}: barcodes[{i}] {code}: {problem}")
            key = gtin14(code)
            if key in barcode_owner and barcode_owner[key] != slug:
                errors.append(f"{rel}: barcodes[{i}] {code}: already belongs to {barcode_owner[key]}")
            barcode_owner.setdefault(key, slug)
        if len({gtin14(c) for c in rec.get("barcodes", [])}) != len(rec.get("barcodes", [])):
            errors.append(f"{rel}: barcodes: the same barcode is listed twice in different forms")
        if not rec.get("barcodes"):
            warnings.append(f"{rel}: no barcode yet")

        referenced = set()
        for i, img in enumerate(rec.get("images", [])):
            if "source_url" in img:
                for problem in _check_url(img["source_url"]):
                    errors.append(f"{rel}: images[{i}]: {problem}")
            if img["kind"] != "photo" and "alt" not in img:
                warnings.append(f"{rel}: images[{i}]: add alt text")
            referenced.add(img["file"])
            for problem in _check_image(images_dir / slug / img["file"]):
                errors.append(f"{rel}: images[{i}] ({img['file']}): {problem}")

        img_folder = images_dir / slug
        if img_folder.exists():
            for extra in sorted(img_folder.iterdir()):
                if extra.name not in referenced:
                    errors.append(
                        f"{extra.relative_to(root)}: image is not listed in {rel}"
                    )

        if not rec.get("images"):
            warnings.append(f"{rel}: no image yet")
        records[slug] = rec

    # 3. Image folders must belong to a record.
    if images_dir.exists():
        for folder in sorted(images_dir.iterdir()):
            if not folder.is_dir():
                errors.append(f"{folder.relative_to(root)}: only folders allowed in data/images")
            elif not (products_dir / f"{folder.name}.yaml").exists():
                errors.append(f"{folder.relative_to(root)}: no matching data/products/{folder.name}.yaml")

    # 4. Cross-record checks.
    seen_names: dict[str, str] = {}
    for slug, rec in records.items():
        names = [rec["name"]] + [a["name"] for a in rec.get("aliases", [])]
        for n in names:
            key = normalise_for_search(n)
            if key in seen_names and seen_names[key] != slug:
                warnings.append(
                    f"data/products/{slug}.yaml: name {n!r} is also used by {seen_names[key]}"
                )
            seen_names.setdefault(key, slug)

    return errors, warnings, records


def validate_all(root: Path = ROOT) -> tuple[list[str], list[str], dict, list[dict]]:
    """validate_repo plus the external/ pass. Returns (errors, warnings, records, external)."""
    from external import validate_external  # here, because external imports this module

    errors, warnings, records = validate_repo(root)
    owners = {gtin14(code): slug for slug, rec in records.items() for code in rec.get("barcodes", [])}
    ext_errors, ext_warnings, external = validate_external(root, owners)
    return errors + ext_errors, warnings + ext_warnings, records, external


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    errors, warnings, records, external = validate_all(root)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print(f"{len(records)} records and {len(external)} imported records checked, "
          f"{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
