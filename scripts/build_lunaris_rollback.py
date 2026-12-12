#!/usr/bin/env python3
"""Build and round-trip verify a Lunaris rollback super image."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "lunaris_rollback"
TOOLS = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86"
LPMAKE = TOOLS / "lpmake.exe"
LPDUMP = TOOLS / "lpdumps.exe"
LPUNPACK = TOOLS / "lpunpack.exe"
SIMG2IMG = TOOLS / "simg2img.exe"
VERIFY_DIR = ROOT / "work" / "build" / "lunaris_rollback" / "super-verify"

# Values from the Lunaris payload manifest for Pacman.
SUPER_SIZE = 9_663_676_416
GROUP_NAME = "nothing_dynamic_partitions"
GROUP_SIZE = 9_659_482_112
METADATA_SIZE = 65_536
METADATA_SLOTS = 3

DYNAMIC_PARTITIONS = (
    "system",
    "product",
    "system_ext",
    "vendor",
    "odm",
    "system_dlkm",
    "vendor_dlkm",
    "odm_dlkm",
)
BOOT_PARTITIONS = (
    "boot",
    "init_boot",
    "vendor_boot",
    "dtbo",
    "vbmeta",
    "vbmeta_system",
    "vbmeta_vendor",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    images = {name: DIST / f"{name}.img" for name in DYNAMIC_PARTITIONS}
    standalone = {name: DIST / f"{name}.img" for name in BOOT_PARTITIONS}
    missing = [str(path) for path in (*images.values(), *standalone.values())
               if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing Lunaris images: " + ", ".join(missing))

    sizes = {name: path.stat().st_size for name, path in images.items()}
    for name, size in sizes.items():
        if size % 4096:
            raise ValueError(f"{name}: size {size} is not 4096-byte aligned")
    used = sum(sizes.values())
    if used > GROUP_SIZE:
        raise ValueError(f"dynamic payload {used} exceeds group size {GROUP_SIZE}")

    output = DIST / "super-lunaris.img"
    command = [
        str(LPMAKE),
        "--metadata-size", str(METADATA_SIZE),
        "--metadata-slots", str(METADATA_SLOTS),
        "--super-name", "super",
        "--device", f"super:{SUPER_SIZE}",
        "--group", f"{GROUP_NAME}_a:{GROUP_SIZE}",
        "--group", f"{GROUP_NAME}_b:{GROUP_SIZE}",
        "--virtual-ab",
        "--sparse",
    ]
    for name, image in images.items():
        command += [
            "--partition",
            f"{name}_a:readonly:{sizes[name]}:{GROUP_NAME}_a",
            "--image", f"{name}_a={image}",
            "--partition", f"{name}_b:readonly:0:{GROUP_NAME}_b",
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
            check=True, capture_output=True, text=True,
        )
        metadata = json.loads(dump.stdout)
        if len(metadata.get("partitions", [])) != 16:
            raise ValueError("rollback super must contain 16 A/B partition entries")
        for slot in (0, 1):
            slot_dump = subprocess.run(
                [str(LPDUMP), f"--slot={slot}", str(raw)],
                check=True, capture_output=True, text=True,
            )
            (DIST / f"lpdump-slot{slot}.txt").write_text(
                slot_dump.stdout, encoding="utf-8"
            )
        subprocess.run(
            [str(LPUNPACK), "--slot=0", str(raw), str(unpacked)], check=True
        )
        roundtrip = {}
        for name, source in images.items():
            extracted = unpacked / f"{name}_a.img"
            source_hash = sha256(source)
            extracted_hash = sha256(extracted)
            if source_hash != extracted_hash:
                raise ValueError(f"{name}: round-trip SHA-256 mismatch")
            empty_b = unpacked / f"{name}_b.img"
            if empty_b.stat().st_size != 0:
                raise ValueError(f"{name}_b: expected an empty inactive partition")
            roundtrip[name] = {
                "source_sha256": source_hash,
                "extracted_sha256": extracted_hash,
                "match": True,
            }
    finally:
        if VERIFY_DIR.exists():
            shutil.rmtree(VERIFY_DIR)

    report = {
        "schema": 1,
        "source": "Lunaris AOSP Pacman 3.12 GMS 2026080917 full OTA payload",
        "output": output.relative_to(ROOT).as_posix(),
        "sparse_bytes": output.stat().st_size,
        "expanded_bytes": SUPER_SIZE,
        "sha256": sha256(output),
        "metadata_size": METADATA_SIZE,
        "metadata_slots": METADATA_SLOTS,
        "virtual_ab": True,
        "groups": {
            f"{GROUP_NAME}_a": GROUP_SIZE,
            f"{GROUP_NAME}_b": GROUP_SIZE,
        },
        "payload_bytes": used,
        "free_bytes_in_active_group": GROUP_SIZE - used,
        "dynamic_images": {
            name: {
                "path": path.relative_to(ROOT).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for name, path in images.items()
        },
        "standalone_images": {
            name: {
                "path": path.relative_to(ROOT).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for name, path in standalone.items()
        },
        "roundtrip_verification": roundtrip,
        "lpdump": metadata,
    }
    report_path = DIST / "lunaris-rollback-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {output}")
    print(f"WROTE: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
