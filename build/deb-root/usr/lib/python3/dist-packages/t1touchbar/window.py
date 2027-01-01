import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar import detection
from t1touchbar.pages.fingerprints import FingerprintsPage
from t1touchbar.pages.touchbar import TouchBarPage


class Window(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("T1 Touch Bar Settings")
        self.set_default_size(760, 620)

        self.fingerprints_page = FingerprintsPage()
        self.touchbar_page = TouchBarPage()
        self.pages = [self.fingerprints_page, self.touchbar_page]

        self.stack = Gtk.Stack()
        self.stack.set_hhomogeneous(False)

        fp = self.fingerprints_page
        fp.title = "Fingerprints"
        fp.icon_name = "auth-fingerprint-symbolic"
        self.stack.add_named(fp, "fingerprints")

        tb = self.touchbar_page
        tb.title = "Touch Bar"
        tb.icon_name = "input-keyboard-symbolic"
        self.stack.add_named(tb, "touchbar")

        # Manual sidebar: Gtk.StackSidebar rendered blank with Adw pages.
        sidebar = Gtk.ListBox()
        sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        sidebar.add_css_class("navigation-sidebar")
        for i, name in enumerate(["fingerprints", "touchbar"]):
            page = fp if i == 0 else tb
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.set_margin_start(8)
            box.set_margin_end(8)
            box.set_margin_top(6)
            box.set_margin_bottom(6)
            icon = Gtk.Image.new_from_icon_name(page.icon_name)
            label = Gtk.Label(label=page.title, xalign=0)
            box.append(icon)
            box.append(label)
            row.set_child(box)
            sidebar.append(row)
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
        recheck.set_tooltip_text("Re-check stack")
        recheck.connect("clicked", lambda _: self.run_detection())
        header.pack_end(recheck)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(split)
        self.set_content(toolbar)

        self._detection_results = None
        self.run_detection()

    def _on_nav_selected(self, listbox, row):
        if row is None:
            return
        names = ["fingerprints", "touchbar"]
        idx = row.get_index()
        if 0 <= idx < len(names):
            self.stack.set_visible_child_name(names[idx])

    def run_detection(self):
        thread = threading.Thread(target=self._detect, daemon=True)
        thread.start()

    def _detect(self):
        results, stack_installed = detection.detect_all()
        GLib.idle_add(self._apply_detection, results, stack_installed)

    def _apply_detection(self, results, stack_installed):
        self._detection_results = results
        for page in self.pages:
            page.update_detection(results, stack_installed)
        return False  # one-shot idle callback