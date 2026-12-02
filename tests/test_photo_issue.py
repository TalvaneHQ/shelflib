"""Turning an "Add a photo" issue into a repo change, and refusing hostile ones."""
from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import photo_from_issue as pfi  # noqa: E402
from validate import validate_repo  # noqa: E402

UPLOAD = "https://github.com/user-attachments/assets/5f2ad261-839f-491b-833f-6b3836750d2c"
RECORD = "name: Gino Tomato Paste\ncategory: canned-food\nimages: []\nverified: false\n"


def body(**changes) -> str:
    fields = {
        "Product": "gino",
        "Kind of image": "illustration",
        "Licence": "public-domain",
        "Source page": "_No response_",
        "Credit": "Ama K.",
        "What the image shows": "_No response_",
        "Image": f'<img width="2400" height="1792" alt="x" src="{UPLOAD}" />',
        "Your right to share it": "- [x] I made this image myself.",
    }
    fields.update(changes)
    return "\n\n".join(f"### {k}\n\n{v}" for k, v in fields.items() if v is not None)


def jpeg(size=(800, 600)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (220, 180, 60)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "schema", tmp_path / "schema")
    (tmp_path / "data" / "products").mkdir(parents=True)
    shutil.copy(ROOT / "data" / "categories.yaml", tmp_path / "data" / "categories.yaml")
    (tmp_path / "data" / "products" / "gino.yaml").write_text(RECORD, encoding="utf-8")
    return tmp_path


def snapshot(repo: Path) -> dict:
    return {p.relative_to(repo): p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_accepted_issue_adds_image_and_record_entry(repo):
    assert pfi.apply(body(), repo, fetch=lambda url: jpeg()) == "gino"
    assert (repo / "data" / "images" / "gino" / "gino-1.jpg").read_bytes() == jpeg()
    errors, _, records = validate_repo(repo)
    assert errors == []
    assert records["gino"]["images"] == [
        {"file": "gino-1.jpg", "license": "public-domain", "kind": "illustration", "credit": "Ama K."}
    ]


def test_optional_fields_and_second_image(repo):
    pfi.apply(body(), repo, fetch=lambda url: jpeg())
    full = body(**{"Source page": "https://commons.wikimedia.org/wiki/File:Eba.png",
                   "What the image shows": "Eba on a plate", "Kind of image": "photo",
                   "Licence": "CC0-1.0"})
    png = io.BytesIO()
    Image.new("RGB", (800, 600)).save(png, "PNG")
    pfi.apply(full, repo, fetch=lambda url: png.getvalue())
    _, _, records = validate_repo(repo)
    second = records["gino"]["images"][1]
    assert second["file"] == "gino-2.png"
    assert second["source_url"].startswith("https://commons.wikimedia.org/")
    assert second["alt"] == "Eba on a plate"


def test_only_the_upload_url_is_fetched(repo):
    seen = []
    pfi.apply(body(), repo, fetch=lambda url: seen.append(url) or jpeg())
    assert seen == [UPLOAD]


@pytest.mark.parametrize("changes, reason", [
    ({"Product": "../../etc/passwd"}, "slug"),
    ({"Product": "no-such-product"}, "no record"),
    ({"Product": None}, "does not look like"),
    ({"Kind of image": "painting"}, "Kind of image"),
    ({"Licence": "Unsplash"}, "Licence"),
    ({"Credit": "_No response_"}, "Credit"),
    ({"Your right to share it": "- [ ] I made this image myself."}, "not ticked"),
    ({"Image": "![x](https://evil.example/a.jpg)"}, "exactly one uploaded image"),
    ({"Image": "http://169.254.169.254/latest/meta-data"}, "exactly one uploaded image"),
    ({"Image": f"{UPLOAD} {UPLOAD[:-1]}d"}, "exactly one uploaded image"),
    ({"Image": "_No response_"}, "does not look like"),
    ({"Credit": "<script>alert(1)</script>"}, "angle brackets"),
    ({"Credit": "=HYPERLINK(1)"}, "spreadsheet formula"),
    ({"Source page": "javascript:alert(1)"}, "https://"),
    ({"What the image shows": "{{ config }}"}, "template syntax"),
])
def test_bad_issues_are_rejected_and_change_nothing(repo, changes, reason):
    before = snapshot(repo)
    with pytest.raises(pfi.Rejected, match=reason):
        pfi.apply(body(**changes), repo, fetch=lambda url: jpeg())
    assert snapshot(repo) == before


@pytest.mark.parametrize("data, reason", [
    (b"<html><script>alert(1)</script></html>", "not a JPEG, PNG or WebP"),
    (b"<svg onload='alert(1)'/>", "not a JPEG, PNG or WebP"),
    (jpeg()[:200], "could not be decoded"),
    (jpeg(size=(100, 100)), "at least"),
])
def test_bad_image_files_are_rejected_and_change_nothing(repo, data, reason):
    before = snapshot(repo)
    with pytest.raises(pfi.Rejected, match=reason):
        pfi.apply(body(), repo, fetch=lambda url: data)
    assert snapshot(repo) == before


def test_download_refuses_other_hosts():
    with pytest.raises(pfi.Rejected):
        pfi.download("https://evil.example/user-attachments/assets/x")


def test_real_issue_body_from_github_parses():
    real = (
        "### Product\n\ngino\n\n### Kind of image\n\nillustration\n\n### Licence\n\npublic-domain\n\n"
        "### Source page\n\n_No response_\n\n### Credit\n\nmawy7\n\n### What the image shows\n\n"
        f'_No response_\n\n### Image\n\n<img width="2400" height="1792" alt="G" src="{UPLOAD}" />\n\n'
        "### Your right to share it\n\n- [x] I made this image myself, or its source page states "
        "it is CC0 or public domain. I agree to release my contribution under CC0."
    )
    req = pfi.read_request(real)
    assert req == {"slug": "gino", "url": UPLOAD,
                   "entry": {"license": "public-domain", "kind": "illustration", "credit": "mawy7"}}
