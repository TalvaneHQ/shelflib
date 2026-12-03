"""A clean external/ for test repos, whatever the real external/ holds."""
from __future__ import annotations

import shutil
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def clean_external(dest: Path) -> None:
    """dest/external with the licence, the real source entries emptied, no exclusions, no sources."""
    base = dest / "external"
    base.mkdir(parents=True)
    shutil.copy(ROOT / "external" / "LICENSE.md", base / "LICENSE.md")
    entries = yaml.safe_load((ROOT / "external" / "sources.yaml").read_text(encoding="utf-8"))
    for e in entries:
        e["records"] = 0
        e["fetched"] = None
    (base / "sources.yaml").write_text(
        yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, width=1000), encoding="utf-8")
    (base / "exclude.yaml").write_text("[]\n", encoding="utf-8")
