# Lunaris rollback set

This directory contains the images extracted from the full Lunaris AOSP Pacman
3.12 GMS OTA (`2026080917`). The original 15 images were checked against the
size and SHA-256 values stored in the OTA payload manifest. `super-lunaris.img`
is rebuilt from the eight exact dynamic partition images and then verified by a
full sparse-to-raw, unpack, and SHA-256 round trip.

No commands below should be run while Android is booted. Keep a copy of personal
data: changing ROMs may require a factory reset because `/data` is not part of
the rollback set.

## Restore slot A

Start in the bootloader and enter fastbootd before flashing `super`:

```powershell
fastboot reboot fastboot
fastboot getvar is-userspace
fastboot flash super super-lunaris.img
fastboot reboot bootloader
fastboot flash boot_a boot.img
fastboot flash init_boot_a init_boot.img
fastboot flash vendor_boot_a vendor_boot.img
fastboot flash dtbo_a dtbo.img
fastboot flash vbmeta_system_a vbmeta_system.img
fastboot flash vbmeta_vendor_a vbmeta_vendor.img
fastboot flash vbmeta_a vbmeta.img
fastboot set_active a
fastboot reboot
```

The expected value for `is-userspace` is `yes`. Do not add
`--disable-verity`/`--disable-verification` when restoring the original Lunaris
images: the extracted AVB chain and partitions belong together.

If Lunaris reaches its boot animation but cannot finish booting after the ROM
switch, return to the bootloader and perform a data wipe only after deciding
that the existing userdata does not need to be preserved:

```powershell
fastboot -w
fastboot reboot
```

The porting test does not flash modem, bootloader, TEE, or other firmware
partitions, so those images are intentionally absent from this rollback set.
