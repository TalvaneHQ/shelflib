"""Turn an accepted "Add a photo" issue into an image file and a record change.

Usage: ISSUE_BODY="..." python tools/photo_from_issue.py [repo_root]

Run by .github/workflows/accept-photo.yml after a maintainer adds the `accept-photo`
label. The issue body is untrusted: anyone can open an issue. Nothing in it is executed or
used as a path. The product must be an existing record, the image may only come from GitHub's
own upload host, and the whole repo is validated again before anything is kept.

Prints the slug on success. On failure prints one reason per line and exits non-zero,
leaving data/ as it was.
"""
from __future__ import annotations

import os
import re
import sys
import urllib.request
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, SLUG_RE, load_yaml  # noqa: E402
from validate import MAX_IMAGE_BYTES, validate_repo  # noqa: E402

KINDS = {"photo", "illustration"}
LICENCES = {"CC0-1.0", "public-domain"}
NO_RESPONSE = "_No response_"

# Files dragged into a GitHub issue are stored here. No other host is fetched.
UPLOAD_URL_RE = re.compile(
    r"https://github\.com/user-attachments/assets/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
_MAGIC = [(b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png")]


class Rejected(Exception):
    """The issue cannot be turned into a photo. The message is shown to the contributor."""


def parse_issue(body: str) -> dict[str, str]:
    """Split an issue-form body into {heading: answer}. Unanswered fields are left out."""
    fields: dict[str, str] = {}
    heading = None
    lines: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n") + ["### "]:
        if line.startswith("### "):
            if heading is not None:
                answer = "\n".join(lines).strip()
                if answer and answer != NO_RESPONSE:
                    fields[heading] = answer
            heading = line[4:].strip()
            lines = []
        else:
            lines.append(line)
    return fields


def read_request(body: str) -> dict:
    """Check the form answers and return what is needed to add the image."""
    f = parse_issue(body)
    if "Product" not in f or "Image" not in f:
        raise Rejected("This does not look like an Add a photo form: Product or Image is missing.")

    slug = f["Product"].strip().lower()
    if not SLUG_RE.match(slug) or len(slug) > 60:
        raise Rejected(
            f"Product must be the record's slug, for example indomie-instant-noodles-chicken-70g. Got {f['Product']!r}."
        )
    kind = f.get("Kind of image", "")
    if kind not in KINDS:
        raise Rejected("Kind of image must be photo or illustration. AI-generated pack images are not accepted.")
    licence = f.get("Licence", "")
    if licence not in LICENCES:
        raise Rejected("Licence must be CC0-1.0 or public-domain.")
    if "Credit" not in f:
        raise Rejected("Credit is missing.")
    if not re.search(r"^- \[[xX]\] ", f.get("Your right to share it", ""), re.M):
        raise Rejected("The box confirming your right to share the image is not ticked.")

    urls = sorted(set(UPLOAD_URL_RE.findall(f["Image"])))
    if len(urls) != 1:
        raise Rejected(
            "The Image box must hold exactly one uploaded image. Drag the file into the box "
            "and wait for the upload to finish. Links to other sites are not fetched."
        )

    entry = {"license": licence, "kind": kind, "credit": f["Credit"]}
    if "Source page" in f:
        entry["source_url"] = f["Source page"]
    if "What the image shows" in f:
        entry["alt"] = f["What the image shows"]
    return {"slug": slug, "url": urls[0], "entry": entry}


def download(url: str) -> bytes:
    """Fetch an uploaded image, refusing anything over the size limit."""
    if not UPLOAD_URL_RE.fullmatch(url):
        raise Rejected("The image is not a GitHub upload.")
    with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 - host checked above
        data = resp.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise Rejected(f"The image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    return data


def _extension(data: bytes) -> str:
    for magic, ext in _MAGIC:
        if data.startswith(magic):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise Rejected("The file is not a JPEG, PNG or WebP image.")


def apply(body: str, root: Path = ROOT, fetch=download) -> str:
    """Add the image from an issue body to the repo at root. Returns the slug."""
    req = read_request(body)
    slug = req["slug"]
    record_path = root / "data" / "products" / f"{slug}.yaml"
    if not record_path.is_file():
        raise Rejected(f"There is no record called {slug!r}.")

    data = fetch(req["url"])
    ext = _extension(data)
    folder = root / "data" / "images" / slug
    number = 1
    while any(folder.glob(f"{slug}-{number}.*")):
        number += 1
    image_path = folder / f"{slug}-{number}.{ext}"

    original = record_path.read_text(encoding="utf-8")
    record = load_yaml(record_path)
    entry = {"file": image_path.name, **req["entry"]}
    record["images"] = [*record.get("images", []), entry]

    folder_was_new = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(data)
    record_path.write_text(
        yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8"
    )

    errors, _warnings, _records = validate_repo(root)
    if errors:
        image_path.unlink()
        if folder_was_new:
            folder.rmdir()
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
