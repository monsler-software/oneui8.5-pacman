# First-boot blockers: SELinux policy and overlay metadata

## 1. Why init died

Last real boot evidence (`work/logs/*/pstore/console-ramoops-0`, sha256 prefix
`cdfb6984`):

```
init: /system/etc/selinux/plat_sepolicy_and_mapping.sha256 and
      /odm/etc/selinux/precompiled_sepolicy.plat_sepolicy_and_mapping.sha256 differ
init: Compiling SELinux policy
secilc: Failed to resolve expandtypeattribute statement at /system_ext/etc/selinux/mapping/33.0.cil:454
secilc: Failed to compile cildb: -2   → exited with status 254
init: Unable to open SELinux policy
init: InitFatalReboot: signal 6 → Kernel panic
```

Every partition mounts successfully first. The kernel, dm-linear, AVB and EROFS
are not involved; init dies in `SetupSelinux` at `t ≈ 1.92 s`.

Nothing's `/vendor/etc/selinux/plat_sepolicy_vers.txt` pins the compat version
to `33.0`. Samsung's own vendor is `202504`, so on Samsung hardware the `33.0`
mapping is never compiled — and it does not compile. In CIL, `typeattributeset`
does not declare a name. The versioned `*_33_0` attributes of a *plat* mapping
are declared by the vendor's `plat_pub_versioned.cil` (Nothing ships them), but
`system_ext` has no vendor-side counterpart, so its mapping must declare its
own. Samsung's `system_ext/etc/selinux/mapping/33.0.cil` declares 207 of the
312 names it references. `CustomFrequencyManager_service_33_0` at line 454 is
simply the first one `secilc` trips over.

| mapping file | declared | referenced |
|---|---:|---:|
| samsung `system_ext/mapping/202504.cil` | 639 | 639 |
| samsung `system_ext/mapping/202404.cil` | 71 | 316 |
| samsung `system_ext/mapping/33.0.cil` | 207 | 312 |
| nothing `system_ext/mapping/33.0.cil` | 135 | 44 |

### Fix

`scripts/fix_sepolicy_mapping.py` prepends the 244 missing
`(typeattribute X)` declarations. Applied through
`work/config/critical-overlays-v7.json`; the patched file lives at
`work/config/sepolicy/system_ext-mapping-33.0.cil`.

Verified with `scripts/verify_sepolicy.sh` (WSL, `erofs-utils` + `secilc`):

| set | result |
|---|---|
| stock Nothing (harness sanity check) | OK, 1 654 713 bytes |
| Samsung framework, pristine | FAILS at `33.0.cil:454` — reproduces the device exactly |
| Samsung framework, patched mapping | OK, 1 572 207 bytes |

Patching only the `system_ext` mapping is sufficient: it produces a
byte-identical policy to also patching the plat and product mappings.

## 2. Overlay layers destroyed directory metadata

`build_images.py` wrote a tar of files only. `mkfs.erofs --tar=f` then invents
every missing parent directory using the build process's identity. On Windows
that meant:

```
/system/etc   uid=197609 gid=197121  0777/rwxrwxrwx  Xattr size: 0   (built)
/system/etc   uid=0      gid=0       0755/rwxr-xr-x  Xattr size: 16  (source)
```

`Xattr size: 0` means no `security.selinux` label. Damaged directories were
`/system/etc`, `/system/etc/init`, `/system/etc/vintf`, `/system/app`,
`/system/priv-app`, `/system_ext/etc` and `/system_ext/etc/selinux`. An
unlabeled `/system/etc` is fatal on its own, whatever the policy says.

`write_layer()` now emits explicit directory entries (uid 0, gid 0, 0755,
`u:object_r:system_file:s0`, which is what `plat_file_contexts` assigns via
`/system(/.*)?` and `/(system_ext|system/system_ext)(/.*)?`). Verified on a
rebuilt layer: `Xattr size: 48`, uid 0, gid 0, 0755.

## 3. The shipped image was a diagnostic build

`dist/first_boot/system.img` carries `/system/etc/init/hw/init.rc` with sha256
prefix `766c5202`, which is `work/config/init-main-trap-v3.rc`, not Samsung's
`1686630747154cab`. Reverted in `critical-overlays-v7.json`.

## 4. Manifests did not match the artifacts

- `critical-overlays-v2.json` lists three operations; `-result.json` records
  one. The two `replace_file` operations that would have grafted Nothing's
  `mapping/33.0.cil` never ran, so that graft never reached any image.
- `critical-overlays-v4.json` lists two operations; `-result.json` is empty.
- `build_images.py` consumes `*-result.json`, so the manifests describe work
  the images do not contain.

`collect_operations()` now resolves same-path collisions deterministically and
prints an `OVERRIDE:` line, so a diagnostic overlay can no longer win silently.

## 5. Claims that did not survive verification

Checked with working Linux `fsck.erofs`/`dump.erofs`; recorded so they are not
re-investigated:

- The images did **not** lose content. `system_ext`: 447 files built vs 446 in
  the source (the one addition is `system_ext_sepolicy_oem.cil`). `system`:
  4932 vs 4715 files, 4 134 860 202 vs 4 135 395 024 bytes. The image shrink
  (7.41 GB → 3.28 GB) is `-zlz4hc,level=9` recompression, not data loss.
- File-level uid/gid/mode/xattrs were preserved correctly. Only implicitly
  created directories were wrong.

## 6. Still open

- `system_ext_sepolicy_oem.cil` (2.4 MB, Nothing's) sits in Samsung's
  `system_ext`. Samsung's init does not feed `*_oem.cil` to `secilc`, so it is
  inert — confirmed, because the device failed on the mapping instead. It is
  still a hazard: adding it to the compile fails with
  `Re-declaration of roleattribute cil_gen_require` at line 5. Recommend
  removing it.
- Nothing's `/odm` ships no `odm_sepolicy.cil`, only `precompiled_sepolicy`.
  A from-source compile therefore contains no odm-specific rules.
- `plat_sepolicy_genfs_202404.cil` is absent from Samsung's tree (it ships
  `202504` and `202604`), so init skips genfs contexts for the vendor API
  level. Non-fatal, but expect sysfs labeling gaps later.
- 49 Samsung-only VINTF interfaces remain, `vendor.samsung.hardware.keymint`
  among them. That is the next expected wall once init survives.
