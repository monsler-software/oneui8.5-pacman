# First-boot diagnostic map

## Evidence sources confirmed for Pacman

- The stock kernel contains `ramoops`/`pstore` support strings.
- Stock fstab mounts the dedicated `nt_log` partition at
  `/mnt/vendor/nt_log` and `/mnt/product/nt_log`.
- The early dynamic-partition fstab is stored in the Nothing `vendor_boot`
  ramdisk as `first_stage_ramdisk/fstab.mt6886` and `fstab.emmc`.
- `system`, `system_ext`, `product`, `vendor`, `odm`, and all three dlkm
  partitions use `slotselect` and are mounted by first-stage init.

## Locating the first failure

| Observable result | Probable stage | Primary evidence |
|---|---|---|
| Returns directly to bootloader | AVB, boot image, or LP metadata | bootloader state and AVB report |
| Reboots before animation | kernel or first-stage init | pstore/console-ramoops, nt_log |
| Animation appears, no ADB | late init, adbd, USB config, or SELinux | pstore, nt_log, recovery files |
| ADB works, animation loops | Zygote, SystemServer, PackageManager, SystemUI | full logcat and process list |
| Black screen with ADB | SurfaceFlinger, composer, SystemUI | logcat, dmesg, SurfaceFlinger dumpsys |
| UI appears then restarts | framework service or privileged app crash loop | crash buffers, tombstones, system_server trace |

The first fix should target the earliest repeatable fatal error. Later Samsung
service failures are ignored until the boot-critical layer is stable.

## Capture command

Run from PowerShell immediately after rebooting the port:

```powershell
powershell -ExecutionPolicy Bypass -File D:\OneUI-8.5-Pacman\scripts\collect_first_boot.ps1
```

If ADB never appears, boot recovery/fastbootd without wiping data and retrieve
`/sys/fs/pstore` and the `nt_log` partition before attempting another boot.
