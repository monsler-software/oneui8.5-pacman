#!/usr/bin/env python3
"""Convert an Android sparse image to a raw image."""

from __future__ import annotations

import argparse
from pathlib import Path
import struct


SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3
CHUNK_CRC32 = 0xCAC4


def convert(source: Path, destination: Path) -> None:
    with source.open("rb") as src, destination.open("wb") as dst:
        header = src.read(28)
        magic, major, _minor, file_header_size, chunk_header_size, block_size, total_blocks, total_chunks, _checksum = struct.unpack("<I4H4I", header)
        if magic != SPARSE_MAGIC or major != 1:
            raise ValueError("not a supported Android sparse image")
        if file_header_size > 28:
            src.seek(file_header_size - 28, 1)
        written_blocks = 0
        zero_block = bytes(block_size)
        for _ in range(total_chunks):
            chunk_header = src.read(chunk_header_size)
            chunk_type, _reserved, chunk_blocks, total_size = struct.unpack("<2H2I", chunk_header[:12])
            data_size = total_size - chunk_header_size
            if chunk_type == CHUNK_RAW:
                expected = chunk_blocks * block_size
                if data_size != expected:
                    raise ValueError("invalid raw chunk size")
                remaining = expected
                while remaining:
                    data = src.read(min(1024 * 1024, remaining))
                    if not data:
                        raise EOFError("truncated raw chunk")
                    dst.write(data)
                    remaining -= len(data)
            elif chunk_type == CHUNK_FILL:
                pattern = src.read(4)
                if len(pattern) != 4 or data_size != 4:
                    raise ValueError("invalid fill chunk")
                block = pattern * (block_size // 4)
                for _ in range(chunk_blocks):
                    dst.write(block)
            elif chunk_type == CHUNK_DONT_CARE:
                if data_size:
                    src.seek(data_size, 1)
                for _ in range(chunk_blocks):
                    dst.write(zero_block)
            elif chunk_type == CHUNK_CRC32:
                src.seek(data_size, 1)
            else:
                raise ValueError(f"unknown sparse chunk type: 0x{chunk_type:04x}")
            written_blocks += chunk_blocks
        if written_blocks != total_blocks:
            raise ValueError(f"block count mismatch: {written_blocks} != {total_blocks}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    convert(args.source, args.destination)
    print(f"WROTE: {args.destination} ({args.destination.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
