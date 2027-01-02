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

Install T1Bridge first, for example with
[macbookpro13-2-ubuntu](https://github.com/KlassyCoder/macbookpro13-2-ubuntu).
Then:

```sh
sudo apt install ./t1-touchbar-settings_0.2.2_amd64.deb
```

Requires python3-gi, GTK4 + libadwaita GIRs, and fprintd (all standard
on a GNOME desktop). The repair actions run as root through polkit: a
shipped rule (`/etc/polkit-1/rules.d/49-t1-touchbar-settings.rules`, a
conffile) grants the active local session user passwordless execution of
the installed `t1-repair` helper, which covers status, mirror sync,
diagnostics and service restarts. Anything that erases or
overwrites Touch ID data or changes system files goes through
`t1-repair-admin` and always asks for a password, as do copies run from the
source folder.

## Pages

Each page says whether anything is wrong and offers a fix. Errors are
explained in plain words, with the raw output under "Technical details".

### Fingerprints

- Add, rename and delete fingerprints. Names are free text and kept by this
  app; fprintd and GNOME Settings show their own fixed finger names.
- T1Bridge allows three fingerprints and refuses a finger it already
  recognises.
- Deleting removes the fingerprint from both the T1 chip and Ubuntu's list.
- **Touch ID status** also reports when the chip stops accepting its key
  (`t1bridge-keybag.service` keeps failing). Restarting the Mac clears it.
- **Repair the fingerprint list** appears only when Ubuntu's list and the chip
  disagree. It rebuilds the list from the chip.
- **Start over** removes all fingerprints, for when adding or using a finger
  keeps failing. The old data is kept as `catacombs.broken.<time>`.
- **Detailed logging** sets `T1BRIDGE_DIAGNOSTICS=1`. Read the result with
  `journalctl -u t1-touchid-auth`.

### Touch Bar

- **Brightness** sets the Touch Bar backlight to full or dim. It is saved in
  `/var/lib/t1-touchbar-settings/brightness` and applied at startup by
  `t1-touchbar-brightness.service`.
- **Restart** restarts `t1-touchbar-hw`. **Set up again** runs
  `touchbar-t1-setup`.
- Two fixes appear only when needed: the udev rule that stops usbmuxd from
  blanking the bar at startup, and removal of the old tiny-dfr program.

### Battery

- **Maximum charge** stops charging at 50 to 100%. 100 means no limit. It does
  not drain a battery that is already above the limit.
- The limit is stored in the Mac's power controller (SMC), not by this app.
  **Removing the app does not remove the limit**, so set it to 100 first. An SMC
  reset should put it back to 100. It was still set after a full shutdown on the
  tested Mac.
- Use either this slider or the service from step 7 of macbookpro13-2-ubuntu,
  not both. That service sets its own value at every start.
- Offered on MacBookPro13,2, 13,3, 14,2 and 14,3. Only the 13,2 has been tested.
- The program that talks to the SMC is based on
  [macbook-charge-limit](https://github.com/jtbrough/macbook-charge-limit) by
  Jordan Brough (MIT).

## Command line

`t1-repair` has a few extra commands for experts. Run
`sudo /usr/lib/t1-touchbar-settings/t1-repair status` for the full state.
`fix-active-meta` and `restore-keybag` copy files between T1Bridge's saved
snapshots and can break Touch ID, so they need `--confirm` and save a backup
first. They are deliberately not in the app.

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
- Setup and troubleshooting: https://github.com/KlassyCoder/macbookpro13-2-ubuntu

## License

MIT; see [LICENSE](LICENSE). `data/smc-charge-limit.c` is based on
macbook-charge-limit, copyright Jordan Brough, also MIT. Its notice is in the
file.
