#!/usr/bin/env python3
"""Apply or restore a reversible debloat manifest to work/port."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
PORT = (ROOT / "work" / "port").resolve()
CONFIG = ROOT / "work" / "config"


def directory_stats(path: Path) -> tuple[int, int]:
    files = 0
    size = 0
    if path.is_dir():
        for item in path.rglob("*"):
            if item.is_file():
                files += 1
                size += item.stat().st_size
    return files, size


def safe_child(base: Path, relative: str) -> Path:
    candidate = (base / relative).resolve()
    if candidate == base or base not in candidate.parents:
        raise ValueError(f"path escapes target root: {relative}")
    return candidate


def load_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or not data.get("name") or not isinstance(data.get("entries"), list):
        raise ValueError("unsupported debloat manifest")
    return data


def apply(manifest_path: Path) -> int:
    manifest = load_manifest(manifest_path)
    quarantine = (ROOT / "work" / "quarantine" / manifest["name"]).resolve()
    records = []
    total_bytes = 0
    for entry in manifest["entries"]:
        relative = entry["path"]
        source = safe_child(PORT, relative)
        destination = safe_child(quarantine, relative)
        if destination.exists() and not source.exists():
            print(f"KEEP QUARANTINED: {relative}")
            files, size = directory_stats(destination)
            status = "already_quarantined"
        elif not source.exists():
            print(f"MISSING: {relative}")
            files, size, status = 0, 0, "missing"
        else:
            files, size = directory_stats(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            print(f"MOVE: {relative} ({size} bytes)")
            status = "moved"
        total_bytes += size
        records.append({**entry, "files": files, "bytes": size, "status": status})
    report = {"schema": 1, "manifest": manifest_path.relative_to(ROOT).as_posix(),
              "quarantine": quarantine.relative_to(ROOT).as_posix(), "bytes_excluded": total_bytes,
              "entries": records}
    report_path = CONFIG / f"{manifest['name']}-result.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"EXCLUDED: {total_bytes} bytes ({total_bytes / 1024**3:.2f} GiB)")
    print(f"WROTE: {report_path}")
    return 0


def restore(manifest_path: Path) -> int:
    manifest = load_manifest(manifest_path)
    quarantine = (ROOT / "work" / "quarantine" / manifest["name"]).resolve()
    for entry in reversed(manifest["entries"]):
        relative = entry["path"]
        source = safe_child(quarantine, relative)
        destination = safe_child(PORT, relative)
        if not source.exists():
            continue
        if destination.exists():
            raise FileExistsError(f"restore destination already exists: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        print(f"RESTORE: {relative}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("apply", "restore"))
    parser.add_argument("--manifest", type=Path, default=CONFIG / "debloat-v1.json")
    args = parser.parse_args()
    return apply(args.manifest.resolve()) if args.command == "apply" else restore(args.manifest.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
