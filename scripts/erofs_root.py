#!/usr/bin/env python3
"""Read and repair the root inode of an EROFS image.

mkfs.erofs in --rebuild mode does not inherit the root directory inode from
either input: it creates a fresh one from the build process. On Windows that
means mode 0777, an MSYS uid/gid, and no security.selinux xattr at all. The
kernel treats an unlabeled directory as u:object_r:unlabeled:s0, and every
domain needs "search" on every component of a path starting at "/".

This build of mkfs.erofs has no Android --file-contexts support and no option
to set the root inode, but --root-xattr-isize reserves inline xattr space on
the root for exactly this kind of post-processing.

The inline xattr body is not hand-encoded here. Its header carries a bloom
filter over xattr names whose polarity is a kernel detail we must not guess:
read it the wrong way round and the kernel reports every xattr as absent. So
mkfs.erofs is used as the oracle instead - it builds a throwaway image whose
root carries the wanted label, and those bytes are copied verbatim. The body is
self-contained because the oracle has no shared xattrs.
"""

from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile


EROFS_MAGIC = 0xE0F5E1E2
EROFS_SUPER_OFFSET = 1024
S_IFMT = 0o170000
S_IFDIR = 0o040000
XATTR_HEADER_SIZE = 12

ROOT = Path(__file__).resolve().parents[1]
MKFS = ROOT / "tools" / "erofs-utils" / "mkfs" / "mkfs.erofs.exe"
MSYS_BIN = Path(r"C:\msys64\usr\bin")


def crc32c(data: bytes, initial: int = 0xFFFFFFFF) -> int:
    """Return the non-final-xor CRC32C value used by the EROFS kernel code."""
    polynomial = 0x82F63B78
    crc = initial
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ polynomial if crc & 1 else crc >> 1
    return crc & 0xFFFFFFFF


def tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(MSYS_BIN), env.get("PATH", "")))
    env["MSYS"] = "winsymlinks:lnk"
    return env


def _icount_to_isize(icount: int) -> int:
    return 0 if icount == 0 else XATTR_HEADER_SIZE + 4 * (icount - 1)


class Image:
    def __init__(self, path: Path) -> None:
        self.path = path
        with path.open("rb") as stream:
            stream.seek(EROFS_SUPER_OFFSET)
            superblock = stream.read(128)
        if struct.unpack_from("<I", superblock)[0] != EROFS_MAGIC:
            raise ValueError(f"not an EROFS image: {path}")
        self.block_size = 1 << superblock[12]
        self.root_nid = struct.unpack_from("<H", superblock, 14)[0]
        self.meta_blkaddr = struct.unpack_from("<I", superblock, 40)[0]
        self.inode_offset = self.meta_blkaddr * self.block_size + self.root_nid * 32

    def read_root(self) -> dict:
        with self.path.open("rb") as stream:
            stream.seek(self.inode_offset)
            head = stream.read(64)
            fmt, icount, mode = struct.unpack_from("<HHH", head)
            extended = bool(fmt & 1)
            body = 64 if extended else 32
            if extended:
                uid, gid = struct.unpack_from("<II", head, 24)
            else:
                uid, gid = struct.unpack_from("<HH", head, 24)
            xattr_isize = _icount_to_isize(icount)
            stream.seek(self.inode_offset + body)
            xattr = stream.read(xattr_isize)
        return {"extended": extended, "body": body, "mode": mode, "uid": uid,
                "gid": gid, "xattr_isize": xattr_isize, "xattr": xattr}

    def patch_root(self, blob: bytes, mode: int = 0o755) -> dict:
        state = self.read_root()
        if state["xattr_isize"] != len(blob):
            raise ValueError(
                f"{self.path.name}: root reserves {state['xattr_isize']} bytes of "
                f"inline xattr space but the label needs exactly {len(blob)}. "
                f"Rebuild with --root-xattr-isize={len(blob)}."
            )
        with self.path.open("r+b") as stream:
            stream.seek(self.inode_offset + 4)
            stream.write(struct.pack("<H", (mode & ~S_IFMT) | S_IFDIR))
            stream.seek(self.inode_offset + 24)
            stream.write(struct.pack("<II", 0, 0) if state["extended"]
                         else struct.pack("<HH", 0, 0))
            stream.seek(self.inode_offset + state["body"])
            stream.write(blob)
            self._refresh_checksum(stream)
        return self.read_root()

    def _refresh_checksum(self, stream) -> None:
        stream.seek(EROFS_SUPER_OFFSET)
        block = bytearray(stream.read(self.block_size - EROFS_SUPER_OFFSET))
        block[4:8] = b"\0\0\0\0"
        stream.seek(EROFS_SUPER_OFFSET + 4)
        stream.write(struct.pack("<I", crc32c(bytes(block))))


def root_xattr_blob(label: str, mkfs: Path = MKFS) -> bytes:
    """Ask mkfs.erofs to encode security.selinux=label on a root directory."""
    with tempfile.TemporaryDirectory() as directory:
        workspace = Path(directory)
        tar_path = workspace / "oracle.tar"
        image_path = workspace / "oracle.img"
        with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as archive:
            info = tarfile.TarInfo(".")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = 1640995200
            info.pax_headers = {"SCHILY.xattr.security.selinux": label}
            archive.addfile(info)
            # mkfs.erofs refuses an empty tarball; one throwaway child is enough.
            child = tarfile.TarInfo("placeholder")
            child.mode = 0o644
            child.uid = 0
            child.gid = 0
            child.mtime = 1640995200
            child.size = 0
            archive.addfile(child, io.BytesIO(b""))
        subprocess.run([str(mkfs), "-b4096", "--tar=f", "--aufs",
                        str(image_path), str(tar_path)],
                       check=True, env=tool_env(), capture_output=True)
        state = Image(image_path).read_root()
    if state["xattr_isize"] <= XATTR_HEADER_SIZE:
        raise ValueError(f"mkfs.erofs did not encode a root xattr for {label!r}")
    if label.encode("ascii") not in state["xattr"]:
        raise ValueError(f"root xattr from mkfs.erofs does not contain {label!r}")
    if state["uid"] or state["gid"] or state["mode"] & 0o7777 != 0o755:
        raise ValueError("oracle root inode did not come out as root:root 0755")
    return state["xattr"]


def describe(state: dict) -> str:
    return (f"mode={state['mode'] & 0o7777:04o} uid={state['uid']} "
            f"gid={state['gid']} xattr_isize={state['xattr_isize']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--label", help="apply this security.selinux label")
    parser.add_argument("--mode", default="0755")
    parser.add_argument("--isize", action="store_true",
                        help="print the --root-xattr-isize value --label needs")
    args = parser.parse_args()
    if args.isize:
        print(len(root_xattr_blob(args.label)))
        return 0
    image = Image(args.image)
    print(f"{args.image.name} before: {describe(image.read_root())}")
    if args.label:
        after = image.patch_root(root_xattr_blob(args.label), int(args.mode, 8))
        print(f"{args.image.name} after:  {describe(after)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
