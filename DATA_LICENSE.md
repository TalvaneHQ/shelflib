# Data licence

Everything in `data/`, and everything built from it (the JSON API files other than the
imported ones below, the processed images and the data bundled in the packages), is dedicated
to the public domain under
[CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/).

That means any app, commercial or not, can copy, change and show ShelfLib product names,
brands, sizes, barcodes and pack photos without asking and without a credit line. Credit is
recorded for every image and apps are welcome to show it, but they do not have to.

By opening a pull request or an issue you confirm that:

1. You wrote the text yourself, or it is plain facts copied from the pack (name, brand, size,
   barcode number).
2. Every barcode was copied from a real pack of that product, in that size.
3. Each image is a photo you took or a drawing you made, or it is already CC0 or public domain
   and you have linked its source in `source_url`.
4. You dedicate your contribution to the public domain under CC0 1.0.

Not accepted into `data/`, even if "free to use" elsewhere: data or photos copied from Open
Food Facts (its ODbL and CC BY-SA licences would follow them in), shop or brand websites,
Google Images,
Unsplash, Pexels, Pixabay or Instagram, and AI-generated pack images.

## Imported records are not CC0

ShelfLib also publishes a separate set of records imported from Open Food Facts, Open Beauty
Facts and Open Products Facts. These are not CC0 and are not ShelfLib data. They are in:

- `external/`
- `api/v1/external/`
- `api/v1/sources.json`
- `images/external/`

The product data (barcodes, names, brands, sizes) is under the Open Database License (ODbL)
1.0. The photos are by those projects' contributors and are under CC BY-SA 3.0. If you show
or keep an imported record, show its `attribution` line. Nobody at ShelfLib has checked them.

[`external/LICENSE.md`](external/LICENSE.md) has the notices and says what ShelfLib changed. The
site's [credits page](https://talvanehq.github.io/shelflib/#/credits) lists every source. This
wording is a draft and has not yet been reviewed by a lawyer.

## Brand names

Brand names and logos on packs belong to their owners. ShelfLib records them only to identify
products, the way a shop's price list does.

The optional `lookup_online()` / `lookupOnline()` feature in the packages returns data from
Open Food Facts and its sister projects. That data is **not** part of ShelfLib and keeps its
own licence: the Open Database License for data, CC BY-SA for photos.
