# Phase 4 Plan - Touch Bar Page

Service health, device/brightness checks, and recovery actions for the
T1Bridge-rendered Touch Bar. Test bed is this machine's live stack, which
already carries the hard-won fixes from the December bring-up (ordering
cycle, usbmuxd race, appletb_backlight ambiguity) - the page's job is to
show those fixes are in place AND to detect their absence on a fresh or
regressed machine.

## Live state on this machine (verified 2026-12-31)

- touchbar-t1.service: active; unit file carries the ordering-cycle fix
  (DefaultDependencies=no, WantedBy=sysinit.target, Before=sockets.target
  basic.target t1-touchbar-hw.socket t1-touchbar-hw.service)
- t1-touchbar-hw.service: active
- t1bridge-import.service: inactive (oneshot, completed - NOT an error)
- t1-touchid-auth.service: inactive (dead), **socket-activated**
  (TriggeredBy: t1-touchid-auth.socket + t1bridge-fingerprint.socket),
  exits when idle - NOT an error. fprintd likewise dbus-activated.
- /dev/dri/touchbar -> card1 (present)
- iBridge 1-3 bConfigurationValue = 2 (correct; 0 = usbmuxd race won)
- /sys/class/backlight: acpi_video0 (max 90) + appletb_backlight (max 2)
  -> the ambiguous-backlight case IS present: display-brightness slot is
  silently disabled unless the installed t1-touchbar-hw binary carries the
  appletb_backlight filter patch. Keyboard backlight: spi::kbd_backlight
  present (discovered separately from /sys/class/leds, unaffected).
- /etc/udev/rules.d/39-usbmuxd.rules shadow rule: present
- tiny-dfr: unit gone, service inactive - legacy renderer already cleaned
- /usr/local/bin/touchbar-t1-setup: present (idempotent bring-up)

## Detection rules (the nuances that matter)

- **Socket-activated units**: t1-touchid-auth (+ its sockets) and fprintd
  are inactive-when-idle by design. Never render them red for that. Show
  "socket-activated (idle)" and only flag failed/error states. Distinguish
  via `systemctl show -p TriggeredBy` / unit file presence of a .socket.
- **Oneshot units**: t1bridge-import inactive (dead) after completing is
  normal; flag only failed.
- **Ordering-cycle regression**: read touchbar-t1.service unit metadata
  (`systemctl cat` or show dropins); if DefaultDependencies != no or
  WantedBy contains multi-user.target instead of sysinit.target, flag it -
  that's the exact config that produced the 90s dev-dri-touchbar stall and
  the blank-bar dependency failure.
- **Boot stall check**: current boot's journal for "Expecting device
  dev-dri-touchbar.device" / "ordering cycle" / touchbar-t1 timeout.
  Verdict row: "boot clean" vs the exact failure found.
- **usbmuxd race**: bConfigurationValue == 0 means the usbmuxd rule zeroed
  it and touchbar-t1 hasn't re-switched (or the shadow rule is missing).
  Check /etc/udev/rules.d/39-usbmuxd.rules exists AND contains
  `usbmuxd_ibridge_end` GOTO before the /lib copy's config-zeroing rule.
- **Ambiguous backlight**: both acpi_video0 (or intel_backlight) and
  appletb_backlight in /sys/class/backlight -> display brightness slot
  disabled unless the binary is patched. We can't read the binary's patch
  state portably; surface the condition + the fix (patch discover_in() in
  crates/t1-platform/src/system_brightness.rs to exclude appletb_backlight,
  rebuild `cargo build --release -p t1-touchbar-hw --features service`,
  swap binary, restart t1-touchbar-hw). Keyboard backlight presence is
  independent (leds class) - show both facts.

## UI (Touch Bar page)

1. **Service health** group: one row per unit (touchbar-t1,
   t1-touchbar-hw, t1bridge-import, t1-touchid-auth, fprintd) with state +
   the socket-activated/oneshot annotation; Refresh button; boot-stall
   verdict row underneath.
2. **Device checks** group: /dev/dri/touchbar (present + target), iBridge
   config value (2 ok / 0 raced / 1 stock), appletb_backlight presence.
3. **Brightness** group: keyboard backlight row (present + level),
   display backlight row with the ambiguity warning when both devices are
   present; level display from sysfs; polkit-gated set-level slider for
   acpi_video0 (root write).
4. **Recovery actions** group (reuse com.klass.t1touchbar.repair polkit
   action + pkexec helper):
   - "Run touchbar-t1-setup" (idempotent bring-up; the manual recovery
     command from the blank-bar runbook)
   - "Restart t1-touchbar-hw" (fixes renderer disconnects when the bar is
     blank but sysfs is healthy)
   - "Switch iBridge to config 2" (echo 2 > bConfigurationValue; the
     manual race recovery)
   - usbmuxd shadow rule row: status (missing/stale/present) +
     "Install/repair rule" button (write the shipped shadow file +
     udevadm control --reload + udevadm trigger for the device)
5. **Legacy renderer** group: tiny-dfr detection (unit file present?
   crash-looping via systemctl status?). If present: "Disable + remove"
   button (disable, rm unit + /usr/local/bin/tiny-dfr, keep
   touchbar-t1.service). If absent: "Already clean" row.
6. Same error-surfacing discipline as Phases 2/3: banner + raw pkexec
   output + last-operation line; no silent failures.

## Helper plumbing

Extend data/t1-repair with a `touchbar` subcommand (root, JSON):
services (with TriggeredBy + unit-file checks), devices (dri symlink,
bConfigurationValue for the 05ac:8600 device - find it by scanning
/sys/bus/usb/devices for idVendor 05ac idProduct 8600 rather than
hardcoding 1-3), backlight inventory + levels, usbmuxd rule status,
tiny-dfr status, boot journal grep. Recovery verbs: `tb-setup`,
`tb-restart-hw`, `tb-config2`, `tb-udev-fix`, `tb-tinydfr-remove`,
`tb-brightness <level>`.

## Tasks

### 4.1 t1-repair touchbar subcommand
All the reads above in one JSON call + the recovery verbs. Verify against
this machine's live state (values in the "Live state" section above).

### 4.2 Service health + boot verdict UI
Rows render with correct annotations (socket-activated broker NOT red,
oneshot import NOT red). Verify: temporarily `systemctl stop
t1-touchbar-hw` -> row goes failed/inactive-with-context, bar blanks;
restart via the Recovery button; bar comes back.

### 4.3 Device + brightness UI
Config-2 detection, dri symlink, backlight ambiguity warning present on
this machine (both devices exist). Slider sets acpi_video0 brightness via
helper; verify level changes in sysfs and on the physical bar if visible.

### 4.4 Recovery actions
Run touchbar-t1-setup + restart-hw + config2 through pkexec; verify each
leaves the stack healthy (t1bridge status all-ready, bar rendering).
usbmuxd rule: verify the shipped shadow matches what's installed; test
"repair" by moving the current /etc rule aside, watching the UI flag
"stale/missing", reinstalling.

### 4.5 tiny-dfr cleanup
Detection says "already clean" on this machine. Verify the removal path
by planting a dummy /etc/systemd/system/tiny-dfr.service, watching it
flag, removing it via the button.

### 4.6 Boot stall verdict
Journal grep renders "boot clean" now. Verify detection by grepping a
known-bad boot's journal (journalctl --list-boots; the December stalls are
in older boots if retained) - at minimum unit-test the grep logic.

### 4.7 Error matrix + exit criteria
- pkexec helper failure -> raw stderr in banner (same as Phase 3)
- iBridge absent (stack not installed) -> "stack not installed" state
  with setup docs pointer (existing update_detection path)
- Exit criteria: blank the Touch Bar live (stop t1-touchbar-hw + unbind),
  recover entirely from the GUI, bar renders again; confirm the recovery
  didn't introduce a 90s stall marker in the journal; brightness slider
  works end-to-end.

## Constraints carried forward

- Cold boot (full shutdown) for anything t1-switch-adjacent; the config-2
  sysfs write is the live-race recovery only.
- touchbar-t1-setup is idempotent - safe to run repeatedly.
- Keep tiny-dfr removal surgical: unit + binary only, never touch
  touchbar-t1.service (t1-switch.sh revert falls back to it).
- appletb_backlight max is 2, acpi_video0 max is 90 - don't mix scales in
  the slider.
- The broker/fprintd idle-exit is normal; the app must not offer to
  "fix" it.