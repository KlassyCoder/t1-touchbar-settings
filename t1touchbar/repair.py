"""Phase 3: repair + diagnostics behind polkit.

All root work goes through the t1-repair helper via pkexec. The polkit
rule (data/49-t1-touchbar-settings.rules) grants the active local session
user com.klass.t1touchbar.repair without a password prompt. ADMIN_COMMANDS
go through t1-repair-admin, which always asks for a password.

No silent failures: every helper invocation surfaces exit code, stdout
JSON, or raw stderr in the page banner / last-operation line.
"""

import json
import os
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from t1touchbar import prefs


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


def _run_async(busy_target, args, on_done, label):
    """Run a helper command off the main thread; flip the row button."""
    busy_target._set_repair_busy(label, True)

    def worker():
        try:
            result = run_repair(*args)
            GLib_idle(lambda: on_done(result, None))
        except RepairError as e:
            GLib_idle(lambda: on_done(None, e))
        except Exception as e:  # pkexec missing, timeout, etc.
            GLib_idle(lambda: on_done(None, e))
        finally:
            GLib_idle(lambda: busy_target._set_repair_busy(label, False))

    threading.Thread(target=worker, daemon=True).start()


def GLib_idle(fn):
    from gi.repository import GLib
    GLib.idle_add(fn)
    return False


class RepairGroup(Adw.PreferencesGroup):
    """Repair & diagnostics rows for the Fingerprints page."""

    def __init__(self, page):
        super().__init__(title="Repair &amp; diagnostics")
        self.page = page
        self.status = None  # last status JSON
        self._busy = {}  # label -> bool

        # State summary
        self.state_row = Adw.ActionRow()
        self.state_row.set_title("Stack state")
        self.state_row.set_subtitle("not loaded - press Refresh")
        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", self._on_refresh)
        self.state_row.add_suffix(refresh_btn)
        self.add(self.state_row)

        # Split-brain view (chip vs mirror vs fprintd)
        self.split_expander = Adw.ExpanderRow()
        self.split_expander.set_title("Chip vs mirror vs fprintd")
        self.split_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.split_box.set_margin_start(12)
        self.split_box.set_margin_top(6)
        self.split_box.set_margin_bottom(6)
        self.split_expander.add_suffix(self.split_box)
        self.add(self.split_expander)

        # Mirror sync
        self.sync_row = Adw.ActionRow()
        self.sync_row.set_title("Sync mirror")
        self.sync_row.set_subtitle(
            "Rebuild the fprintd mirror from the active catacomb generation. "
            "Restarts fprintd - do not run during a sudo prompt or enrollment."
        )
        self.sync_btn = Gtk.Button(label="Sync now")
        self.sync_btn.connect("clicked", self._on_sync)
        self.sync_row.add_suffix(self.sync_btn)
        self.add(self.sync_row)

        # Generations (dynamic rows added under this group)
        self.gen_group_rows = []
        self.gen_placeholder = Adw.ActionRow()
        self.gen_placeholder.set_title("No catacomb generations found")
        self.add(self.gen_placeholder)

        # Wipe & re-enroll
        self.wipe_row = Adw.ActionRow()
        self.wipe_row.set_title("Wipe &amp; re-enroll")
        self.wipe_row.set_subtitle(
            "Escape hatch for LoadMaster 0x8002 (verify works via live "
            "short-circuit but master reload fails). Moves catacombs aside, "
            "fresh enrollment rebuilds chip + keybag + mirror."
        )
        wipe_btn = Gtk.Button(label="Wipe")
        wipe_btn.add_css_class("destructive-action")
        wipe_btn.connect("clicked", self._on_wipe)
        self.wipe_btn = wipe_btn
        self.wipe_row.add_suffix(wipe_btn)
        self.add(self.wipe_row)

        # Diagnostics toggle
        self.diag_row = Adw.SwitchRow()
        self.diag_row.set_title("Broker diagnostics")
        self.diag_row.set_subtitle(
            "T1BRIDGE_DIAGNOSTICS=1 in /etc/t1bridge/diagnostics.conf; "
            "restarts t1-touchid-auth. Watch with: journalctl -f -u t1-touchid-auth"
        )
        self.diag_row.connect("notify::active", self._on_diag)
        self.add(self.diag_row)
        self._diag_loading = True  # suppress notify from programmatic set

        # Raw broker output
        self.raw_expander = Adw.ExpanderRow()
        self.raw_expander.set_title("Raw broker output (t1list)")
        self.raw_label = Gtk.Label(xalign=0)
        self.raw_label.set_wrap(True)
        self.raw_label.set_selectable(True)
        self.raw_expander.add_suffix(self.raw_label)
        self.add(self.raw_expander)

        self.refresh()

    # ---- busy tracking ----------------------------------------------------

    def _set_repair_busy(self, label, busy):
        self._busy[label] = busy
        btn = {
            "sync-mirror": self.sync_btn,
            "wipe": self.wipe_btn,
        }.get(label)
        if btn:
            btn.set_sensitive(not busy)

    # ---- status -----------------------------------------------------------

    def refresh(self):
        _run_async(self, ("status",), self._status_done, "status")

    def _status_done(self, status, err):
        if err:
            self.page._set_error(err)
            return
        self.status = status
        self._render_status()
        self._render_generations()
        chip = status.get("chip") or {}
        self.raw_label.set_text(json.dumps(chip, indent=1))
        self._diag_row_sync()
        self._maybe_auto_sync()

    def _diag_row_sync(self):
        conf_on = False
        try:
            with open("/etc/t1bridge/diagnostics.conf") as f:
                conf_on = "T1BRIDGE_DIAGNOSTICS=1" in f.read()
        except OSError:
            pass
        # The conf file is the source of truth (the broker reads it); the
        # GSettings key mirrors it. If they disagree, the conf wins.
        # Showing the state must not count as the user flipping the switch:
        # that would restart the broker.
        self._diag_loading = True
        self.diag_row.set_active(conf_on)
        self._diag_loading = False
        settings = prefs.get_settings()
        if settings is not None:
            settings.set_boolean("diagnostics-enabled", conf_on)

    def _maybe_auto_sync(self):
        """auto-sync-mirror GSettings key: on startup, if the fprintd mirror
        is missing/invalid while the chip has identities (the 'sudo silently
        skips the fingerprint prompt' state), regenerate the mirror."""
        if getattr(self, "_auto_sync_done", False):
            return
        self._auto_sync_done = True
        settings = prefs.get_settings()
        if settings is None or not settings.get_boolean("auto-sync-mirror"):
            return
        status = self.status or {}
        chip = status.get("chip") or {}
        mirror = status.get("mirror") or {}
        chip_has = bool(chip.get("identities"))
        mirror_ok = any(f.get("fp3_valid") for f in mirror.get("files", []))
        if chip_has and not mirror_ok:
            self.page._set_last_op(
                "auto-sync-mirror: mirror missing/invalid while the chip "
                "has identities - syncing..."
            )
            _run_async(self, ("sync-mirror",), self._auto_sync_done_cb,
                       "sync-mirror")

    def _auto_sync_done_cb(self, result, err):
        if err:
            self.page._set_error(err)
            return
        self.page._set_last_op(
            f"auto-sync-mirror: synced fingers "
            f"{', '.join(result.get('synced', []))} from "
            f"{result.get('generation')}"
        )
        self.refresh()
        self.page._refresh_fingers()

    def _finger_names(self, identities):
        return ", ".join(i["finger_name"] for i in identities) or "(none)"

    def _render_status(self):
        s = self.status
        chip = s.get("chip") or {}
        mirror = s.get("mirror") or {}
        chip_fingers = {i["finger"] for i in chip.get("identities", [])}
        mirror_fingers = set()
        for f in mirror.get("files", []):
            if f.get("fp3_valid"):
                try:
                    mirror_fingers.add(int(f["name"], 16))
                except ValueError:
                    pass
        chip_names = self._finger_names(chip.get("identities", []))
        mirror_names = ", ".join(
            f["name"] + ("" if f.get("fp3_valid") else " (INVALID)")
            for f in mirror.get("files", [])) or "(empty)"
        no_template = any(
            g.get("no_template") for g in s.get("generations", [])
            if g["dir"].rsplit("/", 1)[-1] == s.get("active"))

        summary = (f"chip: {chip_names} | mirror: {mirror_names} | "
                   f"active: {s.get('active') or '(none)'}")
        if chip_fingers and chip_fingers != mirror_fingers:
            summary += " | SPLIT-BRAIN: chip and mirror disagree"
        if no_template:
            summary += " | no fingerprint template saved - enroll a finger"
        self.state_row.set_subtitle(summary)

        # three-way detail
        child = self.split_box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.split_box.remove(child)
            child = nxt
        for title, text in (
            ("T1 chip (broker C_LIST)", chip_names
             + (f" [error: {chip['error']}]" if chip.get("error") else "")),
            ("fprintd mirror", mirror_names),
            ("fprintd (D-Bus)", ", ".join(self.page.enrolled) or "(none / error)"),
        ):
            row = Adw.ActionRow()
            row.set_title(title)
            row.set_subtitle(text)
            self.split_box.append(row)

    def _render_generations(self):
        for row in self.gen_group_rows:
            self.remove(row)
        self.gen_group_rows = []
        gens = self.status.get("generations", []) if self.status else []
        if not gens:
            self.gen_placeholder.set_visible(True)
            return
        self.gen_placeholder.set_visible(False)
        active = self.status.get("active")
        for gen in gens:
            gdir = gen["dir"].rsplit("/", 1)[-1]
            row = Adw.ActionRow()
            bits = [f"{gen.get('count', '?')} identities: "
                    + self._finger_names(gen.get("identities", []))]
            if gen.get("meta_error"):
                bits.append(f"META ERROR: {gen['meta_error']}")
            if gen.get("no_template"):
                bits.append("no fingerprint template")
            if gdir == active:
                bits.append("ACTIVE")
            elif gen.get("orphaned"):
                bits.append("orphaned")
            row.set_title(gdir)
            row.set_subtitle(" | ".join(bits))
            make_active_btn = Gtk.Button(label="Make active")
            make_active_btn.connect("clicked", self._on_make_active, gdir)
            row.add_suffix(make_active_btn)
            kb_btn = Gtk.Button(label="Restore keybag")
            kb_btn.connect("clicked", self._on_restore_keybag, gdir)
            row.add_suffix(kb_btn)
            self.add(row)
            self.gen_group_rows.append(row)

    # ---- actions ----------------------------------------------------------

    def _on_refresh(self, _btn):
        self.page._clear_error()
        self.refresh()

    def _refuse_if_enrolling(self, cmd):
        """These actions restart the Touch ID services."""
        if not self.page._auth_in_flight:
            return False
        self.page._set_error(RepairError(
            cmd, 1, "", "refused: an enrollment is running and this would "
            "interrupt it"))
        return True

    def _on_sync(self, _btn):
        if self._refuse_if_enrolling("sync-mirror"):
            return
        self.page._clear_error()
        _run_async(self, ("sync-mirror",), self._sync_done, "sync-mirror")

    def _sync_done(self, result, err):
        if err:
            self.page._set_error(err)
            return
        self.page._set_last_op(
            f"Mirror synced from {result['generation']}: fingers "
            f"{', '.join(result['synced'])} in {result['dir']}"
        )
        self.refresh()
        self.page._refresh_fingers()

    def _confirm_overwrite(self, heading, what, gdir, on_confirm):
        dialog = Adw.AlertDialog(
            heading=heading,
            body=(f"Overwrites {what} of the active fingerprint data with the "
                  f"copy from {gdir}. Each generation is a matched set, so "
                  "mixing them can stop Touch ID working until you wipe and "
                  "re-enroll. If enrolling already fails, use Wipe & "
                  "re-enroll instead. A backup is saved first in "
                  "/var/lib/t1bridge/touch-id/t1-repair-backups."),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("overwrite", "Back Up and Overwrite")
        dialog.set_response_appearance(
            "overwrite", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def _response(_dialog, response):
            if (response == "overwrite"
                    and not self._refuse_if_enrolling("overwrite")):
                self.page._clear_error()
                on_confirm()

        dialog.connect("response", _response)
        dialog.present(self.page.get_root())

    def _on_make_active(self, _btn, gdir):
        self._confirm_overwrite(
            "Overwrite the active finger list?", "the finger list", gdir,
            lambda: _run_async(
                self, ("fix-active-meta", gdir, "--confirm"),
                lambda r, e: self._gen_done(
                    r, e, f"finger list copied from {gdir}"),
                "status"))

    def _on_restore_keybag(self, _btn, gdir):
        self._confirm_overwrite(
            "Overwrite the active fingerprint data?",
            "the fingerprint templates", gdir,
            lambda: _run_async(
                self, ("restore-keybag", gdir, "--confirm"),
                lambda r, e: self._gen_done(
                    r, e, f"templates copied from {gdir}"),
                "status"))

    def _gen_done(self, result, err, label):
        if err:
            self.page._set_error(err)
            return
        self.page._set_last_op(f"{label}: {json.dumps(result)}")
        self.refresh()

    def _on_wipe(self, _btn):
        dialog = Adw.AlertDialog(
            heading="Wipe Touch ID state?",
            body=("Moves /var/lib/t1bridge/touch-id/catacombs aside "
                  "(catacombs.broken.<timestamp>), clears the fprintd list, and "
                  "restarts the services. All enrolled fingers stop "
                  "working until you enroll them again. Asks for your "
                  "password. Use for LoadMaster 0x8002 "
                  "states where verify short-circuits but master reload "
                  "fails."),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("wipe", "Wipe")
        dialog.set_response_appearance("wipe", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_wipe_response)
        dialog.present(self.page.get_root())

    def _on_wipe_response(self, dialog, response):
        if response != "wipe" or self._refuse_if_enrolling("wipe"):
            return
        self.page._clear_error()
        _run_async(self, ("wipe",), self._wipe_done, "wipe")

    def _wipe_done(self, result, err):
        if err:
            self.page._set_error(err)
            return
        self.page._set_last_op(
            f"Wiped: catacombs moved to {result['moved_to']}. Enroll a "
            f"finger now to rebuild chip + keybag + mirror."
        )
        self.refresh()
        self.page._refresh_fingers()

    def _on_diag(self, switch, _param):
        if getattr(self, "_diag_loading", False):
            return
        if self._refuse_if_enrolling("diag"):
            self._diag_row_sync()
            return
        mode = "on" if switch.get_active() else "off"
        settings = prefs.get_settings()
        if settings is not None:
            settings.set_boolean("diagnostics-enabled", switch.get_active())
        _run_async(self, ("diag", mode), self._diag_done, "diag")

    def _diag_done(self, result, err):
        if err:
            self._diag_row_sync()
            self.page._set_error(err)
            return
        self.page._set_last_op(f"Diagnostics {result['mode']}: {result['conf']}")