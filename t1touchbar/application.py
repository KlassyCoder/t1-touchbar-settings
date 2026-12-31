import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from t1touchbar.window import Window


def _add_icon_search_paths():
    """Make shipped icons (e.g. adw-entry-edit-symbolic, missing from
    Yaru) resolvable in dev runs and user installs."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    repo_data_icons = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "icons",
    )
    candidates = [
        repo_data_icons,
        os.path.join(GLib.get_user_data_dir(), "icons"),
        "/usr/share/icons",
    ]
    for path in candidates:
        if os.path.isdir(path):
            theme.add_search_path(path)


class T1TouchBarApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="com.klass.t1touchbar",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.connect("startup", lambda *_: _add_icon_search_paths())

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            win = Window(application=self)
        win.present()