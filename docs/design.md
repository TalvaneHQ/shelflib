# ShelfLib design (v0)

Date: 2026-12-02. Status: accepted, first version under construction.

## What and why

ShelfLib is an open catalogue of the products a shop stocks: groceries, drinks, personal
care, household and baby items, starting with Nigeria and Ghana. Each record has the product
name, brand, size, barcodes and freely reusable photos of the pack. Developers use it in
point-of-sale, inventory and ordering apps, so a shopkeeper can scan a pack and see
"Indomie Instant Noodles Chicken Flavour, 70 g" instead of typing it.

It is ChopLib's sibling, an open source project from Talvane. It reuses ChopLib's tooling,
security model and site structure.

## Goals

- Scanning or typing a barcode in any app finds the product, instantly and offline.
- Typing "indo" finds Indomie, the same way ChopLib finds Amala.
- Anyone can add a product, a barcode or a photo.
- Zero cost to run, and no way into a consuming app.

## Non-goals (for now)

- Prices, stock levels, suppliers. Those belong to each shop's own app.
- Nutrition facts and ingredient lists. Open Food Facts already does this well.
- Medicines.

## Anti-goals

- Copying Open Food Facts data into the CC0 catalogue. Its ODbL share-alike licence would end
  the CC0 promise.
- Invented barcodes. A wrong barcode puts the wrong product on a receipt. Every barcode
  must come from a real pack.
- AI-generated pack images. They invent packaging.

## Decisions

- **Data source: our own CC0 catalogue, plus an opt-in lookup.** The catalogue holds only what
  contributors add. The packages also offer `lookup_online()` / `lookupOnline()`, which asks
  Open Food Facts (and its sister projects for beauty and household products) about a
  barcode ShelfLib does not know yet. The answer is labelled with its source and its ODbL
  licence and is never copied into the catalogue. It is off unless the app calls it.
- **A separate imported set beside the catalogue.** ShelfLib also publishes records imported
  from Open Food Facts and its two sister projects, for products tagged Nigeria or Ghana. They
  live in `external/`, not `data/`, and are published only under `api/v1/external/` and
  `images/external/`. Each is marked with its source and licence (ODbL for data, CC BY-SA 3.0
  for photos) and as unchecked. The catalogue stays CC0 and the packages hold it alone. A
  maintainer imports by hand; the build never uses the network. The site credits every
  source. The licence wording is a draft pending a lawyer's review. Design:
  [external sources](superpowers/specs/2026-12-02-external-sources-design.md).
- **Scope: everything a shop stocks**, grouped into departments (data/categories.yaml).
- **One record per product per size.** A 70 g and a 120 g pack are two records. A record can
  hold several barcodes (old and new packaging, regional printings).
- **Barcodes are checked**: digits only, a real GTIN length, a correct check digit, and no
  barcode in two records.
- **Lookup by any form of a barcode.** Scanners report UPC-A as 12 or 13 digits; the API
  writes a file for every zero-padded form, so the digits as scanned always work.
- **Images:** CC0 or public domain, `photo` or `illustration`. Re-encoded on build exactly
  as in ChopLib.
- **Seed data has no barcodes.** We could not verify any from here, and a guessed barcode
  is worse than none. Adding barcodes from real packs is the first contribution job.

## How it works

- `data/products/<slug>.yaml`: one product per file.
- `data/images/<slug>/`: pack photos.
- `tools/validate.py`: ChopLib's checks plus barcode checks.
- `tools/build.py`: `dist/api/v1/` with products, a search index, categories, a barcode
  index and one file per barcode; re-encoded images; package data; the site.
- `external/`: imported records, one folder per source, with `sources.yaml` (the credits),
  `exclude.yaml` and `LICENSE.md`. Not CC0.
- `tools/external.py`: checks `external/` and publishes it under `api/v1/external/`.
- `tools/import_off.py`: run by hand by a maintainer. The only tool that fetches imported
  data. The build and the tests never use the network.
- `tools/photo_from_issue.py`, `tools/barcode_from_issue.py`: turn an accepted issue
  (a maintainer adds a label) into a commit.
- `packages/python`, `packages/js`: zero-dependency packages with `search`, `get`,
  `lookup` (offline) and the opt-in `lookup_online`.
- `site/`: the catalogue site, styled as a stock list.

## Left for later

- Scanning with the phone camera on the site.
- Pack sizes in other units (for example "1 paint bucket" for loose garri).
- More countries.
