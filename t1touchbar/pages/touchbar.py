"""Touch Bar page: service health, device/brightness checks, recovery.

Phase 4. All root work goes through the t1-repair helper via pkexec
(same polkit plumbing as the fingerprint repair page). Detection nuances
that matter:

- t1-touchid-auth + fprintd are socket/dbus-activated and idle-exit by
  design; "inactive" for them is NOT an error state.
- t1bridge-import is a oneshot; inactive-after-completing is normal.
- The bare "Expecting device dev-dri-touchbar" journal line appears in
  healthy boots; only timeouts/ordering cycles count as stalls.
- acpi_video0 + appletb_backlight both present = the ambiguous-backlight
  case that silently disables the display-brightness slot unless the
  t1-touchbar-hw binary carries the appletb_backlight filter patch.
"""

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar.pages.common import stack_status_group
from t1touchbar.repair import RepairError, run_repair

UNIT_LABELS = {
    "touchbar-t1.service": "touchbar-t1 (bring-up)",
    "t1-touchbar-hw.service": "t1-touchbar-hw (renderer backend)",
    "t1bridge-import.service": "t1bridge-import (oneshot)",
    "t1-touchid-auth.service": "t1-touchid-auth (broker)",
    "fprintd.service": "fprintd",
}


def _idle(fn):
    GLib.idle_add(fn)
    return False


class TouchBarPage(Adw.PreferencesPage):
    def __init__(self):
        super().__init__(title="Touch Bar", icon_name="input-keyboard-symbolic")
        self.tb = None  # last touchbar status JSON

        # Phase 1 stack detection (shared with the Fingerprints page)
        self.stack_group = stack_status_group([])
        self.add(self.stack_group)

        # Page-level error banner + raw details (Phase 2/3 discipline)
        self.banner = Adw.Banner()
        self.banner.set_revealed(False)
        self.details_expander = Gtk.Expander()
        self.details_expander.set_label("Error details")
        self.details_expander.set_visible(False)
        self.details_label = Gtk.Label(xalign=0)
        self.details_label.set_wrap(True)
        self.details_label.set_selectable(True)
        self.details_expander.set_child(self.details_label)
        banner_group = Adw.PreferencesGroup()
        banner_group.add(self.banner)
        banner_group.add(self.details_expander)
        self.add(banner_group)

        # ---- service health ------------------------------------------------
        self.service_group = Adw.PreferencesGroup(title="Service health")
        self.service_rows = {}
        for unit, label in UNIT_LABELS.items():
            row = Adw.ActionRow()
            row.set_title(label)
            row.set_subtitle("...")
            self.service_group.add(row)
            self.service_rows[unit] = row
        self.boot_row = Adw.ActionRow()
        self.boot_row.set_title("Boot health")
        self.boot_row.set_subtitle("...")
        self.service_group.add(self.boot_row)
        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda _b: self.refresh())
        self.refresh_btn = refresh_btn
        self.boot_row.add_suffix(refresh_btn)
        self.last_op_row = Adw.ActionRow()
        self.last_op_row.set_title("Last operation")
        self.last_op_row.set_subtitle("none yet")
        self.service_group.add(self.last_op_row)
        self.add(self.service_group)

        # ---- device checks -------------------------------------------------
        self.device_group = Adw.PreferencesGroup(title="Device checks")
        self.dri_row = Adw.ActionRow()
        self.device_group.add(self.dri_row)
        self.config_row = Adw.ActionRow()
        self.device_group.add(self.config_row)
        self.backlight_row = Adw.ActionRow()
        self.device_group.add(self.backlight_row)
        self.add(self.device_group)

        # ---- brightness ----------------------------------------------------
        self.bright_group = Adw.PreferencesGroup(title="Brightness")
        self.kbd_row = Adw.ActionRow()
        self.bright_group.add(self.kbd_row)
        self.display_row = Adw.ActionRow()
        self.bright_group.add(self.display_row)
        self.ambiguity_row = Adw.ActionRow()
        self.ambiguity_row.set_title("Ambiguous backlight")
        self.ambiguity_row.set_subtitle(
            "appletb_backlight is registered alongside the real display "
            "backlight. T1Bridge's display-brightness discovery requires "
            "exactly ONE /sys/class/backlight device, so the display "
            "slider is silently disabled unless the installed "
            "t1-touchbar-hw binary carries the appletb_backlight filter "
            "patch (crates/t1-platform/src/system_brightness.rs). "
            "Keyboard brightness is discovered separately and is "
            "unaffected."
        )
        self.ambiguity_row.set_visible(False)
        self.bright_group.add(self.ambiguity_row)
        # display brightness slider (acpi_video0)
        self.scale_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                 spacing=8)
        self.scale_box.set_margin_start(12)
        self.scale_box.set_margin_end(12)
        self.scale_box.set_margin_top(6)
        self.scale_box.set_margin_bottom(6)
        self.bright_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL)
        self.bright_scale.set_hexpand(True)
        self.bright_scale.set_draw_value(True)
        self.bright_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.apply_btn = Gtk.Button(label="Apply")
        self.apply_btn.connect("clicked", self._on_brightness_apply)
        self.scale_box.append(self.bright_scale)
        self.scale_box.append(self.apply_btn)
        self.bright_group.add(self.scale_box)
        self.add(self.bright_group)

        # ---- recovery actions ----------------------------------------------
        self.recovery_group = Adw.PreferencesGroup(title="Recovery actions")
        self.recovery_buttons = []

        setup_row = Adw.ActionRow()
        setup_row.set_title("Run touchbar-t1-setup")
        setup_row.set_subtitle(
            "Idempotent bring-up: modules, hid-multitouch registration, "
            "config-2 switch, activation replay, panel on. The manual "
            "recovery command for a blank Touch Bar."
        )
        setup_btn = Gtk.Button(label="Run")
        setup_btn.connect("clicked", lambda _b: self._run("tb-setup",
                                                          self._setup_done))
        setup_row.add_suffix(setup_btn)
        self.recovery_buttons.append(setup_btn)
        self.recovery_group.add(setup_row)

        hw_row = Adw.ActionRow()
        hw_row.set_title("Restart t1-touchbar-hw")
        hw_row.set_subtitle(
            "Fixes a blank bar when sysfs is healthy (renderer lost its "
            "DRM connection)."
        )
        hw_btn = Gtk.Button(label="Restart")
        hw_btn.connect("clicked", lambda _b: self._run("tb-restart-hw",
                                                       self._restart_done))
        hw_row.add_suffix(hw_btn)
        self.recovery_buttons.append(hw_btn)
        self.recovery_group.add(hw_row)

        config2_row = Adw.ActionRow()
        config2_row.set_title("Switch iBridge to config 2")
        config2_row.set_subtitle(
            "Live recovery for the usbmuxd race (bConfigurationValue stuck "
            "at 0). Cold boot remains the only way to change persistent "
            "USB config."
        )
        config2_btn = Gtk.Button(label="Switch")
        config2_btn.connect("clicked", lambda _b: self._run("tb-config2",
                                                            self._config2_done))
        config2_row.add_suffix(config2_btn)
        self.recovery_buttons.append(config2_btn)
        self.recovery_group.add(config2_row)

        self.udev_row = Adw.ActionRow()
        self.udev_row.set_title("usbmuxd udev shadow rule")
        self.udev_row.set_subtitle("...")
        udev_btn = Gtk.Button(label="Install / repair")
        udev_btn.connect("clicked", lambda _b: self._run("tb-udev-fix",
                                                         self._udev_done))
        self.udev_row.add_suffix(udev_btn)
        self.recovery_buttons.append(udev_btn)
        self.recovery_group.add(self.udev_row)
        self.add(self.recovery_group)

        # ---- legacy renderer -------------------------------------------------
        self.legacy_group = Adw.PreferencesGroup(title="Legacy renderer")
        self.add(self.legacy_group)
        self.legacy_row = None

        self.refresh()

    # ---- error surfacing -----------------------------------------------------

    def _set_error(self, err):
        text = str(err)
        self.banner.set_title(text.split(" | ")[0].split("\n")[0])
        self.banner.set_revealed(True)
        self.details_label.set_text(text)
        self.details_expander.set_visible(True)
        self.details_expander.set_expanded(True)

    def _clear_error(self):
        self.banner.set_revealed(False)
        self.details_label.set_text("")
        self.details_expander.set_visible(False)

    # ---- runner ----------------------------------------------------------------

    def _set_busy(self, busy):
        self.refresh_btn.set_sensitive(not busy)
        for btn in self.recovery_buttons:
            btn.set_sensitive(not busy)
        self.apply_btn.set_sensitive(not busy)

    def _run(self, cmd, on_done, *args):
        self._set_busy(True)

        def worker():
            try:
                result = run_repair(cmd, *args)
                _idle(lambda: self._done(on_done, result, None))
            except Exception as e:
                if not isinstance(e, RepairError):
                    e = RepairError(cmd, -1, "", str(e))
                _idle(lambda: self._done(on_done, None, e))
            finally:
                _idle(lambda: self._set_busy(False))

        threading.Thread(target=worker, daemon=True).start()

    def _done(self, on_done, result, err):
        if err:
            self._set_error(err)
            return
        self._clear_error()
        on_done(result)

    # ---- data ------------------------------------------------------------------

    def refresh(self):
        self._run("touchbar", self._status_done)

    def _status_done(self, tb):
        self.tb = tb
        self._render_services()
        self._render_devices()
        self._render_brightness()
        self._render_udev()
        self._render_tiny()

    def _render_services(self):
        tb = self.tb
        for unit, row in self.service_rows.items():
            info = tb["services"].get(unit, {})
            active = info.get("active", "unknown")
            if active == "failed":
                state = "FAILED"
            elif active == "active":
                state = "running" if info.get("sub") == "running" else "active"
            else:
                # socket-activated / oneshot / dbus-activated units idle by
                # design - except t1-touchbar-hw, whose "inactive" means a
                # blank bar. (fprintd is dbus-activated, which does NOT show
                # up in systemctl TriggeredBy - special-case it.)
                if unit == "t1-touchbar-hw.service":
                    state = "inactive (Touch Bar BLANK)"
                elif unit == "fprintd.service":
                    state = "idle (dbus-activated, normal)"
                elif info.get("socket_activated"):
                    state = "idle (socket-activated, normal)"
                elif "import" in unit:
                    state = "inactive (oneshot, normal)"
                else:
                    state = "inactive"
            row.set_subtitle(f"{state} [{active}/{info.get('sub', '')}]")
        unit_check = tb.get("touchbar_t1_unit", {})
        stall = tb.get("boot_stall", {})
        if unit_check.get("ok") and stall.get("clean"):
            self.boot_row.set_subtitle(
                "boot clean - no dev-dri-touchbar timeout or ordering cycle "
                "this boot; touchbar-t1 unit carries the ordering-cycle fix"
            )
        else:
            detail = "; ".join(stall.get("lines", []))
            if not unit_check.get("ok"):
                detail = (detail + "; " if detail else "") + \
                    "touchbar-t1 unit missing the ordering-cycle fix"
            self.boot_row.set_subtitle(f"STALL RISK: {detail or 'unknown'}")

    def _render_devices(self):
        tb = self.tb
        dri = tb.get("dri_touchbar", {})
        self.dri_row.set_title("/dev/dri/touchbar")
        if dri.get("exists"):
            self.dri_row.set_subtitle(f"present -> {dri.get('target')}")
        else:
            self.dri_row.set_subtitle(
                "MISSING - appletbdrm hasn't bound; run touchbar-t1-setup "
                "or cold boot"
            )
        ib = tb.get("ibridge", {})
        cfg = ib.get("config")
        self.config_row.set_title("iBridge USB configuration")
        if cfg == 2:
            self.config_row.set_subtitle(
                f"config {cfg} (ok) at {ib.get('path')}")
        elif cfg == 0:
            self.config_row.set_subtitle(
                f"config {cfg} - usbmuxd zeroed it and nothing re-switched "
                "(race lost). Use 'Switch iBridge to config 2' below."
            )
        else:
            self.config_row.set_subtitle(f"config {cfg} (expected 2)")
        bl = tb.get("backlights", [])
        names = ", ".join(f"{b['name']} ({b['brightness']}/{b['max']})"
                          for b in bl) or "(none)"
        self.backlight_row.set_title("/sys/class/backlight")
        self.backlight_row.set_subtitle(names)

    def _render_brightness(self):
        tb = self.tb
        kbd = tb.get("kbd_backlight", {})
        self.kbd_row.set_title("Keyboard backlight")
        if kbd.get("max") is not None:
            self.kbd_row.set_subtitle(
                f"{kbd.get('name')}: {kbd.get('brightness')}/{kbd.get('max')}")
        else:
            self.kbd_row.set_subtitle("spi::kbd_backlight not present")
        display = next((b for b in tb.get("backlights", [])
                        if b["name"] in ("acpi_video0", "intel_backlight")),
                       None)
        self.display_row.set_title("Display backlight")
        if display:
            self.display_row.set_subtitle(
                f"{display['name']}: {display['brightness']}/{display['max']}")
            self.bright_scale.set_range(0, display["max"])
            self.bright_scale.set_value(display["brightness"])
        else:
            self.display_row.set_subtitle("no acpi_video0/intel_backlight")
        self.ambiguity_row.set_visible(len(tb.get("backlights", [])) > 1)

    def _render_udev(self):
        rule = self.tb.get("udev_rule", {})
        status = rule.get("status")
        self.udev_row.set_subtitle(
            f"installed at {rule.get('path')} - iBridge excluded from "
            "the usbmuxd config-zeroing race" if status == "ok"
            else f"present at {rule.get('path')} but stale: "
            f"{rule.get('detail')}. Install / repair to fix." if status == "stale"
            else "MISSING - usbmuxd's add-event rule zeroes "
            "bConfigurationValue and races touchbar-t1's config-2 switch "
            "(blank bar at boot). Install / repair."
        )

    def _render_tiny(self):
        tiny = self.tb.get("tiny_dfr", {})
        if self.legacy_row is not None:
            self.legacy_group.remove(self.legacy_row)
        if tiny.get("unit_exists") or tiny.get("binary_exists"):
            row = Adw.ActionRow()
            bits = []
            if tiny.get("unit_exists"):
                bits.append(f"unit present (active: {tiny.get('active', '?')})")
            if tiny.get("binary_exists"):
                bits.append("binary /usr/local/bin/tiny-dfr present")
            row.set_title("tiny-dfr (legacy renderer)")
            row.set_subtitle(
                "Conflict: crash-loops once T1Bridge's t1-touchbar-hw holds "
                "the DRM device. " + "; ".join(bits)
            )
            remove_btn = Gtk.Button(label="Disable + remove")
            remove_btn.connect("clicked",
                               lambda _b: self._run("tb-tinydfr-remove",
                                                    self._tiny_done))
            row.add_suffix(remove_btn)
            self.legacy_group.add(row)
        else:
            row = Adw.ActionRow()
            row.set_title("tiny-dfr (legacy renderer)")
            row.set_subtitle(
                "Already clean - no unit, no binary. touchbar-t1.service "
                "is kept for t1-switch revert.")
            self.legacy_group.add(row)
        self.legacy_row = row

    # ---- action callbacks -------------------------------------------------------

    def _setup_done(self, result):
        if result.get("exit") != 0:
            self._set_error(RepairError(
                "tb-setup", result.get("exit"), result.get("stdout", ""),
                result.get("stderr", "")))
            return
        self._set_last_op("touchbar-t1-setup completed")
        self.refresh()

    def _restart_done(self, result):
        self._set_last_op(
            f"t1-touchbar-hw restarted (active: {result.get('active')})")
        self.refresh()

    def _config2_done(self, result):
        self._set_last_op(
            f"iBridge {result.get('device')} switched to config "
            f"{result.get('config')}")
        self.refresh()

    def _udev_done(self, result):
        self._set_last_op(
            f"usbmuxd shadow rule written to {result.get('written')}")
        self.refresh()

    def _tiny_done(self, result):
        removed = ", ".join(result.get("removed", [])) or "(nothing to remove)"
        self._set_last_op(f"tiny-dfr removed: {removed}")
        self.refresh()

    def _on_brightness_apply(self, _btn):
        level = int(self.bright_scale.get_value())
        self._run("tb-brightness", self._brightness_done, str(level))

    def _brightness_done(self, result):
        self._set_last_op(
            f"Display brightness set to {result.get('brightness')}/"
            f"{result.get('max')}")
        self.refresh()

    def _set_last_op(self, text):
        self.last_op_row.set_subtitle(text)

    # ---- phase 1 integration ----------------------------------------------------

    def update_detection(self, results, stack_installed):
        self.remove(self.stack_group)
        self.stack_group = stack_status_group(results)
        self.add(self.stack_group)