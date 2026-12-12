#!/usr/bin/env python3
"""Audit stock AVB metadata and create an unlocked-bootloader test vbmeta."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "first_boot"
AVBTOOL = ROOT / "tools" / "avb" / "avbtool.py"
STOCK = {
    "vbmeta": ROOT / "output" / "vbmeta.img",
    "vbmeta_system": ROOT / "output" / "vbmeta_system.img",
    "vbmeta_vendor": ROOT / "output" / "vbmeta_vendor.img",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def avbtool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(AVBTOOL), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def main() -> int:
    DIST.mkdir(parents=True, exist_ok=True)
    audit = {}
    for name, image in STOCK.items():
        if not image.is_file():
            raise FileNotFoundError(image)
        info = avbtool("info_image", "--image", str(image)).stdout
        (DIST / f"{name}-stock-info.txt").write_text(info, encoding="utf-8")
        audit[name] = {
            "path": image.relative_to(ROOT).as_posix(),
            "bytes": image.stat().st_size,
            "sha256": sha256(image),
        }

    test_vbmeta = DIST / "vbmeta-disabled.img"
    avbtool(
        "make_vbmeta_image",
        "--output", str(test_vbmeta),
        "--algorithm", "NONE",
        "--flags", "3",
        "--padding_size", "4096",
    )
    test_info = avbtool("info_image", "--image", str(test_vbmeta)).stdout
    if "Algorithm:                NONE" not in test_info or "Flags:                    3" not in test_info:
        raise ValueError("unexpected test vbmeta properties")
    (DIST / "vbmeta-disabled-info.txt").write_text(test_info, encoding="utf-8")

    report = {
        "schema": 1,
        "stock": audit,
        "test": {
            "path": test_vbmeta.relative_to(ROOT).as_posix(),
            "bytes": test_vbmeta.stat().st_size,
            "sha256": sha256(test_vbmeta),
            "algorithm": "NONE",
            "flags": 3,
            "requires_unlocked_bootloader": True,
            "warning": "Debug-only image: verification and dm-verity are disabled.",
        },
    }
    report_path = DIST / "avb-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {test_vbmeta}")
    print(f"WROTE: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
