"""Battery page: the charge, and the level where charging stops."""

import glob
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar.pages.common import Page
from t1touchbar.repair import run_async

LOWEST, HIGHEST, STEP = 50, 100, 5
SAVE_DELAY_MS = 500
CHARGE_REFRESH_S = 30


def _read(directory, name):
    try:
        with open(os.path.join(directory, name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def read_battery(root="/sys/class/power_supply"):
    """(percent, status, on_charger), or None without a battery. No root."""
    battery, on_charger = None, False
    for d in sorted(glob.glob(os.path.join(root, "*"))):
        kind = _read(d, "type")
        if kind == "Battery" and _read(d, "scope") != "Device":
            battery = battery or d
        elif kind in ("Mains", "USB"):
            on_charger = on_charger or _read(d, "online") == "1"
    if battery is None:
        return None
    # "capacity" is a share of the design capacity on these Macs, so it
    # disagrees with what GNOME shows.
    try:
        percent = (100 * int(_read(battery, "charge_now"))
                   / int(_read(battery, "charge_full")))
    except (ValueError, ZeroDivisionError):
        try:
            percent = int(_read(battery, "capacity"))
        except ValueError:
            return None
    return min(round(percent), 100), _read(battery, "status"), on_charger


def describe(percent, status, on_charger, limit):
    """One sentence on what the battery is doing. limit may be None."""
    if not on_charger:
        return "On battery."
    limited = limit is not None and limit < HIGHEST
    if status == "Charging":
        if limited and percent > limit:
            return "Above your limit. Charging should stop shortly."
        if limited:
            return f"Charging. It will stop at {limit}%."
        return "Charging."
    if status == "Discharging":
        return "Plugged in, but still using the battery."
    if limited and percent > limit + 2:
        return ("Above your limit. It will stay there until you unplug the "
                "charger.")
    if limited and percent >= limit - 2:
        return "Charging stopped at your limit."
    if percent >= 98 or (status == "Full" and limit == HIGHEST):
        return "Fully charged."
    return "Plugged in, but not charging."


def snap(value):
    return max(LOWEST, min(HIGHEST, int(value / STEP + 0.5) * STEP))


class BatteryPage(Page):
    def __init__(self):
        super().__init__(title="Battery", icon_name="battery-symbolic")
        self.limit = None  # what the SMC last reported
        self._wanted = None  # chosen by the user, not saved yet
        self._timer = 0
        self._saving = False
        self._on_saved = None
        self._ticker = 0

        group = Adw.PreferencesGroup()
        self.battery_row = Adw.ActionRow(title="Battery",
                                         subtitle="Checking…")
        group.add(self.battery_row)

        self.value_label = Gtk.Label()
        self.scale = Gtk.Scale(
            adjustment=Gtk.Adjustment(
                lower=LOWEST, upper=HIGHEST, step_increment=STEP,
                page_increment=STEP * 2, value=HIGHEST),
            draw_value=False, sensitive=False)
        for mark in (50, 80, 100):
            self.scale.add_mark(mark, Gtk.PositionType.BOTTOM, f"{mark}%")
        self.scale.update_property([Gtk.AccessibleProperty.LABEL],
                                   ["Maximum charge"])
        # Scrolling the page must not change the limit by accident.
        for controller in list(self.scale.observe_controllers()):
            if isinstance(controller, Gtk.EventControllerScroll):
                self.scale.remove_controller(controller)
        # Sent only for changes made by the user, never by set_value().
        self.scale.connect("change-value", self._on_change)

        top = Gtk.Box(spacing=12)
        top.append(Gtk.Label(label="Maximum charge", xalign=0, hexpand=True))
        top.append(self.value_label)
        hint = Gtk.Label(
            label="A lower limit helps the battery last longer if your Mac "
                  "is usually plugged in.", xalign=0, wrap=True)
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      margin_start=12, margin_end=12, margin_top=12,
                      margin_bottom=12)
        for widget in (top, hint, self.scale):
            box.append(widget)
        self.limit_row = Adw.PreferencesRow(activatable=False, child=box)
        group.add(self.limit_row)

        self.unsupported_row = Adw.ActionRow(
            title="Charge limit not available",
            subtitle="It works only on MacBook Pros with a T1 chip.",
            visible=False)
        group.add(self.unsupported_row)
        self.other_row = Adw.ActionRow(
            title="Another program also sets this limit", visible=False)
        group.add(self.other_row)
        self.add(group)

        # The charge comes from ordinary files, so it can be kept current.
        # The limit is read only on opening, "Check again" and after a change.
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self._show()
        self.refresh()

    def set_installed(self, installed):
        """This page does not need T1Bridge."""

    # ---- display ---------------------------------------------------------

    def _on_map(self, _page):
        self._show()
        if not self._ticker:
            self._ticker = GLib.timeout_add_seconds(CHARGE_REFRESH_S,
                                                    self._tick)

    def _on_unmap(self, _page):
        if self._ticker:
            GLib.source_remove(self._ticker)
            self._ticker = 0

    def _tick(self):
        self._show()
        return True

    def _show(self):
        battery = read_battery()
        if battery is None:
            self.battery_row.set_subtitle("No battery found.")
        else:
            self.battery_row.set_subtitle(
                f"{battery[0]}%. {describe(*battery, self.limit)}")
        shown = self.limit if self._wanted is None else self._wanted
        if shown is None:
            self.value_label.set_text("")
        else:
            # The label shows a limit below the slider's range as it is.
            self.value_label.set_text(
                "No limit" if shown == HIGHEST else f"{shown}%")
            self.scale.set_value(shown)

    # ---- reading ---------------------------------------------------------

    def refresh(self):
        self._show()
        if not self._busy():  # a save ends with the newest value anyway
            run_async(("battery",), self._read_done)

    def _read_done(self, result, err):
        if self._busy():
            return
        if err:
            self.limit = None
            self.scale.set_sensitive(False)
            self._show()
            self.show_error(err)
            return
        self.limit = result["limit"]
        self.limit_row.set_visible(result["supported"])
        self.unsupported_row.set_visible(not result["supported"])
        self.scale.set_sensitive(self.limit is not None)
        other = result["other_service"]
        self.other_row.set_visible(bool(other))
        if other:
            self.other_row.set_subtitle(
                f"{other} may change it back when the Mac starts. Remove it "
                "to use only this slider.")
        self._show()

    # ---- saving ----------------------------------------------------------

    def _busy(self):
        return self._saving or self._wanted is not None

    def _on_change(self, _scale, _scroll, value):
        value = snap(value)
        if value != (self.limit if self._wanted is None else self._wanted):
            self._wanted = value
            if self._timer:
                GLib.source_remove(self._timer)
            self._timer = GLib.timeout_add(SAVE_DELAY_MS, self._save)
        self._show()
        return True  # the value has been set here, in whole steps

    def _save(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._saving:
            return False  # _save_done picks up the newer value
        self.clear_error()
        self._saving = True
        value = self._wanted
        run_async(("battery-limit", str(value)),
                  lambda result, err: self._save_done(value, result, err))
        return False

    def _save_done(self, value, result, err):
        self._saving = False
        if not err:
            self.limit = result["limit"]
        if self._wanted == value:
            self._wanted = None
        if self._wanted is not None:
            if not self._timer:
                self._save()
            return
        if err:
            self.show_error(err)
            run_async(("battery",), self._reread_after_error)
        self._show()
        if self._on_saved:
            callback, self._on_saved = self._on_saved, None
            callback(err is None)

    def _reread_after_error(self, result, err):
        """Show the real limit, but keep the error on screen."""
        if not err:
            self._read_done(result, None)

    def finish(self, callback):
        """Save a pending change now. True if callback(ok) will follow."""
        if not self._busy():
            return False
        self._on_saved = callback
        if not self._saving:
            self._save()
        return True
