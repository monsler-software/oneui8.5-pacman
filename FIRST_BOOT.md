# First boot procedure — Nothing Phone (2a) Pacman

This is a destructive development flash. The port image contains a populated
slot A and an empty slot B. Flashing `super.img` replaces the complete dynamic
partition metadata, so it does **not** preserve a bootable second slot.

## Required state

- Battery above 50% and a reliable USB cable.
- Bootloader unlocked.
- The phone must report `is-userspace: yes` (fastbootd, not bootloader fastboot).
- Keep `dist/rollback` on the PC until the device has completed several boots.
- Do not flash Samsung boot, vendor, odm, modem, preloader, lk, tee, or vbmeta.

## Preflight gate (run before touching the phone)

```powershell
wsl bash /mnt/d/OneUI-8.5-Pacman/scripts/verify_build.sh
```

This checks the images that will actually be flashed: EROFS integrity, the
uid/gid/mode/SELinux label of every directory the overlay touches, that no
diagnostic `init.rc` survived, and that the SELinux policy extracted from the
built images compiles against Nothing's vendor policy. A `GATE: FAILED` line
means the device would panic in `SetupSelinux` or mount unlabeled system
directories — fix it before flashing rather than after. See
`work/config/SEPOLICY.md`.

Read-only preflight:

```powershell
fastboot devices
fastboot getvar product
fastboot getvar unlocked
fastboot getvar current-slot
fastboot getvar is-userspace
```

Expected product is `Pacman`, unlocked is `yes`, and is-userspace is `yes`.
If the last value is not `yes`, enter fastbootd with:

```powershell
fastboot reboot fastboot
```

## Port flash

Run only after checking the values above. `super` must be written from
fastbootd and `vbmeta` from bootloader fastboot — in fastbootd the vbmeta write
fails with `vbmeta partition size: 0` and `remote: 'No such file or directory'`.

```powershell
fastboot flash super D:\OneUI-8.5-Pacman\dist\first_boot\super.img
fastboot reboot bootloader
fastboot --slot=a flash vbmeta D:\OneUI-8.5-Pacman\dist\first_boot\vbmeta-disabled.img
fastboot set_active a
fastboot reboot bootloader
fastboot getvar current-slot
fastboot getvar slot-unbootable:a
fastboot getvar slot-retry-count:a
fastboot reboot
```

The second `reboot bootloader` is not optional. `set_active` does not take
effect inside the running bootloader session: `getvar` keeps reporting the old
values and the device still boots the other slot. Expected after the reboot are
`current-slot: a`, `slot-unbootable:a: no` and `slot-retry-count:a: 6`.

Slot B is empty by construction and each failed boot burns one of slot A's six
retries. Once they run out the bootloader marks A unbootable and boots the
empty B, which dies instantly — a symptom that looks like an image regression
but is not. Check the three values above before concluding anything from a
fast failure.

A failing attempt currently lasts about 16 s, so an unattended bootloop
exhausts the slot in under two minutes and everything observed after that is
the empty B. Three observations have already been lost this way. Every boot
test must therefore:

1. re-arm and verify the slot, as above;
2. flash the `single-shot` diagnostic kernel, which stops the loop after one
   attempt — init's fatal handler goes to the bootloader, and `panic=0` halts a
   kernel panic instead of rebooting, so the two failure classes are
   distinguishable;
3. read `getprop ro.boot.slot_suffix` from recovery afterwards. If it says
   `_b`, the run proves nothing.

```powershell
python scripts\build_diagnostic_boot.py --profile single-shot `
  --source dist\lunaris_rollback\boot.img
fastboot flash boot_a dist\diagnostics\boot-single-shot.img
```

Nothing's `boot`, `init_boot`, `vendor_boot` and `dtbo` are used as they are:
the port does not flash them. If they were replaced during diagnostics, restore
them from `dist/lunaris_rollback` first.

`vbmeta-disabled.img` is unsigned and has flags 3 (verification and dm-verity
disabled). It is only for an unlocked first-boot test and is not a release AVB
configuration.

## First useful evidence

Collect with the script rather than by hand. It works from the booted system
and from recovery, and it hashes every pstore record:

```powershell
powershell -ExecutionPolicy Bypass -File D:\OneUI-8.5-Pacman\scripts\collect_first_boot.ps1
```

`ramoops` survives a reboot but is not re-armed until it is consumed, so a
stale dump is byte-identical to a fresh one. The script compares the hashes
against the previous run, writes `STALE-PSTORE.txt` when this boot produced no
new evidence, and clears `/sys/fs/pstore` afterwards (pass `-KeepPstore` to
skip that). If a run is marked stale, no conclusion may be drawn from it —
that is how seven consecutive attempts once analysed the same old panic.

Absence of `console-ramoops-0` is not itself an error. If ADB never appears at
all, boot recovery without wiping data and re-run the script there.

## Full stock rollback

Return to fastbootd and restore the verified stock super image:

```powershell
fastboot flash super D:\OneUI-8.5-Pacman\dist\rollback\super-stock.img
fastboot --slot=a flash vbmeta_system D:\OneUI-8.5-Pacman\dist\rollback\vbmeta_system.img
fastboot --slot=a flash vbmeta_vendor D:\OneUI-8.5-Pacman\dist\rollback\vbmeta_vendor.img
fastboot --slot=a flash vbmeta D:\OneUI-8.5-Pacman\dist\rollback\vbmeta.img
fastboot set_active a
fastboot reboot
```

If userdata encryption metadata is no longer compatible, a factory reset may
be required, but it should not be performed until logs and rollback boot have
been attempted.
