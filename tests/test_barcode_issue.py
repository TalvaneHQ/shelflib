"""Turning an "Add a barcode" issue into a record change, and refusing hostile ones."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import barcode_from_issue as bfi  # noqa: E402
from photo_from_issue import Rejected  # noqa: E402
from validate import validate_repo  # noqa: E402

EAN13 = "4006381333931"
UPCA = "036000291452"


def body(**changes) -> str:
    fields = {
        "Product": "gino",
        "Barcode": EAN13,
        "Where the number comes from": "- [x] I copied it from a real pack of this product, in this size.",
    }
    fields.update(changes)
    return "\n\n".join(f"### {k}\n\n{v}" for k, v in fields.items() if v is not None)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "schema", tmp_path / "schema")
    (tmp_path / "data" / "products").mkdir(parents=True)
    shutil.copy(ROOT / "data" / "categories.yaml", tmp_path / "data" / "categories.yaml")
    (tmp_path / "data" / "products" / "gino.yaml").write_text(
        "name: Gino Tomato Paste\ncategory: canned-food\nbarcodes: []\nimages: []\n", encoding="utf-8")
    (tmp_path / "data" / "products" / "other.yaml").write_text(
        f"name: Other Thing\ncategory: snacks\nbarcodes: ['{UPCA}']\n", encoding="utf-8")
    return tmp_path


def snapshot(repo: Path) -> dict:
    return {p.relative_to(repo): p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_accepted_issue_adds_barcode(repo):
    assert bfi.apply(body(), repo) == "gino"
    errors, _, records = validate_repo(repo)
    assert errors == []
    assert records["gino"]["barcodes"] == [EAN13]


def test_spaces_and_dashes_as_printed_are_accepted(repo):
    bfi.apply(body(Barcode="4 006381 333931"), repo)
    assert validate_repo(repo)[2]["gino"]["barcodes"] == [EAN13]


@pytest.mark.parametrize("changes, reason", [
    ({"Product": "../../etc/passwd"}, "slug"),
    ({"Product": "no-such-product"}, "no record"),
    ({"Product": None}, "does not look like"),
    ({"Barcode": "4006381333932"}, "check digit"),
    ({"Barcode": "12345"}, "digits only"),
    ({"Barcode": "4006381333931; rm -rf /"}, "digits only"),
    ({"Barcode": "$(curl evil)"}, "digits only"),
    ({"Barcode": "2001234567893"}, "in-store"),
    ({"Barcode": "0" + UPCA}, "already belongs to other"),   # another product's barcode, other form
    ({"Where the number comes from": "- [ ] I copied it"}, "not ticked"),
])
def test_bad_issues_are_rejected_and_change_nothing(repo, changes, reason):
    before = snapshot(repo)
    with pytest.raises(Rejected, match=reason):
        bfi.apply(body(**changes), repo)
    assert snapshot(repo) == before


def test_same_barcode_twice_rejected(repo):
    bfi.apply(body(), repo)
    with pytest.raises(Rejected, match="already on this record"):
        bfi.apply(body(), repo)
