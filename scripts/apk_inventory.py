#!/usr/bin/env python3
"""Build an APK package inventory and identify HOME intent providers."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def find_aapt2() -> Path:
    sdk = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "build-tools"
    candidates = sorted(sdk.glob("*/aapt2.exe"), reverse=True)
    if not candidates:
        raise FileNotFoundError("aapt2.exe not found in the Android SDK")
    return candidates[0]


def inspect(aapt2: Path, scan_root: Path, apk: Path) -> dict:
    package_run = subprocess.run([aapt2, "dump", "packagename", apk], capture_output=True, text=True)
    package = package_run.stdout.strip() if package_run.returncode == 0 else ""
    tree_run = subprocess.run(
        [aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", apk],
        capture_output=True, text=True, errors="replace"
    )
    return {
        "path": apk.relative_to(scan_root).as_posix(),
        "bytes": apk.stat().st_size,
        "package": package,
        "home": "android.intent.category.HOME" in tree_run.stdout,
        "manifest_ok": tree_run.returncode == 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    scan_root = args.root.resolve()
    apks = sorted(scan_root.rglob("*.apk"))
    aapt2 = find_aapt2()
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        entries = list(pool.map(lambda apk: inspect(aapt2, scan_root, apk), apks))
    report = {"schema": 1, "root": scan_root.relative_to(ROOT).as_posix(), "apk_count": len(entries),
              "home_providers": [entry for entry in entries if entry["home"]], "packages": entries}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"APKS: {len(entries)}")
    print("HOME PROVIDERS:")
    for entry in report["home_providers"]:
        print(f"- {entry['package']}: {entry['path']}")
    print(f"WROTE: {args.output}")


if __name__ == "__main__":
    main()
