#!/usr/bin/env python3
"""Restore third-party tools at the revisions recorded before cleanup."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "tools" / "dependencies.lock.json"


def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(args, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return (result.stdout or "").strip()


def inside_root(relative: str) -> Path:
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT) or path == ROOT:
        raise ValueError(f"path escapes project: {relative}")
    return path


def patch_applied(repo: Path, patch: Path) -> bool:
    result = subprocess.run(["git", "-C", str(repo), "apply", "--reverse",
                             "--check", str(patch)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="include optional audit tools")
    parser.add_argument("--list", action="store_true", help="print revisions without changing files")
    parser.add_argument("--check", action="store_true", help="verify checkouts and patches without downloading")
    args = parser.parse_args()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    selected = [tool for tool in lock["tools"] if tool["required"] or args.all]
    failed = False
    for tool in selected:
        repo = inside_root(tool["path"])
        if args.list:
            print(f"{tool['path']} {tool['revision']} {tool['url']}")
            continue
        if not (repo / ".git").exists():
            if args.check:
                print(f"MISSING: {tool['path']}")
                failed = True
                continue
            if repo.exists():
                raise FileExistsError(f"refusing to replace existing directory: {repo}")
            repo.parent.mkdir(parents=True, exist_ok=True)
            run("git", "clone", "--no-checkout", tool["url"], str(repo))
            run("git", "-C", str(repo), "-c", "core.autocrlf=false", "checkout",
                "--detach", tool["revision"])
        head = run("git", "-C", str(repo), "rev-parse", "HEAD", capture=True)
        if head != tool["revision"]:
            print(f"WRONG REVISION: {tool['path']}: {head}; expected {tool['revision']}")
            failed = True
            continue
        if tool.get("recursive") and not args.check:
            run("git", "-C", str(repo), "submodule", "update", "--init", "--recursive")
        for item in tool.get("patches", []):
            patch_repo = inside_root(item["repository"])
            patch = inside_root(item["file"])
            if not (patch_repo / ".git").exists():
                print(f"MISSING PATCH REPOSITORY: {item['repository']}")
                failed = True
                continue
            if patch_applied(patch_repo, patch):
                continue
            if args.check:
                print(f"MISSING PATCH: {item['file']}")
                failed = True
                continue
            run("git", "-C", str(patch_repo), "apply", "--check", str(patch))
            run("git", "-C", str(patch_repo), "apply", str(patch))
        print(f"OK: {tool['path']} @ {head}")
    if args.list:
        print("The smali JARs are retained in tools/smali; hashes are in the lock file.")
    return int(failed)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
