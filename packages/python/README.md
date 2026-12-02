# shelflib (Python)

```bash
pip install shelflib
```

```python
import shelflib

shelflib.search("indo")                  # [Product(name='Indomie Instant Noodles Chicken Flavour', ...)]
shelflib.search("milk", country="GH")    # only what is on shelves in Ghana
product = shelflib.lookup(scanned)       # a scanned barcode -> Product, or None
product.size_label                       # "70 g"
```

`search`, `get` and `lookup` use data bundled in the package. No network calls, no runtime
dependencies.

## Barcodes ShelfLib does not know yet (opt-in)

```python
hit = shelflib.lookup(scanned) or shelflib.lookup_online(scanned, user_agent="MyShop/1.0 (me@example.com)")
```

`lookup_online` asks Open Food Facts and its sister projects. Its results are **not**
ShelfLib data: they are under the Open Database License (ODbL), photos under CC BY-SA.
Show `hit.attribution` wherever you display or keep them. Better still, add the product to
ShelfLib so everyone has it.

ShelfLib data is CC0. Images are CC0 or public domain. Code is MIT.
See https://github.com/TalvaneHQ/shelflib to add products, barcodes and photos.
