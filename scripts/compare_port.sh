#!/bin/bash
# Diff a third-party One UI port against our pristine Samsung A34 donor.
#
# Our donor is SM-A346B / A346BXXSGFZG4 / One UI 8.5. Another port built from
# the same donor differs from it only where someone deliberately changed
# something, so the diff is that project's porting patch set, and the parts two
# independent ports share are the device-independent ones.
#
# Usage:
#   bash scripts/compare_port.sh <their-images-dir> [subtree ...]
#
# <their-images-dir> holds their system.img / system_ext.img / product.img in
# any mix of EROFS and ext4. With no subtree arguments the high-signal set is
# used; pass "ALL" to compare whole partitions.
set -u

ROOT=${ROOT:-/mnt/d/OneUI-8.5-Pacman}
THEIRS_DIR=${1:?usage: compare_port.sh <their-images-dir> [subtree ...]}
shift || true
W=${W:-$HOME/oneui/compare}
DONOR=$ROOT/extracted/samsung/partitions

# Where the port's real content lives inside each image. system.img keeps a
# nested system/ directory; the other two are rooted at the mount point.
declare -A PREFIX=( [system]=/system [system_ext]= [product]= )

SUBTREES=("$@")
if [ ${#SUBTREES[@]} -eq 0 ]; then
  SUBTREES=(etc bin build.prop)
fi

note() { printf '%s\n' "$*"; }

extract() { # image destdir inner-path
  local image=$1 dest=$2 inner=$3
  case $inner in
    */build.prop) mkdir -p "$(dirname "$dest")" ;;
    *) mkdir -p "$dest" ;;
  esac
  if [ ! -f "$image" ]; then return 1; fi
  if head -c 1028 "$image" | tail -c 4 | od -An -tx1 | grep -qi 'e2 e1 f5 e0'; then
    fsck.erofs --extract="$dest" --overwrite --no-preserve --path="$inner" "$image" >/dev/null 2>&1
  else
    # ext4: debugfs walks it without root
    debugfs -R "rdump $inner $dest" "$image" >/dev/null 2>&1
  fi
}

manifest() { # path outfile
  # Extracting a single file leaves the file AT the destination path rather
  # than inside it, so handle both shapes.
  if [ -f "$1" ]; then
    printf '%s  ./%s\n' "$(sha256sum "$1" | cut -d' ' -f1)" "$(basename "$1")" > "$2"
    return
  fi
  ( cd "$1" 2>/dev/null && find . -type f -print0 | sort -z |
      xargs -0 -r sha256sum ) > "$2" 2>/dev/null
}

rm -rf "$W"; mkdir -p "$W"
note "comparing against donor: $DONOR"
note "subtrees: ${SUBTREES[*]}"
note ""

for part in system system_ext product; do
  theirs_img=$THEIRS_DIR/$part.img
  ours_img=$DONOR/$part.img
  [ -f "$theirs_img" ] || { note "== $part: not supplied, skipped"; continue; }
  [ -f "$ours_img" ]   || { note "== $part: no donor image, skipped"; continue; }

  for sub in "${SUBTREES[@]}"; do
    inner=${PREFIX[$part]}
    if [ "$sub" = "ALL" ]; then inner=${inner:-/}; else inner=$inner/$sub; fi

    extract "$theirs_img" "$W/theirs/$part/$sub" "$inner"
    extract "$ours_img"   "$W/ours/$part/$sub"   "$inner"
    manifest "$W/theirs/$part/$sub" "$W/theirs-$part-$sub.txt"
    manifest "$W/ours/$part/$sub"   "$W/ours-$part-$sub.txt"

    t=$(wc -l < "$W/theirs-$part-$sub.txt")
    o=$(wc -l < "$W/ours-$part-$sub.txt")
    note "== $part/$sub   theirs=$t  ours=$o"

    join -j 2 -v 2 <(sort -k2 "$W/ours-$part-$sub.txt") \
                   <(sort -k2 "$W/theirs-$part-$sub.txt") 2>/dev/null |
      awk '{print "   ADDED   " $1}' | head -60
    join -j 2 -v 1 <(sort -k2 "$W/ours-$part-$sub.txt") \
                   <(sort -k2 "$W/theirs-$part-$sub.txt") 2>/dev/null |
      awk '{print "   REMOVED " $1}' | head -60
    join -j 2 <(sort -k2 "$W/ours-$part-$sub.txt") \
              <(sort -k2 "$W/theirs-$part-$sub.txt") 2>/dev/null |
      awk '$2 != $3 {print "   CHANGED " $1}' | head -120
    note ""
  done
done

note "trees kept under $W for a closer look:"
note "  diff -u $W/ours/system/etc/init/hw/init.rc $W/theirs/system/etc/init/hw/init.rc"
