# Phase 5 Plan - Packaging + Polish

Release v0.1.0 as a .deb mirroring the t1bridge-ubuntu local-deb model,
plus the polish items the app accumulated across Phases 1-4.

## Current state (verified 2026-12-31)

- Repo: meson builds the python package + fp3gen; `meson install` puts
  python in <prefix>/lib/python3.14/site-packages/t1touchbar, helper +
  fp3gen in <prefix>/lib/x86_64-linux-gnu/t1-touchbar-settings, gschema +
  desktop + polkit action in <prefix>/share. Dev install lives in
  ~/.local; system paths for the .deb.
- data/com.klass.t1touchbar.desktop: Exec=/usr/bin/python3 -m t1touchbar
  (works once the package is in dist-packages), Icon=
  input-touchpad-symbolic (system icon - fine, no custom icon needed).
- data/com.klass.t1touchbar.policy: allow_active=auth_admin_keep with a
  stale org.freedesktop.policykit.exec.path annotation pointing at
  /usr/bin/t1bridge. The actual pkexec gating lives in the rules file;
  the annotation is decorative - fix or drop it.
- data/com.klass.t1touchbar.gschema.xml: two keys marked "Phase 3
  action, key reserved" that Phase 3 never wired (auto-sync-mirror,
  diagnostics-enabled). The diag switch reads/writes
  /etc/t1bridge/diagnostics.conf directly.
- No README yet.
- t1bridge-ubuntu source not in ~/src (cleared); conventions taken from
  the skill: local .debs installed via apt/dpkg, stock .debs kept for
  revert, no PPA.

## Tasks

### 5.1 GSettings wiring (or removal)
Decide per key, then make the schema honest:
- `diagnostics-enabled`: make it the app-side source of truth for the
  broker diag switch - the switch reads the GSettings key at load and
  writes it on toggle; the helper's `diag on|off` stays the mechanism
  that touches /etc/t1bridge/diagnostics.conf. If the key and the conf
  ever disagree, the conf wins (it's what the broker reads) and the
  switch re-syncs from it.
- `auto-sync-mirror`: implement or delete. Proposal: implement - on
  app start, if the fprintd mirror is missing/empty while the chip has
  identities (the "sudo silently skips prompt" state), run sync-mirror
  via pkexec (passwordless via the polkit rule) and note it in the
  Fingerprints page last-operation line. Default off.
- Remove the "(Phase 3 action, key reserved)" wording either way.

### 5.2 polkit policy cleanup
- Drop or correct the stale exec.path annotation (helper is
  /usr/lib/t1-touchbar-settings/t1-repair on the .deb install path).
- Keep allow_active=auth_admin_keep as the action default; the shipped
  rules file downgrades it to YES for the active local session user.

### 5.3 .deb build script
`packaging/build-deb.sh` in the repo:
- meson build + `DESTDIR=<root> meson install --prefix=/usr`
- Assemble DEBIAN/: control (Package t1-touchbar-settings, Version from
  meson project version, Architecture amd64, Depends: python3,
  python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, libglib2.0-bin,
  policykit-1, fprintd; Recommends: none - the T1 stack debs are local
  and versioned separately), postinst (glib-compile-schemas
  /usr/share/glib-2.0/schemas; nothing else - polkit rules and udev
  files are picked up on their own), postrm (compile schemas back).
- Install layout on the .deb:
  - /usr/lib/python3/dist-packages/t1touchbar{,/pages}
  - /usr/lib/t1-touchbar-settings/{t1-repair,fp3gen} (plain lib, not
    multiarch - the helper resolves either)
  - /usr/share/glib-2.0/schemas/com.klass.t1touchbar.gschema.xml
  - /usr/share/applications/com.klass.t1touchbar.desktop
  - /usr/share/polkit-1/actions/com.klass.t1touchbar.policy
  - /etc/polkit-1/rules.d/49-t1-touchbar-settings.rules (confflag so
    local edits survive upgrades)
- dpkg-deb --build into dist/, named
  t1-touchbar-settings_<ver>_amd64.deb.
- Helper path resolution: installed layout uses /usr/lib (non-multiarch)
  - repair.py's candidate list already globs /usr/lib/*/t1-touchbar-
  settings and plain /usr/lib; verify both resolve.

### 5.4 README.md
What it is (settings app for the T1Bridge stack on MacBookPro13,x/14,x/
15,x), screenshot placeholder, stack detection explainer, page-by-page
tour (Fingerprints: list/enroll/delete + repair group; Touch Bar:
service health/device checks/brightness/recovery), polkit model (local
session user, passwordless), install (apt install ./...deb; the T1
stack itself from the t1bridge-ubuntu procedure), failure-mode matrix
the repair actions target (no-flash sudo, split-brain, empty keybag,
LoadMaster 0x8002, blank bar, usbmuxd race), link to
/mnt/shared/ubuntu-setup/touch-id + the t1bridge-touchid-ubuntu skill.

### 5.5 Test matrix on this machine (MacBookPro13,2)
- Clean install: remove the ~/.local dev install (python package,
  helper, fp3gen, schemas), `sudo apt install ./dist/...deb`, launch
  from the desktop entry (or Exec line), both pages render, detection
  runs, pkexec repair actions work passwordless from the system paths.
- Enrolled state: right-index listed, chip/mirror/fprintd agree.
- Mirror-wiped state: sudo rm the mirror file -> Fingerprints page
  shows mirror missing + SPLIT-BRAIN flag -> Sync now restores it ->
  sudo prompts with fingerprint again (verify with a real sudo after;
  agent terminal's SUDO_ASKPASS bypasses fingerprint PAM, test from a
  real tty or accept password fallback proof via fprintd-list).
- Empty-keybag state: this machine's generations are all LTFC stubs -
  the page's "keybag EMPTY" flag is the live test; no chip surgery
  needed.
- Upgrade path: install the deb twice (version bump to 0.1.1 in a
  scratch build) - confflag rules file untouched, schemas recompiled.
- Cold boot after everything: sudo fingerprint auth + Touch Bar render.

### 5.6 Release
- Bump meson version to 0.1.0, build the deb, tag v0.1.0 in git, push
  tag + repo to GitHub (repo already public).
- Copy the deb to /mnt/shared/ubuntu-setup/touch-id/ per the deliverable
  convention (alongside the stack debs), with a one-line README note.

## Exit criteria

- `sudo apt install ./t1-touchbar-settings_0.1.0_amd64.deb` on this
  machine yields a working app launched from the desktop entry, with
  both pages functional and repair actions passwordless.
- Mirror-wiped -> Sync -> sudo-fingerprint-prompt cycle verified.
- v0.1.0 tagged, deb in /mnt/shared/ubuntu-setup/touch-id/.

## Constraints carried forward

- The T1 stack debs stay separate (t1bridge-ubuntu model); our deb must
  not Depend on exact stack versions - Recommends nothing, detect at
  runtime instead.
- polkit rules ship as a conffile in /etc, not /usr/share, so user
  tweaks survive.
- fprintd idle-exit, finger-contact requirement, cold-boot-only USB
  config: same constraints as Phases 1-4.
- GDM/lock-screen fingerprint stays off and unadvertised.