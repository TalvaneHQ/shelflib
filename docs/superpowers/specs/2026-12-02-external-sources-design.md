# Imported records and credits: design

Date: 2026-12-02. Status: approved by the owner on 2026-12-02.

## Intent

ShelfLib has 54 products, no barcodes and no photos, so scanning a pack finds nothing. The
owner wants scanning and photos to work now by taking data from outside sources and crediting
them on a credits page.

The largest open source, Open Food Facts (OFF) and its sister projects, is under the Open
Database License (ODbL), with photos under CC BY-SA 3.0. Both ask for credit and for copies to
stay under the same licence. ShelfLib promises CC0. A credits page does not remove that
conflict, so the owner chose two layers: the CC0 catalogue stays as it is, and a second,
separate set of imported records sits beside it, each record marked with its source and
licence.

## Goals

- Scanning a barcode that OFF knows for Nigeria or Ghana returns a product name, and where OFF
  has them a brand, a size and a photo, from ShelfLib's own API and on the site.
- Every imported record says where it came from, under which licence, and that nobody at
  ShelfLib has checked it.
- A credits page on the site names every source, what was taken, its licence and the date.
- The CC0 promise stays true: nothing from an outside source ends up in `data/`, in the
  existing API files or in the packages.

## Non-goals

- Filling the 54 seed records. They stay without barcodes until someone reads one off a pack.
  The imported set works beside them, not inside them.
- Mapping imported records to ShelfLib departments. Imported records have no department.
- Other sources (shop POS exports, manufacturer lists, Wikidata). The layout allows them
  later; only OFF and its two sister projects are imported now.
- Imported records in the Python and JavaScript packages. The owner will decide later
  whether they ship inside `shelflib` or as separate packages. Until then the packages do
  not change and hold CC0 data only.
- Nutrition, ingredients, prices.
- The legal pages pack (terms, privacy and so on). The site lacks it; it is a separate job.

## Anti-goals

- An imported record that looks like a ShelfLib-checked record, in the API or the site.
- A shop app putting an unchecked imported name on a receipt without the shopkeeper seeing
  that it is a suggestion. The docs must say this plainly.
- The build reaching the network. Importing is a manual maintainer step; the
  result is committed and reviewed like any other change.

## What the sample showed

A sample of 100 OFF records tagged Nigeria: 72 had a name, 58 a brand, 45 a quantity, 93 a
front photo, 98 a barcode with a correct check digit. Names are sometimes junk ("75cl", a bare
barcode), sometimes in another language ("Agua embotellada"), and one was plainly wrong (a
drink named "Indo Mie"). OFF and its sister projects list about 1,320 records tagged Nigeria
and 690 tagged Ghana. After filtering, expect roughly 1,200 to 1,400 usable records. The
overlap with the 54 seed products was not measured.

## Approaches

1. **Two layers (chosen by the owner).** CC0 catalogue untouched; imported records in a
   separate folder, separate API files and separate package functions, each marked with source
   and licence.
2. **Relicense all of ShelfLib to ODbL.** One dataset, but every app must credit ShelfLib and
   share its changes. Ends "use it freely" and is hard to undo. Rejected.
3. **Stay CC0 only**, taking bulk data only from shops and manufacturers who agree in
   writing. Clean, but nothing works until someone signs. Rejected for now; still open as a
   later source inside layer one.

## Design

The parts below marked "(call)" are the designer's choices, not the owner's. The owner chose
the two-layer approach and the credits page.

### Where imported data lives (call)

Outside `data/`, because `DATA_LICENSE.md` says everything in `data/` is CC0.

```
external/
  LICENSE.md                      what is in here and under which licences
  sources.yaml                    one entry per source: the credits
  exclude.yaml                    barcodes a maintainer removed, each with a reason
  <source key>/                   openfoodfacts, openbeautyfacts, openproductsfacts
    products.jsonl                one record per line, sorted by barcode
    images/<gtin14>.jpg           front-of-pack photo, as fetched
```

One folder per source (call), so a later source such as a shop's POS export is one more
folder. Every record in a folder has that folder's key as its `source`. A barcode may appear
in only one folder.

One JSONL file per source, not one file per record, so a re-import gives a readable diff.

Removing a wrong record (call): a maintainer adds its barcode and a reason to `exclude.yaml`.
The importer skips excluded barcodes and the validator refuses a record that is on the list.
A re-import replaces a source's file and photos in full: records that left the source, or
lost their Nigeria or Ghana tag, disappear.

An empty `external/` (sources listed, no records) is a supported state for the validator,
the build, the packages and the site.

`sources.yaml` entry: `key`, `name`, `url`, `license` (SPDX id), `license_url`,
`image_license`, `image_license_url`, `attribution` (the sentence to show), `what` (plain
words: what was taken), `fetched` (date), `records` (count). OFF, Open Beauty Facts and Open
Products Facts are three entries.

A stored record:

```json
{"gtin14":"00000040822938","code":"40822938","name":"Fanta 0,5","brand":"Fanta",
 "quantity":"500 ml","size":{"amount":500,"unit":"ml"},"sold_in":["NG"],
 "source":"openfoodfacts","image":"00000040822938.jpg"}
```

`brand`, `quantity`, `size`, `image` are left out when unknown.

### The importer: `tools/import_off.py` (call)

Run by hand by a maintainer. Never run by CI or the build.

- Asks the search API of the three fixed hosts for records tagged Nigeria and Ghana, 100 per
  page, at most one request every 6 seconds (OFF limits search to 10 a minute). Fields:
  `code, product_name, product_name_en, brands, quantity, countries_tags, image_front_url`.
- Same fences as the existing online lookup: three fixed HTTPS hosts, redirects refused,
  answers capped in size, JSON only, a generic User-Agent naming the public repo.
- Keeps a record only if all of these hold:
  - the barcode passes every existing barcode check (`barcode_problems`);
  - it has a name (English name preferred) that, after the existing cleaning, passes
    `text_problems`, is 2 to 100 characters, and is not only digits or only a size;
  - it is tagged Nigeria or Ghana. `sold_in` records only `NG` and `GH`.
- `brand`: the first entry of OFF's comma-separated list, cleaned.
- `quantity`: OFF's text, cleaned. `size` is added only when the text is one plain number and
  one known unit ("500 ml", "70g", "1.5 L"). Anything else ("40 x 70 g", "16 FL OZ (473 ml)")
  keeps the text and gets no `size`.
- One barcode appears once. If two sources have it, order of preference is food, beauty,
  products.
- Photos: downloads the 400 px front image, only from the projects' own image hosts, only if
  the bytes are a real JPEG that decodes fully. A failed photo does not drop the record.
- Writes the JSONL sorted by `gtin14`, and updates `fetched` and `records` in `sources.yaml`.
- Prints how many records were seen, kept and dropped, with a count per drop reason.

Tests use saved answers, including hostile ones. No test touches the network.

### Checks: `tools/validate.py`

A new pass over `external/`, run on every pull request with the rest:

- Only the files named above may exist there. No symlinks, no hidden files.
- `exclude.yaml` is a list of `{barcode, reason}`; no record may carry a listed barcode.
- Each line is a JSON object with only the known fields, with the same length limits and
  `text_problems` checks as contributor text, and a barcode that passes `barcode_problems`.
- `gtin14` matches `code`, lines are sorted, no barcode twice, `source` is a key in
  `sources.yaml`.
- Each image belongs to a record and is a real, fully decodable JPEG within the existing byte
  and pixel limits. The 400 px minimum side does not apply here; the floor is 100 px.
- A barcode that is also in the CC0 catalogue is a warning, not an error.

### Build: `tools/build.py`

New output. The existing files do not change shape, and still hold CC0 records only.

```
dist/api/v1/sources.json                     the credits, from sources.yaml
dist/api/v1/external/products.json           every imported record
dist/api/v1/external/search-index.json       small, for a picker
dist/api/v1/external/barcodes/<digits>.json  one record, under every scanner form
dist/images/external/<gtin14>-thumb.webp, -medium.webp
```

- A record whose barcode is in the CC0 catalogue is left out. The CC0 record always wins.
- Photos go through the same re-encode-from-pixels step as contributor photos. Sizes: thumb
  and medium only, never enlarged.
- A published record:

```json
{"barcode":{"code":"40822938","type":"EAN-8","gtin14":"00000040822938"},
 "name":"Fanta 0,5","brand":"Fanta","quantity":"500 ml","size":{"amount":500,"unit":"ml"},
 "sold_in":["NG"],"checked":false,
 "source":"Open Food Facts","source_url":"https://world.openfoodfacts.org/product/40822938",
 "license":"ODbL-1.0",
 "attribution":"Product data from Open Food Facts (https://world.openfoodfacts.org/product/40822938), available under the Open Database License.",
 "image":{"urls":{"thumb":"…","medium":"…"},"license":"CC-BY-SA-3.0",
          "credit":"Open Food Facts contributors","changes":"Resized and re-encoded."}}
```

- `meta.json` gains `external_count` and `external_license_note`. `data_license` keeps
  meaning the CC0 catalogue.
- Package data is not touched: `products.json` and `products.js` are unchanged.

An app using the raw API tries `barcodes/<digits>.json` first and, on a 404,
`external/barcodes/<digits>.json`.

### Packages

No change. Deferred by the owner (see Non-goals). The docs show the chain an app can use
today: the offline CC0 lookup, then ShelfLib's imported API file, then the live online lookup.

### Release

The owner decided the imported data goes public as soon as it is merged: a push to `main`
publishes the site and API. The licence wording is published as a draft and corrected after a
lawyer's read.

### Site

Follows the site's existing look. The page loads the two external JSON files after the
catalogue, so the first paint is not slowed.

- **Credits page, `#/credits`.** Linked from the footer and the side navigation. Built from
  `sources.json` and the image credits in the catalogue.

```
Credits

ShelfLib's own catalogue
  54 products, added by contributors. CC0: use freely, no credit needed.
  Photos by: (names from image credits, once there are any)

Imported records
  Open Food Facts          1,034 records   ODbL · photos CC BY-SA 3.0
    Barcodes, names, brands, sizes and front photos of products tagged
    Nigeria or Ghana. Fetched 2 December 2026. Not checked by ShelfLib.
    [Visit Open Food Facts]  [Read the licence]
  Open Beauty Facts          161 records   …
  Open Products Facts         38 records   …

  If you show or keep an imported record, show its attribution line.
```

- **Scanning or typing a barcode** that is only in the imported set opens an imported-record
  page: name, brand, size, photo, a clear "Imported from Open Food Facts, not checked" label,
  the attribution line, the licence, a link to the record at its source, and "Have the pack?
  Add it to ShelfLib", which opens the add-a-product form with only the barcode filled in.
- **Search** on the catalogue page shows imported matches in their own group under the
  catalogue results, each row labelled with its source. The command palette does the same.
- **Wording.** "Data CC0" in the footer, side panel, licence section and API docs becomes
  "Catalogue CC0; imported records keep their source's licence", with a link to Credits. The
  API reference documents the new files and the two-step barcode lookup.
- Content Security Policy does not change: photos are served from the site's own folder.

### Documents

- `DATA_LICENSE.md`: CC0 covers `data/` and what is built from it; `external/` and the
  `external/` API files are not CC0, with a pointer to `external/LICENSE.md`.
- `external/LICENSE.md`: the ODbL and CC BY-SA 3.0 notices, the attribution text, and a
  statement of what was changed (filtered, cleaned, photos resized).
- `README.md`, `CONTRIBUTING.md` (the rule stays: nothing from OFF goes into
  `data/`), `SECURITY.md` (the importer's fences and the new checks), `docs/design.md` (the
  anti-goal becomes "never into the CC0 catalogue").

The licence wording is a draft. It still needs a lawyer's read, after release.

## Constraints

- Offline build. Packages untouched.
- Pinned tooling: no new build dependency.
- The existing API v1 files keep their shape and meaning.
- Imported text is untrusted: every existing text and image check applies to it.

## Left to the builder

- Internal function and file layout in the tools, and how the validator and build share code.
- Exact wording of labels and docs, within the site's voice.
- The shape of the small external search index, and how search scores imported rows.
- Styling of the credits page and the imported-record page, within the existing design.
- Whether the first real import is one commit or split by source.

## Addendum, 3 December 2026

Why: the Open Food Facts host limits anonymous search and tells bots to use its bulk data
export instead, so the importer could not read the food source from the search API.

What: `tools/import_off.py` takes `--export SOURCE=PATH`, once per source. A source given an
export file (tab-separated text, optionally gzip-compressed) is read from that file, line by
line, and its search API is not contacted. Sources without an export use the search API as
before. A maintainer downloads the export by hand; the importer does not. A problem with an
export file fails that source only and leaves its folder as it was.

Unchanged: the fixed hosts, the image hosts and the other fences, and every record check.
Each export row goes through `to_record` like an API answer, photos are still fetched from
the image hosts with the same checks, and the result must pass `validate_external`.
