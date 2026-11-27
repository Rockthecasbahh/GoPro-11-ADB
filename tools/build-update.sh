#!/bin/sh
# Build a flashable UPDATE/ directory from a stock GoPro Labs HERO11 02.32.70
# update, injecting scripts/S99adbtcp into the rootfs.
#
# usage: build-update.sh <stock UPDATE dir> <out dir>
set -eu

if [ $# -lt 2 ]; then
    echo "usage: $0 <stock UPDATE dir> <out dir>" >&2
    exit 2
fi

STOCK=$(cd "$1" && pwd)
OUT=$2
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)

for f in DATA.bin CAMFWV.bin FWUPD.TXT; do
    [ -f "$STOCK/$f" ] || { echo "missing $STOCK/$f" >&2; exit 1; }
done

for tool in debugfs python3; do
    command -v "$tool" >/dev/null 2>&1 || { echo "$tool is required" >&2; exit 1; }
done

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "==> carving rootfs"
python3 "$HERE/carve-rootfs.py" "$STOCK/DATA.bin" "$WORK/rootfs.img"

echo "==> injecting /etc/init.d/S99adbtcp"
printf 'cd /\nwrite %s etc/init.d/S99adbtcp\nsif etc/init.d/S99adbtcp mode 0100755\n' \
    "$REPO/scripts/S99adbtcp" | debugfs -w "$WORK/rootfs.img" >/dev/null 2>&1

if ! debugfs -R "stat /etc/init.d/S99adbtcp" "$WORK/rootfs.img" 2>/dev/null \
        | grep -q "Mode:  0755"; then
    echo "injection failed: script missing or wrong mode" >&2
    exit 1
fi

if command -v e2fsck >/dev/null 2>&1; then
    echo "==> checking filesystem"
    if ! e2fsck -fn "$WORK/rootfs.img" >/dev/null 2>&1; then
        echo "e2fsck reports errors; refusing to build" >&2
        exit 1
    fi
fi

echo "==> repacking DATA.BIN"
python3 "$HERE/repack.py" "$WORK/rootfs.img" "$OUT" "$STOCK"

echo
echo "Ready. Copy the contents of $OUT into a folder named UPDATE/ at the card root."
