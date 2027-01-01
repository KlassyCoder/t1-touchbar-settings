import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from t1touchbar import detection
from t1touchbar.pages.battery import BatteryPage
from t1touchbar.pages.fingerprints import FingerprintsPage
from t1touchbar.pages.touchbar import TouchBarPage


class Window(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("T1 Touch Bar Settings")
        self.set_default_size(760, 620)

        self.battery_page = BatteryPage()
        self.pages = [FingerprintsPage(), TouchBarPage(), self.battery_page]

        self.stack = Gtk.Stack()
        self.stack.set_hhomogeneous(False)
        for page in self.pages:
            self.stack.add_child(page)

        # Manual sidebar: Gtk.StackSidebar rendered blank with Adw pages.
        sidebar = Gtk.ListBox()
        sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        sidebar.add_css_class("navigation-sidebar")
        for page in self.pages:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.set_margin_start(8)
            box.set_margin_end(8)
            box.set_margin_top(6)
            box.set_margin_bottom(6)
            icon = Gtk.Image.new_from_icon_name(page.get_icon_name())
            label = Gtk.Label(label=page.get_title(), xalign=0)
            box.append(icon)
            box.append(label)
            row.set_child(box)
            sidebar.append(row)
        self.sidebar = sidebar
        sidebar.connect("row-selected", self._on_nav_selected)
        sidebar.select_row(sidebar.get_row_at_index(0))

        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        sidebar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar_wrap.set_size_request(190, -1)
        sidebar_wrap.append(sidebar)
        split.append(sidebar_wrap)
        split.append(self.stack)

        header = Adw.HeaderBar()
        recheck = Gtk.Button(icon_name="view-refresh-symbolic")
        recheck.set_tooltip_text("Check again")
        recheck.connect("clicked", lambda _: self.refresh())
        header.pack_end(recheck)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(split)
        self.set_content(toolbar)
        self.connect("close-request", self._on_close)

        self._check_installed()

    def _on_nav_selected(self, listbox, row):
        if row is not None:
            self.stack.set_visible_child(self.pages[row.get_index()])

    def _on_close(self, _window):
        """Keep the app alive until a pending charge limit is saved."""
        if not self.battery_page.finish(self._on_saved):
            return False
        self.set_visible(False)
        return True

    def _on_saved(self, ok):
        if ok:
            self.destroy()
        else:
            self.sidebar.select_row(self.sidebar.get_row_at_index(
                self.pages.index(self.battery_page)))
            self.present()

    def _check_installed(self):
        installed = detection.stack_installed()
        for page in self.pages:
            page.set_installed(installed)

    def refresh(self):
        self._check_installed()
        for page in self.pages:
            page.refresh()
