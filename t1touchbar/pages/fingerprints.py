"""Fingerprints page: list, add and delete fingers through fprintd."""

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar import fprintd, names
from t1touchbar.pages.common import Page, explain
from t1touchbar.repair import RepairGroup

SCAN_HINTS = {
    "enroll-retry-scan": "That didn't read. Touch the sensor again.",
    "enroll-swipe-too-short": "Too quick. Hold your finger there a little "
                              "longer.",
    "enroll-finger-not-centered": "Centre your finger on the sensor and try "
                                  "again.",
    "enroll-remove-and-retry": "Lift your finger, then touch the sensor "
                               "again.",
}


class EnrollDialog(Adw.Dialog):
    """Name a fingerprint, then touch the sensor until it is learned."""

    def __init__(self, page):
        super().__init__(title="Add a Fingerprint", content_width=440)
        self.page = page
        self._proxy = None
        self._cancelled = threading.Event()
        self._enrolling = False
        self._scans = 0

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_start=18, margin_end=18, margin_top=12,
                      margin_bottom=18)

        group = Adw.PreferencesGroup()
        self.name_row = Adw.EntryRow(title="Name",
                                     text=names.suggest(page.enrolled))
        self.name_row.connect("entry-activated", self._on_start_clicked)
        group.add(self.name_row)
        box.append(group)

        self.status = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.status.set_text("Give it any name you like, then select Start.")
        box.append(self.status)

        self.details_label = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.details_label.add_css_class("caption")
        self.details = Gtk.Expander(label="Technical details",
                                    child=self.details_label, visible=False)
        box.append(self.details)

        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.connect("clicked", self._on_cancel_clicked)
        self.start_button = Gtk.Button(label="Start")
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", self._on_start_clicked)
        buttons.append(self.cancel_button)
        buttons.append(self.start_button)
        box.append(buttons)

        toolbar = Adw.ToolbarView(content=box)
        toolbar.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar)
        # Escape or the close button must not leave an enrollment running.
        self.connect("closed", self._on_closed)

    # ---- enrollment ------------------------------------------------------

    def _on_start_clicked(self, _button):
        if not self._enrolling:
            self._start(self.name_row.get_text().strip()
                        or names.suggest(self.page.enrolled))

    def _start(self, name):
        slot = names.pick_slot(name, self.page.enrolled)
        self._enrolling = True
        self.page.enrolling = True
        self._cancelled.clear()
        self._proxy = None
        self._scans = 0
        self.name_row.set_sensitive(False)
        self.start_button.set_sensitive(False)
        self.cancel_button.set_sensitive(True)
        self.details.set_visible(False)
        self.status.set_text("Getting the sensor ready…")
        threading.Thread(target=self._worker, args=(slot, name),
                         daemon=True).start()

    def _worker(self, slot, name):
        def on_claim(proxy):
            self._proxy = proxy
            GLib.idle_add(self._ready)

        try:
            fprintd.enroll(
                self.page.username, slot,
                device_path=self.page.device_path,
                status_cb=lambda s: GLib.idle_add(self._scan_result, s),
                on_claim=on_claim, cancelled=self._cancelled)
        except fprintd.FprintdError as e:
            GLib.idle_add(self._finished_error, e)
            return
        GLib.idle_add(self._finished_ok, slot, name)

    def _ready(self):
        if not self._cancelled.is_set():
            self.status.set_text(
                "Touch the sensor at the right end of the Touch Bar.")
        return False

    def _scan_result(self, result):
        if result == "enroll-stage-passed":
            self._scans += 1
            self.status.set_text(
                f"Good. Lift your finger and touch again. ({self._scans} "
                f"{'scan' if self._scans == 1 else 'scans'} so far)")
        elif result in SCAN_HINTS:
            self.status.set_text(SCAN_HINTS[result])
        return False

    def _finished_ok(self, slot, name):
        names.put(slot, name)
        self._enrolling = False
        self.page.enrolling = False
        self.page.clear_error()
        self.page.show_message(f"\u201c{name}\u201d added.")
        self.page.refresh()
        self.close()
        return False

    def _finished_error(self, err):
        self._enrolling = False
        self.page.enrolling = False
        self._proxy = None
        self.name_row.set_sensitive(True)
        self.start_button.set_sensitive(True)
        self.cancel_button.set_sensitive(True)
        if self._cancelled.is_set():
            self.status.set_text("Stopped. Nothing was added.")
        else:
            self.status.set_text(explain(err))
            self.details_label.set_text(str(err))
            self.details.set_visible(True)
        return False

    # ---- cancel ----------------------------------------------------------

    def _on_cancel_clicked(self, _button):
        if self._enrolling:
            self._stop()
        else:
            self.close()

    def _on_closed(self, _dialog):
        if self._enrolling:
            self._stop()

    def _stop(self):
        if self._cancelled.is_set():
            return
        self.cancel_button.set_sensitive(False)
        self.status.set_text("Stopping…")
        if self._proxy is None:
            # Sensor not claimed yet: enroll() checks this before it starts.
            self._cancelled.set()
            return
        threading.Thread(target=self._cancel_worker, args=(self._proxy,),
                         daemon=True).start()

    def _cancel_worker(self, proxy):
        try:
            fprintd.cancel(proxy, self._cancelled)
        except fprintd.FprintdError:
            pass  # logged; enroll() sees the event and cleans up


class FingerprintsPage(Page):
    def __init__(self):
        super().__init__(title="Fingerprints",
                         icon_name="auth-fingerprint-symbolic")
        self.username = fprintd.current_username()
        self.device_path = None
        self.enrolled = []
        # Repairs restart the Touch ID services, so they wait for this.
        self.enrolling = False
        self._list_failed = False

        self.fingers_group = Adw.PreferencesGroup(
            title="Your fingerprints",
            description="Use these for admin prompts and sudo. Your password "
                        "always works too. Touch ID on this Mac holds up to "
                        f"{names.MAX_FINGERPRINTS} fingerprints.")
        self.add_button = Gtk.Button(label="Add…",
                                     valign=Gtk.Align.CENTER)
        self.add_button.add_css_class("suggested-action")
        self.add_button.connect("clicked", self._on_add_clicked)
        self.fingers_group.set_header_suffix(self.add_button)
        self.empty_row = Adw.ActionRow(title="No fingerprints yet")
        self.fingers_group.add(self.empty_row)
        self._finger_rows = []
        self.add(self.fingers_group)

        self.repair_group = RepairGroup(self)
        self.add(self.repair_group)
        self._refresh_fingers()

    def refresh(self):
        if self.enrolling:
            return
        self._refresh_fingers()
        self.repair_group.refresh()

    def set_busy(self, busy):
        self.fingers_group.set_sensitive(not busy)

    # ---- list ------------------------------------------------------------

    def _refresh_fingers(self):
        threading.Thread(target=self._list_worker, daemon=True).start()

    def _list_worker(self):
        try:
            self.device_path = fprintd.get_device()
            fingers = fprintd.list_fingers(self.username, self.device_path)
        except fprintd.FprintdError as e:
            GLib.idle_add(self._show_list_error, e)
            return
        GLib.idle_add(self._show_fingers, fingers)

    def _show_list_error(self, err):
        self._list_failed = True
        self.show_error(err)
        return False

    def _show_fingers(self, fingers):
        if self._list_failed:
            self._list_failed = False
            self.clear_error()
        self.enrolled = list(fingers)
        for row in self._finger_rows:
            self.fingers_group.remove(row)
        self._finger_rows = []
        self.empty_row.set_visible(not fingers)
        self.add_button.set_sensitive(len(fingers) < names.MAX_FINGERPRINTS)
        for finger in fingers:
            row = Adw.ActionRow(title=names.get(finger), use_markup=False)
            for icon, tip, handler in (
                    ("document-edit-symbolic", "Rename",
                     self._on_rename_clicked),
                    ("user-trash-symbolic", "Delete",
                     self._on_delete_clicked)):
                button = Gtk.Button(icon_name=icon, tooltip_text=tip,
                                    valign=Gtk.Align.CENTER)
                button.add_css_class("flat")
                button.connect("clicked", handler, finger)
                row.add_suffix(button)
            self.fingers_group.add(row)
            self._finger_rows.append(row)
        return False

    # ---- rename ----------------------------------------------------------

    def _on_rename_clicked(self, _button, finger):
        entry = Gtk.Entry(text=names.get(finger), activates_default=True)
        dialog = Adw.AlertDialog(heading="Rename Fingerprint",
                                 extra_child=entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("rename", "Rename")
        dialog.set_response_appearance(
            "rename", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("rename")
        dialog.set_close_response("cancel")
        dialog.set_focus(entry)
        entry.connect("changed", lambda e: dialog.set_response_enabled(
            "rename", bool(e.get_text().strip())))
        dialog.connect("response", self._on_rename_response, entry, finger)
        dialog.present(self.get_root())

    def _on_rename_response(self, _dialog, response, entry, finger):
        if response == "rename":
            names.put(finger, entry.get_text())
            self._show_fingers(self.enrolled)

    # ---- add -------------------------------------------------------------

    def _on_add_clicked(self, _button):
        self.clear_error()
        EnrollDialog(self).present(self.get_root())

    # ---- delete ----------------------------------------------------------

    def _on_delete_clicked(self, _button, finger):
        body = "You can add it again later."
        if len(self.enrolled) == 1:
            body = ("This is your only fingerprint. You'll use your password "
                    "until you add another.")
        dialog = Adw.AlertDialog(
            heading=f"Delete \u201c{names.get(finger)}\u201d?", body=body)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance(
            "delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_delete_response, finger)
        dialog.present(self.get_root())

    def _on_delete_response(self, _dialog, response, finger):
        if response != "delete":
            return
        self.clear_error()
        self.set_busy(True)
        threading.Thread(target=self._delete_worker, args=(finger,),
                         daemon=True).start()

    def _delete_worker(self, finger):
        try:
            fprintd.delete_finger(finger, self.device_path, self.username)
            err = None
        except fprintd.FprintdError as e:
            err = e
        GLib.idle_add(self._delete_finished, finger, err)

    def _delete_finished(self, finger, err):
        self.set_busy(False)
        if err:
            self.show_error(err)
        else:
            self.show_message(f"\u201c{names.get(finger)}\u201d deleted.")
            names.put(finger, "")
        self.refresh()
        return False
