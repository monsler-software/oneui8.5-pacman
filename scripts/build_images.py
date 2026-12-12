#!/usr/bin/env python3
"""Build minimal EROFS images by merging original images with tracked overlay layers."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import subprocess
import tarfile

import erofs_root


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "work" / "config"
BUILD = ROOT / "work" / "build" / "first_boot"
DIST = ROOT / "dist" / "first_boot"
MKFS = ROOT / "tools" / "erofs-utils" / "mkfs" / "mkfs.erofs.exe"
FSCK = ROOT / "tools" / "erofs-utils" / "fsck" / "fsck.erofs.exe"
MSYS_BIN = Path(r"C:\msys64\usr\bin")
PARTITIONS = ("system", "system_ext", "product")
EROFS_MAGIC = 0xE0F5E1E2
EROFS_SUPER_OFFSET = 1024


def crc32c(data: bytes, initial: int = 0xFFFFFFFF) -> int:
    """Return the non-final-xor CRC32C value used by the EROFS kernel code."""
    polynomial = 0x82F63B78
    crc = initial
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ polynomial if crc & 1 else crc >> 1
    return crc & 0xFFFFFFFF


def verify_erofs_superblock(path: Path) -> dict[str, int]:
    with path.open("rb") as stream:
        stream.seek(EROFS_SUPER_OFFSET)
        header = stream.read(16)
        if len(header) != 16 or struct.unpack_from("<I", header)[0] != EROFS_MAGIC:
            raise ValueError(f"not an EROFS image: {path}")
        block_size = 1 << header[12]
        if block_size != 4096:
            raise ValueError(f"unsupported EROFS block size {block_size}: {path}")
        stream.seek(EROFS_SUPER_OFFSET)
        superblock = bytearray(stream.read(block_size - EROFS_SUPER_OFFSET))
    stored_checksum = struct.unpack_from("<I", superblock, 4)[0]
    superblock[4:8] = b"\0\0\0\0"
    calculated_checksum = crc32c(superblock)
    if stored_checksum != calculated_checksum:
        raise ValueError(
            f"invalid EROFS checksum in {path}: stored 0x{stored_checksum:08x}, "
            f"calculated 0x{calculated_checksum:08x}"
        )
    return {"block_size": block_size, "superblock_checksum": stored_checksum}


def tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(MSYS_BIN), env.get("PATH", "")))
    env["MSYS"] = "winsymlinks:lnk"
    return env


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_order(path: Path) -> tuple[int, str]:
    """Order manifests by their version number, not by filename.

    Plain string order puts v11 before v7, so a newer manifest silently loses
    to an older one and its overlay never reaches the image. That is exactly
    how the diagnostic init.rc survived into a boot image once already.
    """
    match = re.search(r"critical-overlays-v(\d+)-result\.json$", path.name)
    return (int(match.group(1)) if match else -1, path.name)


def collect_operations() -> dict[str, dict[str, list]]:
    result = {name: {"whiteouts": [], "files": []} for name in PARTITIONS}
    for path in CONFIG.glob("*-result.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "bytes_excluded" not in data:
            continue
        for entry in data["entries"]:
            if entry["status"] not in ("moved", "already_quarantined"):
                continue
            partition, relative = entry["path"].split("/", 1)
            if partition in result:
                result[partition]["whiteouts"].append(relative)
    # Later manifests override earlier ones for the same path. Resolve that
    # explicitly instead of leaving it to glob order: a manifest that silently
    # loses to another is how a diagnostic overlay survives into a boot image.
    chosen: dict[str, dict[str, dict]] = {name: {} for name in PARTITIONS}
    for path in sorted(CONFIG.glob("critical-overlays-*-result.json"), key=manifest_order):
        data = json.loads(path.read_text(encoding="utf-8"))
        for operation in data.get("operations", []):
            destination = PurePosixPath(operation["destination"])
            parts = destination.parts
            partition = parts[2]
            relative = PurePosixPath(*parts[3:]).as_posix()
            if partition not in result:
                continue
            previous = chosen[partition].get(relative)
            if previous is not None:
                print(f"OVERRIDE: {partition}/{relative}: {path.name} replaces "
                      f"{previous['manifest']}")
            chosen[partition][relative] = {"path": relative,
                                           "source": operation["source"],
                                           "mode": operation.get("mode"),
                                           "selabel": operation.get("selabel"),
                                           "manifest": path.name}
    for partition, entries in chosen.items():
        result[partition]["files"] = [
            {"path": item["path"], "source": item["source"],
             "mode": item["mode"], "selabel": item["selabel"]}
            for item in sorted(entries.values(), key=lambda item: item["path"])
        ]
    for values in result.values():
        values["whiteouts"] = sorted(set(values["whiteouts"]))
    return result


SYSTEM_FILE_LABEL = "u:object_r:system_file:s0"

# The image root is a real inode too, and in --rebuild mode mkfs.erofs inherits
# it from neither input: it invents one from the build process, so on Windows
# the root came out mode 0777, with an MSYS uid/gid and no security.selinux at
# all. An unlabeled "/" is u:object_r:unlabeled:s0 to the kernel, and every
# domain needs "search" on it to resolve any path. Declaring "." in the overlay
# tar does not help - that root is discarded by the rebuild - so the root inode
# is repaired afterwards, see erofs_root.py.
ROOT_LABELS = {
    # plat_file_contexts:1  "/  u:object_r:rootfs:s0"
    "system": "u:object_r:rootfs:s0",
    # These image roots are the /system_ext and /product mount points.
    "system_ext": SYSTEM_FILE_LABEL,
    "product": SYSTEM_FILE_LABEL,
}


def directory_entry(name: str, label: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    info.mode = 0o755
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    info.mtime = 1640995200
    info.pax_headers = {"SCHILY.xattr.security.selinux": label}
    return info


def parent_directories(paths: list[str]) -> list[str]:
    """Return every ancestor directory of the layer entries, shallowest first."""
    directories: set[str] = set()
    for entry in paths:
        parent = PurePosixPath(entry).parent
        while parent.as_posix() not in (".", "/"):
            directories.add(parent.as_posix())
            parent = parent.parent
    return sorted(directories, key=lambda value: (value.count("/"), value))


def write_layer(partition: str, operations: dict[str, list]) -> Path:
    tar_path = BUILD / f"{partition}.overlay.tar"
    with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as archive:
        # mkfs.erofs invents any parent directory the tar does not carry, giving
        # it the build process's uid/gid, mode 0777 and no xattrs. On Windows
        # that stamps an MSYS uid and drops security.selinux, leaving boot
        # directories such as /system/etc unlabeled. Declare them explicitly.
        entries = operations["whiteouts"] + [item["path"] for item in operations["files"]]
        for directory in parent_directories(entries):
            archive.addfile(directory_entry(directory, SYSTEM_FILE_LABEL))
        for removed in operations["whiteouts"]:
            path = PurePosixPath(removed)
            whiteout = path.parent / f".wh.{path.name}"
            info = tarfile.TarInfo(whiteout.as_posix())
            info.size = 0
            info.mode = 0
            info.uid = 0
            info.gid = 0
            info.mtime = 1640995200
            archive.addfile(info, io.BytesIO())
        for replacement in operations["files"]:
            source = ROOT / replacement["source"]
            info = archive.gettarinfo(str(source), arcname=replacement["path"])
            # An executable needs its own mode and label: with 0644 the exec
            # fails outright, and with system_file the target domain has no
            # entrypoint on it, so the domain transition is denied.
            info.mode = int(replacement["mode"], 8) if replacement.get("mode") else 0o644
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = 1640995200
            label = replacement.get("selabel") or SYSTEM_FILE_LABEL
            info.pax_headers = {"SCHILY.xattr.security.selinux": label}
            with source.open("rb") as stream:
                archive.addfile(info, stream)
    return tar_path


def run(command: list[str]) -> None:
    print("RUN:", " ".join(command))
    subprocess.run(command, env=tool_env(), check=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--partition", action="append", choices=PARTITIONS,
                        dest="partitions")
    args = parser.parse_args()
    selected = tuple(args.partitions or PARTITIONS)
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)
    operations = collect_operations()
    report_path = DIST / "build-report.json"
    if args.partitions and report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
    else:
        report = {"schema": 1, "partitions": {}}
    for partition in selected:
        source = ROOT / "extracted" / "samsung" / "partitions" / f"{partition}.img"
        destination = DIST / f"{partition}.img"
        values = operations[partition]
        label = ROOT_LABELS[partition]
        if not values["whiteouts"] and not values["files"]:
            shutil.copy2(source, destination)
            method = "unchanged_copy"
            root = erofs_root.Image(destination).read_root()
        else:
            layer_tar = write_layer(partition, values)
            layer_image = BUILD / f"{partition}.overlay.img"
            run([str(MKFS), "-b4096", "--tar=f", "--aufs",
                 str(layer_image), str(layer_tar)])
            blob = erofs_root.root_xattr_blob(label, MKFS)
            run([str(MKFS), "--clean=data", "-b4096", "-zlz4hc,level=9", "-C65536",
                 "-T1640995200", "--mkfs-time", f"--root-xattr-isize={len(blob)}",
                 str(destination), str(source), str(layer_image)])
            root = erofs_root.Image(destination).patch_root(blob)
            print(f"ROOT: {partition}: {erofs_root.describe(root)} label={label}")
            method = "clean_rebuild_with_overlay"
            # An untouched donor image stores the root label in the shared xattr
            # area, so this inline check only applies to what we rebuilt.
            if label.encode("ascii") not in root["xattr"]:
                raise ValueError(f"{partition}: root inode is not labelled {label}")
        if root["uid"] or root["gid"] or root["mode"] & 0o7777 != 0o755:
            raise ValueError(f"{partition}: root inode is not root:root 0755")
        run([str(FSCK), str(destination)])
        erofs = verify_erofs_superblock(destination)
        report["partitions"][partition] = {
            "method": method,
            "source": source.relative_to(ROOT).as_posix(),
            "output": destination.relative_to(ROOT).as_posix(),
            "bytes": destination.stat().st_size,
            "sha256": sha256(destination),
            "erofs": erofs,
            "root_inode": {"mode": f"{root['mode'] & 0o7777:04o}", "uid": root["uid"],
                           "gid": root["gid"], "label": label,
                           "xattr_isize": root["xattr_isize"]},
            "whiteouts": values["whiteouts"],
            "replacements": values["files"],
        }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"WROTE: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
