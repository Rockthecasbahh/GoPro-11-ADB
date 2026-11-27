#!/usr/bin/env python3
"""
Extract the ext4 rootfs from a GoPro HERO11 DATA.bin.

DATA.bin is a chain of 'MILBEAUT' sections:
    0x00  8  "MILBEAUT"
    0x08  2  unknown (observed 0x0000..0x0003)
    0x0A  2  type   (u16 LE)
    0x0C  4  size   (u32 LE, payload length)
    payload follows the 16-byte header
    next section = section_offset + 16 + size

Section type 8 is the ext4 rootfs. Its declared size is 16 bytes larger than the
filesystem because the payload is zero-padded to a 16-byte boundary; that pad is
dropped here so the result is a clean ext4 image.

Usage: carve-rootfs.py <DATA.bin> <rootfs.img>
"""
import struct
import sys

MAGIC = b"MILBEAUT"
HDR = 16
ROOTFS_TYPE = 8
PAD = 16


def sections(data):
    off = 0
    while off + HDR <= len(data):
        if data[off:off + 8] != MAGIC:
            raise SystemExit(f"no MILBEAUT header at {off:#x} — not a DATA.bin")
        sec_type, size = struct.unpack_from("<HI", data, off + 10)
        yield off, sec_type, size
        off += HDR + size
    if off != len(data):
        raise SystemExit(f"section chain ends at {off:#x}, file is {len(data):#x}")


def main():
    data_path, out_path = sys.argv[1], sys.argv[2]
    data = open(data_path, "rb").read()

    found = [(o, s) for o, t, s in sections(data) if t == ROOTFS_TYPE]
    if len(found) != 1:
        raise SystemExit(f"expected exactly one type-8 section, found {len(found)}")

    off, size = found[0]
    payload = data[off + HDR:off + HDR + size]

    if payload[-PAD:] == b"\0" * PAD:
        payload = payload[:-PAD]

    with open(out_path, "wb") as f:
        f.write(payload)

    print(f"section   {off:#x}  type {ROOTFS_TYPE}  declared {size:,}")
    print(f"rootfs    {len(payload):,} bytes -> {out_path}")


if __name__ == "__main__":
    main()
