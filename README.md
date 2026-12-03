# ShelfLib

**An open catalogue of shop products, with brands, sizes, barcodes and freely reusable pack
photos, for any POS, inventory or ordering app.**

Scan a pack and get "Indomie Instant Noodles Chicken Flavour, 70 g" instead of typing it.
Type "peak" and get Peak Evaporated Milk. ShelfLib covers what a provision shop or supermarket
stocks: groceries, drinks, personal care, household and baby items, starting with Nigeria and
Ghana.

An open source project by **Talvane**, and the sister of
[ChopLib](https://github.com/TalvaneHQ/choplib). Catalogue: CC0. Code: MIT.

Beside the catalogue sits a separate set of imported records from Open Food Facts and its
sister projects. They are not CC0, they keep their source's licence, and nobody at ShelfLib
has checked them. See [Imported records](#imported-records).

Site: https://talvanehq.github.io/shelflib/

## Use it

**Any app that can fetch JSON**

```
GET https://talvanehq.github.io/shelflib/api/v1/barcodes/<digits>.json   # a scanned barcode
GET https://talvanehq.github.io/shelflib/api/v1/external/barcodes/<digits>.json  # imported, unchecked
GET https://talvanehq.github.io/shelflib/api/v1/search-index.json        # for a product picker
GET https://talvanehq.github.io/shelflib/api/v1/products.json            # everything
```

A barcode file exists for every form a scanner may report (as printed, and zero-padded to
12, 13 and 14 digits), so fetch the digits as scanned. A 404 means the catalogue does not know it
yet. Then try the `external/barcodes/<digits>.json` file; a 404 there means neither set has it.

**Python / Django**

```bash
pip install shelflib
```

```python
import shelflib
shelflib.search("indo")                  # [Product(name='Indomie Instant Noodles Chicken Flavour', ...)]
product = shelflib.lookup(scanned)       # Product, or None
product.size_label                       # "70 g"
```

**JavaScript / TypeScript**

```bash
npm install shelflib
```

```js
import { search, lookup, sizeLabel } from "shelflib";
search("indo");
const product = lookup(scanned);
```

The packages bundle the data and work offline.

### Barcodes ShelfLib does not know yet (opt-in)

```js
const hit = lookup(scanned) ?? (await lookupOnline(scanned));
```

`lookupOnline` / `lookup_online` asks Open Food Facts and its sister projects. It only runs
when you call it. Those results are **not** ShelfLib data: they are under the Open Database
License, so show the `attribution` text that comes with each one.

## Imported records

Next to the catalogue, ShelfLib publishes records that a maintainer imports from Open Food
Facts, Open Beauty Facts and Open Products Facts: barcodes, names, brands, sizes and front
photos where available, for products tagged Nigeria or Ghana. They are in `api/v1/external/`
and `images/external/`. The set is empty until an import has been run and merged.

- **They are unchecked suggestions.** Nobody at ShelfLib has compared them with a pack. Each
  has `"checked": false`. Names can be wrong or in another language. Show the shopkeeper the
  name and let them confirm it before it reaches a receipt.
- **Show the attribution line.** Every record has an `attribution` field. Show it, or keep it,
  wherever you show or keep the record. The data is under ODbL 1.0 and the photos under
  CC BY-SA 3.0.
- **The packages do not include them yet.** `pip install shelflib` and `npm install shelflib`
  hold the CC0 catalogue only.
- **The catalogue wins.** A barcode in both sets is published in the catalogue only.

See [Credits](https://talvanehq.github.io/shelflib/#/credits) for each source and its
licence, and [`external/LICENSE.md`](external/LICENSE.md) for the notices. The licence wording
is a draft that still needs a lawyer's review.

## What a product looks like

```json
{
  "slug": "indomie-instant-noodles-chicken-70g",
  "name": "Indomie Instant Noodles Chicken Flavour",
  "brand": "Indomie",
  "manufacturer": "Dufil Prima Foods",
  "category": "pasta-noodles",
  "size": { "amount": 70, "unit": "g" },
  "barcodes": [{ "code": "…", "type": "EAN-13", "gtin14": "0…" }],
  "aliases": [{ "name": "Indomie Chicken" }],
  "sold_in": ["NG", "GH"],
  "images": [],
  "verified": false
}
```

Save the `slug` next to your own price and stock figures. Compare barcodes using `gtin14`.

## Contribute

Have a pack in your hand? Add its barcode or a photo in a minute, on the site or as described
in [CONTRIBUTING.md](CONTRIBUTING.md). Security model and reporting: [SECURITY.md](SECURITY.md).
Design: [docs/design.md](docs/design.md).

For maintainers: `python tools/import_off.py` refreshes the imported records by hand, and
`external/exclude.yaml` lists imported barcodes that were removed. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Status

v0.1: 54 well-known products from Nigeria and Ghana across 26 departments. **None has a
barcode yet, on purpose:** we only accept numbers copied from real packs, and adding them is
the first job for contributors. Every record is unchecked until someone compares it with a pack.
