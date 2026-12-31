# Phase 3 Plan - Fingerprint Repair + Diagnostics (polkit)

The repair page: everything that needs root, behind one polkit action, with
the chip-vs-mirror split-brain made visible. Test bed is this machine, which
has a real `catacombs.broken` generation from the 2026-12-26 recovery - use
it, don't just simulate.

## Root access mechanism

- polkit action `com.klass.t1touchbar.repair` (stub already in
  data/com.klass.t1touchbar.policy) + a shipped rule
  `/usr/share/polkit-1/rules.d/49-t1-touchbar-settings.rules` granting
  `yes` to `actb.get_local_user()` (active local session user) for this
  action only.
- A root helper script shipped with the app:
  `/usr/lib/t1-touchbar-settings/t1-repair`, invoked via
  `pkexec /usr/lib/t1-touchbar-settings/t1-repair <cmd> [args...]`.
  Subcommands (JSON output on stdout, exit code nonzero on failure):
  - `status` - full state dump (below)
  - `sync-mirror [user]` - run the stack's scripts/sync-mirror.sh
  - `fix-active-meta <generation-dir>` - copy identities.meta over the
    active generation's
  - `restore-keybag <generation-dir>` - copy master.raw + user.raw over the
    active generation's, restart t1-touchid-auth + fprintd
  - `wipe` - move catacombs aside, mkdir fresh catacombs (700), restart
    t1-touchid-auth
  - `t1list` - broker C_LIST query (below)
  - `diag on|off` - toggle T1BRIDGE_DIAGNOSTICS=1 in
    /etc/t1bridge/diagnostics.conf, restart t1-touchid-auth
- Every pkexec call: capture stdout+stderr+exit code; nonzero exit or
  unparseable JSON = error surfaced verbatim in the UI banner. No pkexec
  password prompt expected after the rule lands, but if auth_admin fires
  the UI must show why (polkit log line).

## State model (t1-repair status)

Read as root, return JSON:

- `catacombs_root`: /var/lib/t1bridge/touch-id/catacombs exists?
- `active`: contents of catacombs/active (generation dir name)
- `generations`: list of pair-*/ dirs, each with:
  - `identities`: parsed from identities.meta (magic T1IM, ver, count,
    reserved, ulen, user; then count x [16B id hex + finger byte])
  - `master_size` / `user_size`: bytes
  - `empty_keybag`: master.raw is the ~152B LTFC stub (magic check +
    size < 1KB heuristic) vs real template (~9.8KB)
  - `orphaned`: generation has identities but `active` points elsewhere
- `mirror`: /var/lib/fprint/<user>/t1bridge/0/ - list files, each with
  size + FP3 validity (starts with "FP3", GVariant-parseable, type field
  == 1 not 0). Mirror missing/empty = the "sudo silently skips prompt"
  state; chip identities present but mirror empty = split-brain.
- `chip_identities`: from t1list (below), for the side-by-side view.
- `fprintd_identities`: ListEnrolledFingers for the user (already have).
- `broker`: t1-touchid-auth active? fprintd active?

## Broker C_LIST (t1list)

- Socket: /run/t1bridge/fingerprint.sock, root:t1bridge, srw-------.
- Packet: b"T1FP" + ver 0x01 + cmd + 3 zero bytes + len BE16.
  C_OPEN=0x02 (silent), C_LIST=0x03; response 0x83: count, ulen, user,
  then count x [16B id + finger byte].
- Implementation: the stack ships scripts/t1list.c - compile it in the
  helper at install time (cc -o /usr/lib/t1-touchbar-settings/t1list) or
  ship a tiny C file in the repo and build via meson. Run as root via the
  helper. If compile fails at install, the chip view shows the compiler
  error verbatim.

## UI (Fingerprints page, below the existing sections)

New "Repair & diagnostics" group, rows gated on the polkit action:

1. **State summary** (unprivileged read of what status returns; the
   unprivileged parts render immediately, root parts after the first
   status call): chip identities vs mirror vs fprintd view, three columns
   or three rows - the split-brain visible at a glance.
2. **Sync mirror** button: runs `sync-mirror`. Guard: refuse (with a
   message) while an enroll/verify is in flight - fprintd restart kills
   it. After success, re-run status.
3. **Orphaned generations**: listed with identity counts; "Make active"
   per generation (fix-active-meta), plus the reverse fix when `active`
   points at an empty generation: "Copy identities from <gen>".
4. **Keybag**: shows empty-keybag detection per generation; "Restore
   keybag from <gen>" (restore-keybag). Warning text: this reprograms the
   chip's SKS state; verify + sudo afterwards to prove persistence.
5. **Wipe & re-enroll**: destructive-styled button, confirmation dialog
   explaining the LoadMaster 0x8002 scenario (verify works via live
   short-circuit but any master-reload path fails), moves catacombs to
   catacombs.broken.<timestamp>, fresh enroll after.
6. **Diagnostics toggle**: switch row; on = write T1BRIDGE_DIAGNOSTICS=1,
   restart broker; show a "Open journal" button (journalctl
   --grep '^t1bridge-diagnostic ' -f in a terminal via
   gtk.show_uri gnome-terminal -- or a built-in tail view).
7. **t1list raw view**: expander with the raw broker output.

Every action: spinner on the row, result (or raw pkexec stderr) in the
banner + last-operation line, status re-read after. Same no-silent-
failures rule as Phase 2.

## Tasks

### 3.1 polkit + helper plumbing
Rule file, t1-repair script (status/sync-mirror/wipe/diag/t1list
dispatch), pkexec wiring from a test button. Verify: local user gets no
prompt; `pkexec t1-repair status` returns parseable JSON.

### 3.2 Status model + split-brain view
Identities.meta parser (T1IM), LTFC stub detection, FP3 mirror validity
check, three-way view (chip / mirror / fprintd). Verify against this
machine's live catacombs + catacombs.broken.

### 3.3 Mirror sync action
sync-mirror button with in-flight guard; success re-reads status. Verify:
delete the mirror file `7` by hand (root), confirm the UI shows the
missing-mirror state and sudo falls through to password, one-click restore,
sudo prompts again.

### 3.4 Orphaned generation actions
fix-active-meta + copy-identities-over. Verify against catacombs.broken:
point active at the empty/broken generation, watch the UI flag it, fix it.

### 3.5 Keybag restore
restore-keybag from a generation with a real master.raw. Verify the
Restore(NoEnrolledFingerprints) broker state is gone: no-finger verify
fails at UserReadback/PolicyReadbackMismatch instead (template loaded).

### 3.6 Wipe & re-enroll
Confirmation dialog, timestamped catacombs.broken, fresh enroll flow
hands off to the Phase 2 dialog. Verify: t1list shows count=0 after wipe,
enroll rebuilds user 501 + policy + template, sync-mirror populates the
mirror.

### 3.7 Diagnostics toggle + t1list view
Toggle writes the conf and restarts the broker; verify a diagnostic line
appears in the journal after a verify attempt. t1list expander shows live
chip identities.

### 3.8 Error matrix
- pkexec denied (rule removed) -> polkit error verbatim
- t1-repair nonzero exit -> stderr verbatim in banner
- corrupt identities.meta (bad magic) -> parser error shown, not crash
- sync-mirror during active enroll -> refused with message
- fprintd down -> status still renders chip side, mirror side shows the
  fprintd error

### 3.9 Exit criteria
- All of 3.3-3.7 exercised against real state on this machine (including
  catacombs.broken), each verified with t1bridge status / fprintd-list /
  sudo fingerprint auth afterwards.
- Cold boot persistence check after any keybag/wipe operation.

## Constraints carried forward

- sync-mirror restarts fprintd - never while an auth is in flight.
- GUI delete only unlinks the mirror; chip identity survives (say so).
- Cold boot (not reboot) for any t1-switch-adjacent operation.
- GDM/lock-screen fingerprint stays off; don't advertise it.
- Empty-generation commits happen on reboot/import/failed-enroll - the
  status view must re-read on every window focus, not cache.