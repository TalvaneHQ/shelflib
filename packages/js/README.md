# shelflib (JavaScript)

```bash
npm install shelflib
```

```js
import { search, lookup, sizeLabel } from "shelflib";

search("indo");                       // [{ slug: "indomie-instant-noodles-chicken-70g", brand: "Indomie", ... }]
search("milk", { country: "GH" });
const product = lookup(scanned);      // a scanned barcode -> product, or null
sizeLabel(product);                   // "70 g"
```

The data is bundled as a plain ES module. No dependencies, no install scripts, and
`search`, `get` and `lookup` make no network calls.

## Barcodes ShelfLib does not know yet (opt-in)

```js
import { lookup, lookupOnline } from "shelflib";

const hit = lookup(scanned) ?? (await lookupOnline(scanned));
```

`lookupOnline` asks Open Food Facts and its sister projects. Its results are **not**
ShelfLib data: they are under the Open Database License (ODbL), photos under CC BY-SA. Show
`hit.attribution` wherever you display or keep them.

ShelfLib data is CC0. Images are CC0 or public domain. Code is MIT.
Add products, barcodes and photos at https://github.com/TalvaneHQ/shelflib.
