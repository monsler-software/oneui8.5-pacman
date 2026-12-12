#!/usr/bin/env python3
"""Remove only known, reproducible large verification artifacts."""

from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / "work" / "build" / "first_boot").resolve()
TARGETS = (BUILD / "super.raw.img", BUILD / "unpacked", BUILD / "super-verify")

for target in TARGETS:
    resolved = target.resolve()
    if not resolved.is_relative_to(BUILD):
        raise RuntimeError(f"unsafe cleanup target: {resolved}")
    if resolved.is_dir():
        shutil.rmtree(resolved)
        print(f"REMOVED DIR: {resolved}")
    elif resolved.exists():
        resolved.unlink()
        print(f"REMOVED FILE: {resolved}")
