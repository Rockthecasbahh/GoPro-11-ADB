# Update format

## SD card layout

The camera looks for a folder named `UPDATE` at the card root:

```
UPDATE/
  DATA.bin     220,748,912 B   firmware payload
  CAMFWV.bin            64 B   version + checksum
  FWUPD.TXT             10 B   "CAMERA:1\n\n"
```

The update runs without USB, so it is the recovery path when a bad image leaves
the camera without a data connection.

## DATA.bin

A chain of `MILBEAUT` sections. Each section is a 16-byte header followed by its
payload; the next section starts immediately after it:

```
0x00  8   "MILBEAUT"
0x08  2   unknown, observed 0x0000..0x0003
0x0A  2   type      (u16 LE)
0x0C  4   size      (u32 LE, payload length in bytes)
```

`next_section = section_offset + 16 + size`.

Sections in `02.32.70`:

| # | offset | type | payload size | notes |
|---|--------|------|--------------|-------|
| 0 | 0 | 0 | 65,536 | boot stub |
| 1 | 65,552 | 4 | 76,868,560 | |
| 2 | 76,934,128 | 7 | 13,969,952 | |
| 3 | 90,904,096 (`0x56B1630`) | **8** | 129,667,088 | **ext4 rootfs** |
| 4 | 220,571,200 | 9 | 87,552 | |
| 5 | 220,658,768 | 0 | 90,128 | |

The last section ends exactly at the file size, so the chain can be walked
without a table.

### Rootfs section detail

Type 8 holds a plain ext4 filesystem of **129,667,072 B**, but the section's
declared size is `129,667,088` — 16 bytes larger. The extra 16 bytes at the end
of the payload are zeros, and the following section begins at
`offset + 16 + 129,667,088`.

A repacker must therefore write exactly **129,667,072** bytes at `0x56B1630` and
leave the 16-byte pad alone. Writing `size` bytes shifts everything by 16 bytes
and destroys the next section header — the camera will reject the image, or
worse, accept a corrupt one.

The DTB is the section that follows, magic `MILBEAUT` at offset `0xD25A640`; it
is a useful canary when checking a repack.

## CAMFWV.bin

64 bytes, fixed layout:

```
0x00  4   "WFPG" + ':'
0x04  16  zeros
0x14  8   version ASCII, "02.32.70"
0x1C  8   zeros
0x24  4   CRC32 of DATA.bin (u32 LE)
0x28  ... zeros
```

The version string must match or exceed the installed firmware, otherwise the
camera treats the image as a downgrade. This project keeps `02.32.70`.

## Validation

The update is **checksummed, not signed**. The validator compares
`CAMFWV[0x24]` against `crc32(DATA.bin)` and reports `CRC Validation Success`;
mismatch gives `Error! CRC does not match`. The only RSA material in the whole
image belongs to the kernel crypto API and is unrelated to the update path.

There is also an undocumented bypass: a file named `nover.txt` in the `UPDATE`
folder makes the updater skip `DATA.bin` validation entirely
(`Verification Bypass file present, do not validate DATA.bin`). This project
does **not** use it — the CRC is recomputed properly, so the image is
indistinguishable from an official same-version update.

## Repack procedure

Implemented in `tools/repack.py`:

1. Read stock `DATA.bin`.
2. Assert a `MILBEAUT` header sits at `0x56B1630 - 16`, that its type is 8, that
   its size is `129,667,072` or `129,667,088`, and that the 16-byte pad is zero.
3. Splice the new ext4 image at `0x56B1630`, length `129,667,072`.
4. Compute `crc32` over the whole `DATA.bin`.
5. Copy stock `CAMFWV.bin`, write the CRC at `0x24`, keep the version at `0x14`.
6. Re-read both outputs and re-verify the CRC and the spliced bytes.

`tools/carve-rootfs.py` performs the inverse: walk the section chain, write the
type-8 payload to a file, stop at the declared size.
