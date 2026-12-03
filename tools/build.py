"""Build the static API, images and package data from data/.

Usage: python tools/build.py [repo_root]

Output:
  dist/api/v1/meta.json               version, counts, licence
  dist/api/v1/categories.json         departments with their aisle group
  dist/api/v1/search-index.json       small: what an autocomplete or a scanner needs
  dist/api/v1/products.json           every record in full
  dist/api/v1/products/<slug>.json    one record
  dist/api/v1/barcodes.json           {gtin14: slug} for every barcode
  dist/api/v1/barcodes/<digits>.json  one record, under every form a scanner may report
  dist/images/<slug>/<name>-<size>.webp
  dist/api/v1/sources.json            who the imported records come from, with their licences
  dist/api/v1/external/products.json  imported records (not CC0), sorted by gtin14
  dist/api/v1/external/search-index.json
  dist/api/v1/external/barcodes/<digits>.json
  dist/images/external/<gtin14>-thumb.webp, -medium.webp
  packages/python/src/shelflib/data/products.json
  packages/js/data/products.json, products.js

The imported records in external/ are published only under api/v1/external/ and
images/external/. They never enter the CC0 files or the package data.

Every image is decoded and re-encoded from pixels only. Metadata (EXIF, GPS, comments,
embedded profiles) and anything hidden after the image data is dropped, so the files we
publish cannot carry anything except a picture.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    GTIN_LENGTHS, ROOT, barcode_forms, gtin14, load_config, load_yaml, normalise_for_search,
)
from external import NOTE, load_sources, publish_external  # noqa: E402
from validate import validate_all  # noqa: E402

FIELD_ORDER = [
    "slug", "name", "brand", "manufacturer", "category", "size", "pack_count", "barcodes",
    "aliases", "sold_in", "description", "tags", "images", "verified",
]
HOMEPAGE = "https://github.com/TalvaneHQ/shelflib"


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=False),
        encoding="utf-8",
    )


def _process_image(src: Path, out_dir: Path, stem: str, sizes: dict[str, int]) -> dict[str, str]:
    """Re-encode src into WebP at each size. Returns {size_name: file_name}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    produced = {}
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)  # respect camera rotation, then forget EXIF
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            background = Image.new("RGB", im.size, (255, 255, 255))
            background.paste(im, mask=im.split()[-1])
            im = background
        else:
            im = im.convert("RGB")
        # Copy pixels into a brand-new image so no info dict travels with it.
        clean = Image.new("RGB", im.size)
        clean.paste(im)
        for size_name, longest in sizes.items():
            copy = clean.copy()
            copy.thumbnail((longest, longest), Image.Resampling.LANCZOS)
            name = f"{stem}-{size_name}.webp"
            copy.save(out_dir / name, "WEBP", quality=82, method=6)
            produced[size_name] = name
    return produced


def size_label(size: dict | None, pack_count: int | None = None) -> str:
    """"70 g", "50 cl", "6 x 33 cl". Must match sizeLabel in the site and the packages."""
    if not size:
        return ""
    amount = float(size["amount"])
    number = str(int(amount)) if amount.is_integer() else f"{amount:g}"
    text = f"{number} {size['unit']}"
    return f"{pack_count} x {text}" if pack_count else text


def build(root: Path = ROOT) -> int:
    errors, _warnings, records, external = validate_all(root)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        print("Build stopped: fix validation errors first.")
        return 1

    cfg = load_config(root)
    base = cfg["base_url"].rstrip("/")
    version = cfg["api_version"]
    sizes = cfg["image_sizes"]
    categories = load_yaml(root / "data" / "categories.yaml")

    dist = root / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    api = dist / "api" / version

    full: list[dict] = []
    index: list[dict] = []
    by_barcode: dict[str, str] = {}
    for slug in sorted(records):
        rec = dict(records[slug])
        images_out = []
        for img in rec.get("images", []):
            stem = Path(img["file"]).stem
            files = _process_image(
                root / "data" / "images" / slug / img["file"], dist / "images" / slug, stem, sizes
            )
            entry = {k: img[k] for k in ("kind", "license", "credit", "alt", "source_url") if k in img}
            entry["urls"] = {s: f"{base}/images/{slug}/{f}" for s, f in files.items()}
            images_out.append(entry)
        rec["images"] = images_out
        rec["slug"] = slug
        rec["barcodes"] = [
            {"code": code, "type": GTIN_LENGTHS[len(code)], "gtin14": gtin14(code)}
            for code in rec.get("barcodes", [])
        ]
        rec.setdefault("verified", False)
        ordered = {k: rec[k] for k in FIELD_ORDER if k in rec}
        full.append(ordered)
        _write_json(api / "products" / f"{slug}.json", ordered)
        for bc in ordered["barcodes"]:
            by_barcode[bc["gtin14"]] = slug
            for form in barcode_forms(bc["code"]):
                _write_json(api / "barcodes" / f"{form}.json", ordered)

        names = [rec["name"], *[a["name"] for a in rec.get("aliases", [])]]
        index.append({
            "slug": slug,
            "name": rec["name"],
            "brand": rec.get("brand"),
            "size": size_label(rec.get("size"), rec.get("pack_count")) or None,
            "aliases": [a["name"] for a in rec.get("aliases", [])],
            "category": rec["category"],
            "sold_in": rec.get("sold_in", []),
            "barcodes": [bc["gtin14"] for bc in ordered["barcodes"]],
            "search": sorted({normalise_for_search(n) for n in names}),
            "thumb": images_out[0]["urls"]["thumb"] if images_out else None,
        })

    sources = load_sources(root)
    counts = publish_external(root, dist, api, base, sizes, external, sources, set(by_barcode))

    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    built = datetime.fromtimestamp(int(epoch), timezone.utc) if epoch else datetime.now(timezone.utc)
    meta = {
        "name": "ShelfLib",
        "api_version": version,
        "built_at": built.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(full),
        "barcode_count": len(by_barcode),
        "data_license": "CC0-1.0",
        "image_license": "CC0-1.0 or public domain",
        "homepage": HOMEPAGE,
    }
    api_meta = {**meta, "external_count": sum(counts.values()), "external_license_note": NOTE}
    cats = [{"slug": k, "name": v["name"], "group": v["group"]} for k, v in categories.items()]
    _write_json(api / "meta.json", api_meta)
    _write_json(api / "categories.json", cats)
    _write_json(api / "products.json", full)
    _write_json(api / "search-index.json", index)
    _write_json(api / "barcodes.json", dict(sorted(by_barcode.items())))

    bundle = {"meta": meta, "categories": cats, "products": full}
    _write_json(root / "packages" / "python" / "src" / "shelflib" / "data" / "products.json", bundle)
    _write_json(root / "packages" / "js" / "data" / "products.json", bundle)
    # Plain ES module copy, so React Native, older Node and every bundler can import it
    # without JSON import attributes. json.dumps output is valid JavaScript.
    (root / "packages" / "js" / "data" / "products.js").write_text(
        "// Generated by tools/build.py. Do not edit.\nexport default "
        + json.dumps(bundle, ensure_ascii=True, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )

    (dist / ".nojekyll").write_text("", encoding="utf-8")
    # The site is static files only; copy it as it is next to the API.
    shutil.copytree(root / "site", dist, dirs_exist_ok=True)
    print(f"Built {len(full)} products and {len(by_barcode)} barcodes into "
          f"{dist.relative_to(root)}/ (base URL {base})")
    return 0


if __name__ == "__main__":
    sys.exit(build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT))
