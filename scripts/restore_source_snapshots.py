#!/usr/bin/env python3
"""Restore small source files referenced by the preserved build manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "work/config/source-snapshots/index.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_path(relative: str) -> Path:
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT) or path == ROOT:
        raise ValueError(f"path escapes project: {relative}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without copying files")
    parser.add_argument("--include-staging", action="store_true",
                        help="also restore historical work/port files; use only after port.py prepare")
    args = parser.parse_args()
    data = json.loads(INDEX.read_text(encoding="utf-8"))
    failed = False
    for item in data["files"]:
        if not item["path"].startswith("extracted/") and not args.include_staging:
            continue
        source = project_path(item["snapshot"])
        destination = project_path(item["path"])
        if not source.is_file() or digest(source) != item["sha256"]:
            raise ValueError(f"invalid source snapshot: {source}")
        if destination.exists():
            if not destination.is_file() or digest(destination) != item["sha256"]:
                raise FileExistsError(f"refusing to overwrite different local contents: {destination}")
            print(f"OK: {item['path']}")
        elif args.check:
            print(f"MISSING: {item['path']}")
            failed = True
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            print(f"RESTORED: {item['path']}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
