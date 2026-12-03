"""The importer. No test opens a socket: fetch, fetch_image and sleep are always fakes."""
from __future__ import annotations

import gzip
import io
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import import_off  # noqa: E402
from extfixture import clean_external  # noqa: E402
from external import validate_external  # noqa: E402
from import_off import ImportFailed, collect, collect_from_export, image_url_of, run, to_record  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "off"
GOOD = {"code": "40822938", "product_name": "Fanta 0,5", "brands": "Fanta, Coca-Cola", "quantity": "500 ml",
        "countries_tags": ["en:nigeria", "en:austria"]}
IMG = "https://images.openfoodfacts.org/images/products/40822938/front_en.3.400.jpg"


def jpeg(size=(200, 200), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buf, fmt)
    return buf.getvalue()


def prod(code="40822938", name="Fanta", tags=("en:nigeria",), **extra) -> dict:
    return {"code": code, "product_name": name, "countries_tags": list(tags), **extra}


def make_fetch(answers: dict, calls: list | None = None):
    """answers: {(host, country, page): products list}. Anything else is an empty page."""
    def fetch(url: str) -> dict:
        parts = urlsplit(url)
        q = parse_qs(parts.query)
        key = (parts.hostname, q["countries_tags_en"][0], int(q["page"][0]))
        if calls is not None:
            calls.append(key)
        value = answers.get(key, [])
        if isinstance(value, Exception):
            raise value
        return {"products": value}
    return fetch


FOOD = "world.openfoodfacts.org"
BEAUTY = "world.openbeautyfacts.org"


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    clean_external(tmp_path)
    return tmp_path


def no_sleep(_seconds):
    pass


def no_image(url, limit):
    raise ImportFailed("no images in this test")


def do_run(repo, answers, **kw):
    kw.setdefault("fetch_image", no_image)
    kw.setdefault("sleep", no_sleep)
    kw.setdefault("today", "2026-12-03")
    return run(repo, fetch=make_fetch(answers), **kw)


def lines(repo: Path, source="openfoodfacts") -> list[dict]:
    path = repo / "external" / source / "products.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


# ---------- to_record ----------
def test_to_record_good():
    assert to_record(GOOD, "openfoodfacts", set()) == ({
        "gtin14": "00000040822938", "code": "40822938", "name": "Fanta 0,5", "brand": "Fanta",
        "quantity": "500 ml", "size": {"amount": 500, "unit": "ml"}, "sold_in": ["NG"],
        "source": "openfoodfacts"}, None)


@pytest.mark.parametrize("bad", ["75cl", "12345", "x", "{{7*7}}"])
def test_product_name_used_when_english_name_fails_checks(bad):
    rec, _ = to_record({**GOOD, "product_name": "Bottled water", "product_name_en": bad},
                       "openfoodfacts", set())
    assert rec["name"] == "Bottled water"


def test_english_name_preferred():
    rec, _ = to_record({**GOOD, "product_name": "Agua embotellada", "product_name_en": "Bottled water"},
                       "openfoodfacts", set())
    assert rec["name"] == "Bottled water"


@pytest.mark.parametrize("raw,reason", [
    (["not", "a", "dict"], "not a product object"),
    ({**GOOD, "code": "4082293X"}, "bad barcode"),
    ({**GOOD, "code": 40822938}, "bad barcode"),
    ({**GOOD, "code": "40822939"}, "bad barcode"),
    ({**GOOD, "code": "2000000000008"}, "bad barcode"),
    ({**GOOD, "code": "0040822938"}, "bad barcode"),
    ({**GOOD, "code": "00040822938"}, "bad barcode"),
    ({**GOOD, "code": "٤٠٨٢٢٩٣٨"}, "bad barcode"),
    ({k: v for k, v in GOOD.items() if k != "product_name"}, "no usable name"),
    ({**GOOD, "product_name": "6156000010687"}, "no usable name"),
    ({**GOOD, "product_name": "75cl"}, "no usable name"),
    ({**GOOD, "product_name": "x"}, "no usable name"),
    ({**GOOD, "product_name": "{{7*7}}"}, "no usable name"),
    ({**GOOD, "product_name": ["a", "b"]}, "no usable name"),
    ({**GOOD, "product_name": 12}, "no usable name"),
    ({**GOOD, "countries_tags": ["en:france"]}, "not tagged Nigeria or Ghana"),
    ({**GOOD, "countries_tags": "en:nigeria"}, "not tagged Nigeria or Ghana"),
])
def test_to_record_drops(raw, reason):
    assert to_record(raw, "openfoodfacts", {"00012345678905"}) == (None, reason)


@pytest.mark.parametrize("code", ["012345678905", "0012345678905", "00012345678905"])
def test_excluded_in_any_zero_padded_form(code):
    assert to_record({**GOOD, "code": code}, "openfoodfacts", {"00012345678905"}) == (None, "excluded")


def test_hostile_text_cleaned_not_crashing(repo):
    raw = {"code": "40822938", "product_name": "=<b>Milo</b>\u202e", "brands": "<script>", "quantity": "=1+1",
           "countries_tags": ["en:ghana"]}
    rec, _ = to_record(raw, "openfoodfacts", set())
    assert rec["name"] == "bMilo/b"
    long, _ = to_record({**raw, "product_name": "a" * 50_000}, "openfoodfacts", set())
    assert long["name"] == "a" * 100
    # Everything the importer writes for hostile input must pass the validator.
    result = do_run(repo, {(FOOD, "nigeria", 1): [
        {**raw, "countries_tags": ["en:nigeria"]},
        {**raw, "code": "5449000000996", "product_name": "a" * 50_000, "brands": "\n,x", "quantity": "x" * 500},
        {**raw, "code": "4006381333931", "product_name_en": "Milo \u202e\u200b\U0001f600", "brands": "&amp;"},
    ]})
    assert result["kept"] == 3
    errors, _, records = validate_external(repo, set())
    assert errors == [] and len(records) == 3


def test_quantity_without_plain_size():
    rec, _ = to_record({**GOOD, "quantity": "40 x 70 g"}, "openfoodfacts", set())
    assert rec["quantity"] == "40 x 70 g"
    assert "size" not in rec


def test_image_url_of():
    assert image_url_of({"image_front_url": IMG}) == IMG
    for bad in (IMG.replace("https", "http"), "https://example.org/a.jpg", IMG + "?x=1",
                "https://images.openfoodfacts.org/a@b.jpg", 5, None):
        assert image_url_of({"image_front_url": bad}) is None
    assert image_url_of("nope") is None


# ---------- collect ----------
def test_collect_pages_until_short_page():
    calls, sleeps = [], []
    answers = {(FOOD, "nigeria", 1): [prod(f"{i:08d}"[:-1] + "0") for i in range(100)],
               (FOOD, "nigeria", 2): [prod() for _ in range(30)]}
    collect("openfoodfacts", set(), make_fetch(answers, calls), sleeps.append)
    assert calls == [(FOOD, "nigeria", 1), (FOOD, "nigeria", 2), (FOOD, "ghana", 1)]
    assert sleeps == [6.0, 6.0]


def test_collect_stops_at_max_pages(monkeypatch):
    monkeypatch.setattr(import_off, "MAX_PAGES", 3)
    calls = []
    full = {(FOOD, c, p): [prod() for _ in range(100)] for c in ("nigeria", "ghana") for p in range(1, 10)}
    collect("openfoodfacts", set(), make_fetch(full, calls), no_sleep)
    assert len(calls) == 6


def test_collect_merges_countries():
    answers = {(FOOD, "nigeria", 1): [prod(tags=["en:nigeria", "en:ghana"], name="Fanta")],
               (FOOD, "ghana", 1): [prod(tags=["en:ghana"], name="Fanta")]}
    records, _, counts = collect("openfoodfacts", set(), make_fetch(answers), no_sleep)
    assert list(records) == ["00000040822938"]
    assert records["00000040822938"]["sold_in"] == ["GH", "NG"]
    assert counts["seen"] == 2


@pytest.mark.parametrize("answer", [{}, {"products": None}, {"products": "x"}, {"products": {"a": 1}}])
def test_collect_bad_answer_is_failure(answer):
    with pytest.raises(ImportFailed):
        collect("openfoodfacts", set(), lambda url: answer, no_sleep)


def test_collect_fixture_mix():
    page = json.loads((FIXTURES / "food-nigeria-1.json").read_text())
    empty = json.loads((FIXTURES / "empty.json").read_text())
    records, images, counts = collect(
        "openfoodfacts", set(), lambda url: page if "countries_tags_en=nigeria" in url else empty, no_sleep)
    assert sorted(records) == ["00000040822938", "04006381333931", "05449000000996"]
    assert records["05449000000996"]["name"] == "Coca-Cola Original"
    assert records["04006381333931"]["name"] == "bStabilo/b"
    assert dict(counts) == {"seen": 9, "bad barcode": 1, "no usable name": 2,
                            "not tagged Nigeria or Ghana": 1, "not a product object": 1}
    assert images == {"00000040822938": IMG}


# ---------- run ----------
def test_run_writes_sorted_jsonl_and_counts(repo):
    answers = {(FOOD, "nigeria", 1): [prod("5449000000996", "Coca-Cola"), prod("40822938", "Fanta"),
                                      prod("4082293X", "Bad"), "junk"]}
    result = do_run(repo, answers)
    assert result == {"seen": 4, "kept": 2, "dropped": {"bad barcode": 1, "not a product object": 1},
                      "images": 0, "image_failures": 0, "failed": {},
                      "per_source": {"openfoodfacts": 2, "openbeautyfacts": 0, "openproductsfacts": 0}}
    assert [r["code"] for r in lines(repo)] == ["40822938", "5449000000996"]
    errors, _, records = validate_external(repo, set())
    assert errors == [] and len(records) == 2
    sources = yaml.safe_load((repo / "external" / "sources.yaml").read_text())
    assert [s["key"] for s in sources] == ["openfoodfacts", "openbeautyfacts", "openproductsfacts"]
    assert [(s["fetched"], s["records"]) for s in sources] == [("2026-12-03", 2), ("2026-12-03", 0), ("2026-12-03", 0)]
    assert sources[0]["license"] == "ODbL-1.0" and sources[0]["what"].startswith("Barcodes")
    assert not [p for p in (repo / "external").iterdir() if p.name.startswith(".")]


def test_run_prefers_first_source(repo):
    answers = {(FOOD, "nigeria", 1): [prod("012345678905", "Food one")],
               (BEAUTY, "nigeria", 1): [prod("0012345678905", "Beauty one")]}
    result = do_run(repo, answers)
    assert result["kept"] == 1
    assert result["dropped"] == {"already in an earlier source": 1}
    assert [r["name"] for r in lines(repo)] == ["Food one"]
    assert lines(repo, "openbeautyfacts") == []
    assert validate_external(repo, set())[0] == []


def test_run_replaces_source_in_full(repo):
    folder = repo / "external" / "openfoodfacts"
    (folder / "images").mkdir(parents=True)
    old = {"gtin14": "00000000000017", "code": "00000017", "name": "Old thing", "sold_in": ["NG"],
           "source": "openfoodfacts", "image": "00000000000017.jpg"}
    (folder / "products.jsonl").write_text(json.dumps(old) + "\n")
    (folder / "images" / "00000000000017.jpg").write_bytes(jpeg())
    do_run(repo, {(FOOD, "nigeria", 1): [prod("40822938", "Fanta")]})
    assert [r["code"] for r in lines(repo)] == ["40822938"]
    assert not (folder / "images" / "00000000000017.jpg").exists()
    assert validate_external(repo, set())[0] == []


def snapshot(repo: Path) -> dict:
    return {str(p.relative_to(repo)): p.read_bytes() for p in sorted((repo / "external").rglob("*")) if p.is_file()}


def seed_existing(repo: Path) -> None:
    folder = repo / "external" / "openfoodfacts"
    (folder / "images").mkdir(parents=True)
    (folder / "products.jsonl").write_text("old\n")
    (folder / "images" / "00000000000017.jpg").write_bytes(jpeg())


def test_run_network_failure_leaves_files_alone(repo):
    seed_existing(repo)
    before = snapshot(repo)
    answers = {(FOOD, "nigeria", 1): [prod() for _ in range(100)],
               (FOOD, "nigeria", 2): ImportFailed("boom")}
    result = do_run(repo, answers)
    assert set(result["failed"]) == {"openfoodfacts"} and "boom" in result["failed"]["openfoodfacts"]
    after = snapshot(repo)
    food = lambda snap: {p: b for p, b in snap.items() if "/openfoodfacts/" in p}  # noqa: E731
    assert food(after) == food(before) and len(food(before)) == 2
    assert not [p for p in (repo / "external").iterdir() if p.name.startswith(".")]


def test_run_unexpected_error_while_writing_leaves_files_alone(repo, monkeypatch):
    seed_existing(repo)
    before = snapshot(repo)

    def explode(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(import_off, "_save_image", explode)
    answers = {(FOOD, "nigeria", 1): [prod(image_front_url=IMG)]}
    with pytest.raises(RuntimeError):
        do_run(repo, answers, fetch_image=lambda u, n: jpeg())
    assert snapshot(repo) == before
    assert not [p for p in (repo / "external").iterdir() if p.name.startswith(".")]


@pytest.mark.parametrize("answer", [b"\x89PNG\r\n\x1a\n" + b"0" * 50, "raise", jpeg((50, 50)), b"", jpeg(fmt="PNG")])
def test_bad_image_keeps_record(repo, answer):
    def fetch_image(url, limit):
        if answer == "raise":
            raise ImportFailed("nope")
        return answer
    result = do_run(repo, {(FOOD, "nigeria", 1): [prod(image_front_url=IMG)]}, fetch_image=fetch_image)
    assert result["images"] == 0 and result["image_failures"] == 1 and result["kept"] == 1
    assert "image" not in lines(repo)[0]
    assert not list((repo / "external" / "openfoodfacts").glob("images/*"))
    assert validate_external(repo, set())[0] == []


def test_good_image_saved(repo):
    sleeps = []
    answers = {(FOOD, "nigeria", 1): [prod(image_front_url=IMG), prod("5449000000996", "Coke", image_front_url=IMG)]}
    result = do_run(repo, answers, fetch_image=lambda u, n: jpeg(), sleep=sleeps.append)
    assert result["images"] == 2
    assert lines(repo)[0]["image"] == "00000040822938.jpg"
    assert (repo / "external" / "openfoodfacts" / "images" / "00000040822938.jpg").is_file()
    assert 0.5 in sleeps
    assert validate_external(repo, set())[0] == []


def test_no_images_flag(repo):
    called = []
    do_run(repo, {(FOOD, "nigeria", 1): [prod(image_front_url=IMG)]}, images=False,
           fetch_image=lambda u, n: called.append(u))
    assert called == [] and "image" not in lines(repo)[0]


# ---------- network guard ----------
@pytest.mark.parametrize("url", [
    "https://example.org/x", "http://world.openfoodfacts.org/x", "https://world.openfoodfacts.org:444/x",
    "https://user@world.openfoodfacts.org/x", "ftp://world.openfoodfacts.org/x",
])
def test_fetch_refuses_other_hosts(monkeypatch, url):
    def boom(*a, **k):
        pytest.fail("a connection was attempted")
    monkeypatch.setattr(import_off, "_open", boom)
    with pytest.raises(ImportFailed):
        import_off.fetch_json(url)
    with pytest.raises(ImportFailed):
        import_off.fetch_bytes(url, 10)


class FakeResponse:
    def __init__(self, data: bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return self.data[:n]


def test_fetch_caps_size_and_parses(monkeypatch):
    seen = {}

    def opener(request, timeout):
        seen["ua"] = request.get_header("User-agent")
        return FakeResponse(b'{"products": []}')
    monkeypatch.setattr(import_off, "_open", opener)
    assert import_off.fetch_json("https://world.openfoodfacts.org/api") == {"products": []}
    assert seen["ua"] == import_off.USER_AGENT
    with pytest.raises(ImportFailed):
        import_off.fetch_bytes("https://images.openfoodfacts.org/a.jpg", 5)
    monkeypatch.setattr(import_off, "_open", lambda r, t: FakeResponse(b"[1]"))
    with pytest.raises(ImportFailed):
        import_off.fetch_json("https://world.openfoodfacts.org/api")
    monkeypatch.setattr(import_off, "_open", lambda r, t: FakeResponse(b"not json"))
    with pytest.raises(ImportFailed):
        import_off.fetch_json("https://world.openfoodfacts.org/api")


def test_redirects_refused():
    handler = import_off._NoRedirect()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/") is None


# ---------- retries ----------
def flaky(answers, failures, retryable=True):
    """make_fetch, but the first `failures` calls raise."""
    inner = make_fetch(answers)
    state = {"calls": 0}

    def fetch(url):
        state["calls"] += 1
        if state["calls"] <= failures:
            raise ImportFailed("HTTP Error 503", retryable=retryable)
        return inner(url)
    fetch.state = state
    return fetch


def test_retry_then_success(repo):
    fetch = flaky({(FOOD, "nigeria", 1): [prod()]}, 2)
    sleeps = []
    result = run(repo, fetch=fetch, fetch_image=no_image, sleep=sleeps.append, today="2026-12-03")
    assert result["kept"] == 1
    assert sleeps[:2] == [10.0, 60.0]
    assert validate_external(repo, set())[0] == []


def test_retries_give_up_and_leave_files_alone(repo, capsys):
    seed_existing(repo)
    before = snapshot(repo)
    fetch = flaky({}, 99)
    sleeps = []
    result = run(repo, fetch=fetch, fetch_image=no_image, sleep=sleeps.append)
    assert set(result["failed"]) == set(import_off.HOSTS) and result["per_source"] == {}
    assert fetch.state["calls"] == 9  # 3 attempts for each of the 3 sources
    assert sleeps.count(10.0) == 3 and sleeps.count(60.0) == 3
    assert snapshot(repo) == before
    assert capsys.readouterr().err.count("retry ") == 6


def test_non_retryable_not_retried(repo):
    fetch = flaky({}, 99, retryable=False)
    run(repo, fetch=fetch, fetch_image=no_image, sleep=no_sleep)
    assert fetch.state["calls"] == 3  # once per source


def test_image_retried_once_then_failure(repo):
    calls, sleeps = [], []

    def fetch_image(url, limit):
        calls.append(url)
        raise ImportFailed("HTTP Error 503", retryable=True)
    result = run(repo, fetch=make_fetch({(FOOD, "nigeria", 1): [prod(image_front_url=IMG)]}),
                 fetch_image=fetch_image, sleep=sleeps.append, today="2026-12-03")
    assert len(calls) == 2 and 5.0 in sleeps
    assert result["image_failures"] == 1 and result["kept"] == 1


def test_get_marks_retryable(monkeypatch):
    import urllib.error

    def failing(exc):
        def opener(request, timeout):
            raise exc
        return opener
    cases = [(urllib.error.HTTPError("u", 503, "busy", {}, None), True),
             (urllib.error.HTTPError("u", 429, "slow", {}, None), True),
             (urllib.error.HTTPError("u", 500, "broken", {}, None), False),
             (urllib.error.HTTPError("u", 404, "gone", {}, None), False),
             (urllib.error.HTTPError("u", 302, "moved", {}, None), False),
             (TimeoutError("t"), True), (ConnectionResetError("r"), True),
             (urllib.error.URLError("dns"), True)]
    for exc, retryable in cases:
        monkeypatch.setattr(import_off, "_open", failing(exc))
        with pytest.raises(ImportFailed) as info:
            import_off.fetch_json("https://world.openfoodfacts.org/x")
        assert info.value.retryable is retryable, exc
    monkeypatch.setattr(import_off, "_open", lambda r, t: FakeResponse(b"nope"))
    with pytest.raises(ImportFailed) as info:
        import_off.fetch_json("https://world.openfoodfacts.org/x")
    assert not info.value.retryable
    with pytest.raises(ImportFailed) as info:
        import_off.fetch_json("https://example.org/x")
    assert not info.value.retryable


def test_opener_ignores_proxies():
    import urllib.request
    # The default opener adds a ProxyHandler that reads environment variables; ours has none.
    assert not any(isinstance(h, urllib.request.ProxyHandler) for h in import_off._OPENER.handlers)


def test_failed_rollback_keeps_staging(repo, monkeypatch, capsys):
    seed_existing(repo)
    real = import_off.os.rename
    state = {"n": 0}

    def rename(a, b):
        state["n"] += 1
        if state["n"] == 2:  # the first move into place fails...
            raise OSError("fail")
        if state["n"] >= 3:  # ...and so does the undo
            raise OSError("undo fail")
        return real(a, b)
    monkeypatch.setattr(import_off.os, "rename", rename)
    with pytest.raises(import_off._RollbackFailed):
        do_run(repo, {(FOOD, "nigeria", 1): [prod()]})
    stages = [p for p in (repo / "external").iterdir() if p.name.startswith(".import-")]
    assert len(stages) == 1 and str(stages[0]) in capsys.readouterr().err


# ---------- one source failing ----------
FAIL = ImportFailed("HTTP Error 503: busy", retryable=True)
OLD_FOOD = {"gtin14": "00000000000017", "code": "00000017", "name": "Old food", "sold_in": ["NG"],
            "source": "openfoodfacts"}


def seed_food(repo: Path, *records: dict) -> None:
    folder = repo / "external" / "openfoodfacts"
    folder.mkdir()
    (folder / "products.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    path = repo / "external" / "sources.yaml"
    entries = yaml.safe_load(path.read_text())
    entries[0].update(fetched="2026-01-01", records=len(records))
    path.write_text(yaml.safe_dump(entries, sort_keys=False, width=1000))


def test_failed_source_kept_others_replaced(repo):
    seed_food(repo, {**OLD_FOOD, "image": "00000000000017.jpg"})
    (repo / "external" / "openfoodfacts" / "images").mkdir()
    (repo / "external" / "openfoodfacts" / "images" / "00000000000017.jpg").write_bytes(jpeg())
    old = {p: b for p, b in snapshot(repo).items() if "openfoodfacts/" in p}
    old_entry = yaml.safe_load((repo / "external" / "sources.yaml").read_text())[0]
    answers = {(FOOD, "nigeria", 1): FAIL,
               (BEAUTY, "nigeria", 1): [prod("40822938", "Cream")]}
    result = do_run(repo, answers)
    assert list(result["failed"]) == ["openfoodfacts"] and "503" in result["failed"]["openfoodfacts"]
    assert result["per_source"] == {"openbeautyfacts": 1, "openproductsfacts": 0}
    assert {p: b for p, b in snapshot(repo).items() if "openfoodfacts/" in p} == old
    sources = yaml.safe_load((repo / "external" / "sources.yaml").read_text())
    assert sources[0] == old_entry
    assert [(s["fetched"], s["records"]) for s in sources[1:]] == [("2026-12-03", 1), ("2026-12-03", 0)]
    assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Cream"]
    assert validate_external(repo, set())[0] == []


def test_every_source_failing_changes_nothing(repo):
    seed_food(repo, OLD_FOOD)
    before = snapshot(repo)
    result = do_run(repo, {(h, c, 1): FAIL for h in (FOOD, BEAUTY, "world.openproductsfacts.org")
                           for c in ("nigeria", "ghana")})
    assert set(result["failed"]) == set(import_off.HOSTS) and result["kept"] == 0
    assert snapshot(repo) == before


def test_kept_earlier_source_drops_barcode_from_later_one(repo):
    seed_food(repo, OLD_FOOD)
    answers = {(FOOD, "nigeria", 1): FAIL,
               (BEAUTY, "nigeria", 1): [prod("00000017", "Same thing"), prod("40822938", "Cream")]}
    result = do_run(repo, answers)
    assert result["dropped"] == {"already in an earlier source": 1}
    assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Cream"]
    assert validate_external(repo, set())[0] == []


def test_kept_later_source_drops_barcode_from_fresh_earlier_one(repo):
    folder = repo / "external" / "openbeautyfacts"
    folder.mkdir()
    old = {**OLD_FOOD, "source": "openbeautyfacts", "name": "Old beauty"}
    (folder / "products.jsonl").write_text(json.dumps(old) + "\n")
    path = repo / "external" / "sources.yaml"
    entries = yaml.safe_load(path.read_text())
    entries[1].update(fetched="2026-01-01", records=1)
    path.write_text(yaml.safe_dump(entries, sort_keys=False, width=1000))
    answers = {(BEAUTY, "nigeria", 1): FAIL,
               (FOOD, "nigeria", 1): [prod("00000017", "Same thing"), prod("40822938", "Fanta")]}
    result = do_run(repo, answers)
    assert result["dropped"] == {"already in a source that was not refreshed": 1}
    assert [r["name"] for r in lines(repo)] == ["Fanta"]
    assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Old beauty"]
    assert validate_external(repo, set())[0] == []


def test_cli_exit_code_and_report(repo, monkeypatch, capsys):
    results = [{"seen": 1, "kept": 1, "dropped": {}, "images": 0, "image_failures": 0,
                "per_source": {"openbeautyfacts": 1}, "failed": {"openfoodfacts": "the source is busy"}},
               {"seen": 1, "kept": 1, "dropped": {}, "images": 0, "image_failures": 0,
                "per_source": {"openbeautyfacts": 1}, "failed": {}}]
    monkeypatch.setattr(import_off, "run", lambda *a, **k: results.pop(0))
    assert import_off.main([str(repo)]) == 1
    assert "openfoodfacts" in capsys.readouterr().err
    assert import_off.main([str(repo)]) == 0


# ---------- retry policy ----------
def http_error(code, headers=None, body=b""):
    import urllib.error
    return urllib.error.HTTPError("https://world.openfoodfacts.org/x", code, "msg", headers or {},
                                  io.BytesIO(body))


def waits_for(monkeypatch, headers, attempts=2):
    calls = {"n": 0}

    def opener(request, timeout):
        calls["n"] += 1
        raise http_error(503, headers)
    monkeypatch.setattr(import_off, "_open", opener)
    sleeps = []
    fetch = import_off.with_retries(import_off.fetch_json, sleeps.append)
    with pytest.raises(ImportFailed):
        fetch("https://world.openfoodfacts.org/x")
    return sleeps, calls["n"]


def test_retry_after_replaces_wait(monkeypatch):
    sleeps, calls = waits_for(monkeypatch, {"Retry-After": "120"})
    assert sleeps == [120.0, 120.0] and calls == 3


def test_retry_after_capped(monkeypatch):
    assert waits_for(monkeypatch, {"Retry-After": "9999"})[0] == [300.0, 300.0]


@pytest.mark.parametrize("value", ["soon", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", "nan"])
def test_bad_retry_after_ignored(monkeypatch, value):
    assert waits_for(monkeypatch, {"Retry-After": value})[0] == [10.0, 60.0]


def test_bulk_download_notice_not_retried(monkeypatch):
    calls = []

    def opener(request, timeout):
        calls.append(1)
        raise http_error(503, body=b"<html>Anonymous clients are limited. Data can be freely downloaded.</html>")
    monkeypatch.setattr(import_off, "_open", opener)
    sleeps = []
    with pytest.raises(ImportFailed) as info:
        import_off.with_retries(import_off.fetch_json, sleeps.append)("https://world.openfoodfacts.org/x")
    assert len(calls) == 1 and sleeps == []
    assert str(info.value) == "the source is limiting anonymous requests; use its bulk download"


def test_plain_503_still_retried(monkeypatch):
    waits_for(monkeypatch, {})
    assert import_off.RETRY_WAITS == (10.0, 60.0) and 500 not in import_off.RETRY_STATUSES


# ---------- bulk export files ----------
BEAUTY_HOST = "world.openbeautyfacts.org"
HEADER = ["url", "image_url", "countries_tags", "quantity", "code", "brands", "product_name", "extra"]


def export_row(code="40822938", name="Fanta", tags="en:nigeria,en:austria", brands="Fanta, Coca-Cola",
               quantity="500 ml", image="") -> str:
    row = {"url": "u", "image_url": image, "countries_tags": tags, "quantity": quantity, "code": code,
           "brands": brands, "product_name": name, "extra": "x"}
    return "\t".join(row[h] for h in HEADER)


def write_export(path: Path, rows: list[str], header: list[str] = HEADER) -> Path:
    text = "\t".join(header) + "\n" + "".join(r + "\n" for r in rows)
    if path.name.endswith(".gz"):
        path.write_bytes(gzip.compress(text.encode("utf-8")))
    else:
        path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("name", ["en.off.csv", "en.off.csv.gz"])
def test_export_matches_to_record(tmp_path, name):
    path = write_export(tmp_path / name, [
        export_row(image=IMG), export_row("5449000000996", "Coca-Cola", "en:ghana", "", ""),
        export_row("4006381333931", "Stabilo", "en:france"), export_row("4000000000000", "Other", "")])
    records, images, counts = collect_from_export("openfoodfacts", path, set())
    want, _ = to_record({"code": "40822938", "product_name": "Fanta", "brands": "Fanta, Coca-Cola",
                         "quantity": "500 ml", "countries_tags": ["en:nigeria", "en:austria"]},
                        "openfoodfacts", set())
    assert records["00000040822938"] == want
    assert records["05449000000996"]["sold_in"] == ["GH"]
    assert "brand" not in records["05449000000996"] and "quantity" not in records["05449000000996"]
    assert sorted(records) == ["00000040822938", "05449000000996"]
    assert images == {"00000040822938": IMG}
    assert dict(counts) == {"seen": 2}


@pytest.mark.parametrize("image", ["http://images.openfoodfacts.org/a.jpg", "https://example.org/a.jpg"])
def test_export_image_url_checked(tmp_path, image):
    path = write_export(tmp_path / "e.csv", [export_row(image=image)])
    records, images, _ = collect_from_export("openfoodfacts", path, set())
    assert list(records) == ["00000040822938"] and images == {}


def test_export_hostile_rows(repo, tmp_path):
    rows = [export_row("40822938", "<b>Milo</b> {{7*7}} Drink"), export_row("5449000000996", "=SUM(A1)"),
            export_row("4006381333931", "a" * 50_000), export_row("4082293X", "Bad code"),
            export_row("", "No code"), export_row("7622210449283", 'The "Big" one'),
            "short\ten:ghana", export_row("4000539000003", "x" * 1_000_001), "", "\t\t"]
    path = write_export(tmp_path / "e.csv.gz", rows)
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert counts["malformed row"] == 2 and counts["bad barcode"] == 2
    assert records["07622210449283"]["name"] == 'The "Big" one'
    assert records["04006381333931"]["name"] == "a" * 100
    result = run(repo, fetch=make_fetch({}), fetch_image=no_image, sleep=no_sleep, today="2026-12-03",
                 exports={"openfoodfacts": path})
    assert result["failed"] == {} and result["kept"] == len(records)
    errors, _, found = validate_external(repo, set())
    assert errors == [] and len(found) == len(records)


def test_export_long_line_skipped_whole(tmp_path):
    long_line = export_row("4000539000003", "Fine") + "\t" + "y" * 2_500_000
    path = write_export(tmp_path / "e.csv", [long_line, export_row()])
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert list(records) == ["00000040822938"] and counts["malformed row"] == 1


def test_export_duplicate_barcode_first_wins(tmp_path):
    path = write_export(tmp_path / "e.csv", [export_row(name="First"), export_row(name="Second")])
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert records["00000040822938"]["name"] == "First" and counts["duplicate row"] == 1


def test_run_with_export_skips_that_search(repo, tmp_path):
    path = write_export(tmp_path / "food.csv.gz", [export_row(image=IMG)])
    calls = []

    def fetch(url):
        calls.append(urlsplit(url).hostname)
        assert urlsplit(url).hostname != FOOD, "the food search API must not be contacted"
        return {"products": [prod("5449000000996", "Lotion")] if urlsplit(url).hostname == BEAUTY_HOST
                and "nigeria" in url else []}
    result = run(repo, fetch=fetch, fetch_image=lambda u, n: jpeg(), sleep=no_sleep, today="2026-12-03",
                 exports={"openfoodfacts": path})
    assert result["failed"] == {} and result["kept"] == 2 and result["images"] == 1
    assert result["per_source"] == {"openfoodfacts": 1, "openbeautyfacts": 1, "openproductsfacts": 0}
    assert set(calls) == {BEAUTY_HOST, "world.openproductsfacts.org"}
    assert lines(repo)[0]["image"] == "00000040822938.jpg"
    assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Lotion"]
    sources = yaml.safe_load((repo / "external" / "sources.yaml").read_text())
    assert [(s["fetched"], s["records"]) for s in sources] == [("2026-12-03", 1)] * 2 + [("2026-12-03", 0)]
    assert validate_external(repo, set())[0] == []


def test_bad_exports_fail_only_that_source(repo, tmp_path):
    corrupt = tmp_path / "bad.csv.gz"
    corrupt.write_bytes(b"this is not gzip")
    nocol = write_export(tmp_path / "nocol.csv", [export_row()], header=["code", "product_name", "x"])
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    seed_existing(repo)
    for path in (corrupt, nocol, empty, tmp_path / "missing.csv"):
        before = {p: b for p, b in snapshot(repo).items() if "/openfoodfacts/" in p}
        result = run(repo, fetch=make_fetch({(BEAUTY, "nigeria", 1): [prod("40822938", "Cream")]}),
                     fetch_image=no_image, sleep=no_sleep, today="2026-12-03", exports={"openfoodfacts": path})
        assert list(result["failed"]) == ["openfoodfacts"] and path.name in result["failed"]["openfoodfacts"]
        assert {p: b for p, b in snapshot(repo).items() if "/openfoodfacts/" in p} == before
        assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Cream"]


def test_missing_column_message(tmp_path):
    path = write_export(tmp_path / "e.csv", [], header=["code", "product_name"])
    with pytest.raises(ImportFailed, match="countries_tags"):
        collect_from_export("openfoodfacts", path, set())


def test_cli_export_usage_errors(repo, tmp_path):
    good = write_export(tmp_path / "e.csv", [export_row()])
    before = snapshot(repo)
    for argv in (["--export", f"nosuch={good}"], ["--export", f"openfoodfacts={good}", "--export",
                                                  f"openfoodfacts={good}"],
                 ["--export", f"openfoodfacts={tmp_path / 'missing.csv'}"], ["--export", "openfoodfacts"],
                 ["--export"]):
        assert import_off.main([str(repo), *argv]) == 2
    assert snapshot(repo) == before
    assert not [p for p in (repo / "external").iterdir() if p.name.startswith(".")]


def test_cli_reports_how_each_source_was_read(repo, tmp_path, monkeypatch, capsys):
    good = write_export(tmp_path / "food.csv", [export_row()])
    seen = {}
    monkeypatch.setattr(import_off, "run", lambda root, **k: seen.update(k) or {
        "seen": 1, "kept": 1, "dropped": {}, "images": 0, "image_failures": 0,
        "per_source": {"openfoodfacts": 1}, "failed": {}})
    assert import_off.main([str(repo), "--export", f"openfoodfacts={good}", "--no-images"]) == 0
    out = capsys.readouterr().out
    assert "openfoodfacts: reading from export file food.csv" in out and str(tmp_path) not in out
    assert "openbeautyfacts: reading from search API" in out
    assert seen == {"images": False, "exports": {"openfoodfacts": good}}


def test_export_short_rows_counted_only_when_tagged(tmp_path):
    path = write_export(tmp_path / "e.csv", ["short\tline", "a\ten:ghana", "\t\t", export_row()])
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert list(records) == ["00000040822938"] and counts["malformed row"] == 1 and counts["seen"] == 1


def test_export_line_length_boundary(tmp_path):
    ok = export_row("4000539000003", "Fine")
    ok += "\t" + "y" * (1_000_000 - len(ok) - 1)
    assert len(ok) == 1_000_000
    path = write_export(tmp_path / "e.csv", [ok, ok + "y", export_row()])
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert sorted(records) == ["00000040822938", "04000539000003"] and counts["malformed row"] == 1


def test_export_long_code_not_remembered_but_dropped(tmp_path):
    path = write_export(tmp_path / "e.csv", [export_row("1" * 30, "Long code"), export_row()])
    records, _, counts = collect_from_export("openfoodfacts", path, set())
    assert list(records) == ["00000040822938"] and counts["bad barcode"] == 1


def test_export_byte_order_mark(tmp_path):
    path = tmp_path / "e.csv"
    path.write_bytes("\ufeff".encode("utf-8") + ("\t".join(HEADER) + "\n" + export_row() + "\n").encode())
    assert list(collect_from_export("openfoodfacts", path, set())[0]) == ["00000040822938"]


def test_run_unknown_export_source_is_value_error(repo, tmp_path):
    with pytest.raises(ValueError):
        run(repo, fetch=make_fetch({}), fetch_image=no_image, sleep=no_sleep,
            exports={"nosuch": tmp_path / "x.csv"})


def test_truncated_gzip_and_wrong_file_fail_only_that_source(repo, tmp_path):
    seed_existing(repo)
    rows = [export_row(code=f"{i:07d}".ljust(8, "0")[:7] + "0") for i in range(500)]
    full = gzip.compress(("\t".join(HEADER) + "\n" + "".join(r + "\n" for r in rows)).encode())
    cut = tmp_path / "cut.csv.gz"
    cut.write_bytes(full[: len(full) // 2])
    wrong = write_export(tmp_path / "wrong.csv", [export_row(tags="en:france")])
    for path, text in ((cut, "cut.csv.gz"), (wrong, "no rows tagged Nigeria or Ghana; is this the right export?")):
        before = {p: b for p, b in snapshot(repo).items() if "/openfoodfacts/" in p}
        result = run(repo, fetch=make_fetch({(BEAUTY, "nigeria", 1): [prod("40822938", "Cream")]}),
                     fetch_image=no_image, sleep=no_sleep, today="2026-12-03", exports={"openfoodfacts": path})
        assert list(result["failed"]) == ["openfoodfacts"] and text in result["failed"]["openfoodfacts"]
        assert {p: b for p, b in snapshot(repo).items() if "/openfoodfacts/" in p} == before
        assert [r["name"] for r in lines(repo, "openbeautyfacts")] == ["Cream"]
