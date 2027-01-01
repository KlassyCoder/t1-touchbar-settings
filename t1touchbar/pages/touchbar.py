"""Touch Bar page: is it working, and how to fix it if not."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from t1touchbar.pages.common import Page
from t1touchbar.repair import RepairError, run_async


def check(tb):
    """Plain-language problems in a t1-repair touchbar dict, worst first."""
    if not tb["ibridge"]["path"]:
        return ["The Touch Bar hardware wasn't found. Turn the Mac fully off, "
                "then on again."]
    problems = []
    if tb["ibridge"]["config"] != 2 or not tb["dri_touchbar"]["exists"]:
        problems.append("The Touch Bar isn't set up. Use Set up again below.")
    elif tb["services"]["t1-touchbar-hw.service"]["active"] != "active":
        problems.append("The Touch Bar software isn't running. Use Restart "
                        "below.")
    if not tb["touchbar_t1_unit"]["ok"]:
        problems.append("The Touch Bar's startup file is missing or out of "
                        "date, so starting the Mac may take two minutes. See "
                        "docs/touchbar-touchid.md in macbookpro13-2-ubuntu.")
    return problems


BRIGHTNESS = ("full", "dim")


class TouchBarPage(Page):
    def __init__(self):
        super().__init__(title="Touch Bar",
                         icon_name="input-keyboard-symbolic")
        self._buttons = []

        status_group = Adw.PreferencesGroup(title="Status")
        self.status_row = Adw.ActionRow(title="Touch Bar status",
                                        subtitle="Checking…")
        status_group.add(self.status_row)
        self.add(status_group)

        self._loading = False
        self.brightness_row = Adw.ComboRow(
            title="Brightness",
            subtitle="Changes only the Touch Bar, and is kept after a "
                     "restart.",
            model=Gtk.StringList.new(["Full", "Dim"]),
            sensitive=False)
        self.brightness_row.connect("notify::selected", self._on_brightness)
        brightness_group = Adw.PreferencesGroup(title="Display")
        brightness_group.add(self.brightness_row)
        self.add(brightness_group)

        self.fix_group = Adw.PreferencesGroup(title="Troubleshooting")
        self.restart_row = self._action(
            "Restart the Touch Bar",
            "Try this first if it's blank, frozen or not responding.",
            "Restart", "tb-restart-hw", self._restart_done)
        self.setup_row = self._action(
            "Set up again",
            "Try this if restarting didn't help. It can take up to a minute.",
            "Set Up", "tb-setup", self._setup_done)
        # The next two are only shown when they are needed.
        self.udev_row = self._action(
            "Prevent a blank Touch Bar at startup",
            "Ubuntu's iPhone support can switch the Touch Bar off while the "
            "Mac starts. This stops it. iPhones still work.",
            "Fix", "tb-udev-fix", self._udev_done)
        self.tiny_row = self._action(
            "Remove old Touch Bar software",
            "An older program, tiny-dfr, is installed and conflicts with the "
            "current one.",
            "Remove", "tb-tinydfr-remove", self._tiny_done)
        self.udev_row.set_visible(False)
        self.tiny_row.set_visible(False)
        self.add(self.fix_group)

        self.refresh()

    def _action(self, title, subtitle, label, command, on_done):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        button = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        button.connect("clicked", lambda _b: self._run(command, on_done))
        row.add_suffix(button)
        self._buttons.append(button)
        self.fix_group.add(row)
        return row

    # ---- status ----------------------------------------------------------

    def refresh(self):
        run_async(("touchbar",), self._status_done)

    def _status_done(self, tb, err):
        if err:
            self.status_row.set_subtitle("Couldn't check.")
            self.show_error(err)
            return
        self.status_row.set_subtitle(
            "\n".join(check(tb)) or "No problems found.")
        level = tb["brightness"]
        self.brightness_row.set_sensitive(level is not None)
        if level is not None:
            # Showing the level must not count as the user choosing it.
            self._loading = True
            self.brightness_row.set_selected(BRIGHTNESS.index(level))
            self._loading = False
        self.udev_row.set_visible(tb["udev_rule"]["status"] != "ok")
        self.tiny_row.set_visible(tb["tiny_dfr"]["unit_exists"]
                                  or tb["tiny_dfr"]["binary_exists"])

    # ---- actions ---------------------------------------------------------

    def _on_brightness(self, row, _param):
        if not self._loading:
            self._run("tb-brightness", lambda _result: None,
                      BRIGHTNESS[row.get_selected()])

    def _run(self, command, on_done, *args):
        self.clear_error()
        self._set_busy(True)

        def done(result, err):
            self._set_busy(False)
            if err:
                self.show_error(err)
            else:
                on_done(result)
            self.refresh()

        run_async((command, *args), done)

    def _set_busy(self, busy):
        for button in self._buttons:
            button.set_sensitive(not busy)
        self.brightness_row.set_sensitive(not busy)

    def _restart_done(self, result):
        if result.get("active") == "active":
            self.show_message("Touch Bar restarted.")
        else:
            self.show_error(RepairError(
                "tb-restart-hw", 0, "",
                f"t1-touchbar-hw is {result.get('active')}"))

    def _setup_done(self, result):
        if result.get("exit") == 0:
            self.show_message("Touch Bar set up again. If it's still blank, "
                              "use Restart.")
        else:
            self.show_error(RepairError(
                "tb-setup", result.get("exit"), result.get("stdout", ""),
                result.get("stderr", "")))

    def _udev_done(self, _result):
        self.show_message("Fixed. This takes effect the next time the Mac "
                          "starts.")

    def _tiny_done(self, _result):
        self.show_message("Old Touch Bar software removed.")
