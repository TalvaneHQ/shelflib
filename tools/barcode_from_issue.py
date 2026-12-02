"""Turn an accepted "Add a barcode" issue into a record change.

Usage: ISSUE_BODY="..." python tools/barcode_from_issue.py [repo_root]

Run by .github/workflows/accept-barcode.yml after a maintainer adds the `accept-barcode`
label. The issue body is untrusted: anyone can open an issue. Nothing in it is executed or
used as a path. The product must be an existing record, the barcode must be digits with a
correct check digit and must not belong to another product, and the whole repo is
validated again before anything is kept.

Prints the slug on success. On failure prints one reason per line and exits non-zero,
leaving data/ as it was.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, SLUG_RE, gtin14, load_yaml  # noqa: E402
from photo_from_issue import Rejected, parse_issue  # noqa: E402
from validate import barcode_problems, validate_repo  # noqa: E402


def read_request(body: str) -> dict:
    f = parse_issue(body)
    if "Product" not in f or "Barcode" not in f:
        raise Rejected("This does not look like an Add a barcode form: Product or Barcode is missing.")
    slug = f["Product"].strip().lower()
    if not SLUG_RE.match(slug) or len(slug) > 60:
        raise Rejected(f"Product must be the record's slug. Got {f['Product']!r}.")
    # Allow spaces or dashes the way numbers are printed under a barcode, nothing else.
    raw = f["Barcode"].strip()
    if not re.fullmatch(r"[0-9][0-9 -]{6,20}[0-9]", raw):
        raise Rejected("Barcode must be the number printed under the bars: digits only.")
    code = re.sub(r"[ -]", "", raw)
    if len(code) not in (8, 12, 13, 14):
        raise Rejected(f"Barcode has {len(code)} digits. Product barcodes have 8, 12, 13 or 14.")
    problems = barcode_problems(code)
    if problems:
        raise Rejected("Barcode: " + problems[0])
    if not re.search(r"^- \[[xX]\] ", f.get("Where the number comes from", ""), re.M):
        raise Rejected("The box confirming you copied the number from a real pack is not ticked.")
    return {"slug": slug, "code": code}


def apply(body: str, root: Path = ROOT) -> str:
    req = read_request(body)
    slug, code = req["slug"], req["code"]
    record_path = root / "data" / "products" / f"{slug}.yaml"
    if not record_path.is_file():
        raise Rejected(f"There is no record called {slug!r}.")
    record = load_yaml(record_path)
    if any(gtin14(c) == gtin14(code) for c in record.get("barcodes", [])):
        raise Rejected(f"{code} is already on this record.")
    _errors, _warnings, records = validate_repo(root)
    for other_slug, other in records.items():
        if other_slug != slug and any(gtin14(c) == gtin14(code) for c in other.get("barcodes", [])):
            raise Rejected(f"{code} already belongs to {other_slug}. One barcode can only be on one product.")

    original = record_path.read_text(encoding="utf-8")
    record["barcodes"] = [*record.get("barcodes", []), code]
    record_path.write_text(
        yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8"
    )
    errors, _warnings, _records = validate_repo(root)
    if errors:
        record_path.write_text(original, encoding="utf-8")
        prefix = f"data/products/{slug}.yaml: "
        raise Rejected("\n".join(e.removeprefix(prefix) for e in errors))
    return slug


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    try:
        print(apply(os.environ.get("ISSUE_BODY", ""), root))
    except Rejected as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
