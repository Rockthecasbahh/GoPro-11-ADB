#!/usr/bin/env python3
"""
Splice a modified ext4 rootfs back into a HERO11 DATA.bin and fix the checksum.

The update path is CRC32 only — it is not signed. The camera compares
CAMFWV.bin[0x24] against crc32(DATA.bin), so a rebuilt image only has to carry a
correct checksum and the same (or newer) version string.

Layout notes that matter:
  * type-8 rootfs section sits at ROOTFS_OFF with a 16-byte header before it.
  * its declared size is ROOTFS_LEN + 16 because of a zero pad. Write exactly
    ROOTFS_LEN bytes and leave the pad alone, or the next section header shifts.
  * CAMFWV.bin is 64 bytes: "WFPG:" at 0x00, version ASCII at 0x14, CRC at 0x24.

Usage: repack.py <rootfs.img> <outdir> [stock UPDATE dir]
"""
import os
import shutil
import struct
import sys
import zlib

ROOTFS_OFF = 0x56B1630
ROOTFS_LEN = 129667072
SEC_HDR = 16
MAGIC = b"MILBEAUT"

VER_OFF = 0x14
VER_LEN = 8
CRC_OFF = 0x24
EXPECT_VER = b"02.32.70"

DEFAULT_STOCK = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "..", "fw", "h11_labs", "UPDATE")


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__.strip())

    rootfs_path, outdir = sys.argv[1], sys.argv[2]
    stock = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_STOCK

    data = bytearray(open(os.path.join(stock, "DATA.bin"), "rb").read())
    img = open(rootfs_path, "rb").read()

    hdr = bytes(data[ROOTFS_OFF - SEC_HDR:ROOTFS_OFF])
    if hdr[:8] != MAGIC:
        raise SystemExit(f"no MILBEAUT header before {ROOTFS_OFF:#x}: {hdr[:8]!r}")

    sec_type, sec_size = struct.unpack_from("<HI", hdr, 10)
    if sec_type != 8:
        raise SystemExit(f"section type {sec_type} != 8 (rootfs)")

    if sec_size not in (ROOTFS_LEN, ROOTFS_LEN + SEC_HDR):
        raise SystemExit(f"unexpected section size {sec_size}")
    if len(img) != ROOTFS_LEN:
        raise SystemExit(f"rootfs is {len(img)} bytes, expected {ROOTFS_LEN}")

    tail = data[ROOTFS_OFF + ROOTFS_LEN:ROOTFS_OFF + sec_size]
    if tail != b"\0" * len(tail):
        raise SystemExit("rootfs pad is not zero — splice offset looks wrong")

    data[ROOTFS_OFF:ROOTFS_OFF + ROOTFS_LEN] = img

    crc = zlib.crc32(bytes(data)) & 0xFFFFFFFF

    camfwv = bytearray(open(os.path.join(stock, "CAMFWV.bin"), "rb").read())
    if bytes(camfwv[VER_OFF:VER_OFF + VER_LEN]) != EXPECT_VER:
        raise SystemExit(
            f"version drift: {bytes(camfwv[VER_OFF:VER_OFF+VER_LEN])!r} != {EXPECT_VER!r}")
    struct.pack_into("<I", camfwv, CRC_OFF, crc)

    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "DATA.BIN"), "wb") as f:
        f.write(data)
    with open(os.path.join(outdir, "CAMFWV.bin"), "wb") as f:
        f.write(camfwv)
    shutil.copy(os.path.join(stock, "FWUPD.TXT"), os.path.join(outdir, "FWUPD.TXT"))

    # verify by reading back what was written
    rd = open(os.path.join(outdir, "DATA.BIN"), "rb").read()
    rc = open(os.path.join(outdir, "CAMFWV.bin"), "rb").read()
    if zlib.crc32(rd) & 0xFFFFFFFF != struct.unpack_from("<I", rc, CRC_OFF)[0]:
        raise SystemExit("verify failed: CRC mismatch after write")
    if rd[ROOTFS_OFF:ROOTFS_OFF + ROOTFS_LEN] != img:
        raise SystemExit("verify failed: rootfs bytes differ after write")

    print(f"CRC       0x{crc:08x}")
    print(f"DATA.BIN  {len(rd):,} bytes")
    print(f"version   {rc[VER_OFF:VER_OFF + VER_LEN].decode()}")
    print(f"out       {outdir}")


if __name__ == "__main__":
    main()
