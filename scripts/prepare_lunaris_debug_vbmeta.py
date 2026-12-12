#!/usr/bin/env python3
"""Preserve Lunaris AVB descriptors while disabling verification flags."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "dist" / "lunaris_rollback" / "vbmeta.img"
DIST = ROOT / "dist" / "diagnostics"
OUTPUT = DIST / "vbmeta-lunaris-flags3.img"
AVBTOOL = ROOT / "tools" / "avb" / "avbtool.py"

VBMETA_FLAGS_OFFSET = 120
VBMETA_FLAGS_DISABLED = 3


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def info(path: Path) -> str:
    return subprocess.run(
        [sys.executable, str(AVBTOOL), "info_image", "--image", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout


def main() -> int:
    if not SOURCE.is_file():
        raise FileNotFoundError(SOURCE)
    source = SOURCE.read_bytes()
    if source[:4] != b"AVB0":
        raise ValueError("source is not a vbmeta image")
    if len(source) != 8192:
        raise ValueError(f"unexpected Lunaris vbmeta size: {len(source)}")
    if struct.unpack_from(">I", source, VBMETA_FLAGS_OFFSET)[0] != 0:
        raise ValueError("source vbmeta flags are not zero")

    patched = bytearray(source)
    struct.pack_into(">I", patched, VBMETA_FLAGS_OFFSET, VBMETA_FLAGS_DISABLED)
    changed = [i for i, (a, b) in enumerate(zip(source, patched)) if a != b]
    if changed != [VBMETA_FLAGS_OFFSET + 3]:
        raise ValueError(f"unexpected changed byte offsets: {changed}")

    DIST.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_bytes(patched)
    source_info = info(SOURCE)
    patched_info = info(OUTPUT)
    if "Flags:                    0" not in source_info:
        raise ValueError("source flag audit failed")
    if "Flags:                    3" not in patched_info:
        raise ValueError("patched flag audit failed")
    for marker in (
        "Partition Name:          boot",
        "Partition Name:          vbmeta_system",
        "Partition Name:          vbmeta_vendor",
        "Partition Name:        dtbo",
        "Partition Name:        init_boot",
        "Partition Name:        vendor_boot",
    ):
        if marker not in patched_info:
            raise ValueError(f"descriptor missing after patch: {marker}")

    (DIST / "vbmeta-lunaris-flags3-info.txt").write_text(
        patched_info, encoding="utf-8"
    )
    report = {
        "schema": 1,
        "purpose": "unlocked boot test retaining Lunaris AVB descriptors",
        "source": SOURCE.relative_to(ROOT).as_posix(),
        "source_bytes": len(source),
        "source_sha256": sha256(SOURCE),
        "output": OUTPUT.relative_to(ROOT).as_posix(),
        "output_bytes": OUTPUT.stat().st_size,
        "output_sha256": sha256(OUTPUT),
        "flags": VBMETA_FLAGS_DISABLED,
        "changed_byte_offsets": changed,
        "descriptors_preserved": True,
        "signature_expected_to_be_invalid": True,
        "requires_unlocked_bootloader": True,
    }
    (DIST / "vbmeta-lunaris-flags3-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(patched_info, end="")
    print(f"WROTE: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
