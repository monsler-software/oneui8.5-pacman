#!/usr/bin/env python3
"""Extract Nothing and Samsung EROFS partitions without hard-coded paths."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
FSCK_EROFS = ROOT / "tools" / "erofs-utils" / "fsck" / "fsck.erofs.exe"
MSYS_BIN = Path(r"C:\msys64\usr\bin")
PARTITIONS = ("system", "system_ext", "product", "vendor", "odm")


def tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env["MSYS"] = "winsymlinks:lnk"
    env["PATH"] = os.pathsep.join((str(MSYS_BIN), env.get("PATH", "")))
    return env


def extract_image(image: Path, destination: Path) -> bool:
    if not image.is_file():
        print(f"MISSING: {image}")
        return False
    destination.mkdir(parents=True, exist_ok=True)
    print(f"EXTRACT: {image} -> {destination}")
    result = subprocess.run(
        [str(FSCK_EROFS), f"--extract={destination}", str(image)], env=tool_env(), text=True
    )
    if result.returncode:
        print(f"FAILED ({result.returncode}): {image}", file=sys.stderr)
        return False
    return True


def main() -> int:
    if not FSCK_EROFS.is_file() or not MSYS_BIN.is_dir():
        print("EROFS tool or MSYS2 runtime is missing", file=sys.stderr)
        return 2
    started = time.monotonic()
    jobs = [
        (ROOT / "extracted" / "samsung" / "partitions" / f"{p}.img", ROOT / "extracted" / "samsung" / p)
        for p in PARTITIONS
    ] + [(ROOT / "output" / f"{p}.img", ROOT / "extracted" / "nothing" / p) for p in PARTITIONS]
    ok = all(extract_image(image, destination) for image, destination in jobs)
    print(f"Finished in {time.monotonic() - started:.1f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
