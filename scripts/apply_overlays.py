#!/usr/bin/env python3
"""Apply tracked base-over-port file replacements with reversible backups."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def safe_workspace_path(relative: str) -> Path:
    path = (ROOT / relative).resolve()
    if ROOT.resolve() not in path.parents:
        raise ValueError(f"path escapes workspace: {relative}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    manifest_path = args.manifest.resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    backup_root = ROOT / "work" / "quarantine" / manifest["name"]
    records = []
    for operation in manifest["operations"]:
        action = operation.get("action", "replace_file")
        source = safe_workspace_path(operation["source"])
        destination = safe_workspace_path(operation["destination"])
        relative_destination = destination.relative_to(ROOT / "work" / "port")
        backup = backup_root / relative_destination
        if action == "replace_file":
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination, backup)
            backup_record = backup.relative_to(ROOT).as_posix()
        elif action == "add_file":
            if destination.exists() and digest(destination) != digest(source):
                raise FileExistsError(f"refusing to overwrite untracked file: {destination}")
            backup_record = None
        else:
            raise ValueError(f"unsupported overlay action: {action}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        records.append({**operation, "source_sha256": digest(source),
                        "destination_sha256": digest(destination),
                        "backup": backup_record})
        print(f"{action.upper()}: {operation['destination']} <- {operation['source']}")
    result = ROOT / "work" / "config" / f"{manifest['name']}-result.json"
    result.write_text(json.dumps({"schema": 1, "manifest": manifest_path.relative_to(ROOT).as_posix(),
                                  "operations": records}, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
