# Reverse-engineering notes

Everything below was derived from the shipped `02.32.70` Labs image and confirmed
on hardware. Addresses are for the specific binaries in that image and will move
between firmware versions.

## Method

- Firmware sections parsed from `DATA.bin`; rootfs is a plain ext4 image (see
  `FLASH-FORMAT.md`).
- Native analysis with Ghidra (via the REA MCP provider) on the aarch64 ELF
  binaries: `usr/bin/adbd`, `usr/local/gopro/bin/gpUsb`,
  `usr/local/gopro/bin/gpMtpServer`, `sbin/finit`.
- Behavioural confirmation on the host with `qemu-aarch64-static -L <rootfs>`.
  `-strace` is the key tool: it shows the exact syscall a camera binary dies on
  without needing a shell on the device.
- Final confirmation over the resulting shell.

## Init chain

Kernel command line: `init=/sbin/finit root=/dev/ipcublk rootwait ro`.

`/sbin/finit` is a small custom binary, not BusyBox `init`. It loads
`/etc/early-modules` and then execs `/etc/init.d/rc.local`.

`rc.local` loops the glob `/etc/init.d/S??*` in alphabetical order and runs each
with the argument `start`:

```sh
for i in /etc/init.d/S??* ; do
  [ ! -f "$i" ] && continue
  case "$i" in
    *.sh) ( trap - INT QUIT TSTP; set start; . $i ) ;;   # sourced
    *)    if [ -x "$i" ]; then $i start; else halt -n -f -i; fi ;;
  esac
done
```

Two consequences:

- A hook must be named `S??something` and be executable, or the system halts.
- The `/etc/rcS.d`, `/etc/rc2.d` and `/etc/rc5.d` directories exist and are
  populated only with stock sysvinit links (`networking`, `dbus-1`, ...). The
  GoPro `S40`/`S50`/`S60`/`S70`/`S75`/`S76`/`S77` scripts are **not** linked
  there and are reached only through `rc.local`.

Children of `rc.local` do not reliably survive it exiting; long-running
processes must move to a new session with `setsid`.

## adbd

`/usr/bin/adbd`, a glibc Linux port (links `libbsd.so.0`, `libcrypto.so.1.0.2`,
not bionic). Never started by stock firmware.

### Properties

`property_get(name, out, default)` decompiles to:

```c
memcpy(buf, "PROP_", 5);
memcpy(buf + 5, name, strlen(name) + 1);
local_8 = getenv(buf);
if (!local_8) local_8 = "";
if (!*local_8 && default) strcpy(out, default);
```

The property name keeps its dots verbatim. The environment variable is therefore
`PROP_ro.adb.secure`, not `PROP_ro_adb_secure`. Shells cannot assign names
containing dots; use `env`.

### Defaults and startup path

- `ro.secure` default is `"1"` → `should_drop_privileges()` returns 1 → the
  process does `prctl(PR_CAPBSET_DROP)`, `setgid(2000)`, `setuid(2000)` and
  skips the `*smartsocket*` listener. Setting `PROP_ro.secure=0` keeps root and
  takes the `*smartsocket*` path, which needs a writable `/dev/socket`.
- `ro.adb.secure` default is `"0"` → no host-key authentication, even with no
  environment at all.
- USB transport is only initialised if `/dev/android_adb` or
  `/dev/usb-ffs/adb/ep0` exists. Otherwise `local_4 = 0`.
- Port selection, verbatim:

```c
property_get("service.adb.tcp.port", buf, "");
if (!buf[0]) property_get("persist.adb.tcp.port", buf, "");
if (sscanf(buf, "%d", &port) == 1 && port > 0) start_tcp(port);
else if (!have_usb_transport) start_tcp(0x15b3);   /* 5555 */
```

So with no properties and no FunctionFS gadget, adbd listens on **5555**.

The listener binds `INADDR_ANY`:

```c
sa.sin_family = AF_INET;
sa.sin_port   = htons(port);
sa.sin_addr.s_addr = htonl(0);      /* 0.0.0.0 */
```

## The firewall

`/etc/init.d/S70gopro` runs `iptables-restore < /usr/local/gopro/scripts/iptrules`.
The filter table:

```
-A INPUT -i usb0 -g SMARTY
-A SMARTY -p tcp --dport 80    -j ACCEPT
-A SMARTY -p tcp --dport 8080  -j ACCEPT
-A SMARTY -p udp --dport 8554  -j ACCEPT
-A SMARTY -p udp --dport 67    -j ACCEPT
-A SMARTY -p udp --dport 68    -j ACCEPT
-A SMARTY -p tcp --dport 8081  -j ACCEPT
-A SMARTY -j REJECT --reject-with icmp-port-unreachable
```

Because the chain ends in `REJECT`, a rule must be inserted **before** it
(`-I SMARTY 1 ...`), not appended. The reject is ICMP port-unreachable, which
`connect()` reports as `ECONNREFUSED` — this is why a listening adbd looks dead.

`iptables` is `/usr/sbin/iptables` → `xtables-multi` (legacy), the same backend
`iptables-restore` uses.

## gpUsb USB classes

`gpUsb` changes USB personality from a one-byte class through
`usb_class_change(byte *class, int len)`, which accepts `len == 1` and
`class < 9`. `usb_configfs_create_class(class)` maps:

| class | configfs functions created |
|-------|----------------------------|
| 0 | `mtp.usb0` |
| 2 | `acm.usb0` |
| 5 | `ffs.adb` |
| 6 | `ncm.usb0` + `mtp.usb0` |
| 7 | `ncm.usb0` |
| 8 | `acm.GS0` |

Class 5 is the stock ADB path and it is **broken by ordering**: the function
`usb_configfs_create_class(5)` creates `ffs.adb` *and writes the UDC* before
control returns, and only afterwards does the caller run
`/bin/sh /usr/bin/adb_script.sh` to mount FunctionFS and start `adbd`.
FunctionFS will not bind without a daemon already holding `ep0`, so the bind
fails and the UDC is left unbound — the camera then presents no USB device at
all, only charging. Attempting to pre-create `ffs.adb` from an init script is
equally fragile and produced the same result.

The TCP path avoids the gadget entirely and is therefore the safe route.

Kernel support is present (`CONFIG_USB_CONFIGFS_F_FS=y`, `CONFIG_USB_F_FS=y`,
`CONFIG_USB_CONFIGFS=y`), so this is a sequencing problem, not a missing driver.

## Test harness for camera binaries

```sh
qemu-aarch64-static -L rootfs rootfs/usr/bin/adbd            # run
qemu-aarch64-static -strace -L rootfs rootfs/usr/bin/adbd    # trace syscalls
```

Unprivileged calls fail on the host where they succeed on the camera
(`setgroups`, `setgid`, `setuid`, `prctl(PR_CAPBSET_DROP)`). To keep observing,
patch a **throwaway copy**: replace the `bl` to the call with `mov w0, #0`
(`00 00 80 52`) and nop the `bl exit` guards (`1f 20 03 d5`). Never flash a
patched binary.

With that, `adbd` binds `0.0.0.0:5555` on the host and the behaviour matches the
device.

## Useful device facts

- Camera IP on the NCM link: `172.27.192.51`; host lands on `.52`/`.53`.
- HTTP API: `http://172.27.192.51:8080/gp/gpControl/...`; also on port 80.
- Port 8081 accepts TCP and stays silent.
- USB ID `2672:0059`; three interfaces (CDC NCM, CDC Data, MTP).
- Root filesystem is `/dev/ipcublk` ext4, mounted `ro` at boot, remountable
  `rw`; `/tmp/fuse_d` (the SD) and `/tmp/fuse_b` are `ipcufs` and writable.
