import io
import json
import urllib.error

import pytest

import shelflib
from shelflib import _online


def test_prefix_search_finds_indomie_first():
    assert shelflib.search("indo")[0].brand == "Indomie"


def test_search_ignores_case_and_accents():
    assert shelflib.search("NESCAFE")[0].slug == "nescafe-classic"


def test_alias_and_brand_search():
    assert shelflib.search("coke")[0].slug == "coca-cola-original-50cl"
    assert shelflib.search("semovita")[0].slug == "golden-penny-semovita-1kg"


def test_size_label():
    assert shelflib.get("indomie-instant-noodles-chicken-70g").size_label == "70 g"
    assert shelflib.get("coca-cola-original-50cl").size_label == "50 cl"
    assert shelflib.get("milo-chocolate-malt-drink").size_label == ""


def test_filters():
    gh = shelflib.search("milk", limit=50, country="gh")
    assert gh and all("GH" in p.sold_in for p in gh)
    assert all(p.category == "soft-drinks" for p in shelflib.search("a", limit=50, category="soft-drinks"))


def test_get_missing_and_limits():
    assert shelflib.get("does-not-exist") is None
    assert shelflib.search("   ") == []
    assert len(shelflib.search("a", limit=3)) == 3
    assert shelflib.search("a", limit=-1) == []


def test_check_digit():
    assert shelflib.check_digit_ok("4006381333931")
    assert shelflib.check_digit_ok("036000291452")
    assert shelflib.check_digit_ok("4 006381 333931")
    assert not shelflib.check_digit_ok("4006381333932")
    assert not shelflib.check_digit_ok("abc")


def test_lookup_unknown_or_invalid_returns_none():
    assert shelflib.lookup("4006381333931") is None
    assert shelflib.lookup("not a barcode") is None


def test_categories_have_groups():
    cats = shelflib.categories()
    assert {"slug", "name", "group"} <= set(cats[0])
    assert {c["group"] for c in cats} >= {"Groceries", "Drinks", "Household"}


# ---------- lookup_online, with the network replaced ----------

class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_open(answers, seen):
    def _open(req, timeout):
        seen.append(req.full_url)
        host = req.full_url.split("/")[2]
        answer = answers.get(host)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return FakeResponse(answer if isinstance(answer, bytes) else json.dumps(answer).encode())
    return _open


def test_online_rejects_invalid_barcode_before_any_request(monkeypatch):
    seen = []
    monkeypatch.setattr(_online._opener, "open", fake_open({}, seen))
    for bad in ["4006381333932", "123", "4006381333931/../../x", "4006381333931?x=1", "١٢٣٤٥٦٧٨"]:
        with pytest.raises(ValueError):
            shelflib.lookup_online(bad)
    assert seen == []


def test_online_finds_and_cleans(monkeypatch):
    seen = []
    answers = {"world.openfoodfacts.org": {"status": 1, "product": {
        "product_name": "<script>alert(1)</script>Nutella‮",
        "brands": "=HYPERLINK(\"x\")Ferrero",
        "quantity": "400 g",
        "image_front_url": "https://images.openfoodfacts.org/images/products/400/front.jpg",
        "extra": "ignored",
    }}}
    monkeypatch.setattr(_online._opener, "open", fake_open(answers, seen))
    hit = shelflib.lookup_online("4006381333931")
    assert hit.name == "scriptalert(1)/scriptNutella"
    assert "<" not in hit.name and "‮" not in hit.name
    assert hit.brand == 'HYPERLINK("x")Ferrero'
    assert hit.image_url.startswith("https://images.openfoodfacts.org/")
    assert hit.license == "ODbL-1.0" and "Open Database License" in hit.attribution
    assert seen == ["https://world.openfoodfacts.org/api/v2/product/4006381333931.json?fields="
                    "code,product_name,brands,quantity,image_front_url"]


def test_online_drops_images_from_other_hosts(monkeypatch):
    answers = {"world.openfoodfacts.org": {"status": 1, "product": {
        "product_name": "X", "image_front_url": "https://evil.example/tracker.jpg"}}}
    monkeypatch.setattr(_online._opener, "open", fake_open(answers, []))
    assert shelflib.lookup_online("4006381333931").image_url is None


def test_online_falls_through_sources_and_returns_none(monkeypatch):
    seen = []
    monkeypatch.setattr(_online._opener, "open", fake_open({}, seen))
    assert shelflib.lookup_online("036000291452") is None
    assert [u.split("/")[2] for u in seen] == [
        "world.openfoodfacts.org", "world.openbeautyfacts.org", "world.openproductsfacts.org"]


def test_online_oversized_or_garbage_answers_are_ignored(monkeypatch):
    answers = {
        "world.openfoodfacts.org": b"x" * 1_000_001,
        "world.openbeautyfacts.org": b"not json",
        "world.openproductsfacts.org": {"status": 1, "product": {"product_name": "Key Soap"}},
    }
    monkeypatch.setattr(_online._opener, "open", fake_open(answers, []))
    assert shelflib.lookup_online("036000291452").source == "Open Products Facts"


def test_online_unreachable_raises(monkeypatch):
    down = urllib.error.URLError("no network")
    answers = {h: down for _, h in _online.SOURCES.values()}
    monkeypatch.setattr(_online._opener, "open", fake_open(answers, []))
    with pytest.raises(shelflib.OnlineLookupError):
        shelflib.lookup_online("036000291452")


def test_lookup_and_digit_search_with_barcodes(monkeypatch):
    bundle = {"meta": {}, "categories": [], "products": [{
        "slug": "sample", "name": "Sample Product", "category": "snacks",
        "barcodes": [{"code": "036000291452", "type": "UPC-A", "gtin14": "00036000291452"}],
    }]}
    for fn in (shelflib._bundle, shelflib._products, shelflib._by_gtin14):
        fn.cache_clear()
    monkeypatch.setattr(shelflib, "_bundle", lambda: bundle)
    try:
        for scanned in ("036000291452", "0036000291452", "00036000291452", "0 36000 29145 2"):
            assert shelflib.lookup(scanned).slug == "sample"
        assert shelflib.lookup("036000291453") is None
        assert shelflib.search("0360")[0].slug == "sample"
        assert shelflib.search("36000291452")[0].slug == "sample"
    finally:
        shelflib._products.cache_clear()
        shelflib._by_gtin14.cache_clear()
