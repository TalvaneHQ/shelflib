# Imported Records and Credits Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a second, separately licensed set of product records imported from Open Food Facts and its sister projects, published beside the CC0 catalogue in the API and the site, with a credits page.

**Architecture:** Imported data lives in `external/` (outside the CC0 `data/` folder) as one JSONL file and one image folder per source. A hand-run importer writes it; the validator checks it on every pull request; the build publishes it under `api/v1/external/` and `images/external/`. The site loads it after the catalogue and shows it labelled as imported and unchecked. The packages do not change.

**Tech Stack:** Python 3.13 standard library, PyYAML, jsonschema, Pillow, pytest (all already pinned in `tools/requirements.txt`); the site is plain HTML, CSS and one vanilla JS file.

**Spec:** `docs/superpowers/specs/2026-12-02-external-sources-design.md`

## Global Constraints

- Nothing from an outside source goes into `data/`, the existing `api/v1/` files (`products.json`, `search-index.json`, `barcodes.json`, `barcodes/`, `products/`), or `packages/`.
- The existing API v1 files keep their shape. `meta.json` only gains keys.
- No new dependency. `tools/requirements.txt` does not change.
- The build and the tests never touch the network. Only `tools/import_off.py`, run by hand, does.
- Imported text is untrusted: `text_problems` and `barcode_problems` apply to every imported record; the site inserts it with `textContent` only (the existing `h()` helper), never `innerHTML`.
- Only three hosts are ever contacted: `world.openfoodfacts.org`, `world.openbeautyfacts.org`, `world.openproductsfacts.org`, plus their image hosts listed in `packages/python/src/shelflib/_online.py` (`_IMAGE_HOSTS`). HTTPS only, redirects refused.
- An empty imported set (sources listed, no records, no source folders) is a supported state everywhere.
- Source keys: `openfoodfacts`, `openbeautyfacts`, `openproductsfacts`. Licence ids: `ODbL-1.0` for data, `CC-BY-SA-3.0` for photos.
- Site Content Security Policy does not change.
- Work on branch `external-sources`. Run tests with
  `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests`.

## Review Focus

1. The importer loses the network halfway through a source: the files already in `external/<source>/` must be left exactly as they were (test in Task 3).
2. One barcode reported in two zero-padded forms by two sources (12 digits in one, 13 in another) is one record, kept from the preferred source (test in Task 3; cross-folder duplicate is a validator error, test in Task 1).
3. OFF fields of the wrong type or hostile content (`product_name` as a list or number, HTML, `{{ }}`, a leading `=`, invisible characters, a 50,000-character string): the importer drops or cleans the record and never crashes (test in Task 3).
4. A barcode that is in the imported set and later added to the CC0 catalogue: the build publishes only the CC0 record, and no `external/barcodes/<digits>.json` exists for it (test in Task 2).
5. The site when the external files are missing, empty or slow: the catalogue works as before, the credits page says there are no imported records yet, and `#/b/<digits>` does not say "not on our shelves" before the external data has loaded or failed (browser check in Task 5).

---

### Task 1: External layout and validator

**Files:**
- Create: `tools/external.py`, `external/sources.yaml`, `external/exclude.yaml`, `external/LICENSE.md`, `tests/test_external.py`
- Modify: `tools/common.py` (add `clean_text`, `parse_size`), `tools/validate.py` (`_check_image` gains parameters; add `validate_all`; `main` uses it)

**Interfaces:**
- Produces, in `tools/common.py`:
  - `clean_text(value, limit: int = 160) -> str | None`: the same rules as `_clean` in `packages/python/src/shelflib/_online.py` (NFC; control, format, private-use and surrogate characters become spaces; `<` and `>` removed; whitespace collapsed; leading `= + - @` and spaces stripped; cut to `limit`; non-strings and empty results give `None`).
  - `parse_size(text: str) -> dict | None`: `{"amount": number, "unit": unit}` only when the whole text is one number and one unit from `g kg ml cl l`, any letter case, optional space, comma or dot decimal ("500 ml", "70g", "1,5 L"). Amount must be above 0 and at most 100000. Whole numbers come back as `int`. Anything else gives `None`.
- Produces, in `tools/validate.py`:
  - `_check_image(path, min_side: int = MIN_IMAGE_SIDE, formats: tuple[str, ...] = ("jpeg", "png", "webp")) -> list[str]`
  - `validate_all(root: Path = ROOT) -> tuple[list[str], list[str], dict, list[dict]]`: `validate_repo` plus the external pass; returns errors, warnings, catalogue records, external records. `validate_repo` keeps its signature and behaviour. `external.py` is imported inside the function to avoid a circular import.
- Produces, in `tools/external.py`:
  - `EXTERNAL_DIR = "external"`, `EXTERNAL_MIN_IMAGE_SIDE = 100`, `MAX_LINE_BYTES = 2048`, `MAX_JSONL_BYTES = 5 * 1024 * 1024`
  - `load_sources(root: Path) -> dict[str, dict]`: `sources.yaml` entries by `key`; `{}` when `external/` does not exist.
  - `load_excluded(root: Path) -> set[str]`: the `gtin14` of every barcode in `exclude.yaml`.
  - `validate_external(root: Path, catalogue_gtins: set[str]) -> tuple[list[str], list[str], list[dict]]`: errors, warnings, records from all sources sorted by `gtin14`.
- `external/sources.yaml` is a list. Each entry has exactly these keys: `key`, `name`, `url`, `record_url` (contains `{code}`), `license`, `license_name`, `license_url`, `image_license`, `image_license_url`, `attribution`, `what`, `fetched` (ISO date or null), `records` (integer). Initial content: the three sources, `fetched: null`, `records: 0`. Values for Open Food Facts: `url: https://world.openfoodfacts.org`, `record_url: https://world.openfoodfacts.org/product/{code}`, `license: ODbL-1.0`, `license_name: Open Database License`, `license_url: https://opendatacommons.org/licenses/odbl/1-0/`, `image_license: CC-BY-SA-3.0`, `image_license_url: https://creativecommons.org/licenses/by-sa/3.0/`, `attribution: Product data from Open Food Facts (https://world.openfoodfacts.org), available under the Open Database License.`, `what: Barcodes, names, brands, sizes and front photos of products tagged Nigeria or Ghana.` The other two follow the same pattern with their own names and hosts.
- `external/exclude.yaml` is a list of `{barcode: "<digits>", reason: "<text>"}`. Initial content: `[]`.
- `external/LICENSE.md`: states that this folder is not CC0; data is ODbL 1.0 from the three projects, photos CC BY-SA 3.0 by their contributors; the attribution sentences; what ShelfLib changed (kept only records tagged Nigeria or Ghana with a valid barcode and a name, cleaned text, kept five fields, resized and re-encoded photos); marked as a draft pending legal review.
- A stored record line has only these keys: `gtin14`, `code`, `name`, `source` (required), `sold_in` (required, non-empty, only `NG` and `GH`), and optional `brand`, `quantity`, `size`, `image`.

Rules `validate_external` enforces, each with the file and line number in the message:

- Under `external/`: only `LICENSE.md`, `sources.yaml`, `exclude.yaml`, and folders named after a source key holding `products.jsonl` and an `images/` folder of `<gtin14>.jpg` files. No symlinks, no hidden files, nothing else.
- `sources.yaml`: a list of mappings with exactly the keys above; unique `key` matching `SLUG_RE`; `url`, `license_url`, `image_license_url` pass `_check_url`; text values pass `text_problems` (skip `record_url`, which must start with `https://` and contain `{code}` once).
- `exclude.yaml`: a list of `{barcode, reason}`; barcode is 8, 12, 13 or 14 ASCII digits; reason is 3 to 200 characters and passes `text_problems`.
- `products.jsonl`: file at most `MAX_JSONL_BYTES`; each line at most `MAX_LINE_BYTES`, valid JSON, an object with only known keys.
- `code` passes the schema pattern and `barcode_problems`; `gtin14 == gtin14(code)`; lines strictly ascending by `gtin14`; no `gtin14` twice in a file or across folders; `source` equals the folder name; `gtin14` not in the exclude list.
- `name` 2 to 100 characters, `brand` 1 to 60, `quantity` 1 to 40; every string passes `text_problems`.
- `size`: `amount` a number above 0 and at most 100000, `unit` in the schema's unit list.
- `image`, when present, equals `<gtin14>.jpg` and the file passes `_check_image(path, EXTERNAL_MIN_IMAGE_SIDE, ("jpeg",))`. Every file in `images/` is referenced by a record.
- `records` in `sources.yaml` equals the number of lines in that source's file (0 when the folder is absent).
- A `gtin14` also in `catalogue_gtins`: a warning naming both.

- [ ] **Step 1: Write the failing tests** in `tests/test_external.py`. Reuse the `repo` fixture pattern from `tests/test_security.py` (copy the fixture; also copy `external/sources.yaml`, `exclude.yaml` and `LICENSE.md` from the real repo into the temp repo). Helpers: `put(repo, source, records, images=())` writes a sorted JSONL and JPEG files (make a JPEG with Pillow, 200x200). A valid base record: `{"gtin14":"00000040822938","code":"40822938","name":"Fanta Orange","brand":"Fanta","quantity":"500 ml","size":{"amount":500,"unit":"ml"},"sold_in":["NG"],"source":"openfoodfacts"}` with `records: 1` set in the temp `sources.yaml`.

  Tests, one assertion target each:
  - `test_empty_external_is_valid`: no source folders gives no errors and `[]` records.
  - `test_missing_external_folder_is_valid`: delete `external/`; no errors.
  - `test_good_record_passes` and returns one record.
  - `test_clean_text`: `clean_text(" =<b>Milo</b>​ ") == "bMilo/b"`, `clean_text(5) is None`, `clean_text("x" * 500, 40)` has length 40.
  - `test_parse_size`: `"500 ml"` gives `{"amount": 500, "unit": "ml"}`; `"70g"` gives 70 g; `"1,5 L"` gives `{"amount": 1.5, "unit": "l"}`; `"40 x 70 g"`, `"16 FL OZ (473 ml)"`, `"0 g"`, `"premium quality"`, `""` give `None`.
  - Parametrised `test_bad_record_rejected` over: unknown key; bad check digit (`40822939`); in-store barcode (`2000000000008`); `gtin14` not matching `code`; `source` not the folder name; name with `<script>`; name `"=SUM(A1)"`; name of 1 character; name of 101 characters; `sold_in` `["FR"]`; `sold_in` empty; `size` unit `"oz"`; `image` naming a missing file; line that is not JSON; line that is a JSON list. Each asserts at least one error mentioning `products.jsonl`.
  - `test_unsorted_lines_rejected`, `test_duplicate_barcode_in_file_rejected`.
  - `test_same_barcode_in_two_sources_rejected`: `0012345678905` (as `code` `012345678905`) in `openfoodfacts` and `code` `0012345678905` in `openbeautyfacts`.
  - `test_excluded_barcode_rejected`: record's barcode listed in `exclude.yaml` in a different zero-padded form.
  - `test_records_count_must_match`.
  - `test_unexpected_file_rejected` (`external/openfoodfacts/notes.txt`), `test_unknown_source_folder_rejected`, `test_symlink_rejected`.
  - `test_unreferenced_image_rejected`, `test_png_named_jpg_rejected`, `test_small_image_rejected` (50x50), `test_300px_image_accepted` (below the catalogue's 400 px floor).
  - `test_barcode_also_in_catalogue_is_warning`: a catalogue product with the same barcode gives a warning and no error, via `validate_all`.
  - `test_validate_repo_unchanged`: `validate_repo` still returns three values and ignores `external/`.

- [ ] **Step 2: Run to confirm they fail**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests/test_external.py`
Expected: collection error, `No module named 'external'`.

- [ ] **Step 3: Implement** `clean_text` and `parse_size` in `tools/common.py`; the `_check_image` parameters and `validate_all` in `tools/validate.py` (`main` calls `validate_all` and prints `N records and M imported records checked`); `tools/external.py`; and the three files in `external/`.

- [ ] **Step 4: Run the whole suite**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests && python3 tools/validate.py | tail -1`
Expected: all pass; last line `54 records and 0 imported records checked, 0 errors, 108 warnings`.

- [ ] **Step 5: Commit** `git add tools external tests && git commit -m "Add the external layer: layout, checks and licence notice"`

---

### Task 2: Build the external API files and photos

**Files:**
- Modify: `tools/build.py`, `tools/external.py`, `.github/workflows/check.yml`, `.github/workflows/pages.yml`, `.github/workflows/release.yml` (job `timeout-minutes: 10` becomes `20` for the jobs that run the build)
- Test: `tests/test_external.py`

**Interfaces:**
- Consumes: `validate_all`, `load_sources`, record shape from Task 1; `_process_image`, `size_label`, `_write_json` in `tools/build.py`; `barcode_forms`, `gtin14`, `GTIN_LENGTHS`, `normalise_for_search` in `tools/common.py`.
- Produces: `publish_external(root: Path, dist: Path, api: Path, base: str, sizes: dict[str, int], records: list[dict], sources: dict[str, dict], catalogue_gtins: set[str]) -> dict[str, int]` in `tools/external.py`, returning the published count per source key. `build()` calls it after the catalogue is written and uses `validate_all` in place of `validate_repo`.
- Output files and shapes (Task 4 and 5 read these):
  - `api/v1/sources.json`: a list, one object per source in `sources.yaml` order, with the `sources.yaml` keys except `record_url`, and `records` set to the published count.
  - `api/v1/external/products.json`: a list of published records, sorted by `gtin14`.
  - `api/v1/external/barcodes/<digits>.json`: one published record, written for every form from `barcode_forms(code)`.
  - `api/v1/external/search-index.json`: a list of `{"gtin14", "name", "brand", "size", "sold_in", "source", "search", "thumb"}`; `size` is `size_label(size)` or the `quantity` text or `null`; `source` is the source key; `search` is the sorted set of `normalise_for_search(name)` and, when there is a brand not already in the name, `normalise_for_search(brand + " " + name)`; `thumb` is the thumb URL or `null`.
  - `images/external/<gtin14>-thumb.webp` and `-medium.webp`, made with `_process_image` using only the `thumb` and `medium` sizes from the config.
  - A published record, keys in this order, optional ones left out when unknown:
    `barcode` (`{"code","type","gtin14"}`), `name`, `brand`, `quantity`, `size`, `sold_in`, `checked` (always `false`), `source` (the source's `name`), `source_key`, `source_url` (`record_url` with `{code}` filled in), `license` (the source's `license`), `attribution` (`Product data from <name> (<source_url>), available under the <license_name>.`), `image` (`{"urls": {"thumb", "medium"}, "license": <image_license>, "credit": "<name> contributors", "changes": "Resized and re-encoded."}`).
  - `meta.json` gains `external_count` (integer) and `external_license_note`: `Records under external/ are imported from other projects and keep their own licences. See sources.json.`

- [ ] **Step 1: Write the failing tests** in `tests/test_external.py`, building a temp repo with two imported records (one with a 300x200 JPEG) and running `build(repo)`:
  - `test_build_writes_external_files`: the five outputs exist; `external/products.json` has 2 records; the record with the photo has `image.urls.thumb` ending `/images/external/00000040822938-thumb.webp`; that WebP file exists and is at most 160 px on its longest side; the medium file is not wider than 300 px (never enlarged).
  - `test_published_record_shape`: equals the example in the spec for `40822938` field for field (`source` `"Open Food Facts"`, `source_url` `"https://world.openfoodfacts.org/product/40822938"`, `license` `"ODbL-1.0"`, `checked` `False`, the attribution sentence).
  - `test_barcode_files_for_every_form`: a 12-digit `code` produces `external/barcodes/` files with 12, 13 and 14 digits.
  - `test_catalogue_barcode_wins` (Review Focus 4): add a catalogue product with barcode `40822938`; after the build `api/v1/barcodes/40822938.json` exists, `api/v1/external/barcodes/40822938.json` does not, `external/products.json` has 1 record, and `meta.json` `external_count` is 1.
  - `test_cc0_files_hold_no_imported_data`: the imported names appear in none of `products.json`, `search-index.json`, `barcodes.json`, nor in `packages/python/src/shelflib/data/products.json`.
  - `test_sources_json_counts`: `records` per source equals the published count; no `record_url` key.
  - `test_build_with_no_external_records`: `external/products.json` is `[]`, `sources.json` lists three sources with `records` 0, `meta.json` `external_count` is 0.
  - `test_build_strips_image_metadata`: a source JPEG saved with EXIF and a trailing payload after the image data produces a WebP with neither (follow the existing metadata test in `tests/test_security.py`).

- [ ] **Step 2: Run to confirm they fail**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests/test_external.py -k build`
Expected: FAIL, missing `sources.json`.

- [ ] **Step 3: Implement** `publish_external` and the `build()` changes; update the docstring at the top of `tools/build.py` with the new outputs; raise the three workflow timeouts.

- [ ] **Step 4: Run the whole suite and a real build**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests && python3 tools/build.py && python3 -c "import json;print(json.load(open('dist/api/v1/meta.json'))['external_count'], len(json.load(open('dist/api/v1/sources.json'))))" && node --test packages/js/test.mjs 2>&1 | tail -3`
Expected: all pass; prints `0 3`; JS tests pass.

- [ ] **Step 5: Commit** `git commit -am "Publish imported records under api/v1/external"`

---

### Task 3: The importer

**Files:**
- Create: `tools/import_off.py`, `tests/test_import_off.py`, `tests/fixtures/off/` (saved answers as JSON files)

**Interfaces:**
- Consumes: `clean_text`, `parse_size`, `text_problems`, `gtin14` from `tools/common.py`; `barcode_problems` from `tools/validate.py`; `load_excluded`, `load_sources` from `tools/external.py`.
- Produces, in `tools/import_off.py`:
  - `HOSTS = {"openfoodfacts": "world.openfoodfacts.org", "openbeautyfacts": "world.openbeautyfacts.org", "openproductsfacts": "world.openproductsfacts.org"}` (dict order is the preference order), `IMAGE_HOSTS` (the six hosts from `_online.py`), `COUNTRIES = {"nigeria": "NG", "ghana": "GH"}`, `PAGE_SIZE = 100`, `MAX_PAGES = 60`, `SEARCH_GAP_SECONDS = 6.0`, `IMAGE_GAP_SECONDS = 0.5`, `MAX_ANSWER_BYTES = 5_000_000`, `MAX_IMAGE_BYTES = 2_000_000`, `USER_AGENT = "ShelfLib-importer/0.1 (+https://github.com/TalvaneHQ/shelflib)"`.
  - `search_url(host: str, country: str, page: int) -> str`: `https://{host}/api/v2/search?countries_tags_en={country}&fields=code,product_name,product_name_en,brands,quantity,countries_tags,image_front_url&page_size=100&page={page}`.
  - `to_record(raw, source: str, excluded: set[str]) -> tuple[dict | None, str | None]`: a stored record (Task 1 shape, without `image`) or `None` with a drop reason from exactly: `"not a product object"`, `"bad barcode"`, `"excluded"`, `"no usable name"`, `"not tagged Nigeria or Ghana"`.
  - `image_url_of(raw) -> str | None`: `image_front_url` if it passes the same rule as `_image` in `_online.py`, else `None`.
  - `fetch_json(url: str) -> dict` and `fetch_bytes(url: str, limit: int) -> bytes`: HTTPS only, host must be in `HOSTS` values or `IMAGE_HOSTS`, redirects refused, size capped, `USER_AGENT` sent; raise `ImportFailed` on any failure.
  - `collect(source: str, excluded: set[str], fetch=fetch_json, sleep=time.sleep) -> tuple[dict[str, dict], dict[str, str], collections.Counter]`: records by `gtin14`, image URL by `gtin14`, drop counts. Pages each country until a page returns fewer than `PAGE_SIZE` products or `MAX_PAGES` is reached. A barcode seen under both countries is one record with both codes in `sold_in`, sorted.
  - `run(root: Path, images: bool = True, fetch=fetch_json, fetch_image=fetch_bytes, sleep=time.sleep, today: str | None = None) -> dict`: collects all three sources first, drops from later sources any `gtin14` an earlier source has, then for each source replaces `external/<source>/` in full (written to a temporary folder beside it and swapped in), and updates `fetched` and `records` in `sources.yaml` keeping every other key and the entry order. Returns `{"seen": int, "kept": int, "dropped": {reason: count}, "images": int, "image_failures": int, "per_source": {key: count}}`.
  - CLI: `python tools/import_off.py [repo_root] [--no-images]` prints those numbers.
- Rules inside `to_record`:
  - `code`: a string of ASCII digits, length 8, 12, 13 or 14, with no `barcode_problems`.
  - name: `clean_text(product_name_en, 100)` or, if that is `None`, `clean_text(product_name, 100)`. Dropped when shorter than 2 characters, when `text_problems(name)` is non-empty, when it is only digits and spaces, or when `parse_size(name)` is not `None`.
  - `brand`: the part of `brands` before the first comma, `clean_text(…, 60)`; left out if empty or if `text_problems` is non-empty.
  - `quantity`: `clean_text(quantity, 40)`; left out on the same conditions. `size`: `parse_size(quantity)` when not `None`.
  - `sold_in`: `NG` if `"en:nigeria"` is in `countries_tags`, `GH` if `"en:ghana"` is; none gives the drop reason.
- Images in `run`: fetched only for kept records with an image URL; saved as `external/<source>/images/<gtin14>.jpg` only if the bytes start with the JPEG magic, decode fully with Pillow as JPEG, and the shortest side is at least 100 px; then the record gets `"image": "<gtin14>.jpg"`. Any failure counts as an image failure and the record is kept without a photo.

- [ ] **Step 1: Write the failing tests** in `tests/test_import_off.py`. No test may open a socket: pass fake `fetch`, `fetch_image` and `sleep` functions. Put two saved search answers in `tests/fixtures/off/` (`food-nigeria-1.json` with a mix of good and bad products, `empty.json` with `{"products": []}`).
  - `test_to_record_good`: `{"code":"40822938","product_name":"Fanta 0,5","brands":"Fanta, Coca-Cola","quantity":"500 ml","countries_tags":["en:nigeria","en:austria"]}` gives `{"gtin14":"00000040822938","code":"40822938","name":"Fanta 0,5","brand":"Fanta","quantity":"500 ml","size":{"amount":500,"unit":"ml"},"sold_in":["NG"],"source":"openfoodfacts"}`.
  - `test_english_name_preferred`: `product_name` `"Agua embotellada"`, `product_name_en` `"Bottled water"` gives name `"Bottled water"`.
  - Parametrised `test_to_record_drops` with the expected reason: `raw` is a list (`"not a product object"`); code `"4082293X"`, code `40822938` as an integer, code with a wrong check digit, code `"2000000000008"` (`"bad barcode"`); code in the excluded set in another zero-padded form (`"excluded"`); name missing, name `"6156000010687"`, name `"75cl"`, name `"x"`, name `"{{7*7}}"`, name `["a","b"]`, name `12` (`"no usable name"`); `countries_tags` `["en:france"]`, `countries_tags` a string (`"not tagged Nigeria or Ghana"`).
  - `test_hostile_text_cleaned_not_crashing` (Review Focus 3): name `"=<b>Milo</b>‮"` gives name `"bMilo/b"`; a 50,000-character name is cut to 100; brand `"<script>"` and quantity `"=1+1"` are handled without an exception and the record is still valid for `validate_external`.
  - `test_quantity_without_plain_size`: quantity `"40 x 70 g"` keeps `quantity` and has no `size`.
  - `test_image_url_of`: accepts `https://images.openfoodfacts.org/images/products/40822938/front_en.3.400.jpg`; rejects `http://…`, another host, a URL with `?` or `@`, a non-string.
  - `test_collect_pages_until_short_page`: fake `fetch` returning 100, then 30 products for Nigeria and 0 for Ghana is called for exactly pages 1 and 2 of Nigeria and page 1 of Ghana; `sleep` is called with `6.0` between search requests.
  - `test_collect_merges_countries`: the same code under both countries gives `sold_in == ["GH","NG"]`.
  - `test_run_writes_sorted_jsonl_and_counts`: against a temp repo; afterwards `validate_external(repo, set())` has no errors and `sources.yaml` has today's date and the right `records`.
  - `test_run_prefers_first_source` (Review Focus 2): code `012345678905` from food and `0012345678905` from beauty gives one record, in `external/openfoodfacts/`.
  - `test_run_replaces_source_in_full`: a record and image present before the run and absent from the new answers are gone after it.
  - `test_run_network_failure_leaves_files_alone` (Review Focus 1): existing `external/openfoodfacts/products.jsonl`, images and `sources.yaml`; fake `fetch` raises `ImportFailed` on the second page; `run` raises, and all three are byte-for-byte unchanged.
  - `test_bad_image_keeps_record`: `fetch_image` returning PNG bytes, raising, or returning a 50x50 JPEG leaves the record without `image`, counts an image failure, and writes no file.
  - `test_fetch_refuses_other_hosts`: `fetch_json("https://example.org/x")` and `fetch_json("http://world.openfoodfacts.org/x")` raise `ImportFailed` before any connection (assert by patching the opener to fail the test if called).

- [ ] **Step 2: Run to confirm they fail**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests/test_import_off.py`
Expected: collection error, `No module named 'import_off'`.

- [ ] **Step 3: Implement** `tools/import_off.py`. `sources.yaml` is rewritten with `yaml.safe_dump(..., sort_keys=False, allow_unicode=True, width=1000)`.

- [ ] **Step 4: Run the whole suite**

Run: `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests`
Expected: all pass.

- [ ] **Step 5: Commit** `git add tools tests && git commit -m "Add the Open Food Facts importer"`

---

### Task 4: Site, credits page and licence wording

Before editing, load the `impeccable` skill for the site's existing design rules. After building, run `unslop:unslop` in its light polish mode on the new page and tell it to go ahead without stopping: the site's current look is the brand, and only what its audit finds on the new parts gets fixed.

**Files:**
- Modify: `site/index.html`, `site/assets/app.js`, `site/assets/app.css`

**Interfaces:**
- Consumes: `api/v1/sources.json` and `api/v1/external/products.json` from Task 2.
- Produces, in `site/assets/app.js` (Task 5 builds on these):
  - `db.sources` (array, `[]` until loaded), `db.external` (array of published records), `db.extByGtin` (`Map` from `gtin14` to record), `db.externalState`: `"loading"`, `"ready"` or `"failed"`.
  - `loadExternal()`: called once after `load()` and the first `route()`; fetches both files with `credentials: "omit"`; on success fills the fields and sets `"ready"`, on any failure leaves them empty and sets `"failed"`; then calls `route()` again only if the current route is `/credits`, starts with `/b/` or `/x/`, or the catalogue has a search query.
  - Route `/credits`, rendered by `renderCredits(view)`.
- Credits page content, in this order (wording may be tuned to the site's voice, facts may not change):
  - Heading "Credits".
  - "ShelfLib's own catalogue": the product count, "added by contributors", "CC0: use freely, no credit needed", and "Photos by" with the distinct image `credit` values from the catalogue sorted by name, or a line saying there are no photos yet.
  - "Imported records": one block per source with its name, record count, data licence and photo licence, its `what` text, "Fetched <date in words>", "Not checked by ShelfLib", and two links: the source `url` and `license_url` (`rel="noopener"`, only if the value starts with `https://`). A source with 0 records shows "Nothing imported yet".
  - A closing line: "If you show or keep an imported record, show its attribution line."
  - While `externalState` is `"loading"` the imported section shows a loading line; on `"failed"` it says the list could not be loaded.
- Wording changes in `site/index.html`: the side panel foot and the footer say "Catalogue CC0. Imported records keep their source's licence. Code MIT." with a "Credits" link to `#/credits`; a "Credits" item joins the side navigation; the licence section of the API page explains the two layers and links to Credits. The API reference table gains rows for `api/v1/sources.json`, `api/v1/external/products.json`, `api/v1/external/search-index.json` and `api/v1/external/barcodes/<digits>.json`, a paragraph on the two-step lookup (`barcodes/<digits>.json`, then on 404 `external/barcodes/<digits>.json`), the fields of an imported record, and this sentence: "Imported records are not checked by ShelfLib. Show them as a suggestion for the shopkeeper to confirm, and show the attribution line." The quickstart's lookup example shows the same chain using `fetch` for the imported step.

- [ ] **Step 1: Implement** the loading, the route, the page, the styles and the wording.

- [ ] **Step 2: Build and check in a browser**

Run: `python3 tools/build.py && python3 -m http.server -d dist 8765` and open `http://localhost:8765/#/credits` in a real or headless browser.
Expected: the credits page shows 54 products, "no photos yet", three sources each "Nothing imported yet", working links; no console errors and no CSP violations; light and dark themes both read correctly; at 375 px wide nothing scrolls sideways. Then rename `dist/api/v1/sources.json` and reload: the page says the list could not be loaded and the catalogue at `#/` still works.

- [ ] **Step 3: Run the suite** `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests` (the build tests copy `site/`). Expected: all pass.

- [ ] **Step 4: Commit** `git commit -am "Site: credits page and two-layer licence wording"`

---

### Task 5: Site, imported records in scan and search

Same design steps as Task 4: `impeccable` before, `unslop:unslop` light mode after.

**Files:**
- Modify: `site/assets/app.js`, `site/assets/app.css`, `site/index.html` (only if a template section is needed)

**Interfaces:**
- Consumes: `db.external`, `db.extByGtin`, `db.externalState`, `loadExternal()` from Task 4; the existing `lookup`, `barcodeProblem`, `gtin14`, `localImage`, `box`, `h`, `normalise` and search scoring helpers in `site/assets/app.js`.
- Produces: route `/x/<gtin14>` (14 digits) rendered by `renderImported(view, record)`; `searchExternal(query, limit)` returning imported records scored with the same scoring function the catalogue search uses.

Behaviour:

- `#/b/<digits>`: a catalogue match goes to `#/p/<slug>` as now. Otherwise, if `externalState` is `"loading"`, show a short "Looking it up" state and decide when loading ends. If the imported set has the barcode (compare by `gtin14`), `location.replace("#/x/" + gtin14)`. Otherwise the existing unknown-barcode page.
- `#/x/<gtin14>`: unknown gtin14 after loading gives the existing not-found page. A known one shows: the name as the heading; a label "Imported from <source>, not checked" that cannot be mistaken for the catalogue's verified mark; brand, size (`size` formatted as the catalogue does, else the `quantity` text), barcode, where sold; the photo from the site's own `images/external/` path via `localImage`, with a caption "Photo: <credit>. <image licence>. Resized."; the attribution line; the licence with a link to Credits; a link "See it on <source>" to `source_url` (`rel="noopener"`, only if it starts with `https://`); and a primary action "Have the pack? Add it to ShelfLib" linking to `#/contribute/product?barcode=<code>`. Nothing but the barcode is passed to the form.
- Catalogue search (text or digits, no department selected): under the catalogue results, a group headed "Imported, not checked" with up to 20 imported matches, each row showing name, brand, size and the source name, linking to `#/x/<gtin14>`. The group is absent when there are no matches or the imported set is not loaded. When the catalogue has no match but the imported set does, the empty state for the catalogue is not shown alone: the imported group appears with the existing "Add it" action still offered.
- Command palette: imported matches appear after catalogue matches, at most 5, labelled with the source name.
- Imported records never appear in department views, counts, the contribute forms' product pickers, or the "needs a barcode / photo / check" filters.

- [ ] **Step 1: Implement.**

- [ ] **Step 2: Make a local test set and check in a browser** (Review Focus 5). Create `external/openfoodfacts/products.jsonl` in a scratch copy of the repo (not in this working tree) with three records, one with a photo, one whose name is `Tom & Jerry "quoted" 'single'`, and one long name of 100 characters; build it; serve `dist`.

  Expected: `#/b/40822938` lands on `#/x/00000040822938` with the label, photo, attribution and working links; typing the barcode in the catalogue search lists it under "Imported, not checked"; a name search finds it; the quoted name displays exactly as written; the 100-character name wraps without breaking the layout at 375 px; the command palette lists it; `#/c/soft-drinks` does not; `#/x/00000000000000` shows not found; with `dist/api/v1/external/products.json` renamed, `#/b/40822938` ends on the unknown-barcode page and the catalogue still works; no console errors or CSP violations in any of these.

- [ ] **Step 3: Run the suite and the real build** `PYTHONPATH=packages/python/src python3 -m pytest -q tests packages/python/tests && python3 tools/build.py`. Expected: all pass, build succeeds with 0 imported records.

- [ ] **Step 4: Commit** `git commit -am "Site: imported records in barcode lookup and search"`

---

### Task 6: Documents

Load the `writing-guidelines` skill first.

**Files:**
- Modify: `DATA_LICENSE.md`, `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/design.md`

Changes, all facts from the spec:

- `DATA_LICENSE.md`: CC0 covers `data/` and what is built from it. A new section says `external/`, `api/v1/external/`, `api/v1/sources.json` and `images/external/` are not CC0, names the three sources and both licences, and points to `external/LICENSE.md` and the site's credits page. The "Not accepted" paragraph stays and now says "into `data/`". The paragraph on `lookup_online()` stays.
- `README.md`: the tagline area says the catalogue is CC0 and that an imported, unchecked set from Open Food Facts sits beside it under its own licence. The "Any app that can fetch JSON" block gains the `external/barcodes/<digits>.json` line and one sentence on the two-step lookup. A short "Imported records" section: what they are, that they are unchecked suggestions to confirm before they reach a receipt, that the attribution line must be shown, that the packages do not include them yet, and a link to Credits. A "For maintainers" line on `python tools/import_off.py` and `external/exclude.yaml`.
- `CONTRIBUTING.md`: the rule "Nothing copied from Open Food Facts" becomes "Nothing copied from Open Food Facts into `data/`", with one sentence on why the imported set is separate. A maintainer section: how to re-import, and how to remove a wrong imported record (add its barcode and a reason to `external/exclude.yaml`, re-run the importer or delete the line and lower `records`, run `python tools/validate.py`).
- `SECURITY.md`: under what is checked, a section "Imported records" listing the importer's fences (three fixed HTTPS hosts plus their image hosts, redirects refused, size caps, JSON only, run by hand, never by CI) and that imported text and photos pass the same text, barcode and image checks, with photos re-drawn from pixels. Under advice for apps: imported records are unchecked.
- `docs/design.md`: the anti-goal becomes "Copying Open Food Facts data into the CC0 catalogue"; the data-source decision gains a paragraph on the imported set with a link to the spec; "How it works" gains `external/`, `tools/external.py` and `tools/import_off.py`.

- [ ] **Step 1: Edit the five files.**
- [ ] **Step 2: Check** `grep -n -i "open food facts" README.md DATA_LICENSE.md CONTRIBUTING.md SECURITY.md docs/design.md` and read each hit: none may still say imported data is never stored by ShelfLib.
- [ ] **Step 3: Commit** `git commit -am "Docs: the imported set, its licences and how to maintain it"`

---

### Task 7: The first real import

Done by the session lead, not a subagent: it needs the network and judgement on what to exclude.

- [ ] **Step 1: Run** `python3 tools/import_off.py` (about 10 minutes of search requests, then photos). Record the printed numbers.
- [ ] **Step 2: Review** the kept records: sort `external/*/products.jsonl` by name and read through for junk, wrong-language names and plainly wrong products. Add each to `external/exclude.yaml` with a reason, then re-run with the exclusions (or remove the lines and their photos and lower `records`).
- [ ] **Step 3: Verify** `python3 tools/validate.py | tail -1` shows 0 errors; `python3 tools/build.py` succeeds; note the build time against the 20-minute CI limit; run the full test suite and `node --test packages/js/test.mjs`.
- [ ] **Step 4: Check in a browser** the credits page counts, one imported record page with a photo, and a search.
- [ ] **Step 5: Commit** `git add external && git commit -m "Import records tagged Nigeria or Ghana from Open Food Facts"`

### Task 8: Publish

The owner decided the imported data goes public as soon as it is merged.

- [ ] **Step 1:** Final whole-branch review, then merge `external-sources` into `main` and push.
- [ ] **Step 2:** Confirm the `Check` and `Publish API` runs succeed with `gh run list -R TalvaneHQ/shelflib -L 4`.
