"""Check the external/ folder: records imported from Open Food Facts and its sister projects.

Unlike data/, this folder is not CC0 (see external/LICENSE.md). Everything in it is
untrusted text, so every line goes through the same text and barcode rules as a
contributed record. Nothing here touches the network.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from common import (
    GTIN_LENGTHS, SLUG_RE, barcode_forms, gtin14, load_yaml, normalise_for_search, text_problems,
)
from validate import _check_image, _check_url, barcode_problems

EXTERNAL_DIR = "external"
EXTERNAL_MIN_IMAGE_SIDE = 100
MAX_LINE_BYTES = 2048
MAX_JSONL_BYTES = 5 * 1024 * 1024

TOP_FILES = {"LICENSE.md", "sources.yaml", "exclude.yaml"}
SOURCE_KEYS = ["key", "name", "url", "record_url", "license", "license_name", "license_url",
               "image_license", "image_license_url", "attribution", "what", "fetched", "records"]
RECORD_KEYS = {"gtin14", "code", "name", "source", "sold_in", "brand", "quantity", "size", "image"}
REQUIRED = ("gtin14", "code", "name", "source", "sold_in")
COUNTRIES = ("NG", "GH")
UNITS = ("g", "kg", "ml", "cl", "l", "pcs", "sheets", "m")  # the schema's unit list
_CODE_RE = re.compile(r"^([0-9]{8}|[0-9]{12,14})$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _read_sources(root: Path) -> tuple[list, list[str]]:
    """The raw list in sources.yaml, and any problems reading it."""
    path = root / EXTERNAL_DIR / "sources.yaml"
    if not path.is_file() or path.is_symlink():
        return [], []
    try:
        data = load_yaml(path)
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        return [], [f"{EXTERNAL_DIR}/sources.yaml: could not be read: {exc}".splitlines()[0]]
    if not isinstance(data, list):
        return [], [f"{EXTERNAL_DIR}/sources.yaml: must be a list of sources"]
    return data, []


def load_sources(root: Path) -> dict[str, dict]:
    """sources.yaml entries by key. Empty when external/ does not exist."""
    entries, _ = _read_sources(root)
    return {e["key"]: e for e in entries
            if isinstance(e, dict) and isinstance(e.get("key"), str) and SLUG_RE.match(e["key"])}


def load_excluded(root: Path) -> set[str]:
    """The gtin14 of every barcode in exclude.yaml."""
    path = root / EXTERNAL_DIR / "exclude.yaml"
    if not path.is_file() or path.is_symlink():
        return set()
    try:
        data = load_yaml(path)
    except (yaml.YAMLError, UnicodeDecodeError):
        return set()
    out = set()
    for e in data if isinstance(data, list) else []:
        code = e.get("barcode") if isinstance(e, dict) else None
        if isinstance(code, str) and _CODE_RE.match(code):
            out.add(gtin14(code))
    return out


def _check_sources(root: Path, entries: list, errors: list[str]) -> None:
    where = f"{EXTERNAL_DIR}/sources.yaml"
    seen: set[str] = set()
    for i, e in enumerate(entries, 1):
        tag = f"{where}: entry {i}"
        if not isinstance(e, dict) or set(e) != set(SOURCE_KEYS):
            errors.append(f"{tag}: must be a mapping with exactly these keys: {', '.join(SOURCE_KEYS)}")
            continue
        key = e["key"]
        if not isinstance(key, str) or not SLUG_RE.match(key):
            errors.append(f"{tag}: key must be lowercase words (letters and digits) joined by dashes")
        elif key in seen:
            errors.append(f"{tag}: key {key!r} is listed twice")
        else:
            seen.add(key)
        for field in ("url", "license_url", "image_license_url"):
            if not isinstance(e[field], str):
                errors.append(f"{tag}: {field} must be text")
            else:
                errors.extend(f"{tag}: {field}: {p.replace('source_url', field)}" for p in _check_url(e[field]))
        rec_url = e["record_url"]
        if not (isinstance(rec_url, str) and rec_url.startswith("https://") and rec_url.count("{code}") == 1):
            errors.append(f"{tag}: record_url must start with https:// and contain {{code}} once")
        for field in ("key", "name", "license", "license_name", "image_license", "attribution", "what"):
            if not isinstance(e[field], str):
                errors.append(f"{tag}: {field} must be text")
            else:
                errors.extend(f"{tag}: {field}: {p}" for p in text_problems(e[field]))
        if e["fetched"] is not None and not (isinstance(e["fetched"], str) and _DATE_RE.match(e["fetched"])):
            errors.append(f"{tag}: fetched must be a date like 2026-12-02 (written in quotes) or null")
        if not isinstance(e["records"], int) or isinstance(e["records"], bool) or e["records"] < 0:
            errors.append(f"{tag}: records must be a whole number")


def _check_exclude(root: Path, errors: list[str]) -> None:
    path = root / EXTERNAL_DIR / "exclude.yaml"
    where = f"{EXTERNAL_DIR}/exclude.yaml"
    if not path.is_file():
        return
    try:
        data = load_yaml(path)
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        errors.append(f"{where}: could not be read: {exc}".splitlines()[0])
        return
    if not isinstance(data, list):
        errors.append(f"{where}: must be a list")
        return
    for i, e in enumerate(data, 1):
        if not isinstance(e, dict) or set(e) != {"barcode", "reason"}:
            errors.append(f"{where}: entry {i}: must have exactly barcode and reason")
            continue
        if not (isinstance(e["barcode"], str) and _CODE_RE.match(e["barcode"])):
            errors.append(f"{where}: entry {i}: barcode must be 8, 12, 13 or 14 digits (written in quotes)")
        reason = e["reason"]
        if not isinstance(reason, str) or not 3 <= len(reason) <= 200:
            errors.append(f"{where}: entry {i}: reason must be 3 to 200 characters")
        else:
            errors.extend(f"{where}: entry {i}: reason: {p}" for p in text_problems(reason))


def _check_layout(root: Path, keys: set[str], errors: list[str]) -> None:
    base = root / EXTERNAL_DIR
    for p in sorted(base.iterdir()):
        rel = p.relative_to(root)
        if p.is_symlink():
            errors.append(f"{rel}: symlinks are not allowed in external/")
        elif p.name.startswith("."):
            errors.append(f"{rel}: hidden files are not allowed")
        elif p.is_file() and p.name in TOP_FILES:
            continue
        elif p.is_dir() and p.name in keys:
            _check_source_folder(root, p, errors)
        else:
            errors.append(f"{rel}: unexpected file or folder in external/")


def _check_source_folder(root: Path, folder: Path, errors: list[str]) -> None:
    for p in sorted(folder.iterdir()):
        rel = p.relative_to(root)
        if p.is_symlink():
            errors.append(f"{rel}: symlinks are not allowed in external/")
        elif p.name.startswith("."):
            errors.append(f"{rel}: hidden files are not allowed")
        elif p.is_file() and p.name == "products.jsonl":
            continue
        elif p.is_dir() and p.name == "images":
            for img in sorted(p.iterdir()):
                irel = img.relative_to(root)
                if img.is_symlink():
                    errors.append(f"{irel}: symlinks are not allowed in external/")
                elif not (img.is_file() and re.fullmatch(r"[0-9]{14}\.jpg", img.name)):
                    errors.append(f"{irel}: images/ may only hold <gtin14>.jpg files")
        else:
            errors.append(f"{rel}: unexpected file or folder in external/{folder.name}/")


def _text_field(rec: dict, field: str, lo: int, hi: int, errors: list[str], at: str) -> None:
    value = rec[field]
    if not isinstance(value, str):
        errors.append(f"{at}: {field} must be text")
        return
    if not lo <= len(value) <= hi:
        errors.append(f"{at}: {field} must be {lo} to {hi} characters")
    errors.extend(f"{at}: {field}: {p}" for p in text_problems(value))


def _check_record(rec: dict, source: str, excluded: set[str], at: str) -> list[str]:
    errors: list[str] = []
    unknown = sorted(set(rec) - RECORD_KEYS)
    if unknown:
        errors.append(f"{at}: unknown keys: {', '.join(map(str, unknown))}")
    missing = [k for k in REQUIRED if k not in rec]
    if missing:
        errors.append(f"{at}: missing keys: {', '.join(missing)}")
        return errors
    for field in ("gtin14", "code", "source"):
        if not isinstance(rec[field], str):
            errors.append(f"{at}: {field} must be text")
    if errors and any("must be text" in m for m in errors):
        # Cannot safely compare or look up values of the wrong type.
        for field, hi in (("name", 100),):
            _text_field(rec, field, 2, hi, errors, at)
        return errors
    code = rec["code"]
    if not (isinstance(code, str) and _CODE_RE.match(code)):
        errors.append(f"{at}: code must be 8, 12, 13 or 14 digits")
    else:
        errors.extend(f"{at}: code {code}: {p}" for p in barcode_problems(code))
        if rec["gtin14"] != gtin14(code):
            errors.append(f"{at}: gtin14 {rec['gtin14']!r} does not match code {code}")
    if rec["source"] != source:
        errors.append(f"{at}: source must be {source!r}, the folder name")
    if rec["gtin14"] in excluded:
        errors.append(f"{at}: barcode {rec['gtin14']} is in external/exclude.yaml")
    _text_field(rec, "name", 2, 100, errors, at)
    for field, hi in (("brand", 60), ("quantity", 40)):
        if field in rec:
            _text_field(rec, field, 1, hi, errors, at)
    sold = rec["sold_in"]
    if not (isinstance(sold, list) and sold and len(set(map(str, sold))) == len(sold)
            and all(c in COUNTRIES for c in sold)):
        errors.append(f"{at}: sold_in must be a non-empty list of NG and GH, each once")
    if "size" in rec:
        size = rec["size"]
        amount = size.get("amount") if isinstance(size, dict) else None
        if not (isinstance(size, dict) and set(size) == {"amount", "unit"}
                and isinstance(amount, (int, float)) and not isinstance(amount, bool)
                and 0 < amount <= 100000 and size["unit"] in UNITS):
            errors.append(f"{at}: size must be an amount above 0 (at most 100000) and a unit from {', '.join(UNITS)}")
    return errors


def validate_external(root: Path, catalogue_gtins) -> tuple[list[str], list[str], list[dict]]:
    """Return (errors, warnings, records sorted by gtin14).

    catalogue_gtins is a set of gtin14 strings, or a dict from gtin14 to catalogue slug
    (the warning then names the slug).
    """
    errors: list[str] = []
    warnings: list[str] = []
    records: list[dict] = []
    base = root / EXTERNAL_DIR
    if not base.is_dir():
        return errors, warnings, records

    entries, problems = _read_sources(root)
    errors.extend(problems)
    _check_sources(root, entries, errors)
    _check_exclude(root, errors)
    sources = load_sources(root)
    excluded = load_excluded(root)
    _check_layout(root, set(sources), errors)

    seen: dict[str, str] = {}
    for key in sorted(sources):
        folder = base / key
        rel = f"{EXTERNAL_DIR}/{key}/products.jsonl"
        path = folder / "products.jsonl"
        lines = 0
        referenced: set[str] = set()
        if path.is_file() and not path.is_symlink():
            if path.stat().st_size > MAX_JSONL_BYTES:
                errors.append(f"{rel}: file is larger than {MAX_JSONL_BYTES} bytes")
                lines = None
            else:
                raw = path.read_bytes().split(b"\n")
                if raw and raw[-1] == b"":
                    raw.pop()
                lines = len(raw)
                prev = ""
                for n, line in enumerate(raw, 1):
                    at = f"{rel}:{n}"
                    if len(line) > MAX_LINE_BYTES:
                        errors.append(f"{at}: line is longer than {MAX_LINE_BYTES} bytes")
                        continue
                    try:
                        rec = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        errors.append(f"{at}: not valid JSON")
                        continue
                    if not isinstance(rec, dict):
                        errors.append(f"{at}: must be a JSON object")
                        continue
                    problems = _check_record(rec, key, excluded, at)
                    g = rec.get("gtin14")
                    if isinstance(g, str):
                        if g in seen:
                            problems.append(f"{at}: gtin14 {g} is also at {seen[g]}")
                        else:
                            seen[g] = at
                        if g < prev:
                            problems.append(f"{at}: lines must be in ascending gtin14 order")
                        prev = g
                    if "image" in rec:
                        img = rec["image"]
                        if not (isinstance(g, str) and img == f"{g}.jpg"):
                            problems.append(f"{at}: image must be <gtin14>.jpg")
                        else:
                            referenced.add(img)
                            for p in _check_image(folder / "images" / img, EXTERNAL_MIN_IMAGE_SIDE, ("jpeg",)):
                                problems.append(f"{at}: image {img}: {p}")
                    errors.extend(problems)
                    if not problems:
                        records.append(rec)
                    gc = gtin14(rec["code"]) if not problems else None
                    if gc and gc in catalogue_gtins:
                        slug = catalogue_gtins.get(gc) if isinstance(catalogue_gtins, dict) else None
                        warnings.append(
                            f"{at}: barcode {gc} is also in the catalogue"
                            + (f" ({slug})" if slug else "") + f" and in {key}"
                        )
        images = folder / "images"
        if images.is_dir():
            for img in sorted(images.iterdir()):
                if img.name not in referenced and img.is_file() and not img.is_symlink() \
                        and re.fullmatch(r"[0-9]{14}\.jpg", img.name):
                    errors.append(f"{img.relative_to(root)}: image is not used by any record in {rel}")
        count = sources[key].get("records")
        if lines is not None and isinstance(count, int) and count != lines:
            errors.append(f"{EXTERNAL_DIR}/sources.yaml: {key}: records is {count} but {rel} has {lines} lines")
    records.sort(key=lambda r: r["gtin14"])
    return errors, warnings, records


NOTE = "Records under external/ are imported from other projects and keep their own licences. See sources.json."


def _published(rec: dict, src: dict, base: str, urls: dict | None) -> dict:
    """One record as the API shows it. Key order is part of the format."""
    source_url = src["record_url"].replace("{code}", rec["code"])
    out = {"barcode": {"code": rec["code"], "type": GTIN_LENGTHS[len(rec["code"])], "gtin14": rec["gtin14"]},
           "name": rec["name"]}
    for key in ("brand", "quantity", "size", "sold_in"):
        if key in rec:
            out[key] = rec[key]
    out.update({
        "checked": False,
        "source": src["name"],
        "source_key": src["key"],
        "source_url": source_url,
        "license": src["license"],
        "attribution": f"Product data from {src['name']} ({source_url}), "
                       f"available under the {src['license_name']}.",
    })
    if urls:
        out["image"] = {"urls": urls, "license": src["image_license"],
                        "license_url": src["image_license_url"],
                        "credit": f"{src['name']} contributors", "changes": "Resized and re-encoded."}
    return out


def publish_external(root: Path, dist: Path, api: Path, base: str, sizes: dict[str, int],
                     records: list[dict], sources: dict[str, dict],
                     catalogue_gtins: set[str]) -> dict[str, int]:
    """Write api/v1/external/, its photos and sources.json. Returns the published count per source.

    A record whose barcode is in the CC0 catalogue is left out: the catalogue always wins.
    """
    from build import _process_image, _write_json, size_label  # build imports this module

    wanted = {k: sizes[k] for k in ("thumb", "medium")}
    counts = {key: 0 for key in sources}
    products: list[dict] = []
    index: list[dict] = []
    for rec in sorted(records, key=lambda r: r["gtin14"]):
        if rec["gtin14"] in catalogue_gtins:
            continue
        src = sources[rec["source"]]
        urls = None
        if "image" in rec:
            stem = rec["gtin14"]
            files = _process_image(root / EXTERNAL_DIR / rec["source"] / "images" / rec["image"],
                                   dist / "images" / "external", stem, wanted)
            urls = {s: f"{base}/images/external/{f}" for s, f in files.items()}
        out = _published(rec, src, base, urls)
        products.append(out)
        counts[rec["source"]] += 1
        for form in barcode_forms(rec["code"]):
            _write_json(api / "external" / "barcodes" / f"{form}.json", out)
        names = {normalise_for_search(rec["name"])}
        brand = rec.get("brand")
        if brand and normalise_for_search(brand) not in normalise_for_search(rec["name"]):
            names.add(normalise_for_search(f"{brand} {rec['name']}"))
        index.append({
            "gtin14": rec["gtin14"], "name": rec["name"], "brand": brand,
            "size": size_label(rec.get("size")) or rec.get("quantity") or None,
            "sold_in": rec["sold_in"], "source": rec["source"],
            "search": sorted(names), "thumb": urls["thumb"] if urls else None,
        })
    _write_json(api / "external" / "products.json", products)
    _write_json(api / "external" / "search-index.json", index)
    _write_json(api / "sources.json", [
        {**{k: v for k, v in s.items() if k != "record_url"}, "records": counts[key]}
        for key, s in sources.items()
    ])
    return counts
