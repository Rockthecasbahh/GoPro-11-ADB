# HERO11 root ADB over USB

Enable **`adb` as root** on a GoPro HERO11 Black running GoPro Labs firmware,
using the camera's own `adbd` binary — no gadget rewiring, no bootloader
patches, no custom kernel.

ADB runs over the USB NCM link the camera already exposes for its HTTP API:

```
$ adb connect 172.27.192.51:5555
connected to 172.27.192.51:5555
$ adb shell id
uid=0(root) gid=0(root) groups=1003,1004,1007,...
```

## Status

| | |
|---|---|
| Camera | HERO11 Black, model `58` |
| Firmware | `H22.01.02.32.70` (GoPro Labs) |
| Kernel | `4.19.124 #1 SMP PREEMPT aarch64` |
| Verified | root shell over `172.27.192.51:5555`, survives reboot |
| Risk to USB | none — the USB gadget is left byte-for-byte stock |

This repository covers **only** the ADB bring-up. It does not add GP-Log,
Bluetooth microphones, or any other camera feature.

## Why this is not just "start adbd"

The camera ships `/usr/bin/adbd` (a glibc port, not Android bionic) but never
runs it. Four things stand between you and a shell, and each one alone is enough
to make it look impossible:

1. **Properties are environment variables with literal dots.**
   `property_get()` decompiles to `getenv("PROP_" + name)` — no `.`→`_`
   mangling. So the variable is `PROP_service.adb.tcp.port`, which
   `/bin/sh` cannot export. It has to go through `env`.
2. **`rc.local`'s children are reaped.** The daemon must be started in its own
   session with `setsid`, or it dies when `rc.local` exits.
3. **The camera firewall rejects the port.** `/usr/local/gopro/scripts/iptrules`
   jumps `usb0` into the `SMARTY` chain, which permits only tcp/80, 8080, 8081
   and a few UDP ports, then:

   ```
   -A SMARTY -j REJECT --reject-with icmp-port-unreachable
   ```

   That ICMP reject is reported by the host as **`ECONNREFUSED`** — identical to
   a closed port. `adbd` can be listening happily while every probe says the
   port is dead.
4. **The "proper" USB-class ADB path deadlocks.** `gpUsb` has an ADB class
   (`usb_class_change` value `5` → `ffs.adb`), but it creates the FunctionFS
   function *and binds the UDC before* running `adb_script.sh`. FunctionFS needs
   a daemon holding `ep0` before the bind, so that order fails and leaves the
   entire gadget unbound — the camera then enumerates nothing at all and only
   charges. Do not take that path.

## Install

### 1. Build the update image

```sh
./tools/build-update.sh /path/to/stock/UPDATE ./out
```

`stock/UPDATE` is any official GoPro Labs HERO11 `02.32.70` update
(`DATA.bin`, `CAMFWV.bin`, `FWUPD.TXT`). The script carves the ext4 rootfs out
of `DATA.bin`, injects `scripts/S99adbtcp`, and repacks it with a correct CRC32.

### 2. Flash from SD card

1. Power the camera off and remove the microSD card.
2. Copy `out/` to the card root and rename it **`UPDATE`** so you have
   `UPDATE/DATA.BIN`, `UPDATE/CAMFWV.bin`, `UPDATE/FWUPD.TXT`.
3. Insert the card and power on. The camera updates and restarts.
4. Delete the `UPDATE` folder afterwards so it does not reflash on every boot.

### 3. Connect

The camera appears as a USB network device. The host gets an address on
`172.27.192.0/24`; the camera is always `.51`.

```sh
adb connect 172.27.192.51:5555
adb shell
```

## What actually changes

Exactly one file is added to the rootfs:

```
/etc/init.d/S99adbtcp      (mode 0755, 1433 bytes)
```

and one directory entry is written by the repack step (the file itself). No
binary is patched, no library replaced, no config edited, no kernel or DTB
touched.

`S99adbtcp` does three things:

- inserts an `ACCEPT` for tcp/5555 ahead of the chain-terminating `REJECT`
  (in `SMARTY`, `WLAN`, and `INPUT`);
- starts `adbd` under `setsid` with `PROP_ro.secure=0`,
  `PROP_ro.adb.secure=0`, `PROP_service.adb.tcp.port=5555`;
- retries if `adbd` exits.

Because `gpUsb` is untouched, the camera keeps its normal MTP + NCM gadget and
the GoPro app keeps working.

## Uninstall

Flash a stock GoPro Labs `02.32.70` update, or over ADB:

```sh
adb shell 'mount -o remount,rw / && rm /etc/init.d/S99adbtcp'
```

The camera is then back to stock behaviour on the next boot.

## Security

This is a **development** build:

- `adbd` runs as **root** with authentication disabled (`ro.adb.secure=0`).
- It listens on all interfaces, so anyone who can reach the camera's network —
  the USB link, and the Wi-Fi AP if the `WLAN` rule is in place — gets a root
  shell.

Do not leave this image on a camera you use around untrusted networks, and do
not treat the `WLAN` rule as safe for everyday use.

## Layout

```
README.md               this file
docs/FINDINGS.md        reverse-engineering notes: offsets, decompiled logic
docs/FLASH-FORMAT.md    DATA.bin / CAMFWV.bin structure and validation
scripts/S99adbtcp       the init script that is added to the rootfs
tools/carve-rootfs.py   extract the ext4 rootfs from DATA.bin
tools/repack.py         splice a rootfs back in and fix the CAMFWV CRC
tools/build-update.sh   carve + inject + repack, end to end
```

## Disclaimer

Unofficial, unaffiliated with GoPro. Flashing modified firmware to a camera can
brick it and will almost certainly void the warranty. This image only changes
userspace and is CRC-valid, but you are still installing software the vendor did
not ship — you accept that risk. Keep a stock `UPDATE` folder on hand: the SD
update path works even when USB does not.

Tested on one HERO11 Black (`02.32.70`). Nothing here is validated against other
models or firmware versions, and the binary addresses in `docs/FINDINGS.md` will
move between releases.

## Prior art and scope

The firmware update path on this camera is **CRC32 only — it is not signed**.
`nover.txt` in the update folder is an undocumented switch that skips
`DATA.bin` validation entirely. None of that is required here: this project
keeps the stock version string and recomputes the CRC honestly, so the camera
accepts the image as a normal same-version update.

Everything was established by static analysis of the shipped firmware plus
on-device verification; see `docs/FINDINGS.md` for the method, including how to
run camera binaries on a host under `qemu-aarch64` to observe their real
syscalls.
