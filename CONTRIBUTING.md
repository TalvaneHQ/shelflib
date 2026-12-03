# Contributing to ShelfLib

Thank you for helping. All you need is a pack in your hand. The site has a form for each job
and checks your answers as you type: https://talvanehq.github.io/shelflib/#/contribute

The jobs, most needed first:

1. **Add a barcode** to a product that has none.
2. **Add a photo** of the front of a pack.
3. **Add a product** that is missing.
4. **Check a record** against a real pack.

## The rules that matter most

- **Every barcode comes from a real pack** of that product, in that size. Never from a
  website, a spreadsheet or memory. A wrong barcode puts the wrong product on someone's receipt.
- **One record is one product in one size.** A 70 g and a 120 g pack are two records, with
  different barcodes.
- **Photos are your own**, of a real pack. Not from shop or brand websites, Google Images,
  Unsplash, Pexels or Instagram, and never AI-generated.
- **Nothing copied from Open Food Facts into `data/`.** It is a great project, but its licence
  would follow its data into the catalogue and end the "use it freely" promise. That is why
  ShelfLib keeps the records it imports from Open Food Facts in a separate folder,
  `external/`, under their own licence.

## Adding a product by hand

Create `data/products/<slug>.yaml`. The slug is the name in lowercase with dashes, then the
size: `gino-tomato-paste-70g.yaml`.

```yaml
name: Gino Tomato Paste
brand: Gino
category: canned-food          # one of data/categories.yaml
size:
  amount: 70
  unit: g                      # g, kg, ml, cl, l, pcs, sheets or m
barcodes: ["6151234567890"]    # quoted, digits only, from a real pack
aliases:
  - name: Gino sachet
sold_in: [NG, GH]              # countries where this exact pack is on shelves
tags: [sachet]
images: []
verified: false
```

Only `name` and `category` are required. Open a pull request; the checks say exactly what to
fix if anything is wrong, including a barcode whose last digit does not match.

## Adding a photo by hand

1. Put the file in `data/images/<slug>/`, named like `gino-tomato-paste-70g-1.jpg`. JPEG, PNG
   or WebP, at least 400px on the shortest side, under 10 MB.
2. Add it to the product's file:

```yaml
images:
  - file: gino-tomato-paste-70g-1.jpg
    license: CC0-1.0
    kind: photo                # photo or illustration
    credit: Ama K.
    alt: Front of a 70 g sachet of Gino Tomato Paste
```

The build removes all hidden data from photos (including GPS location), so it's safe to send
straight from your phone.

By contributing you agree to release your work under CC0 (see `DATA_LICENSE.md`).

## For maintainers: accepting a barcode or a photo

Barcodes and photos sent through the site arrive as issues titled "Barcode: ..." or
"Photo: ...".

- **Barcode:** the form has already checked the digits. Check that the product and size are
  right and that the contributor ticked the box. Then add the `accept-barcode` label.
- **Photo:** look at the image. Check that it is a real pack of this product and size, taken
  by the contributor. Then add the `accept-photo` label.

Within a few minutes the change is in the catalogue, the issue is closed with a thank-you, and
the site and API show it. If something is wrong, the issue gets a comment saying what to fix
and the label is removed. To turn one down, close the issue as "not planned" with a reason.

## For maintainers: imported records

The records in `external/` come from Open Food Facts, Open Beauty Facts and Open Products
Facts. Nobody edits them by hand.

**Re-import.** Run `python tools/import_off.py` by hand. Add `--no-images` to skip photos. It
is the only tool that fetches imported data. CI never runs it, and the build and the tests
never use the network. It waits
between requests. When a source is briefly unavailable it tries again twice (after 10 and 60
seconds, or after the time the server asks for, up to 5 minutes). It replaces each source's
records and photos in full, so `--no-images` also removes the photos already imported. A
source that still fails keeps its folder as it was, the other sources are still imported, and
the command exits with an error that names the failed sources and why. If every source fails,
nothing changes. A barcode stays in one source only, counting the sources that were not
refreshed. It prints how many records it saw, kept and dropped, and why. Then run `python tools/validate.py`, and review and commit
the result like any other change.

**When a source limits anonymous requests.** Open Food Facts limits anonymous search requests and
points bots to its bulk export. Download the export by hand from the project's data page
(<https://world.openfoodfacts.org/data>, file `en.openfoodfacts.org.products.csv.gz`, about
1.5 GB) and pass it with `--export openfoodfacts=<path>`. The option can be given once for
each source. A source given an export is read from that file and its search API is not
contacted. The other sources still use the search API. The importer does not download the
export itself. Do not commit the export file. The command prints, for each source, whether it
was read from the search API or from an export file.

**Remove a wrong imported record.**

1. Add its barcode and a reason to `external/exclude.yaml`:

```yaml
- barcode: "40822938"
  reason: Name is for a different product.
```

2. Re-run the importer, which skips excluded barcodes. Or delete the record's line from
   `external/<source>/products.jsonl` and lower `records` for that source in
   `external/sources.yaml` by one.
3. Run `python tools/validate.py`. It refuses a record whose barcode is on the list.

## Working on the code

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes --no-deps -r tools/requirements.txt
python tools/validate.py
python tools/build.py
PYTHONPATH=packages/python/src pytest -q tests packages/python/tests
node --test packages/js/test.mjs
```

Please read `SECURITY.md` before changing anything in `tools/` or in the packages' online
lookup.
