# Phase 2 Plan - Fingerprints Page (read + enroll + delete)

Replace the Fingerprints stub with real fprintd integration. Hard rule for
this phase: **no silent failures**. Every D-Bus call, subprocess, and signal
is wrapped; every error reaches the user with the raw message, and every
operation logs its full trace.

## fprintd API surface (verified names)

- Bus name: `net.reactivated.Fprint` (NOT org.freedesktop.fprintd)
- Object: `/net/reactivated/Fprint/Manager`, method `GetDevices` ->
  `o` device paths; device object `/net/reactivated/Fprint/Device/0`
- Device methods: `ListEnrolledFingers(s username)` -> `as` (finger codes
  like `right-index-finger`), `Claim`, `Release`, `Enroll(s username,
  s finger)`, `Cancel`, `DeleteEnrolledFinger(s username, s finger)`
- Device signals: `EnrollStatus(s)` (progress strings during enroll),
  `VerifyStatus(s)` (not needed this phase)
- Device properties: `DeviceName`, `SupportedFingers(as)`, `Enrolling(b)`,
  `Verifying(b)`
- fprintd is dbus-activated and exits ~30s after its last client; "no owner"
  is normal idle, and the first call may block on activation - use generous
  call timeouts (10s+) and one retry on activation failure.

## New module: t1touchbar/fprintd.py

Thin synchronous wrapper (worker threads call it; no async plumbing):

- `get_device()` -> device path or raises FprintdError with context
- `list_fingers(username)` -> list[str]
- `enroll(username, finger, status_cb)` -> claim, Enroll, pump EnrollStatus
  via signal connection (installed from the worker thread, marshalled with
  GLib.idle_add), wait for completion, Release in finally
- `delete_finger(username, finger)`
- `cancel()` -> Cancel (wired to a Cancel button)
- Every method logs: `fprintd: <method>(<args>) -> <result or error>` to
  stderr AND to `~/.cache/t1-touchbar-settings/fprintd.log` (append, with
  timestamps), so post-mortems never depend on what the UI showed.

Custom `FprintdError(Exception)` carrying: method name, GLib.Error message
verbatim, and the raw D-Bus error name (e.g. `org.freedesktop.fprintd.NoSuchDevice`,
`org.gtk.gio.DBusError` timeout). The UI shows all three parts.

## Username / finger constants

- Username: `GLib.Environment.get_user_name()` (matches the logged-in user
  the Settings panel uses; fprintd stores per-user).
- Finger picker rows built from the device's `SupportedFingers` property,
  falling back to the canonical set (left/right thumb/index/middle/ring/
  pinky) if the property query fails - the fallback failure is itself shown.

## UI (Fingerprints page)

Layout top to bottom:

1. **Adw.Banner** (dismissable, error color) for page-level errors: device
   missing, ListEnrolledFingers failed, fprintd unreachable. Banner text =
   one-line summary; a "Details" expander below carries the full raw error.
2. **Enrolled fingers group**: one row per enrolled finger (icon, finger
   name, Delete button). Empty state: "No fingerprints enrolled".
3. **Enroll group**: finger chooser (dropdown from SupportedFingers) +
   "Enroll finger" button.
4. **Enroll progress**: while enrolling, the enroll button becomes a
   progress area fed by EnrollStatus strings ("Move your finger", etc.) +
   Cancel button.
5. **Last operation line**: persistent one-line status ("Enrolled
   right-index-finger at 14:32", "Delete failed: <error>") so the result of
   the previous action is never lost when a banner is dismissed.

## Error matrix - every case, explicit handling

| Case | Detection | User-visible result |
|---|---|---|
| fprintd not installed | D-Bus name absent AND activation fails | Banner: "fprintd not reachable - is it installed?"; page degrades to read-only |
| fprintd idle (no owner) | NameHasOwner false | NOT an error; first call activates; if activation times out, retry once, then banner |
| D-Bus call timeout | Gio call timeout | Banner + last-op line with method name and "timed out after Ns" |
| Device missing (GetDevices empty / Device/0 gone) | GetDevices -> [] | Banner: "No fingerprint device. T1 chip not claimed - run stack diagnostics (Phase 3)" |
| NoSuchDevice on enroll | D-Bus error name | Banner with raw error name + message verbatim; hint: T1 driver not claiming 05ac:8600 |
| Device busy (Claim fails) | Claim error | Banner: "Device busy - another app (e.g. a sudo prompt or GNOME Settings) is holding it; retry in a few seconds" + Retry button |
| enroll-unknown-error (keybag bootstrap) | fprintd-enroll/Enroll failure string | Banner: "Keybag not bootstrapped. Restart t1-touchid-auth and retry" + button that runs the restart via polkit action (stub: pkexec systemctl restart until Phase 3) |
| No finger on sensor | EnrollStatus stalls / capture timeout error | Banner: "No finger detected - place a finger on the sensor and retry" (the classic silent T1 failure) |
| Enroll timeout (fprintd internal) | EnrollStatus end + error | Raw error shown |
| Finger already enrolled | ListEnrolledFingers contains it before enroll | Pre-empt: chooser disables enrolled fingers with "(enrolled)" suffix; if Enroll still errors, raw message shown |
| Max fingers reached | Enroll error | Raw message verbatim |
| "name owner changed during operation" (fprintd restarted mid-op, e.g. by sync-mirror.sh) | D-Bus error | Banner: "fprintd restarted mid-operation - retry"; Retry button re-runs the same op |
| Delete: NoEnrolledPrints | D-Bus error | Banner raw; row list refreshes from a fresh ListEnrolledFingers |
| Delete succeeds but mirror/chip split | after Delete | Last-op line: "Deleted from fprintd mirror. The T1 chip identity survives - GUI delete does not erase the chip (known T1Bridge behavior)" |
| ListEnrolledFingers returns malformed blobs (FP3 crash-loop territory) | D-Bus error or hang->timeout | Banner with raw error + hint that mirror files may be corrupt (Phase 3 sync-mirror fixes) |
| fprintd-enroll subprocess fallback nonzero exit | exit code + stderr | Last-op line with exit code and full stderr |
| Cancel pressed | user action | Cancel() called; result of Cancel itself checked and shown if it fails |
| Release fails after op | Release error | Logged always; shown in last-op line as a non-fatal warning (operation itself succeeded) |

## Subprocess fallback

If the D-Bus Enroll path proves flaky in testing, fall back to running
`fprintd-enroll -f <finger>` as the current user, capturing stdout+stderr
verbatim for the last-op line. D-Bus stays primary (needed for live status).

## Tasks

### 2.1 fprintd.py wrapper + logging
Module with the methods above, FprintdError, file+stderr logging. Unit-test
by hand: list fingers as the logged-in user on this machine (expect the
enrolled right-index finger once the mirror is synced - if the mirror is
missing, ListEnrolledFingers returns empty and that empty result is itself
surfaced, not hidden).

### 2.2 Device + enrolled list UI
GetDevices/Device/0 resolution, ListEnrolledFingers rows, empty state,
banner wiring. Refresh button (same as Re-check) re-reads the list.

### 2.3 Enroll flow
Chooser from SupportedFingers (with fallback), Enroll + EnrollStatus
progress, Cancel button, keybag-bootstrap hint with pkexec restart,
no-finger-on-sensor message. Verify against real hardware: enroll a second
finger, watch the progress strings.

### 2.4 Delete flow
Per-row Delete with confirmation (Adw.AlertDialog - deletes are
destructive), NoEnrolledPrints handling, split-brain note in last-op line.
Verify: delete the test finger, confirm sudo auth still works via the chip
identity (the mirror file is gone but pam_fprintd reads the mirror - so
actually verify ListEnrolledFingers is empty after and document that sudo
now falls through to password until re-sync; this is exactly the Phase 3
mirror case, surface it as such).

### 2.5 Error-matrix pass
Walk the table above top to bottom on the real machine, forcing each case
where possible (kill fprintd mid-enroll for the owner-changed case, unplug
nothing - T1 is internal, so device-missing is simulated by stopping
t1-touchid-auth). Every row must produce a visible, accurate message. Fix
anything that renders as a generic "Something went wrong".

### 2.6 Exit criteria verification
- Enroll a finger from the GUI; `fprintd-list <user>` agrees.
- Delete it from the GUI; list agrees; split-brain note shown.
- Force at least three error cases (fprintd stopped, no finger on sensor,
  busy device) and screenshot each distinct message.
- fprintd.log contains a full trace of every operation performed.

## Constraints carried forward

- enroll/verify need physical finger contact while running - the UI must
  say so before starting, not just after a timeout.
- Never run anything that restarts fprintd while an operation is in flight.
- All fprintd work happens as the logged-in user; no polkit/root in Phase 2
  except the keybag-restart helper (pkexec).