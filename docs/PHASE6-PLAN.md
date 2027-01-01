# Phase 6 Plan - Battery charge limit

Add a Battery page with a slider for the maximum battery charge. Target version:
0.2.0.

**Status, 2027-01-01:** built and installed on the MacBookPro13,2. Ticked items
below have been checked; the rest are still open.

## What we know (MacBookPro13,2, 2026-12-31)

- The Mac's power controller (SMC) has a charge limit, the one-byte key `BCLM`.
  Ubuntu's `applesmc` driver cannot write it, and there is no
  `charge_control_end_threshold` file.
- A small C program that talks to the SMC ports works. With the limit at 90, the
  battery charged from 86% to 89.8% and stopped: status `Full`, current 0, charger
  connected.
- The related key `BFCL` (charging light) cannot be read on this model. Do not use
  it.
- The limit does not drain a battery that is already above it.
- sysfs `capacity` is a share of the design capacity here (it read 87 when the
  battery was at 89.8%). Use `charge_now / charge_full`.
- The limit survives a full shutdown.
- Reported by others, not yet checked here: the limit applies in macOS, and is
  cleared by an SMC reset.

Source to start from: `steps/7-battery/mbp-charge-limit.c` in
macbookpro13-2-ubuntu, a modified copy of
[jtbrough/macbook-charge-limit](https://github.com/jtbrough/macbook-charge-limit)
(MIT). Background: `docs/battery.md` in the same repository.

## Design decisions

- **The SMC is the only place the limit is stored.** The slider shows what the SMC
  reports, and the app saves no copy. That avoids a startup service and a saved
  value that disagrees with the real one. Task 6.0 checks that this is enough.
- **Range 50 to 100 in steps of 5.** 100 means no limit. Below 50 has little
  benefit and leaves too little charge. The helper enforces the range too.
- **No password.** Changing the limit is harmless and easy to undo, like the
  brightness setting, so it goes through `t1-repair`, not `t1-repair-admin`. The
  consequence is that any program in the user's session could change it, but only
  within 50 to 100.
- **Its own page.** It is not a Touch Bar setting, and it must work even when the
  Touch Bar or T1Bridge does not.

## Tasks

### 6.0 Check that the limit survives (before writing code)

Needs the user and the real Mac. Set a limit, then read it back:

- [ ] after a restart
- [x] after a full shutdown (2027-01-01: about three minutes off, on the charger.
      The limit was still 80, with nothing setting it at startup, so no startup
      service was added.)
- [ ] after a sleep of several minutes with the lid closed
- [ ] also confirm that charging stops at the limit during sleep on the charger

If a restart or shutdown clears it, save the value in
`/var/lib/t1-touchbar-settings/charge-limit` and reapply it with a oneshot unit, as
`t1-touchbar-brightness.service` does for brightness. Otherwise add no service.

### 6.1 `data/smc-charge-limit.c`

Copy the program, with these changes:

- Keep the full MIT notice and Jordan Brough's copyright in the file.
- Commands: `read` and `set <50-100>`. Print only the number on success.
- Take an exclusive `flock` on a file in `/run`, so two copies never talk to the
  SMC at once.
- Try a failed read or write up to three times, with a short pause. The kernel's
  `applesmc` driver uses the same ports and does not know about our lock, so a
  clash is possible.
- Keep the read-back check after a write, the timeouts and the Apple check.

### 6.2 `data/t1-repair`

- `battery` returns `{"supported": bool, "limit": int or null}`.
- `battery-limit <n>` checks that `n` is a whole number from 50 to 100, runs
  `smc-charge-limit set`, and returns the value read back.
- Neither command goes in `ADMIN_COMMANDS`.
- `supported` is true only for the T1 models: MacBookPro13,2, 13,3, 14,2 and 14,3.
  On anything else, do not touch the ports.
- Look for the program only beside `t1-repair` and in the repository's `builddir`.
  Do not copy `find_fp3gen`'s wider search, which includes home folders.
- Update the docstring and the usage text.

### 6.3 `t1touchbar/pages/battery.py`

A `BatteryPage(Page)` with one group:

- **Battery** row: the current charge, and one sentence on what is happening. Read
  from `/sys/class/power_supply` without root, finding the battery by its `type`.
- **Maximum charge** row: a `Gtk.Scale` with marks at 50, 80 and 100, the value
  beside it, and the subtitle "A lower limit helps the battery last longer if your
  Mac is usually plugged in."

Put the sentence in a plain function, `describe(percent, status, on_charger,
limit)`, so it can be tested without a window:

| Situation | Text |
|---|---|
| On battery | "On battery." |
| Charging, below the limit | "Charging. It will stop at 80%." |
| Stopped at the limit (within 2 points) | "Charging stopped at your limit." |
| More than 2 points above the limit, on the charger | "Above your limit. It will stay there until you unplug the charger." |
| Limit is 100 | "Charging." or "Fully charged." |

Slider behaviour:

- Snap to steps of 5 while dragging.
- Save about half a second after the last change, not at every step of a drag.
  If the value changes during a save, save the newest one afterwards. Save a
  pending change when the window closes.
- Setting the slider from code must not count as a change (`_loading`, as on the
  Touch Bar page).
- After a failed save, go back to the value the SMC reports.
- Show an existing value as it is, even if it is not a step of 5 or is below 50.
  Change it only when the user moves the slider.
- Remove the scale's scroll controller, so scrolling the page with the trackpad
  cannot change the limit by accident.
- Keep it disabled until the first read succeeds. If the model is not supported,
  say so and hide the slider.
- Read the SMC only when the app opens, on "Check again" and after a change. Never
  poll it.

### 6.4 `window.py` and `common.py`

- Add the page to the sidebar as "Battery", with `battery-symbolic` (check that
  Yaru has it). The page names are written out in three places; replace them with
  one list and a loop.
- The "T1Bridge isn't installed" notice must not appear on this page, so it
  overrides `set_installed`.
- `EXPLANATIONS` words its timeout message for Touch ID. Add battery entries above
  it: "The charge limit couldn't be changed. Try again."

### 6.5 Build and package

- `meson.build`: build and install `smc-charge-limit` beside `fp3gen`, install
  `battery.py`, and set the version to 0.2.0.
- Ship the MIT notice in `/usr/share/doc/t1-touchbar-settings/copyright`.
- Update the package description and the policy's description text. Leave the
  polkit rules file alone: it is a conffile, and it needs no change.
- `build-deb.sh` empties `dist/`, so build in a scratch copy to keep older
  packages.

### 6.6 README

- Describe the Battery page and credit macbook-charge-limit.
- **Removing the app does not remove the limit**, because the Mac stores it. Say to
  set the slider to 100 first.
- An SMC reset puts the limit back to 100.
- Use either this slider or step 7 of macbookpro13-2-ubuntu, not both: that step's
  service would set its own value again at each start. Add the same note, and a
  pointer to this app, to that repository's `docs/battery.md` once 0.2.0 is out.

## Tests

Without hardware:

- [x] Helper, with the program mocked: accepts 50, 80 and 100; refuses 49, 101,
      "80.5", "-1", "abc" and nothing; refuses an unsupported model without running
      the program; reports a failed write as an error.
- [x] `describe()` for every row of the table, including exactly at the limit.
- [x] `smc-charge-limit` refuses bad arguments before opening the ports.
- [ ] Headless UI run with the helper stubbed: loading saves nothing, one drag
      saves once, a failure restores the old value, scrolling changes nothing.
      Look at screenshots of the normal, unsupported and error states.
- [x] The existing tests still pass.

On the Mac, with the user:

- [x] The slider opens at the value already set.
- [ ] Move it to 80. No password is asked for, and the value is still there after
      reopening the app.
- [x] Drain below 80, plug in, and check that charging stops near 80. (From 75% it
      stopped at 79.7%, with a current of 0.)
- [ ] Set it to 100 and check that charging resumes.
- [ ] Touch Bar, Touch ID and the fans still behave normally, and
      `journalctl -k -g applesmc` shows no new errors.

## Risks

- **Clashes with the kernel driver.** The lock covers only our own program. A clash
  should cause one failed read or write, on either side, which the retries and the
  read-back check are there to catch. Keeping SMC access rare makes it unlikely.
- **Only the 13,2 has been tested.** The 14,3 is reported to work with the same key
  through another driver. 13,3 and 14,2 are unknown.
- **A future Ubuntu kernel may support this itself.** Patches have been submitted.
  Once `charge_control_end_threshold` exists, the helper should use that file
  instead of the ports, or the page should go if GNOME Settings offers the same
  control. Not part of this phase.

## Order

6.0 first, because it decides whether a startup service is needed. Then 6.1 and
6.2, with a command-line check on the Mac, before the page (6.3, 6.4), packaging
(6.5) and README (6.6). Commit and release after the checks on the Mac pass.
