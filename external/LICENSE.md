# Licence of the `external/` folder

DRAFT: pending legal review.

This folder is not CC0. The rest of ShelfLib's data is CC0; this folder is different.

- The product data (barcodes, names, brands, sizes) comes from Open Food Facts, Open Beauty Facts and Open Products Facts. It is available under the Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/
- The product photos are by the contributors to those projects and are licensed under CC BY-SA 3.0: https://creativecommons.org/licenses/by-sa/3.0/

## Attribution

- Product data from Open Food Facts (https://world.openfoodfacts.org), available under the Open Database License.
- Product data from Open Beauty Facts (https://world.openbeautyfacts.org), available under the Open Database License.
- Product data from Open Products Facts (https://world.openproductsfacts.org), available under the Open Database License.

## What ShelfLib changed

- Kept only records tagged Nigeria or Ghana that have a valid barcode and a name.
- Cleaned the text.
- Kept five fields: name, brand, quantity, size and photo (plus the barcode and where it is sold).
- Resized and re-encoded the photos.

Files in `sources.yaml` list each source, its licences and when it was last fetched.
