# Phase 1 Plan - Scaffold

Goal: a runnable `t1-touchbar-settings` app skeleton on the T1 machine that
detects the T1Bridge stack and renders the two stub pages. No repair actions
yet (Phase 3), no real fingerprint logic beyond presence detection.

## Environment prerequisites (verified 2026-12-31)

- meson + ninja: installed
- libadwaita-1 + gir1.2-adw-1 (1.9.1): installed
- python3-gi: MISSING - install `python3-gi` (and `python3-gi-cairo` if
  needed) before anything runs. System python is 3.14.9.
- GTK4: present via libadwaita deps; confirm `gir1.2-gtk-4.0`.

## Repo layout

```
t1-touchbar-settings/
  meson.build                  # top-level: python module + data install
  data/
    com.klass.t1touchbar.gschema.xml
    com.klass.t1touchbar.policy          # polkit action stub, Phase 3 fills it
    com.klass.t1touchbar.desktop
    icons/ (placeholder for v0.1)
  t1touchbar/
    __init__.py
    application.py              # Adw.Application, window, nav
    window.py                   # Adw.ApplicationWindow + Adw.Leaflet/sidebar
    pages/
      fingerprints.py           # stub page
      touchbar.py               # stub page
    detection.py                # stack detection (below)
    prefs.py                    # GSettings wrapper
  docs/PHASES.md
```

Install layout (meson): python package to `/lib/t1-touchbar-settings/`,
gschema compiled to `/usr/share/glib-2.0/schemas/`, desktop file to
`/usr/share/applications/`, polkit policy to `/usr/share/polkit-1/actions/`.
Dev run via `meson setup builddir && meson compile -C builddir &&
meson install` or directly `python3 t1touchbar/application.py` with
GSETTINGS_SCHEMA_DIR pointed at the uncompiled schema.

## Tasks

### 1.1 Install python deps
`sudo apt install python3-gi` (+ gir1.2-gtk-4.0 if absent). Verify:
`python3 -c "import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1')"`
exits 0.

### 1.2 GSettings schema
`com.klass.t1touchbar` with initial keys:
- `auto-sync-mirror` (boolean, default false) - Phase 3 uses it
- `diagnostics-enabled` (boolean, default false) - Phase 3
Nothing else yet. Compile + `gsettings set com.klass.t1touchbar ...` round-trip.

### 1.3 Application skeleton
- Adw.Application id `com.klass.t1touchbar`, activates single window
- Adw.ApplicationWindow, Adw.Leaflet (sidebar mode on wide, stack on narrow):
  Fingerprints / Touch Bar pages + AboutPage
- Pages are Adw.PreferencesPage stubs with one row each ("Stack detection"
  status row for now)
- Desktop file + gschema + polkit stub installed via meson

### 1.4 Stack detection (detection.py)
Pure-read probes, no root, each returns present/version/state + a human
string. Surfed in the UI as a status list:

1. iBridge hardware: USB vendor:product 05ac:8600 present
   (`lsusb -d 05ac:8600` or scan /sys/bus/usb/devices/*/idVendor+idProduct).
   Also read bConfigurationValue; note config 1 vs 2 (config 2 = T1Bridge
   active).
2. T1Bridge stack installed: `t1bridge` binary exists; `t1bridge status`
   requires root - Phase 1 only checks binary presence + version
   (`t1bridge --version` or dpkg t1bridge-ubuntu).
3. systemd units exist: `systemctl list-unit-files` grep for
   touchbar-t1.service, t1-touchbar-hw.service, t1-touchid-auth.service,
   t1bridge-import.service. Report active/inactive/missing. `is-active`
   works unprivileged.
4. fprintd reachable: D-Bus name `net.reactivated.Fprint` (NOT
   org.freedesktop.fprintd). Use Gio.DBus; do NOT call ListEnrolledFingers
   yet (Phase 2). Name presence is enough.
5. Catacomb store: /var/lib/t1bridge/touch-id/catacombs/ exists (readable
   as user? dir is likely root-700 - if unreadable, report "present,
   root-only" and defer to polkit in Phase 3).

Detection runs on a background thread at startup (D-Bus/lsusb are fast but
keep the UI responsive), refreshable via a "Re-check" button.

### 1.5 Not-installed state
When probes 1-3 fail: both pages show an Adw.StatusPage explaining the stack
isn't installed, with the setup procedure reference (the t1bridge-ubuntu
README / skill deliverable at /mnt/shared/ubuntu-setup/). App still opens.

### 1.6 Smoke test on the T1 machine
Run the app on ck-macbook-pro-2016: window opens, sidebar nav works, all
five probes report correctly against the live T1Bridge install (expected:
iBridge present at config 2, t1bridge binary present, units present,
fprintd name reachable or dbus-activatable, catacombs root-only).

## Exit criteria (from PHASES.md)

App runs on the T1 machine, detects T1Bridge presence, two stub pages
render. Plus: `meson install` produces a working .desktop entry.

## Risks / unknowns

- python3-gi on 3.14: confirm PyGObject version supports GTK 4.16+/Adwaita
  1.9 APIs used (Leaflet is stable since Adwaita 1.2, low risk).
- fprintd is dbus-activated: a plain name-has-owner check may return false
  while idle. Use `Gio.DBusProxy.call` with DO_GET or just attempt
  ListEnrolledFingers with a timeout in Phase 2; Phase 1 treats "no owner"
  as reachable-but-idle, not broken.
- Unprivileged `systemctl list-unit-files` works; some unit states may need
  root - don't block on it.
- gschema compile at install time needs `glib-2.0-dev`/`gsettings` schemas
  dir writable only as root - fine for .deb, use GSETTINGS_SCHEMA_DIR for
  dev runs.

## Sequencing

1.1 -> 1.2 -> 1.3 -> 1.4 -> 1.5 -> 1.6 (linear; 1.2 and 1.3 can overlap)