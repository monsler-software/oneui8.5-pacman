#!/usr/bin/env python3
"""Build a temporary Pacman boot image that preserves early-init failures."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCE_BOOT = ROOT / "dist" / "lunaris_rollback" / "boot.img"
MKBOOTIMG = ROOT / "tools" / "mkbootimg" / "mkbootimg.py"
UNPACK_BOOTIMG = ROOT / "tools" / "mkbootimg" / "unpack_bootimg.py"
DIST = ROOT / "dist" / "diagnostics"
WORK = ROOT / "work" / "build" / "diagnostic_boot"

# Pacman's bootloader truncates the beginning of the boot image cmdline while
# merging it with its own arguments.  Keep expendable padding first so the
# diagnostic androidboot property survives.
PADDING = "diagpad=00000000000000000000000000000000"

PROFILES = {
    # An init that aborts reboots to recovery with no record; make it panic so
    # ramoops keeps the console log.
    "init-fatal": (
        "boot-init-fatal-panic",
        (
            PADDING,
            "diagrun=post_precompiled_policy_01",
            "androidboot.init_fatal_panic=true",
            "androidboot.init_fatal_reboot_target=recovery",
            "panic=5",
            "loglevel=7",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
    # Every log channel on this device is dead for a pre-trigger failure, so
    # stop trying to read one. Send init's fatal handler to the bootloader
    # instead: the device then appears on USB as a fastboot device, which is an
    # event the host can timestamp precisely. Time from "fastboot reboot" to
    # fastboot reappearing measures how far init gets, and a device that lands
    # here at all proves init took a fatal error rather than panicking or
    # hanging. It also stops the retry counter from burning down.
    "init-fatal-bootloader": (
        "boot-init-fatal-bootloader",
        (
            PADDING,
            "diagrun=init_fatal_to_bootloader_01",
            "androidboot.init_fatal_reboot_target=bootloader",
            "loglevel=8",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
    # One attempt per test. A failing boot burns one of slot A's six retries,
    # and attempts here take about 18 s, so a loop exhausts the slot in under
    # two minutes and the bootloader silently falls through to the empty slot
    # B. Every observation after that point is of an empty partition and is
    # worthless - this has cost two sessions already.
    #
    # So stop the loop after the first attempt, and make the two failure
    # classes distinguishable while doing it:
    #   init takes a fatal error -> reboots to the bootloader, appears on USB
    #   the kernel panics        -> panic=0 halts instead of rebooting
    "single-shot": (
        "boot-single-shot",
        (
            PADDING,
            "diagrun=single_shot_01",
            "androidboot.init_fatal_reboot_target=bootloader",
            "panic=0",
            "loglevel=8",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
    # The reliable single-attempt instrument.
    #
    # "single-shot" only stops the loop if the bootloader honours init's request
    # to come back to fastboot, which needs a BCB write and does not always
    # happen - observed working once and failing the next time, and each failed
    # stop costs the whole slot. Do not depend on it.
    #
    # Here init's fatal handler is turned into a sysrq crash instead, and
    # panic=0 tells the kernel to halt rather than reboot. The device stops
    # dead on the first attempt no matter what the bootloader does, so exactly
    # one retry is ever consumed and the breadcrumbs in /metadata belong to a
    # single known boot.
    "halt-on-fatal": (
        "boot-halt-on-fatal",
        (
            PADDING,
            "diagrun=halt_on_fatal_01",
            "androidboot.init_fatal_panic=true",
            "panic=0",
            "loglevel=8",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
    # Back to ramoops, with the two things the successful capture had and every
    # attempt since has lacked.
    #
    # The one full record this project ever got - init's fatal text and its
    # backtrace, saved as work/logs/console-ramoops-0.txt - was taken with
    # ignore_loglevel set. Later profiles dropped it, on the reasoning that the
    # console filter does not matter when reading /dev/kmsg directly. It matters
    # for ramoops: the ramoops zone is fed by the console, the bootloader pins
    # loglevel=0 by appending its own arguments after ours, and MTK's printk
    # controller gates the console on top of that. Raising
    # /proc/sys/kernel/printk to 8 at runtime did not revive it; ignore_loglevel
    # is a separate flag that cannot be overridden by a later loglevel= and is
    # what made the zone record in the first place. That, not a dead zone, is
    # why an erased pstore record kept coming back byte-identical.
    #
    # init_fatal_panic only became usable after finding 19: upstream init writes
    # 0 to /proc/sys/kernel/sysrq as its first act in on early-init, which
    # disarms the fatal handler for everything past that point, and the debug
    # init.rc now leaves sysrq enabled. The successful capture predates that
    # discovery and every attempt after it lacked sysrq, so this pairing has
    # never actually been tried.
    #
    # panic=5 rather than a halt: the reboot is warm, which is what keeps the
    # ramoops DRAM zone intact. Read it from recovery afterwards - the pstore
    # file there holds the boot immediately before, so enter recovery straight
    # after an attempt, and erase the old record first so a stale one cannot be
    # mistaken for a fresh capture.
    "fatal-console": (
        "boot-fatal-console",
        (
            PADDING,
            "diagrun=fatal_console_01",
            "androidboot.init_fatal_panic=true",
            "ignore_loglevel",
            "loglevel=8",
            "printk.devkmsg=on",
            "panic=5",
        ),
    ),
    # The instrument that replaces the breadcrumbs.
    #
    # Used with critical-overlays-v15, which starts a recorder that copies
    # /dev/kmsg to the nt_reserve2 partition with direct 4 KiB writes. The log
    # is read back from recovery afterwards, so nothing here needs to survive
    # in DRAM: ramoops is useless on this device anyway, its console zone came
    # back byte-identical after an erase and a real panic.
    #
    # permissive because the recorder writes to a raw block device from init's
    # own domain, which enforcing would deny; honoured only because build.prop
    # sets ro.debuggable=1. If the port suddenly gets further under this
    # profile, that is itself the answer and the run should be repeated
    # enforcing.
    #
    # The console loglevel is deliberately not set: the bootloader appends its
    # own loglevel=0 after our arguments and wins, and it does not matter,
    # because /dev/kmsg carries every record regardless of what the console
    # filter admits.
    "raw-log": (
        "boot-raw-log",
        (
            PADDING,
            "diagrun=raw_log_01",
            "androidboot.selinux=permissive",
            "androidboot.init_fatal_reboot_target=recovery",
            "printk.devkmsg=on",
        ),
    ),
    # A boot that hangs writes nothing at all: no panic means no ramoops, no
    # AEE record in expdb, and nt_kmsg is only flushed once system_server
    # starts. Turn the hang itself into a panic so the console log survives.
    "hang": (
        "boot-hang-panic",
        (
            PADDING,
            "diagrun=hang_panic_01",
            "androidboot.init_fatal_panic=true",
            "hung_task_panic=1",
            "hung_task_timeout_secs=20",
            "softlockup_panic=1",
            "panic=10",
            "loglevel=8",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
    # Same as "hang", plus permissive SELinux. Two questions at once: whether
    # denials are what kills init, and whether they are what silently swallowed
    # the /metadata breadcrumbs. Honoured only because build.prop sets
    # ro.debuggable=1.
    "hang-permissive": (
        "boot-hang-permissive",
        (
            PADDING,
            "diagrun=hang_perm_01",
            "androidboot.selinux=permissive",
            "androidboot.init_fatal_panic=true",
            "hung_task_panic=1",
            "hung_task_timeout_secs=20",
            "panic=10",
            "loglevel=8",
            "ignore_loglevel",
            "printk.devkmsg=on",
        ),
    ),
}

OS_VERSION = "16.0.0"
OS_PATCH_LEVEL = "2026-08"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="init-fatal")
    parser.add_argument("--source", type=Path, default=SOURCE_BOOT,
                        help="boot image to take the kernel from; prefer one "
                             "dumped from the device over a saved rollback copy")
    args = parser.parse_args()
    name, parts = PROFILES[args.profile]
    cmdline = " ".join(parts)
    source_boot = args.source

    if not source_boot.is_file():
        raise FileNotFoundError(source_boot)
    DIST.mkdir(parents=True, exist_ok=True)
    if WORK.exists():
        shutil.rmtree(WORK)
    source_unpack = WORK / "source"
    verify_unpack = WORK / "verify"
    source_unpack.mkdir(parents=True)
    verify_unpack.mkdir(parents=True)

    subprocess.run(
        [sys.executable, str(UNPACK_BOOTIMG), "--boot_img", str(source_boot),
         "--out", str(source_unpack)],
        check=True,
    )
    kernel = source_unpack / "kernel"
    if not kernel.is_file() or kernel.stat().st_size == 0:
        raise ValueError("source boot image did not contain a kernel")

    output = DIST / f"{name}.img"
    subprocess.run(
        [sys.executable, str(MKBOOTIMG),
         "--header_version", "4",
         "--kernel", str(kernel),
         "--os_version", OS_VERSION,
         "--os_patch_level", OS_PATCH_LEVEL,
         "--cmdline", cmdline,
         "--output", str(output)],
        check=True,
    )
    verify = subprocess.run(
        [sys.executable, str(UNPACK_BOOTIMG), "--boot_img", str(output),
         "--out", str(verify_unpack)],
        check=True,
        capture_output=True,
        text=True,
    )
    if sha256(kernel) != sha256(verify_unpack / "kernel"):
        raise ValueError("diagnostic image kernel differs from the source kernel")
    if f"command line args: {cmdline}" not in verify.stdout:
        raise ValueError("diagnostic kernel command line did not round-trip")
    if f"os version: {OS_VERSION}" not in verify.stdout:
        raise ValueError("source OS version did not round-trip")
    if f"os patch level: {OS_PATCH_LEVEL}" not in verify.stdout:
        raise ValueError("source OS patch level did not round-trip")

    report = {
        "schema": 1,
        "purpose": "temporary fastboot boot image for early-init diagnostics",
        "do_not_flash": True,
        "profile": args.profile,
        "source": source_boot.as_posix(),
        "source_sha256": sha256(source_boot),
        "kernel_sha256": sha256(kernel),
        "output": output.relative_to(ROOT).as_posix(),
        "output_bytes": output.stat().st_size,
        "output_sha256": sha256(output),
        "header_version": 4,
        "os_version": OS_VERSION,
        "os_patch_level": OS_PATCH_LEVEL,
        "cmdline": cmdline,
        "verification": {
            "kernel_roundtrip_match": True,
            "cmdline_roundtrip_match": True,
        },
    }
    report_path = DIST / f"{name}-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(verify.stdout, end="")
    print(f"WROTE: {output}")
    print(f"WROTE: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
