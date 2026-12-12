#!/bin/bash
# Gate the built images before flashing. Run under WSL.
#
# Everything here inspects dist/first_boot/*.img, not work/port: the staging
# tree and the artifact have diverged before, and only the artifact is flashed.
#
# Requires: erofs-utils, secilc
# Usage:    bash scripts/verify_build.sh
set -u

ROOT=${ROOT:-/mnt/d/OneUI-8.5-Pacman}
D=$ROOT/dist/first_boot
W=${1:-$HOME/oneui/gate}
fail=0

note() { printf '  %-56s %s\n' "$1" "$2"; }
bad()  { printf '  %-56s %s\n' "$1" "$2"; fail=1; }

rm -rf "$W"; mkdir -p "$W"

echo "=== 1. images present and readable"
for p in system system_ext product; do
  if fsck.erofs "$D/$p.img" >/dev/null 2>&1; then
    note "$p.img" "ok  $(stat -c%s "$D/$p.img") bytes"
  else
    bad "$p.img" "FAILED fsck.erofs"
  fi
done

echo
echo "=== 2. directory metadata of overlay-touched paths"
# mkfs.erofs invents parent directories with the build process identity unless
# the layer tar declares them. Unlabeled /system/etc alone prevents boot.
check_dir() { # img path [display]
  local out label
  label=${3:-$2}
  out=$(dump.erofs --path="$2" "$1" 2>/dev/null)
  local uid gid mode xattr
  uid=$(sed -n 's/^Uid: *\([0-9]*\).*/\1/p' <<<"$out")
  gid=$(sed -n 's/^Uid:.*Gid: *\([0-9]*\).*/\1/p' <<<"$out")
  mode=$(sed -n 's/.*Access: *\([0-7]*\).*/\1/p' <<<"$out")
  xattr=$(sed -n 's/.*Xattr size: *\([0-9]*\).*/\1/p' <<<"$out")
  if [ -z "$uid" ]; then bad "$label" "not found"; return; fi
  if [ "$uid" = 0 ] && [ "$gid" = 0 ] && [ "$mode" = 0755 ] && [ "${xattr:-0}" -gt 0 ]; then
    note "$label" "ok  uid=0 gid=0 0755 xattr=$xattr"
  else
    bad "$label" "uid=$uid gid=$gid $mode xattr=${xattr:-0}"
  fi
}
# The image root is the one directory neither input to --rebuild supplies, so
# mkfs.erofs invents it every time. Unlabeled "/" denies "search" to every
# domain and no path resolves at all. See scripts/erofs_root.py.
for p in system system_ext product; do
  check_dir "$D/$p.img" / "$p.img  /"
done
for p in /system /system/etc /system/etc/init /system/etc/init/hw /system/etc/vintf \
         /system/app /system/priv-app; do
  check_dir "$D/system.img" "$p"
done
for p in /etc /etc/selinux /etc/selinux/mapping; do
  check_dir "$D/system_ext.img" "$p"
done

echo
echo "=== 3. no diagnostic init.rc"
rm -rf "$W/rc"
fsck.erofs --extract="$W/rc" --overwrite --no-preserve --path=/system/etc/init/hw/init.rc \
  "$D/system.img" >/dev/null 2>&1
built=$(find "$W/rc" -type f 2>/dev/null | head -1)
trap_sha=$(sha256sum "$ROOT/work/config/init-main-trap-v3.rc" | cut -d' ' -f1)
if [ -z "$built" ]; then
  bad "init.rc" "not extracted"
elif [ "$(sha256sum "$built" | cut -d' ' -f1)" = "$trap_sha" ]; then
  bad "init.rc" "still the init-main-trap-v3 diagnostic build"
else
  note "init.rc" "ok  not the diagnostic trap"
fi

echo
echo "=== 4. the built policy actually compiles against Nothing vendor"
fsck.erofs --extract="$W/sys"  --overwrite --no-preserve --path=/system/etc/selinux "$D/system.img"     >/dev/null 2>&1
fsck.erofs --extract="$W/sext" --overwrite --no-preserve --path=/etc/selinux        "$D/system_ext.img" >/dev/null 2>&1
fsck.erofs --extract="$W/prod" --overwrite --no-preserve --path=/etc/selinux        "$D/product.img"    >/dev/null 2>&1
fsck.erofs --extract="$W/vend" --overwrite --no-preserve --path=/etc/selinux "$ROOT/output/vendor.img"  >/dev/null 2>&1
fsck.erofs --extract="$W/odm"  --overwrite --no-preserve --path=/etc/selinux "$ROOT/output/odm.img"     >/dev/null 2>&1

V=$(tr -d '\r\n' < "$W/vend/plat_sepolicy_vers.txt")
S=$W/sys  # fsck.erofs --path extracts the contents, not the path prefix
args=( "$S/plat_sepolicy.cil" -m -M true -G -N -c 33 "$S/mapping/$V.cil" )
for f in "$S/mapping/$V.compat.cil" \
         "$W/sext/system_ext_sepolicy.cil" "$W/sext/mapping/$V.cil" \
         "$W/sext/mapping/$V.compat.cil" \
         "$W/prod/product_sepolicy.cil" "$W/prod/mapping/$V.cil" \
         "$W/vend/plat_pub_versioned.cil" "$W/vend/vendor_sepolicy.cil" \
         "$W/odm/odm_sepolicy.cil"; do
  [ -f "$f" ] && args+=( "$f" )
done
if secilc "${args[@]}" -o "$W/policy.bin" -f /dev/null 2>&1 | sed 's/^/    /'; then :; fi
if [ -f "$W/policy.bin" ]; then
  note "secilc (compat $V)" "ok  $(stat -c%s "$W/policy.bin") bytes"
else
  bad "secilc (compat $V)" "FAILED - init will panic in SetupSelinux"
fi

echo
if [ "$fail" -eq 0 ]; then
  echo "GATE: PASSED - images may be flashed"
else
  echo "GATE: FAILED - do not flash"
fi
exit "$fail"
