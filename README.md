# t1-touchbar-settings

GTK4/libadwaita settings app for the Apple T1 iBridge stack (Touch ID +
Touch Bar) on Ubuntu, for MacBookPro13,x / 14,x / 15,x machines running
[T1Bridge](https://github.com/standardagents/t1bridge) 0.1.12 (the
nonderbe/t1bridge-ubuntu packaging).

Stock Ubuntu fprintd does not claim the T1 iBridge (05ac:8600) on these
machines; T1Bridge provides the driver, the fingerprint broker
(`t1-touchid-auth`), the Touch Bar renderer (`t1-touchbar-hw`), and the
catacomb storage under `/var/lib/t1bridge/touch-id/`. This app is the
settings + repair surface for that stack.

## Install

The T1Bridge stack itself comes first (see
`/mnt/shared/ubuntu-setup/touch-id/` and the `t1bridge-touchid-ubuntu`
runbook). Then:

```sh
sudo apt install ./t1-touchbar-settings_0.1.2_amd64.deb
```

Requires python3-gi, GTK4 + libadwaita GIRs, and fprintd (all standard
on a GNOME desktop). The repair actions run as root through polkit: a
shipped rule (`/etc/polkit-1/rules.d/49-t1-touchbar-settings.rules`, a
conffile) grants the active local session user passwordless execution of
the installed `t1-repair` helper, which covers status, mirror sync,
diagnostics, brightness and service restarts. Anything that erases or
overwrites Touch ID data or changes system files goes through
`t1-repair-admin` and always asks for a password, as do copies run from the
source folder.

## Pages

### Fingerprints

- Enrolled fingers via fprintd D-Bus (`ListEnrolledFingers`), enroll via
  a modal dialog (name the finger, watch EnrollStatus, cancel), delete
  via `DeleteEnrolledFinger`, which removes the finger from both the T1
  chip and the fprintd mirror.
- Every failure surfaces: banner + raw D-Bus error (method, error name,
  message) + a persistent last-operation line. No silent failures.
- **Repair & diagnostics** (polkit-gated):
  - Stack state: chip identities (broker C_LIST) vs fprintd mirror files
    vs fprintd's D-Bus view, with explicit SPLIT-BRAIN and
    missing-template flags.
  - Sync mirror: regenerate the FP3 mirror blobs from the active catacomb
    generation (fixes "sudo silently skips the fingerprint prompt").
  - Per-generation: Make active / Restore keybag. Last resort: these copy
    files from one generation over the active one, and generations are
    matched sets, so mixing them can break Touch ID. Both ask first and
    save a backup in `/var/lib/t1bridge/touch-id/t1-repair-backups`. On the
    command line they need `--confirm`.
  - Wipe & re-enroll: escape hatch for the LoadMaster 0x8002 state. Also
    moves the fprintd mirror aside.
  - Diagnostics toggle: T1BRIDGE_DIAGNOSTICS=1 for the broker.
  - Auto-sync option (GSettings `auto-sync-mirror`): on startup, sync the
    mirror automatically when it is missing while the chip has identities.

### Touch Bar

- Service health: touchbar-t1, t1-touchbar-hw, t1bridge-import,
  t1-touchid-auth, fprintd - with activation-aware annotations (the
  broker and fprintd idle-exit by design; an inactive t1-touchbar-hw
  means a blank bar).
- Boot health: verdict from the current boot's journal (dev-dri-touchbar
  timeouts, ordering cycles) + a check that touchbar-t1.service carries
  the ordering-cycle fix.
- Device checks: /dev/dri/touchbar, iBridge USB configuration (2 = ok,
  0 = lost the usbmuxd race), backlight inventory.
- Brightness: keyboard backlight level, display backlight (acpi_video0)
  with an ambiguity warning when appletb_backlight is registered
  alongside it (that combination silently disables the display-brightness
  slot unless the renderer binary is patched), and a working slider.
- Recovery actions: run touchbar-t1-setup (idempotent bring-up), restart
  t1-touchbar-hw, switch the iBridge to config 2, install/repair the
  usbmuxd udev shadow rule, remove the legacy tiny-dfr renderer.

## Failure modes covered

| Symptom | Cause | Fix |
|---|---|---|
| sudo skips fingerprint prompt entirely | fprintd mirror missing | Sync mirror |
| sudo flashes then password | empty chip keybag / policy wiped | Wipe & re-enroll |
| verify works, master reload fails (LoadMaster 0x8002) | pre-reprogram keybag blob | Wipe & re-enroll |
| GNOME Settings shows no fingerprints but sudo works | chip/mirror split-brain | Sync mirror |
| Touch Bar blank at boot | usbmuxd config-zeroing race | udev shadow rule + config-2 switch |
| Touch Bar blank after suspend/renderer loss | t1-touchbar-hw dead | Restart t1-touchbar-hw |
| ~90s boot stall | touchbar-t1 ordering cycle | unit-file check + fix |

## Tests

`/usr/bin/python3 -m unittest discover tests` (uses a temporary fake store).

## Build from source

```sh
meson setup builddir && meson compile -C builddir
meson install -C builddir            # dev install (~/.local with --prefix)
packaging/build-deb.sh               # dist/t1-touchbar-settings_<ver>_amd64.deb
```

Dev run: `GSETTINGS_SCHEMA_DIR=$PWD/data /usr/bin/python3 -m t1touchbar`
from the repo root (use /usr/bin/python3 - the Hermes/venv python lacks
gi).

## Links

- T1Bridge stack: https://github.com/standardagents/t1bridge
- Ubuntu packaging: https://github.com/nonderbe/t1bridge-ubuntu
- Setup runbook: /mnt/shared/ubuntu-setup/touch-id/ (and the
  t1bridge-touchid-ubuntu skill)