#!/usr/bin/env python3
"""Build a stock Nothing sparse super image for emergency rollback."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "output"
DIST = ROOT / "dist" / "rollback"
TOOLS = ROOT / "tools" / "aosp15_partition_tools" / "windows_x86"
LPMAKE = TOOLS / "lpmake.exe"
LPDUMP = TOOLS / "lpdumps.exe"
SIMG2IMG = TOOLS / "simg2img.exe"

SUPER_SIZE = 9 * 1024**3
GROUP_SIZE = 9_661_579_264
PARTITIONS = (
    "odm", "odm_dlkm", "product", "system",
    "system_dlkm", "system_ext", "vendor", "vendor_dlkm",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    DIST.mkdir(parents=True, exist_ok=True)
    images = {name: SOURCE / f"{name}.img" for name in PARTITIONS}
    if any(not path.is_file() for path in images.values()):
        raise FileNotFoundError("one or more stock dynamic partition images are missing")
    sizes = {name: path.stat().st_size for name, path in images.items()}
    used = sum(sizes.values())
    if used > GROUP_SIZE:
        raise ValueError(f"stock payload {used} exceeds group size {GROUP_SIZE}")

    output = DIST / "super-stock.img"
    command = [
        str(LPMAKE), "--metadata-size", "65536", "--metadata-slots", "3",
        "--super-name", "super", "--device", f"super:{SUPER_SIZE}",
        "--group", f"main_a:{GROUP_SIZE}", "--group", f"main_b:{GROUP_SIZE}",
        "--virtual-ab", "--sparse",
    ]
    for name, image in images.items():
        command += [
            "--partition", f"{name}_a:readonly:{sizes[name]}:main_a",
            "--image", f"{name}_a={image}",
            "--partition", f"{name}_b:readonly:0:main_b",
        ]
    command += ["--output", str(output)]
    subprocess.run(command, check=True)

    raw = DIST / "super-stock.raw.tmp"
    try:
        subprocess.run([str(SIMG2IMG), str(output), str(raw)], check=True)
        result = subprocess.run(
            [str(LPDUMP), "--json", str(raw)], check=True,
            capture_output=True, text=True,
        )
        metadata = json.loads(result.stdout)
        if len(metadata.get("partitions", [])) != 16:
            raise ValueError("rollback super has an unexpected partition table")
    finally:
        raw.unlink(missing_ok=True)

    vbmeta = {}
    for name in ("vbmeta", "vbmeta_system", "vbmeta_vendor"):
        source = SOURCE / f"{name}.img"
        destination = DIST / f"{name}.img"
        shutil.copy2(source, destination)
        vbmeta[name] = {"path": destination.relative_to(ROOT).as_posix(),
                        "sha256": sha256(destination)}

    report = {
        "schema": 1,
        "output": output.relative_to(ROOT).as_posix(),
        "sparse_bytes": output.stat().st_size,
        "expanded_bytes": SUPER_SIZE,
        "sha256": sha256(output),
        "payload_bytes": used,
        "vbmeta": vbmeta,
        "lpdump": metadata,
    }
    (DIST / "rollback-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(f"WROTE: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
