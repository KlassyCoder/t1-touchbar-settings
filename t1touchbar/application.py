import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio  # noqa: E402

from t1touchbar.window import Window


class T1TouchBarApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="com.klass.t1touchbar",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            win = Window(application=self)
        win.present()