#!/usr/bin/env python3
"""Carve contiguous APK/ZIP files from a raw filesystem image by EOCD records."""

from __future__ import annotations

import argparse
import mmap
from pathlib import Path
import struct
import zipfile


EOCD = b"PK\x05\x06"


def carve(image: Path, output: Path, needle: bytes | None) -> int:
    output.mkdir(parents=True, exist_ok=True)
    found = 0
    seen: set[tuple[int, int]] = set()
    with image.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        position = 0
        while True:
            eocd = data.find(EOCD, position)
            if eocd < 0:
                break
            position = eocd + 4
            if eocd + 22 > len(data):
                continue
            _disk, _cd_disk, disk_entries, entries, cd_size, cd_offset, comment_size = struct.unpack_from("<4H2IH", data, eocd + 4)
            if disk_entries != entries or entries == 0 or comment_size > 65535:
                continue
            start = eocd - cd_size - cd_offset
            end = eocd + 22 + comment_size
            key = (start, end)
            if start < 0 or end > len(data) or key in seen or data[start:start + 2] != b"PK":
                continue
            seen.add(key)
            blob = data[start:end]
            if needle and needle not in blob:
                continue
            target = output / f"carved_{start:010x}_{end - start}.apk"
            target.write_bytes(blob)
            try:
                with zipfile.ZipFile(target) as archive:
                    if "AndroidManifest.xml" not in archive.namelist():
                        target.unlink()
                        continue
                    archive.testzip()
            except (OSError, zipfile.BadZipFile):
                target.unlink(missing_ok=True)
                continue
            found += 1
            print(target)
    print(f"CARVED: {found}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--contains", help="Only retain ZIPs containing this byte string")
    args = parser.parse_args()
    carve(args.image, args.output, args.contains.encode() if args.contains else None)


if __name__ == "__main__":
    main()
