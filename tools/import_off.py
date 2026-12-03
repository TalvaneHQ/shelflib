"""Fetch products tagged Nigeria or Ghana from Open Food Facts and its sister projects.

Run by hand: python tools/import_off.py [repo_root] [--no-images] [--export SOURCE=PATH ...]

This is the only code in the repository that uses the network. Everything it gets is
untrusted: every record is cleaned and checked before it is written, and external/<source>/
is replaced in full (staged beside it, then swapped in) or not touched at all. A source that
cannot be fetched keeps its folder as it was; the others are still imported.

A source can be read from its bulk export file instead of from its search API, for example
when the host limits anonymous search and points bots to the export. Download the file by
hand (the importer never downloads it) and give it with --export, once per source, for
example --export openfoodfacts=en.openfoodfacts.org.products.csv.gz. The file is tab-separated
text with a header line, plain or gzip-compressed (by a .gz name). It is read as a stream,
line by line, never executed and never unpacked to disk. A source with an export does not
contact its search API at all. Each row goes through the same checks as an API answer, and
photos are still fetched from the projects' image hosts.
"""
from __future__ import annotations

import collections
import datetime
import gzip
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, clean_text, gtin14, parse_size, text_problems  # noqa: E402
from external import EXTERNAL_DIR, EXTERNAL_MIN_IMAGE_SIDE, load_excluded, load_sources  # noqa: E402
from validate import _check_image, barcode_problems  # noqa: E402

HOSTS = {
    "openfoodfacts": "world.openfoodfacts.org",
    "openbeautyfacts": "world.openbeautyfacts.org",
    "openproductsfacts": "world.openproductsfacts.org",
}
IMAGE_HOSTS = {
    "images.openfoodfacts.org", "static.openfoodfacts.org",
    "images.openbeautyfacts.org", "static.openbeautyfacts.org",
    "images.openproductsfacts.org", "static.openproductsfacts.org",
}  # same six hosts as _IMAGE_HOSTS in packages/python/src/shelflib/_online.py
COUNTRIES = {"nigeria": "NG", "ghana": "GH"}
PAGE_SIZE = 100
MAX_PAGES = 60
SEARCH_GAP_SECONDS = 6.0
IMAGE_GAP_SECONDS = 0.5
MAX_ANSWER_BYTES = 5_000_000
MAX_IMAGE_BYTES = 2_000_000
TIMEOUT_SECONDS = 30
USER_AGENT = "ShelfLib-importer/0.1 (+https://github.com/TalvaneHQ/shelflib)"

SEEN = "seen"  # key in the Counter that collect returns: products looked at, not dropped
_CODE_RE = re.compile(r"[0-9]{8}|[0-9]{12,14}", re.ASCII)
_IMAGE_RE = re.compile(r"https://([a-z0-9.-]+)/[A-Za-z0-9/._-]+\.(?:jpg|jpeg|png|webp)")


RETRY_WAITS = (10.0, 60.0)  # seconds to wait before each further attempt
IMAGE_RETRY_WAITS = (5.0,)
RETRY_STATUSES = (429, 502, 503, 504)
MAX_RETRY_AFTER = 300.0  # longest wait a Retry-After header can ask for
BULK_NOTICE = "freely downloaded"  # the 503 page that tells anonymous clients to use the bulk download
MAX_EXPORT_LINE = 1_000_000  # characters; a longer line in an export file is skipped
EXPORT_REQUIRED = ("code", "product_name", "countries_tags")
EXPORT_TAGS = ("en:nigeria", "en:ghana")
BULK_MESSAGE = "the source is limiting anonymous requests; use its bulk download"


class ImportFailed(Exception):
    """The run cannot continue. Nothing under external/ has been changed.

    retryable is True for failures that may pass by themselves (busy server, dropped connection).
    retry_after is the number of seconds the server asked us to wait, if it said.
    """

    def __init__(self, message: str = "", retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class _RollbackFailed(RuntimeError):
    """The swap failed and could not be undone. The staging folder holds the old data."""


def search_url(host: str, country: str, page: int) -> str:
    return (f"https://{host}/api/v2/search?countries_tags_en={country}"
            "&fields=code,product_name,product_name_en,brands,quantity,countries_tags,image_front_url"
            f"&page_size={PAGE_SIZE}&page={page}")


# ---------- one product ----------
def image_url_of(raw) -> str | None:
    value = raw.get("image_front_url") if isinstance(raw, dict) else None
    if not isinstance(value, str) or len(value) > 400:
        return None
    m = _IMAGE_RE.fullmatch(value)
    return value if m and m.group(1) in IMAGE_HOSTS else None


def _optional_text(value, limit: int) -> str | None:
    text = clean_text(value, limit)
    return text if text and not text_problems(text) else None


def _name_ok(name: str | None) -> bool:
    return (name is not None and len(name) >= 2 and not text_problems(name)
            and not all(c.isdigit() or c == " " for c in name) and parse_size(name) is None)


def to_record(raw, source: str, excluded: set[str]) -> tuple[dict | None, str | None]:
    """A stored record (without image) or None and the reason it was dropped."""
    if not isinstance(raw, dict):
        return None, "not a product object"
    code = raw.get("code")
    if not (isinstance(code, str) and _CODE_RE.fullmatch(code)) or barcode_problems(code):
        return None, "bad barcode"
    if gtin14(code) in excluded:
        return None, "excluded"
    name = next((n for n in (clean_text(raw.get(f), 100) for f in ("product_name_en", "product_name"))
                 if _name_ok(n)), None)
    if name is None:
        return None, "no usable name"
    tags = raw.get("countries_tags")
    tags = tags if isinstance(tags, list) else []
    sold_in = [c for c, tag in (("GH", "en:ghana"), ("NG", "en:nigeria")) if tag in tags]
    if not sold_in:
        return None, "not tagged Nigeria or Ghana"
    rec: dict = {"gtin14": gtin14(code), "code": code, "name": name}
    brands = raw.get("brands")
    brand = _optional_text(brands.split(",")[0], 60) if isinstance(brands, str) else None
    if brand:
        rec["brand"] = brand
    quantity = _optional_text(raw.get("quantity"), 40)
    if quantity:
        rec["quantity"] = quantity
        size = parse_size(quantity)
        if size:
            rec["size"] = size
    rec["sold_in"] = sold_in
    rec["source"] = source
    return rec, None


# ---------- network ----------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _NoRedirect, urllib.request.HTTPSHandler)


def _open(request: urllib.request.Request, timeout: float):
    return _OPENER.open(request, timeout=timeout)


def _get(url: str, limit: int) -> bytes:
    try:
        parts = urlsplit(url)
        allowed = set(HOSTS.values()) | IMAGE_HOSTS
        if (parts.scheme != "https" or parts.hostname not in allowed or parts.port is not None
                or parts.username is not None or parts.password is not None):
            raise ImportFailed(f"refusing to fetch {url[:100]!r}: only https on the Open *Facts hosts")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with _open(request, TIMEOUT_SECONDS) as response:
            data = response.read(limit + 1)
    except ImportFailed:
        raise
    except urllib.error.HTTPError as exc:  # a refused redirect (3xx) lands here too
        if exc.code == 503 and BULK_NOTICE in _error_body(exc):
            raise ImportFailed(BULK_MESSAGE) from exc
        raise ImportFailed(f"could not fetch {url[:100]!r}: HTTP Error {exc.code}: {exc.reason}",
                           retryable=exc.code in RETRY_STATUSES,
                           retry_after=_retry_after(exc)) from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:  # URLError is an OSError
        # Timeouts, resets and dropped connections may pass; a bad URL (ValueError) will not.
        raise ImportFailed(f"could not fetch {url[:100]!r}: {type(exc).__name__}: {exc}",
                           retryable=not isinstance(exc, ValueError)) from exc
    if len(data) > limit:
        raise ImportFailed(f"{url[:100]!r}: answer is larger than {limit} bytes")
    return data


def _error_body(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read(20000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - no readable body
        return ""


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    """The Retry-After header as seconds, when it is a plain non-negative number."""
    try:
        value = exc.headers.get("Retry-After") if exc.headers is not None else None
        seconds = float(value.strip()) if isinstance(value, str) else None
    except (ValueError, AttributeError):
        return None
    return seconds if seconds is not None and 0 <= seconds < float("inf") else None


def fetch_bytes(url: str, limit: int) -> bytes:
    return _get(url, limit)


def fetch_json(url: str) -> dict:
    data = _get(url, MAX_ANSWER_BYTES)
    try:
        answer = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ImportFailed(f"{url[:100]!r}: answer is not JSON") from exc
    if not isinstance(answer, dict):
        raise ImportFailed(f"{url[:100]!r}: answer is not a JSON object")
    return answer


def with_retries(fn, sleep=time.sleep, waits=RETRY_WAITS):
    """Wrap a fetch function: retry when it raises a retryable ImportFailed, waiting `waits` in turn."""
    def wrapper(*args):
        for attempt, wait in enumerate((*waits, None), 1):
            try:
                return fn(*args)
            except ImportFailed as exc:
                if not exc.retryable or wait is None:
                    raise
                if exc.retry_after is not None:
                    wait = min(exc.retry_after, MAX_RETRY_AFTER)
                print(f"retry {attempt} of {len(waits)} in {wait:g}s: {str(args[0])[:80]}",
                      file=sys.stderr)
                sleep(wait)
    return wrapper


# ---------- one source ----------
def collect(source: str, excluded: set[str], fetch=fetch_json, sleep=time.sleep):
    """(records by gtin14, image URL by gtin14, counts). The counts hold a reason per drop
    and SEEN for every product looked at."""
    host = HOSTS[source]
    fetch = with_retries(fetch, sleep)
    records: dict[str, dict] = {}
    images: dict[str, str] = {}
    counts: collections.Counter = collections.Counter()
    first = True
    for country_name, country_code in COUNTRIES.items():
        for page in range(1, MAX_PAGES + 1):
            if not first:
                sleep(SEARCH_GAP_SECONDS)
            first = False
            answer = fetch(search_url(host, country_name, page))
            products = answer.get("products") if isinstance(answer, dict) else None
            if not isinstance(products, list):
                raise ImportFailed(f"{host}: answer has no list of products (page {page})")
            for raw in products:
                counts[SEEN] += 1
                rec, reason = to_record(raw, source, excluded)
                if rec is None:
                    counts[reason] += 1
                    continue
                key = rec["gtin14"]
                if key in records:
                    records[key]["sold_in"] = sorted(set(records[key]["sold_in"]) | set(rec["sold_in"]))
                    continue
                records[key] = rec
                url = image_url_of(raw)
                if url:
                    images[key] = url
            if len(products) < PAGE_SIZE:
                break
    return records, images, counts


def _export_lines(handle):
    """Yield each line of an open text file without its newline. A line longer than
    MAX_EXPORT_LINE is yielded as None, and the rest of it is read in small pieces and dropped."""
    while True:
        line = handle.readline(MAX_EXPORT_LINE + 1)
        if not line:
            return
        if len(line) > MAX_EXPORT_LINE and not line.endswith("\n"):
            while True:
                rest = handle.readline(65536)
                if not rest or rest.endswith("\n"):
                    break
            yield None
            continue
        yield line[:-1] if line.endswith("\n") else line


def collect_from_export(source: str, path: Path, excluded: set[str]):
    """Like collect, but reads the source's bulk export file (tab-separated, optionally .gz).
    The file is untrusted: read as a stream, never unpacked, every row checked by to_record."""
    path = Path(path)
    records: dict[str, dict] = {}
    images: dict[str, str] = {}
    counts: collections.Counter = collections.Counter()
    seen_codes: set[str] = set()
    try:
        opener = gzip.open if path.name.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8-sig", errors="replace", newline="\n") as handle:
            lines = _export_lines(handle)
            header = next(lines, None)
            if not header or not header.strip():
                raise ImportFailed(f"{path.name}: the export file has no header line")
            names = [n.strip() for n in header.split("\t")]
            missing = [c for c in EXPORT_REQUIRED if c not in names]
            if missing:
                raise ImportFailed(f"{path.name}: the export file has no column: {', '.join(missing)}")
            col = {name: names.index(name) for name in (*EXPORT_REQUIRED, "brands", "quantity", "image_url")
                   if name in names}
            need = max(col[c] for c in EXPORT_REQUIRED)
            for line in lines:
                if line is None:
                    counts["malformed row"] += 1
                    continue
                if not any(tag in line for tag in EXPORT_TAGS):  # most rows: not ours, not even split
                    continue
                fields = line.rstrip("\r").split("\t")
                if len(fields) <= need:
                    counts["malformed row"] += 1
                    continue
                tags = [t.strip() for t in fields[col["countries_tags"]].split(",")]
                if not any(t in EXPORT_TAGS for t in tags):
                    continue
                counts[SEEN] += 1
                raw: dict = {"countries_tags": tags}
                for name, field in (("code", "code"), ("product_name", "product_name"), ("brands", "brands"),
                                    ("quantity", "quantity"), ("image_front_url", "image_url")):
                    if field in col and col[field] < len(fields) and fields[col[field]] != "":
                        raw[name] = fields[col[field]]
                code = raw.get("code")
                if code in seen_codes:
                    counts["duplicate row"] += 1
                    continue
                if code is not None and len(code) <= 14:  # a longer code is never valid; to_record drops it
                    seen_codes.add(code)
                rec, reason = to_record(raw, source, excluded)
                if rec is None:
                    counts[reason] += 1
                    continue
                key = rec["gtin14"]
                if key in records:
                    counts["duplicate row"] += 1
                    continue
                records[key] = rec
                url = image_url_of(raw)
                if url:
                    images[key] = url
        if not counts[SEEN]:
            raise ImportFailed(f"{path.name}: no rows tagged Nigeria or Ghana; is this the right export?")
    except ImportFailed:
        raise
    except (OSError, EOFError, zlib.error) as exc:  # missing file, not gzip, truncated, bad data
        raise ImportFailed(f"{path.name}: could not read the export file: {type(exc).__name__}: {exc}") from exc
    return records, images, counts


# ---------- the run ----------
def _stage_source(stage: Path, key: str, records: dict, image_urls: dict, images: bool,
                  fetch_image, sleep, tally: dict) -> int:
    """Write stage/<key>/. Returns the number of records written."""
    folder = stage / key
    folder.mkdir()
    fetched_any = False
    for gtin in sorted(records):
        rec = records[gtin]
        url = image_urls.get(gtin)
        if images and url:
            if fetched_any:
                sleep(IMAGE_GAP_SECONDS)
            fetched_any = True
            if _save_image(folder / "images", f"{gtin}.jpg", url, fetch_image):
                rec["image"] = f"{gtin}.jpg"
                tally["images"] += 1
            else:
                tally["image_failures"] += 1
    with open(folder / "products.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for gtin in sorted(records):
            f.write(json.dumps(records[gtin], ensure_ascii=False) + "\n")
    return len(records)


def _save_image(folder: Path, name: str, url: str, fetch_image) -> bool:
    try:
        data = fetch_image(url, MAX_IMAGE_BYTES)
    except Exception:  # noqa: BLE001 - a missing photo never fails the run
        return False
    if not isinstance(data, bytes):
        return False
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    if _check_image(path, EXTERNAL_MIN_IMAGE_SIDE, ("jpeg",)):
        path.unlink()
        return False
    return True


def run(root: Path, images: bool = True, fetch=fetch_json, fetch_image=fetch_bytes,
        sleep=time.sleep, today: str | None = None,
        exports: dict[str, Path] | None = None) -> dict:
    root = Path(root)
    exports = exports or {}
    unknown = sorted(set(exports) - set(HOSTS))
    if unknown:
        raise ValueError(f"unknown source in exports: {', '.join(unknown)}")
    base = root / EXTERNAL_DIR
    sources_path = base / "sources.yaml"
    today = today or datetime.date.today().isoformat()
    sources = load_sources(root)
    missing = [k for k in HOSTS if k not in sources]
    if missing:
        raise ImportFailed(f"external/sources.yaml has no entry for: {', '.join(missing)}")
    excluded = load_excluded(root)

    # 1. Fetch each source. A source that fails is kept as it is; the others go on.
    fetched: dict[str, tuple[dict, dict]] = {}
    failed: dict[str, str] = {}
    seen = 0
    dropped: collections.Counter = collections.Counter()
    used_api = False
    for key in HOSTS:
        if key not in exports and used_api:
            sleep(SEARCH_GAP_SECONDS)
        try:
            if key in exports:
                records, image_urls, counts = collect_from_export(key, exports[key], excluded)
            else:
                used_api = True
                records, image_urls, counts = collect(key, excluded, fetch, sleep)
        except ImportFailed as exc:
            failed[key] = str(exc)
            continue
        seen += counts.pop(SEEN, 0)
        dropped.update(counts)
        fetched[key] = (records, image_urls)

    # Keep a barcode in one source only, in the order of HOSTS, counting the kept sources too.
    kept_codes = {key: _stored_gtins(base / key) for key in failed}
    collected: dict[str, tuple[dict, dict]] = {}
    claimed: set[str] = set()
    for n, key in enumerate(HOSTS):
        if key in failed:
            claimed |= kept_codes[key]
            continue
        records, image_urls = fetched[key]
        later_kept: set[str] = set().union(*(kept_codes[k] for k in list(HOSTS)[n + 1:] if k in failed))
        for gtin in [g for g in records if g in claimed or g in later_kept]:
            del records[gtin]
            image_urls.pop(gtin, None)
            dropped["already in an earlier source" if gtin in claimed
                    else "already in a source that was not refreshed"] += 1
        claimed.update(records)
        collected[key] = (records, image_urls)

    if not collected:  # every source failed: nothing changes
        return {"seen": seen, "kept": 0, "dropped": dict(dropped), "images": 0, "image_failures": 0,
                "per_source": {}, "failed": failed}

    # 2. Stage the new folders and sources.yaml beside the old ones.
    tally = {"images": 0, "image_failures": 0}
    per_source: dict[str, int] = {}
    fetch_image = with_retries(fetch_image, sleep, IMAGE_RETRY_WAITS)
    stage = Path(tempfile.mkdtemp(prefix=".import-", dir=base))
    keep_stage = False
    try:
        for key, (records, image_urls) in collected.items():
            per_source[key] = _stage_source(stage, key, records, image_urls, images,
                                            fetch_image, sleep, tally)
        entries = yaml.safe_load(sources_path.read_text(encoding="utf-8"))
        for entry in entries:
            if isinstance(entry, dict) and entry.get("key") in per_source:
                entry["fetched"] = today
                entry["records"] = per_source[entry["key"]]
        new_sources = stage / "sources.yaml"
        new_sources.write_text(
            yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")

        # 3. Swap. Renames only; undo them if one fails.
        _swap(base, stage, list(per_source))
    except _RollbackFailed:
        keep_stage = True
        print(f"The swap failed and could not be undone. The old data is in {stage / 'old'}",
              file=sys.stderr)
        raise
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)

    return {"seen": seen, "kept": sum(per_source.values()), "dropped": dict(dropped),
            "images": tally["images"], "image_failures": tally["image_failures"],
            "per_source": per_source, "failed": failed}


def _stored_gtins(folder: Path) -> set[str]:
    """The gtin14 of every record already in a source folder. Unreadable lines are skipped."""
    out: set[str] = set()
    path = folder / "products.jsonl"
    if not path.is_file() or path.is_symlink():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            gtin = json.loads(line).get("gtin14")
        except (ValueError, AttributeError):
            continue
        if isinstance(gtin, str):
            out.add(gtin)
    return out


def _swap(base: Path, stage: Path, keys: list[str]) -> None:
    old = stage / "old"
    old.mkdir()
    done: list[tuple[str, bool]] = []
    try:
        for key in keys + ["sources.yaml"]:
            live = base / key
            had = os.path.lexists(live)
            if had:
                os.rename(live, old / key)
            done.append((key, had))
            os.rename(stage / key, live)
    except BaseException as exc:
        try:
            for key, had in reversed(done):
                live = base / key
                if os.path.lexists(live):
                    if live.is_dir() and not live.is_symlink():
                        shutil.rmtree(live)
                    else:
                        live.unlink()
                if had:
                    os.rename(old / key, live)
        except Exception as undo:
            raise _RollbackFailed(f"rollback failed: {undo}") from exc
        raise


def _parse_args(argv: list[str]):
    """(root or None, images, exports) or None when the usage is wrong."""
    positional: list[str] = []
    exports: dict[str, Path] = {}
    images = True
    it = iter(argv)
    for arg in it:
        if arg == "--no-images":
            images = False
        elif arg == "--export" or arg.startswith("--export="):
            value = arg[len("--export="):] if arg.startswith("--export=") else next(it, "")
            source, _, name = value.partition("=")
            if source not in HOSTS or not name or source in exports or not Path(name).is_file():
                return None
            exports[source] = Path(name)
        elif arg.startswith("--"):
            return None
        else:
            positional.append(arg)
    if len(positional) > 1:
        return None
    return (Path(positional[0]) if positional else ROOT), images, exports


def main(argv: list[str]) -> int:
    parsed = _parse_args(argv)
    if parsed is None:
        print("usage: python tools/import_off.py [repo_root] [--no-images] [--export SOURCE=PATH ...]\n"
              f"  SOURCE is one of: {', '.join(HOSTS)}; each at most once; PATH must be a file",
              file=sys.stderr)
        return 2
    root, images, exports = parsed
    for key in HOSTS:
        how = f"export file {exports[key].name}" if key in exports else "search API"
        print(f"{key}: reading from {how}")
    try:
        result = run(root, images=images, exports=exports)
    except ImportFailed as exc:
        print(f"Import failed, nothing was changed: {exc}", file=sys.stderr)
        return 1
    failed = result["failed"]
    if failed and not result["per_source"]:
        print("Every source failed, nothing was changed.", file=sys.stderr)
    print(f"seen {result['seen']}, kept {result['kept']}, "
          f"photos {result['images']} (failed {result['image_failures']})")
    for key, n in result["per_source"].items():
        print(f"  {key}: {n}")
    for reason, n in sorted(result["dropped"].items()):
        print(f"  dropped {n}: {reason}")
    for key, message in failed.items():
        print(f"  FAILED {key} (kept as it was): {message}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
