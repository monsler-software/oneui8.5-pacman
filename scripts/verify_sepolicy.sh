#!/bin/bash
# Offline reproduction of init's OpenSplitPolicy(), run under WSL.
#
# Compiling the split policy on the PC turns a flash-boot-panic-collect cycle
# into a few seconds, and it is the only way to know whether a policy change
# helped: a stale /sys/fs/pstore dump looks exactly like a fresh one.
#
# Requires: erofs-utils, secilc  (apt-get install erofs-utils secilc)
# Usage:    bash scripts/verify_sepolicy.sh [workdir]
set -u

ROOT=${ROOT:-/mnt/d/OneUI-8.5-Pacman}
W=${1:-$HOME/oneui/pol}
FIX=$ROOT/scripts/fix_sepolicy_mapping.py

fail=0

extract() { # image destdir path
  if fsck.erofs --extract="$2" --overwrite --no-preserve "--path=$3" "$1" >/dev/null 2>&1; then
    echo "  ok   $(basename "$1") $3"
  else
    echo "  FAIL $(basename "$1") $3"; fail=1
  fi
}

# init picks the compat version from the vendor partition, not from the
# framework. Nothing pins 33.0; Samsung's own vendor would ask for 202504.
compile() { # label sysdir sextdir proddir
  local label=$1 sys=$W/$2 sext=$W/$3 prod=$W/$4
  local vers; vers=$(tr -d '\r\n' < "$W/vend/plat_sepolicy_vers.txt")
  local args=( "$sys/plat_sepolicy.cil" -m -M true -G -N -c 33 "$sys/mapping/$vers.cil" )
  local f
  for f in "$sys/mapping/$vers.compat.cil" \
           "$sext/system_ext_sepolicy.cil" "$sext/mapping/$vers.cil" \
           "$sext/mapping/$vers.compat.cil" \
           "$prod/product_sepolicy.cil" "$prod/mapping/$vers.cil" \
           "$W/vend/plat_pub_versioned.cil" "$W/vend/vendor_sepolicy.cil" \
           "$W/odm/odm_sepolicy.cil"; do
    [ -f "$f" ] && args+=( "$f" )
  done
  mkdir -p "$W/out"; rm -f "$W/out/$label.bin"
  echo "== $label (compat version $vers)"
  secilc "${args[@]}" -o "$W/out/$label.bin" -f /dev/null 2>&1 | sed 's/^/   /' | head -10
  # A failure here is not necessarily an error: port_pristine is expected to
  # fail until the mapping is patched. The gate at the end decides.
  if [ -f "$W/out/$label.bin" ]; then
    echo "   OK  $(stat -c%s "$W/out/$label.bin") bytes  sha=$(sha256sum "$W/out/$label.bin" | cut -c1-16)"
  else
    echo "   FAILED"
  fi
}

echo "=== extracting the policy set init reads"
rm -rf "$W"; mkdir -p "$W"
extract "$ROOT/output/system.img"                            "$W/nsys"  /system/etc/selinux
extract "$ROOT/output/system_ext.img"                        "$W/nsext" /etc/selinux
extract "$ROOT/output/product.img"                           "$W/nprod" /etc/selinux
extract "$ROOT/output/vendor.img"                            "$W/vend"  /etc/selinux
extract "$ROOT/output/odm.img"                               "$W/odm"   /etc/selinux
extract "$ROOT/extracted/samsung/partitions/system.img"      "$W/sys"   /system/etc/selinux
extract "$ROOT/extracted/samsung/partitions/system_ext.img"  "$W/sext"  /etc/selinux
extract "$ROOT/extracted/samsung/partitions/product.img"     "$W/prod"  /etc/selinux

echo
# The stock Nothing set must compile. If it does not, the harness is wrong and
# no result below means anything.
compile baseline_nothing nsys nsext nprod

echo
compile port_pristine sys sext prod

echo
echo "=== applying the system_ext compat-mapping fix"
rm -rf "$W/sext_fix"; cp -r "$W/sext" "$W/sext_fix"
vers=$(tr -d '\r\n' < "$W/vend/plat_sepolicy_vers.txt")
python3 "$FIX" "$W/sext/mapping/$vers.cil" "$W/sext_fix/mapping/$vers.cil" \
  --report "$W/out/sepolicy-mapping-fix.json" | sed 's/^/  /'
echo
compile port_fixed sys sext_fix prod

echo
if [ ! -f "$W/out/baseline_nothing.bin" ] || [ ! -f "$W/out/port_fixed.bin" ]; then
  echo "GATE: FAILED"; exit 1
fi
[ -f "$W/out/port_pristine.bin" ] && echo "NOTE: pristine Samsung set compiled; the fix may no longer be needed"
echo "GATE: PASSED - patched Samsung policy compiles against Nothing vendor at $vers"
exit $fail
