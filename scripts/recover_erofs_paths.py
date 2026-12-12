#!/usr/bin/env python3
"""Recover selected paths when full EROFS extraction hits NTFS case collisions."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FSCK = ROOT / "tools" / "erofs-utils" / "fsck" / "fsck.erofs.exe"
MSYS_BIN = Path(r"C:\msys64\usr\bin")


def safe_child(base: Path, name: str) -> Path:
    path = (base / name).resolve()
    if base.resolve() not in path.parents:
        raise ValueError(f"unsafe component name: {name}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    manifest_path = args.manifest.resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    image = (ROOT / manifest["image"]).resolve()
    destination_parent = (ROOT / manifest["destination_parent"]).resolve()
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(MSYS_BIN), env.get("PATH", "")))
    env["MSYS"] = "winsymlinks:lnk"
    records = []
    with tempfile.TemporaryDirectory(prefix="erofs-recover-", dir=ROOT / "work") as temporary:
        temporary_root = Path(temporary)
        for name in manifest["include"]:
            destination = safe_child(destination_parent, name)
            if destination.exists():
                print(f"KEEP: {destination.relative_to(ROOT)}")
                status = "already_present"
            else:
                extract_root = temporary_root / name
                extract_root.mkdir()
                source_path = f"{manifest['source_parent']}/{name}"
                command = [str(FSCK), "--overwrite", f"--path={source_path}", f"--extract={extract_root}", str(image)]
                result = subprocess.run(command, env=env)
                if result.returncode:
                    raise RuntimeError(f"failed to recover {source_path}: {result.returncode}")
                shutil.copytree(extract_root, destination, symlinks=True, copy_function=shutil.copy2)
                print(f"RECOVER: {source_path} -> {destination.relative_to(ROOT)}")
                status = "recovered"
            files = [path for path in destination.rglob("*") if path.is_file()]
            records.append({"name": name, "status": status, "files": len(files),
                            "bytes": sum(path.stat().st_size for path in files)})
    result_path = ROOT / "work" / "config" / "recover-missed-v1-result.json"
    result_path.write_text(json.dumps({"schema": 1, "manifest": manifest_path.relative_to(ROOT).as_posix(),
                                       "entries": records}, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
