# One UI 8.5 for Nothing Phone (2a), Pacman

[English](README.md) | [Русский](README.ru.md)

An experimental port of Samsung's framework on top of Nothing's hardware base.
The scripts, helper service source code, configuration, and change history are preserved.
Firmware archives, built images, extracted filesystems, and logs were removed when
preparing the project for publication. To build it, obtain the source firmware again.

## Requirements for recreating the environment

The existing Python build scripts target **Windows x64 + MSYS2**, while the
verification scripts run under **WSL/Linux**. The build scripts use Windows .exe
tools and the path C:\msys64\usr\bin. To work entirely on Linux, adapt these paths.

- Python 3.10 or newer, Git, PowerShell, and tar.
- MSYS2 installed at C:\msys64, with a C/C++ compiler, make, autoconf, automake,
  libtool, pkg-config, LZ4, and the LZ4/LZMA development headers; zstd, libdeflate,
  and libuuid as needed.
- WSL with Bash, erofs-utils, and secilc for EROFS and SELinux checks. fsck.erofs
  must support --extract, --path, --overwrite, and --no-preserve; dump.erofs must
  support --path. If the distribution package is too old, build the revision in
  tools/dependencies.lock.json with the preserved patch in a separate Linux directory.
- Android SDK Platform Tools (adb/fastboot) for working with the device.
  SDK Build Tools (aapt2/zipalign), a JDK, and Android NDK r27 for inspecting APK/JAR
  files and rebuilding the helper services. The NDK is not required to build images
  from the preserved files.
- A filesystem that supports files larger than 4 GB. Allow **150–200 GB of free space**
  for the full working environment, with headroom over the project's previous 143 GB.

## Source firmware and expected paths

Use the same versions: the preserved configuration's sizes, binary patch offsets,
and checksums refer to these builds.

| Source | Version | Files to provide locally |
| --- | --- | --- |
| Nothing Phone (2a), Pacman | Android 16 / SDK 36, Pacman_B4.1-260414-2141, security patch 2026-04-01 | Full OTA: place payload.bin at input/nothing/payload.bin |
| Samsung Galaxy A34, SM-A346B / a34x | A346BXXSGFZG4, CSC A346BOXMGFZG4, Android 16 / SDK 36, One UI 80500, security patch 2026-07-05 | Place AP_A346BXXSGFZG4_A346BXXSGFZG4_MQB112103238_REV00_user_low_ship_MULTI_CERT_meta_OS16.tar.md5 in input/samsung/ |
| Lunaris, Pacman, optional | Lunaris-AOSP-Pacman-OFFICIAL-3.12-GMS-2026080917.zip | Required to recreate dist/lunaris_rollback and diagnostic boot images |
| Third-party Infinix port, optional | OneUI8.5_X678B.zip | Used for comparison; not required for the main build |

Obtain the full Nothing OTA and the specified Samsung build from a source you trust.
The original download links were not preserved in the old project; the names and
versions above identify the inputs and do not mean the archives are included in the
repository. BL/CP/CSC/HOME_CSC were present in the Samsung working directory, but
extracting the framework partitions requires AP.
Detailed filenames, sizes, and available checksums are preserved in
work/config/source-firmware.json and work/config/source-firmware/nothing/payload_properties.txt.

## Python and tools

Run all commands from the project root. The examples use D:\OneUI-8.5-Pacman;
replace it with your actual path if different.

~~~powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python scripts/setup_tools.py
python scripts/restore_source_snapshots.py
~~~

All third-party Git repository revisions are pinned in tools/dependencies.lock.json.
setup_tools.py downloads those commits and applies the preserved local patches.
Use --all to include the research tools as well.
The smali 3.0.10 JAR files used during development are preserved in tools/smali.

restore_source_snapshots.py restores small files under extracted/ that the build
manifests reference. It checks SHA-256 and refuses to overwrite local files with
different contents. These snapshots contain XML/CIL/RC files and metadata; they do
not restore images. Historical files from work/port are also preserved in the
snapshots, but are not restored by default, so they do not interfere with port.py prepare.

After installing the dependencies, build the EROFS tools in an **MSYS2 MSYS** terminal:

~~~bash
cd /d/OneUI-8.5-Pacman/tools/erofs-utils
./autogen.sh
./configure --enable-lz4 --enable-lzma
make -j"$(nproc)"
~~~

Check that tools/erofs-utils/mkfs/mkfs.erofs.exe and
tools/erofs-utils/fsck/fsck.erofs.exe exist. They need the MSYS2 runtime from
C:\msys64\usr\bin during the build; the Python scripts add this directory to PATH.

## Extracting partition images

After downloading the Nothing OTA, extract its payload.bin into input/nothing/.
With the Python environment activated, run:

~~~powershell
python tools/payload_dumper/payload_dumper.py input/nothing/payload.bin --out output
~~~

For Samsung, extract super.img.lz4 from the AP archive, decompress LZ4, and convert
Android sparse format to a raw image:

~~~powershell
New-Item -ItemType Directory -Force input/samsung/ap, extracted/samsung/ap, extracted/samsung/partitions | Out-Null
tar -xf input/samsung/AP_A346BXXSGFZG4_A346BXXSGFZG4_MQB112103238_REV00_user_low_ship_MULTI_CERT_meta_OS16.tar.md5 -C input/samsung/ap super.img.lz4
& 'C:\msys64\usr\bin\lz4.exe' -d input/samsung/ap/super.img.lz4 extracted/samsung/ap/super.img
python scripts/sparse_to_raw.py extracted/samsung/ap/super.img extracted/samsung/ap/super.unsparse.img
python tools/lpunpack/lpunpack.py extracted/samsung/ap/super.unsparse.img extracted/samsung/partitions
~~~

The current build needs Samsung's system.img, system_ext.img, and product.img
in extracted/samsung/partitions/, along with Nothing's partitions in output/.
Expected donor image SHA-256 hashes are recorded in work/config/port_manifest.json.

## Rebuilding the preserved state

Once the tools and source images are ready:

~~~powershell
python scripts/restore_source_snapshots.py --check
python scripts/build_images.py
python scripts/build_super.py
python scripts/prepare_avb.py
python scripts/build_rollback.py
~~~

Outputs are written to dist/first_boot/ and dist/rollback/.
The current build reads **work/config/*-result.json**: these files are build inputs,
not disposable logs. Files ending in *.json.disabled are not included.
Rebuilding the preserved state does not require applying every historical overlay
from v1 through v82 or running port.py prepare. Full extraction is needed for
research and editing the tree; build_images.py rebuilds the donor EROFS images
with the preserved overlay layers.

The APEX/JAR/SO files and service binaries used by the port remain in work/config;
deleting all binary files would discard necessary changes. The configuration
represents an experimental debug build. Archived reports for previous images are
in docs/reports/; those images are not included in a fresh clone.

For full extraction and a new audit, use:

~~~powershell
python scripts/extract_all.py
python scripts/port.py audit
python scripts/port.py prepare
~~~

Extracting the complete Samsung filesystem onto a filesystem that is not case
sensitive can cause filename collisions. recover_erofs_paths.py can recover selected
components. A new audit/prepare overwrites some metadata: run these commands when
creating a new working tree, rather than as a required step for a regular rebuild.

## Verification and diagnostic images

Install the verification tools in Ubuntu/WSL, then use the actual project path:

~~~bash
sudo apt install erofs-utils secilc
cd /mnt/d/OneUI-8.5-Pacman
ROOT="$PWD" bash scripts/verify_build.sh
ROOT="$PWD" bash scripts/verify_sepolicy.sh
~~~

If you need the Lunaris rollback and diagnostic boot images, extract the full
Lunaris OTA into a separate directory and dump its payload directly into
dist/lunaris_rollback:

~~~powershell
python tools/payload_dumper/payload_dumper.py 'D:\Lunaris\payload.bin' --out dist/lunaris_rollback
python scripts/build_lunaris_rollback.py
python scripts/build_diagnostic_boot.py --profile single-shot
~~~

The diagnostic boot builder reads dist/lunaris_rollback/boot.img by default.
The flashing and log collection procedure is described in FIRST_BOOT.md;
the porting plan is in PORTING_PLAN.md, and the findings are in work/config/FINDINGS-*.md.

## Files kept in Git

The repository keeps scripts/, src/, work/config/, documentation, the dependency
lock file, tool patches, and the small smali JAR files. .gitattributes preserves
work/config file bytes without automatic line ending conversion, keeping the
recorded SHA-256 hashes intact.
.gitignore excludes firmware, images, full extractions, builds, logs, downloaded
tools, and Python caches. It intentionally does not ignore all *.jar, *.so, or
*.apex files. Original screenshots remain local and are also excluded from Git.

The cleanup report is in docs/cleanup-report.json. After configuring your own
GitHub remote, use git add . and review git status before the first commit.
