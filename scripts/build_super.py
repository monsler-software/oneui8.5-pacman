#!/usr/bin/env python3
"""Build and validate a sparse Virtual A/B super image for Nothing Pacman."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "first_boot"
LPMAKE = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86" / "lpmake.exe"
LPDUMP = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86" / "lpdumps.exe"
LPUNPACK = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86" / "lpunpack.exe"
SIMG2IMG = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86" / "simg2img.exe"
VERIFY_DIR = ROOT / "work" / "build" / "first_boot" / "super-verify"

SUPER_SIZE = 9 * 1024**3
GROUP_SIZE = 9_661_579_264
METADATA_SIZE = 65_536
METADATA_SLOTS = 3

IMAGES = {
    "odm": ROOT / "output" / "odm.img",
    "odm_dlkm": ROOT / "output" / "odm_dlkm.img",
    "product": DIST / "product.img",
    "system": DIST / "system.img",
    "system_dlkm": ROOT / "output" / "system_dlkm.img",
    "system_ext": DIST / "system_ext.img",
    "vendor": ROOT / "output" / "vendor.img",
    "vendor_dlkm": ROOT / "output" / "vendor_dlkm.img",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    missing = [str(path) for path in IMAGES.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing partition images: " + ", ".join(missing))

    sizes = {name: path.stat().st_size for name, path in IMAGES.items()}
    for name, size in sizes.items():
        if size % 4096:
            raise ValueError(f"{name}: image size {size} is not 4096-byte aligned")
    used = sum(sizes.values())
    if used > GROUP_SIZE:
        raise ValueError(f"partition payload {used} exceeds group size {GROUP_SIZE}")

    output = DIST / "super.img"
    command = [
        str(LPMAKE),
        "--metadata-size", str(METADATA_SIZE),
        "--metadata-slots", str(METADATA_SLOTS),
        "--super-name", "super",
        "--device", f"super:{SUPER_SIZE}",
        "--group", f"main_a:{GROUP_SIZE}",
        "--group", f"main_b:{GROUP_SIZE}",
        "--virtual-ab",
        "--sparse",
    ]
    for name, image in IMAGES.items():
        command += [
            "--partition", f"{name}_a:readonly:{sizes[name]}:main_a",
            "--image", f"{name}_a={image}",
            "--partition", f"{name}_b:readonly:0:main_b",
        ]
    command += ["--output", str(output)]

    print("RUN:", " ".join(command))
    subprocess.run(command, check=True)
    raw = VERIFY_DIR / "super.raw.img"
    unpacked = VERIFY_DIR / "unpacked"
    if VERIFY_DIR.exists():
        shutil.rmtree(VERIFY_DIR)
    unpacked.mkdir(parents=True)
    try:
        subprocess.run([str(SIMG2IMG), str(output), str(raw)], check=True)
        dump = subprocess.run(
            [str(LPDUMP), "--json", str(raw)],
            check=True,
            capture_output=True,
            text=True,
        )
        metadata = json.loads(dump.stdout)
        if not metadata.get("partitions"):
            raise ValueError("lpdump returned no partitions")
        for slot in (0, 1):
            slot_dump = subprocess.run(
                [str(LPDUMP), f"--slot={slot}", str(raw)],
                check=True,
                capture_output=True,
                text=True,
            )
            (DIST / f"lpdump-slot{slot}.txt").write_text(
                slot_dump.stdout, encoding="utf-8"
            )
        subprocess.run(
            [str(LPUNPACK), "--slot=0", str(raw), str(unpacked)], check=True
        )
        roundtrip = {}
        for name, source in IMAGES.items():
            extracted = unpacked / f"{name}_a.img"
            source_hash = sha256(source)
            extracted_hash = sha256(extracted)
            if source_hash != extracted_hash:
                raise ValueError(f"{name}: extracted image hash mismatch")
            empty_b = unpacked / f"{name}_b.img"
            if empty_b.stat().st_size != 0:
                raise ValueError(f"{name}_b: expected an empty inactive partition")
            roundtrip[name] = {"sha256": source_hash, "match": True}
    finally:
        if VERIFY_DIR.exists():
            shutil.rmtree(VERIFY_DIR)
    report = {
        "schema": 1,
        "output": output.relative_to(ROOT).as_posix(),
        "sparse_bytes": output.stat().st_size,
        "expanded_bytes": SUPER_SIZE,
        "sha256": sha256(output),
        "metadata_size": METADATA_SIZE,
        "metadata_slots": METADATA_SLOTS,
        "virtual_ab": True,
        "groups": {"main_a": GROUP_SIZE, "main_b": GROUP_SIZE},
        "payload_bytes": used,
        "free_bytes_in_active_group": GROUP_SIZE - used,
        "images": {
            name: {
                "path": path.relative_to(ROOT).as_posix(),
                "bytes": sizes[name],
            }
            for name, path in IMAGES.items()
        },
        "roundtrip_verification": roundtrip,
        "lpdump": metadata,
    }
    report_path = DIST / "super-build-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {output}")
    print(f"WROTE: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
