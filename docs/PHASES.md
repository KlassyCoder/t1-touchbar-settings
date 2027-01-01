# t1-touchbar-settings - Project Phases

Settings app for the Apple T1 iBridge stack (Touch ID + Touch Bar) on Ubuntu,
targeting MacBookPro13,x/14,x/15,x T1 machines running the T1Bridge 0.1.12
stack (standardagents/t1bridge + nonderbe/t1bridge-ubuntu).

## Stack

- GTK4 + libadwaita, Python via PyGObject (GNOME 50 native look, fastest path
  for subprocess/D-Bus/file logic)
- fprintd over D-Bus (`net.reactivated.Fprint`, object
  `/net/reactivated/Fprint/Manager`, Device/0) for enrollment
- `t1bridge` CLI + systemd units for Touch Bar and keybag state
- polkit `.policy` for root-only ops (catacomb restore, t1-switch, mirror sync)
- GSettings schema (`com.klass.t1touchbar`) for app preferences; the T1
  stack's own config stays in its own files
- Packaged as .debs, same model as t1bridge-ubuntu

## Phase 1 - Scaffold

- Repo skeleton: `t1touchbar/` Python package, `data/` for schema + polkit
  policy + desktop file, meson build
- GSettings schema with app prefs (e.g. auto-sync-mirror on login)
- Adw.ApplicationWindow with Adw.Leaflet/sidebar: Fingerprints page,
  Touch Bar page, About
- App launches, shows stub pages, detects the stack: is t1bridge installed
  (`t1bridge status` runnable), is the iBridge present (USB 05ac:8600),
  is fprintd responsive
- Graceful "stack not installed" state with link to setup docs

Exit criteria: app runs on the T1 machine, detects T1Bridge presence,
two empty pages render.

## Phase 2 - Fingerprint page (read + enroll)

- List enrolled fingers via fprintd `ListEnrolledFingers` for the current
  user; show Enabled/Disabled/hidden state the same way gnome-control-center
  decides it (device present + count)
- Enroll flow: `fprintd-enroll -f <finger>` in a background thread with
  progress/scan UI; handle enroll-unknown-error (keybag bootstrap) by
  prompting the `t1-touchid-auth` restart retry
- Delete finger via fprintd `DeleteEnrolledFinger`; warn that GUI delete
  only unlinks the fprintd mirror, the T1 chip identity survives
- Live status line: `t1bridge status` summary (rows ready/not)

Exit criteria: enroll + delete a finger from the GUI on real hardware;
sudo fingerprint auth works after.

## Phase 3 - Fingerprint repair + diagnostics (polkit)

- polkit action `com.klass.t1touchbar.repair`, authorized via polkit rules
  for the local session user; every action below runs through it
- Mirror triage: detect missing/empty `/var/lib/fprint/<user>/t1bridge/0/`
  mirror (the "sudo silently skips prompt" case); one-click run of
  `sync-mirror.sh` (regenerates FP3 mirror blobs from the active generation's
  identities.meta, restarts fprintd)
- Catacomb view: show `/var/lib/t1bridge/touch-id/catacombs/active`,
  generation count from identities.meta, orphaned-generation warning
  (active pointing at an empty generation) with copy-old-meta-over action
- Keybag repair: detect empty keybag (master.raw ~152B LTFC stub vs ~9.8KB
  real template); action to restore orphaned generation's master.raw +
  user.raw over the active one and restart t1-touchid-auth + fprintd
- Wipe-and-re-enroll escape hatch for the LoadMaster 0x8002 state: move
  catacombs aside, fresh enroll, sync mirror
- Broker C_LIST query (compile/run t1list as root) to show the chip's
  labeled identities alongside fprintd's view; surface the split-brain
  (chip vs mirror) explicitly
- Diagnostics toggle: set T1BRIDGE_DIAGNOSTICS=1, restart broker, tail
  `journalctl --grep '^t1bridge-diagnostic '` into the app

Exit criteria: reproduce the no-flash sudo failure on the test machine,
fix it from the GUI, verify sudo prompts again after a cold boot.

## Phase 4 - Touch Bar page

- Service health: state of `touchbar-t1.service`, `t1-touchbar-hw.service`,
  `t1bridge-import.service`, `t1-touchid-auth.service`; detect the ordering-
  cycle / 90s dev-dri-touchbar timeout failure mode from unit metadata
- Device checks: `/dev/dri/touchbar` present? iBridge `bConfigurationValue`
  == 2? appletb_backlight in sysfs?
- Brightness slot health: display-brightness vs keyboard-brightness slots;
  flag the ambiguous-backlight case (appletb_backlight alongside the real
  display backlight) that silently disables the display slider
- Recovery actions: `touchbar-t1-setup` (idempotent), restart
  t1-touchbar-hw, manual config-2 switch via sysfs; show the usbmuxd
  udev-rule shadow status and offer to install/repair it
- Legacy renderer cleanup: detect tiny-dfr.service crash-looping, offer
  disable + delete (keeping touchbar-t1.service)

Exit criteria: blank the Touch Bar on the test machine, recover it from the
GUI, confirm boot stays fast (no 90s stall).

## Phase 5 - Packaging + polish

- .deb build mirroring t1bridge-ubuntu conventions (control, postinst that
  installs the GSettings schema + polkit policy, desktop file)
- polkit rule shipped so the local user gets the repair actions without a
  password prompt every time
- README: what it is, stack detection, page-by-page tour, link to the
  T1Bridge setup procedure
- Test matrix on MacBookPro13,2: clean install, enrolled state, mirror-wiped
  state, empty-keybag state
- Release v0.1.0

Exit criteria: `apt install ./t1-touchbar-settings_0.1.0_amd64.deb` on a
fresh T1 machine yields a working app; all repair actions verified against
the failure modes above.

## Phase 6 - Battery charge limit (0.2.0)

- Battery page with a slider for the maximum charge, 50 to 100%
- The limit is stored in the Mac's power controller (SMC), so there is no startup
  service
- Plan, results and remaining checks: [PHASE6-PLAN.md](PHASE6-PLAN.md)

## Known constraints carried through all phases

- fprintd is dbus-activated and exits ~30s idle; "Deactivated successfully"
  is normal, not a crash
- enroll/verify/match need physical finger contact on the sensor while running
- sync-mirror.sh restarts fprintd - never run while a fingerprint auth is
  in flight
- T1 USB config only switches at cold boot; t1-switch actions need a full
  shutdown, not reboot
- GDM/lock-screen fingerprint is deliberately off upstream (Secure Enclave
  hang); don't advertise it
- Hermes/agent sudo quirk: SUDO_ASKPASS injection bypasses fingerprint PAM;
  test auth paths from a real terminal