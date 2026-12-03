"""The external/ layer: layout, record checks and the text helpers it relies on."""
from __future__ import annotations

import copy
import io
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from common import clean_text, parse_size, text_problems  # noqa: E402
from extfixture import clean_external  # noqa: E402
from build import build  # noqa: E402
from external import validate_external  # noqa: E402
from validate import validate_all, validate_repo  # noqa: E402

BASE = {
    "gtin14": "00000040822938", "code": "40822938", "name": "Fanta Orange", "brand": "Fanta",
    "quantity": "500 ml", "size": {"amount": 500, "unit": "ml"}, "sold_in": ["NG"],
    "source": "openfoodfacts",
}


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    for name in ("schema", "site"):
        shutil.copytree(ROOT / name, tmp_path / name)
    clean_external(tmp_path)
    shutil.copy(ROOT / "shelflib.toml", tmp_path / "shelflib.toml")
    (tmp_path / "data" / "products").mkdir(parents=True)
    (tmp_path / "data" / "images").mkdir()
    shutil.copy(ROOT / "data" / "categories.yaml", tmp_path / "data" / "categories.yaml")
    return tmp_path


def jpeg(size=(200, 200), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buf, fmt)
    return buf.getvalue()


def set_count(repo: Path, source: str, count: int) -> None:
    path = repo / "external" / "sources.yaml"
    sources = yaml.safe_load(path.read_text())
    for s in sources:
        if s["key"] == source:
            s["records"] = count
    path.write_text(yaml.safe_dump(sources, sort_keys=False))


def put(repo: Path, source: str, records, images=(), raw_lines=None, count=None) -> None:
    folder = repo / "external" / source
    (folder / "images").mkdir(parents=True, exist_ok=True)
    lines = raw_lines if raw_lines is not None else [
        json.dumps(r) for r in sorted(records, key=lambda r: r["gtin14"] if isinstance(r, dict) else "")
    ]
    (folder / "products.jsonl").write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    for name in images:
        (folder / "images" / name).write_bytes(jpeg())
    set_count(repo, source, len(lines) if count is None else count)


def run(repo: Path, catalogue=frozenset()):
    return validate_external(repo, set(catalogue))


def joined(repo: Path, **kw) -> str:
    return "\n".join(run(repo, **kw)[0])


def rec(**changes) -> dict:
    r = copy.deepcopy(BASE)
    r.update(changes)
    return r


def test_empty_external_is_valid(repo):
    errors, _, records = run(repo)
    assert errors == [] and records == []


def test_missing_external_folder_is_valid(repo):
    shutil.rmtree(repo / "external")
    errors, _, records = run(repo)
    assert errors == [] and records == []


def test_good_record_passes(repo):
    put(repo, "openfoodfacts", [BASE])
    errors, _, records = run(repo)
    assert errors == []
    assert len(records) == 1


def test_clean_text():
    assert clean_text(" =<b>Milo</b>​ ") == "bMilo/b"
    assert clean_text(5) is None
    assert len(clean_text("x" * 500, 40)) == 40


def test_clean_text_cut_leaves_no_trailing_space():
    out = clean_text("word " * 20, 10)
    assert out == "word word" and not text_problems(out)


def test_parse_size():
    assert parse_size("500 ml") == {"amount": 500, "unit": "ml"}
    assert parse_size("70g") == {"amount": 70, "unit": "g"}
    assert parse_size("1,5 L") == {"amount": 1.5, "unit": "l"}
    assert isinstance(parse_size("500 ml")["amount"], int)
    for bad in ("40 x 70 g", "16 FL OZ (473 ml)", "0 g", "premium quality", ""):
        assert parse_size(bad) is None


BAD = {
    "unknown key": rec(extra=1),
    "bad check digit": rec(code="40822939", gtin14="00000040822939"),
    "in-store barcode": rec(code="2000000000008", gtin14="02000000000008"),
    "gtin14 mismatch": rec(gtin14="00000040822945"),
    "wrong source": rec(source="openbeautyfacts"),
    "script in name": rec(name="<script>"),
    "formula name": rec(name="=SUM(A1)"),
    "short name": rec(name="F"),
    "long name": rec(name="F" * 101),
    "bad country": rec(sold_in=["FR"]),
    "empty sold_in": rec(sold_in=[]),
    "bad unit": rec(size={"amount": 5, "unit": "oz"}),
    "missing image": rec(image="00000040822938.jpg"),
}


@pytest.mark.parametrize("record", list(BAD.values()), ids=list(BAD))
def test_bad_record_rejected(repo, record):
    put(repo, "openfoodfacts", [record])
    assert "products.jsonl" in joined(repo)


@pytest.mark.parametrize("line", ["not json", "[1, 2]"], ids=["not json", "json list"])
def test_bad_line_rejected(repo, line):
    put(repo, "openfoodfacts", [], raw_lines=[line])
    assert "products.jsonl" in joined(repo)


def test_unsorted_lines_rejected(repo):
    a, b = rec(), rec(code="12345670", gtin14="00000012345670")
    put(repo, "openfoodfacts", [], raw_lines=[json.dumps(a), json.dumps(b)])
    assert "products.jsonl" in joined(repo)


def test_duplicate_barcode_in_file_rejected(repo):
    put(repo, "openfoodfacts", [], raw_lines=[json.dumps(BASE)] * 2)
    assert "products.jsonl" in joined(repo)


def test_same_barcode_in_two_sources_rejected(repo):
    a = rec(code="012345678905", gtin14="00012345678905")
    b = rec(code="0012345678905", gtin14="00012345678905", source="openbeautyfacts")
    put(repo, "openfoodfacts", [a])
    put(repo, "openbeautyfacts", [b])
    assert "openbeautyfacts/products.jsonl" in joined(repo)


def test_excluded_barcode_rejected(repo):
    (repo / "external" / "exclude.yaml").write_text(
        yaml.safe_dump([{"barcode": "0000040822938", "reason": "Owner asked"}]))
    put(repo, "openfoodfacts", [BASE])
    assert "products.jsonl" in joined(repo)


def test_records_count_must_match(repo):
    put(repo, "openfoodfacts", [BASE], count=5)
    assert "sources.yaml" in joined(repo)


def test_unexpected_file_rejected(repo):
    put(repo, "openfoodfacts", [BASE])
    (repo / "external" / "openfoodfacts" / "notes.txt").write_text("hi")
    assert "notes.txt" in joined(repo)


def test_unknown_source_folder_rejected(repo):
    (repo / "external" / "mystery").mkdir()
    assert "mystery" in joined(repo)


def test_symlink_rejected(repo):
    put(repo, "openfoodfacts", [BASE])
    (repo / "external" / "link").symlink_to(repo / "external" / "openfoodfacts")
    assert "link" in joined(repo)


def test_unreferenced_image_rejected(repo):
    put(repo, "openfoodfacts", [BASE], images=["00000040822938.jpg"])
    assert "00000040822938.jpg" in joined(repo)


def test_png_named_jpg_rejected(repo):
    put(repo, "openfoodfacts", [rec(image="00000040822938.jpg")])
    (repo / "external" / "openfoodfacts" / "images" / "00000040822938.jpg").write_bytes(jpeg(fmt="PNG"))
    assert "00000040822938.jpg" in joined(repo)


def test_small_image_rejected(repo):
    put(repo, "openfoodfacts", [rec(image="00000040822938.jpg")])
    (repo / "external" / "openfoodfacts" / "images" / "00000040822938.jpg").write_bytes(jpeg((50, 50)))
    assert "00000040822938.jpg" in joined(repo)


def test_300px_image_accepted(repo):
    put(repo, "openfoodfacts", [rec(image="00000040822938.jpg")])
    (repo / "external" / "openfoodfacts" / "images" / "00000040822938.jpg").write_bytes(jpeg((300, 300)))
    assert joined(repo) == ""


def test_barcode_also_in_catalogue_is_warning(repo):
    (repo / "data" / "products" / "fanta-orange.yaml").write_text(
        "name: Fanta Orange\ncategory: snacks\nsold_in: [NG]\ndescription: A plain description.\n"
        "barcodes: ['40822938']\nimages: []\n")
    put(repo, "openfoodfacts", [BASE])
    errors, warnings, records, external = validate_all(repo)
    assert errors == []
    assert any("fanta-orange" in w and "openfoodfacts" in w for w in warnings)
    assert len(external) == 1 and "fanta-orange" in records


def test_validate_repo_unchanged(repo):
    put(repo, "openfoodfacts", [rec(name="<script>")])
    assert len(validate_repo(repo)) == 3
    assert validate_repo(repo)[0] == []


@pytest.mark.parametrize("value", [[1], {"a": 1}, 5, None, True], ids=["list", "dict", "number", "null", "bool"])
@pytest.mark.parametrize("field", ["gtin14", "code", "name", "brand", "quantity", "size", "sold_in", "source", "image"])
def test_wrong_types_are_errors_not_crashes(repo, field, value):
    put(repo, "openfoodfacts", [], raw_lines=[json.dumps({**BASE, field: value})])
    errors, _, records = run(repo)
    assert errors and records == []


@pytest.mark.parametrize("bad", [
    [{"key": "openfoodfacts", 1: "x"}],
    {"key": "openfoodfacts"},
    ["not a mapping"],
], ids=["mixed keys", "not a list", "entry not a mapping"])
def test_malformed_sources_yaml_is_error(repo, bad):
    (repo / "external" / "sources.yaml").write_text(yaml.safe_dump(bad))
    assert "sources.yaml" in joined(repo)


@pytest.mark.parametrize("bad", [{"barcode": "40822938"}, ["text"], [{1: "a", "barcode": "x"}]],
                         ids=["not a list", "entry not a mapping", "mixed keys"])
def test_malformed_exclude_yaml_is_error(repo, bad):
    (repo / "external" / "exclude.yaml").write_text(yaml.safe_dump(bad))
    assert "exclude.yaml" in joined(repo)


def test_bad_source_key_never_used_as_path(repo):
    path = repo / "external" / "sources.yaml"
    sources = yaml.safe_load(path.read_text())
    sources[0]["key"] = "../data"
    path.write_text(yaml.safe_dump(sources))
    (repo / "data" / "products.jsonl").write_text("not read\n")
    errors, _, _ = run(repo)
    assert any("key" in e for e in errors)
    assert not any("data/products.jsonl" in e for e in errors)


# ---------- publishing (build) ----------
SECOND = {"gtin14": "00123456789012", "code": "123456789012", "name": "Plain Biscuit",  # UPC-A
          "sold_in": ["GH"], "source": "openbeautyfacts"}


def jpeg_file(size=(300, 200), payload=b"", exif=None) -> bytes:
    buf = io.BytesIO()
    kw = {"exif": exif} if exif is not None else {}
    Image.new("RGB", size, (200, 120, 40)).save(buf, "JPEG", **kw)
    return buf.getvalue() + payload


def built(repo: Path, *records, photo: bytes | None = None, photo_for=BASE) -> Path:
    """Fill the temp repo with imported records and build it. Returns dist/api/v1."""
    (repo / "packages" / "python" / "src" / "shelflib").mkdir(parents=True)
    (repo / "packages" / "js").mkdir(parents=True)
    by_source: dict[str, list] = {}
    for r in records:
        by_source.setdefault(r["source"], []).append(r)
    for source, recs in by_source.items():
        put(repo, source, recs)
    if photo is not None:
        folder = repo / "external" / photo_for["source"] / "images"
        (folder / f"{photo_for['gtin14']}.jpg").write_bytes(photo)
    assert build(repo) == 0
    return repo / "dist" / "api" / "v1"


def with_photo(r: dict) -> dict:
    return dict(r, image=f"{r['gtin14']}.jpg")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_build_writes_external_files(repo):
    api = built(repo, with_photo(BASE), SECOND, photo=jpeg_file())
    for name in ("sources.json", "external/products.json", "external/search-index.json",
                 "external/barcodes/40822938.json", "external/barcodes/00000040822938.json"):
        assert (api / name).is_file(), name
    products = read(api / "external" / "products.json")
    assert len(products) == 2
    shot = next(p for p in products if p["barcode"]["code"] == "40822938")
    assert shot["image"]["urls"]["thumb"].endswith("/images/external/00000040822938-thumb.webp")
    images = repo / "dist" / "images" / "external"
    with Image.open(images / "00000040822938-thumb.webp") as im:
        assert max(im.size) <= 160
    with Image.open(images / "00000040822938-medium.webp") as im:
        assert im.width <= 300  # never enlarged
    assert not [p for p in products if "image" in p and p is not shot]


def test_published_record_shape(repo):
    api = built(repo, with_photo(BASE), photo=jpeg_file())
    out = read(api / "external" / "products.json")[0]
    base = out["image"]["urls"]["thumb"].rsplit("/images/", 1)[0]
    assert list(out) == ["barcode", "name", "brand", "quantity", "size", "sold_in", "checked",
                         "source", "source_key", "source_url", "license", "attribution", "image"]
    url = "https://world.openfoodfacts.org/product/40822938"
    assert out["barcode"] == {"code": "40822938", "type": "EAN-8", "gtin14": "00000040822938"}
    assert out["name"] == "Fanta Orange" and out["brand"] == "Fanta"
    assert out["quantity"] == "500 ml" and out["size"] == {"amount": 500, "unit": "ml"}
    assert out["sold_in"] == ["NG"] and out["checked"] is False
    assert out["source"] == "Open Food Facts" and out["source_key"] == "openfoodfacts"
    assert out["source_url"] == url and out["license"] == "ODbL-1.0"
    assert out["attribution"] == (f"Product data from Open Food Facts ({url}), "
                                  "available under the Open Database License.")
    assert out["image"] == {
        "urls": {"thumb": f"{base}/images/external/00000040822938-thumb.webp",
                 "medium": f"{base}/images/external/00000040822938-medium.webp"},
        "license": "CC-BY-SA-3.0", "license_url": "https://creativecommons.org/licenses/by-sa/3.0/",
        "credit": "Open Food Facts contributors",
        "changes": "Resized and re-encoded."}
    # Optional keys are left out when unknown.
    api2 = built_again(repo, SECOND)
    bare = read(api2 / "external" / "products.json")[0]
    assert list(bare) == ["barcode", "name", "sold_in", "checked", "source", "source_key",
                          "source_url", "license", "attribution"]


def built_again(repo: Path, *records) -> Path:
    shutil.rmtree(repo / "external" / "openfoodfacts")
    set_count(repo, "openfoodfacts", 0)
    for source, recs in {r["source"]: [r] for r in records}.items():
        put(repo, source, recs)
    assert build(repo) == 0
    return repo / "dist" / "api" / "v1"


def test_search_index_entry(repo):
    api = built(repo, with_photo(BASE), photo=jpeg_file())
    [entry] = read(api / "external" / "search-index.json")
    assert list(entry) == ["gtin14", "name", "brand", "size", "sold_in", "source", "search", "thumb"]
    assert entry["size"] == "500 ml" and entry["source"] == "openfoodfacts"
    assert entry["search"] == ["fanta orange"]  # brand already in the name
    assert entry["thumb"].endswith("00000040822938-thumb.webp")


def test_barcode_files_for_every_form(repo):
    api = built(repo, SECOND)
    names = {p.stem for p in (api / "external" / "barcodes").glob("*.json")}
    assert names == {"123456789012", "0123456789012", "00123456789012"}


def test_catalogue_barcode_wins(repo):
    (repo / "data" / "products" / "test-fanta.yaml").write_text(
        'name: Test Fanta\ncategory: snacks\nsold_in: [NG]\ndescription: A plain description.\n'
        'images: []\nbarcodes: ["40822938"]\n', encoding="utf-8")
    api = built(repo, BASE, SECOND)
    assert (api / "barcodes" / "40822938.json").is_file()
    assert not (api / "external" / "barcodes" / "40822938.json").exists()
    assert len(read(api / "external" / "products.json")) == 1
    assert read(api / "meta.json")["external_count"] == 1
    assert read(api / "meta.json")["external_license_note"].startswith("Records under external/")


def test_cc0_files_hold_no_imported_data(repo):
    (repo / "data" / "products" / "test-biscuit.yaml").write_text(
        'name: Test Biscuit\ncategory: snacks\nsold_in: [NG]\ndescription: A plain description.\n'
        'images: []\n', encoding="utf-8")
    api = built(repo, BASE, SECOND)
    files = [api / "products.json", api / "search-index.json", api / "barcodes.json",
             repo / "packages" / "python" / "src" / "shelflib" / "data" / "products.json",
             repo / "packages" / "js" / "data" / "products.json"]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert "Fanta Orange" not in text and "Plain Biscuit" not in text, f
        assert "external_count" not in text or f.name == "meta.json", f
    assert not (api / "products" / "00000040822938.json").exists()


def test_sources_json_counts(repo):
    api = built(repo, BASE, SECOND)
    sources = read(api / "sources.json")
    assert [s["key"] for s in sources] == ["openfoodfacts", "openbeautyfacts", "openproductsfacts"]
    assert [s["records"] for s in sources] == [1, 1, 0]
    assert all("record_url" not in s for s in sources)
    assert sources[0]["license"] == "ODbL-1.0" and sources[0]["image_license"] == "CC-BY-SA-3.0"


def test_build_with_no_external_records(repo):
    (repo / "packages" / "python" / "src" / "shelflib").mkdir(parents=True)
    (repo / "packages" / "js").mkdir(parents=True)
    assert build(repo) == 0
    api = repo / "dist" / "api" / "v1"
    assert read(api / "external" / "products.json") == []
    assert [s["records"] for s in read(api / "sources.json")] == [0, 0, 0]
    assert read(api / "meta.json")["external_count"] == 0


def test_build_strips_image_metadata(repo):
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMaker"
    exif[0x8825] = {2: (6.0, 27.0, 0.0)}
    photo = jpeg_file(exif=exif, payload=b"<?php system($_GET['c']); ?>")
    built(repo, with_photo(BASE), photo=photo)
    out = sorted((repo / "dist" / "images" / "external").glob("*.webp"))
    assert [p.name for p in out] == ["00000040822938-medium.webp", "00000040822938-thumb.webp"]
    for p in out:
        raw = p.read_bytes()
        assert b"SecretCameraMaker" not in raw and b"php" not in raw
        with Image.open(p) as im:
            assert not im.getexif()
            assert "exif" not in im.info and "xmp" not in im.info and "icc_profile" not in im.info


def test_slug_external_is_reserved(repo):
    (repo / "data" / "products" / "external.yaml").write_text(
        "name: Test Product\ncategory: snacks\nbarcodes: ['40822938']\nsold_in: [NG]\n"
        "description: A plain description.\nimages: []\n")
    errors = validate_repo(repo)[0]
    assert any("'external' is reserved" in e for e in errors), errors
