"""Touch ID troubleshooting, and the root helper behind it.

All root work goes through the t1-repair helper via pkexec. The polkit
rule (data/49-t1-touchbar-settings.rules) grants the active local session
user com.klass.t1touchbar.repair without a password prompt. ADMIN_COMMANDS
go through t1-repair-admin, which always asks for a password.

Failures are always shown on the page, with the raw output under
"Technical details".
"""

import json
import os
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar import names, prefs

DIAG_CONF = "/etc/t1bridge/diagnostics.conf"


# Keep in step with ADMIN_COMMANDS in data/t1-repair.
ADMIN_COMMANDS = ("wipe", "fix-active-meta", "restore-keybag",
                  "tb-udev-fix", "tb-tinydfr-remove")


class RepairError(Exception):
    """pkexec/helper failure: carries exit code + raw output."""

    def __init__(self, cmd, exit_code, stdout, stderr):
        self.cmd = cmd
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        detail = stderr.strip() or stdout.strip() or "(no output)"
        super().__init__(f"t1-repair {cmd} exited {exit_code}: {detail}")


def _candidate_helpers():
    """Repo dev run: <repo>/data/t1-repair. Installed: <libdir>/t1-touchbar-settings/t1-repair
    where libdir is meson's (possibly multiarch, e.g. lib/x86_64-linux-gnu).
    Derived from this module's location:
    <prefix>/lib[/multiarch]/pythonX.Y/site-packages/t1touchbar/repair.py."""
    import glob
    import sysconfig
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    # repo layout: <repo>/t1touchbar/repair.py -> <repo>/data/t1-repair
    candidates.append(os.path.join(here, os.pardir, "data", "t1-repair"))
    # installed: walk up from site-packages/t1touchbar to the lib dir(s)
    lib = os.path.dirname(os.path.dirname(here))  # <prefix>/lib
    candidates.append(os.path.join(lib, "t1-touchbar-settings", "t1-repair"))
    multiarch = sysconfig.get_config_var("multiarchsuffix")
    if multiarch:
        candidates.append(
            os.path.join(lib, multiarch, "t1-touchbar-settings", "t1-repair"))
    # last resort: any t1-touchbar-settings dir under lib trees
    for base in ("/usr/local/lib", "/usr/lib", lib, os.path.expanduser("~/.local/lib")):
        candidates.extend(glob.glob(os.path.join(base, "**", "t1-touchbar-settings", "t1-repair"),
                                    recursive=True))
    return candidates


def helper_path():
    for cand in _candidate_helpers():
        cand = os.path.normpath(cand)
        if os.access(cand, os.X_OK):
            return cand
    raise RepairError(
        "path", 127, "",
        "t1-repair helper not found or not executable. Searched: "
        + ", ".join(os.path.normpath(c) for c in _candidate_helpers()),
    )


def run_repair(*args, timeout=90):
    """Run the helper as root via pkexec. Returns parsed JSON stdout."""
    helper = helper_path()
    if args[0] in ADMIN_COMMANDS:
        timeout = 600  # includes the time spent at the password prompt
        # A source checkout has one helper, which asks for a password anyway.
        if os.access(helper + "-admin", os.X_OK):
            helper += "-admin"
    proc = subprocess.run(
        ["pkexec", helper, *args],
        capture_output=True, text=True, timeout=timeout,
    )
    if proc.returncode != 0:
        raise RepairError(" ".join(args), proc.returncode, proc.stdout, proc.stderr)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise RepairError(
            " ".join(args), proc.returncode, proc.stdout,
            f"helper output was not JSON: {e}",
        )


def run_async(args, on_done):
    """Run a helper command off the main thread, then on_done(result, err)."""
    def finish(result, err):
        on_done(result, err)
        return False

    def worker():
        try:
            result, err = run_repair(*args), None
        except RepairError as e:
            result, err = None, e
        except Exception as e:  # pkexec missing, timeout, etc.
            result, err = None, RepairError(" ".join(args), -1, "", str(e))
        GLib.idle_add(finish, result, err)

    threading.Thread(target=worker, daemon=True).start()


# The key relay can fail once or twice at startup and then recover.
RELAY_RETRIES = 3


def check(status):
    """(message, list_needs_repair) for a t1-repair status dict."""
    chip = status.get("chip") or {}
    if chip.get("error"):
        return ("The Touch ID chip isn't responding. Turn the Mac fully off, "
                "then on again.", False)
    # Before the list checks: nothing below helps while the chip refuses its key.
    relay = status.get("relay") or {}
    if (relay.get("active") == "failed"
            or (relay.get("active") == "activating"
                and relay.get("restarts", 0) >= RELAY_RETRIES)):
        return ("Touch ID has stopped working. Restart the Mac. If that "
                "doesn't help, turn it fully off, then on again. You don't "
                "need to remove your fingerprints.", False)
    if relay.get("active") == "activating":
        return ("Touch ID is starting. Select Check again at the top in a "
                "minute.", False)
    chip_fingers = {i["finger"] for i in chip.get("identities", [])}
    listed = set()
    for f in (status.get("mirror") or {}).get("files", []):
        try:
            listed.add(int(f["name"], 16) if f.get("fp3_valid") else f["name"])
        except ValueError:
            listed.add(f["name"])
    if not chip_fingers and not listed:
        return "No fingerprints added yet.", False
    if chip_fingers != listed:
        if not chip_fingers:
            return ("Ubuntu lists a fingerprint that the Touch ID chip "
                    "doesn't have. Delete it above, then add it again.", False)
        return ("Ubuntu's fingerprint list doesn't match the Touch ID chip. "
                "Repair the list below.", True)
    for g in status.get("generations", []):
        if (os.path.basename(g["dir"]) == status.get("active")
                and g.get("no_template")):
            return ("Your saved fingerprint data is empty. Delete your "
                    "fingerprints above, then add them again.", False)
    return "No problems found.", False


class RepairGroup(Adw.PreferencesGroup):
    """Troubleshooting rows on the Fingerprints page."""

    def __init__(self, page):
        super().__init__(title="Troubleshooting")
        self.page = page
        self._auto_sync_checked = False
        self._loading_switch = False

        self.state_row = Adw.ActionRow(title="Touch ID status",
                                       subtitle="Checking…")
        self.add(self.state_row)

        # Only shown when the list and the chip disagree.
        self.sync_row = Adw.ActionRow(
            title="Repair the fingerprint list",
            subtitle="Rebuilds the list from the Touch ID chip. Your "
                     "fingerprints are kept.")
        self.sync_btn = Gtk.Button(label="Repair", valign=Gtk.Align.CENTER)
        self.sync_btn.connect("clicked", self._on_sync)
        self.sync_row.add_suffix(self.sync_btn)
        self.sync_row.set_visible(False)
        self.add(self.sync_row)

        self.wipe_row = Adw.ActionRow(
            title="Start over",
            subtitle="Removes all fingerprints so you can add them again. Use "
                     "this if adding or using a finger keeps failing.")
        self.wipe_btn = Gtk.Button(label="Start Over…",
                                   valign=Gtk.Align.CENTER)
        self.wipe_btn.add_css_class("destructive-action")
        self.wipe_btn.connect("clicked", self._on_wipe)
        self.wipe_row.add_suffix(self.wipe_btn)
        self.add(self.wipe_row)

        self.diag_row = Adw.SwitchRow(
            title="Detailed logging",
            subtitle="Records extra Touch ID details in the system log to "
                     "help find a problem. Normally off.")
        self.diag_row.connect("notify::active", self._on_diag)
        self.add(self.diag_row)
        self._load_switch()

        self.refresh()

    # ---- status -----------------------------------------------------------

    def refresh(self):
        run_async(("status",), self._status_done)

    def _status_done(self, status, err):
        if err:
            self.state_row.set_subtitle("Couldn't check.")
            self.page.show_error(err)
            return
        message, repair_list = check(status)
        self.state_row.set_subtitle(message)
        self.sync_row.set_visible(repair_list)
        self._load_switch()
        if not self._auto_sync_checked:
            self._auto_sync_checked = True
            settings = prefs.get_settings()
            if (repair_list and settings is not None
                    and settings.get_boolean("auto-sync-mirror")):
                self._on_sync(None)

    def _load_switch(self):
        try:
            with open(DIAG_CONF) as f:
                on = f.read().startswith("T1BRIDGE_DIAGNOSTICS=1")
        except OSError:
            on = False
        # Showing the state must not count as the user flipping the switch:
        # that would restart the Touch ID service.
        self._loading_switch = True
        self.diag_row.set_active(on)
        self._loading_switch = False

    # ---- actions ----------------------------------------------------------

    def _busy(self, busy):
        for widget in (self.sync_btn, self.wipe_btn, self.diag_row):
            widget.set_sensitive(not busy)
        self.page.set_busy(busy)

    def _run(self, args, done_text, on_ok=None):
        """These all restart the Touch ID services."""
        if self.page.enrolling:
            self.page.show_message("Finish adding your fingerprint first.")
            self._load_switch()
            return
        self.page.clear_error()
        self._busy(True)

        def done(_result, err):
            self._busy(False)
            if err:
                self.page.show_error(err)
            else:
                if on_ok:
                    on_ok()
                self.page.show_message(done_text)
            self.page.refresh()

        run_async(args, done)

    def _on_sync(self, _btn):
        self._run(("sync-mirror",), "Fingerprint list repaired.")

    def _on_diag(self, switch, _param):
        if self._loading_switch:
            return
        on = switch.get_active()
        self._run(("diag", "on" if on else "off"),
                  f"Detailed logging turned {'on' if on else 'off'}.")

    def _on_wipe(self, _btn):
        dialog = Adw.AlertDialog(
            heading="Remove all fingerprints?",
            body="Touch ID will stop working until you add a finger again. "
                 "Your password still works, and you'll need it to continue. "
                 "A copy of the old data is kept.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("wipe", "Remove All")
        dialog.set_response_appearance(
            "wipe", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_wipe_response)
        dialog.present(self.page.get_root())

    def _on_wipe_response(self, _dialog, response):
        if response == "wipe":
            self._run(("wipe",),
                      "All fingerprints removed. Add one to use Touch ID again.",
                      on_ok=names.clear)
