"""Fingerprints page: list / enroll / delete via fprintd, no silent failures.

Enrollment happens in a modal dialog (name the finger, start, watch status,
cancel). Every failure surfaces: banner + raw details in the dialog, and a
persistent last-operation line on the page.
"""

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from t1touchbar import fprintd
from t1touchbar.pages.common import stack_status_group
from t1touchbar.repair import RepairGroup, RepairError

FINGER_LABELS = {
    "left-thumb": "Left thumb",
    "left-index-finger": "Left index",
    "left-middle-finger": "Left middle",
    "left-ring-finger": "Left ring",
    "left-pinky-finger": "Left pinky",
    "right-thumb": "Right thumb",
    "right-index-finger": "Right index",
    "right-middle-finger": "Right middle",
    "right-ring-finger": "Right ring",
    "right-pinky-finger": "Right pinky",
}


def finger_label(finger):
    return FINGER_LABELS.get(finger, finger.replace("-", " ").title())


class EnrollDialog(Adw.Dialog):
    """Modal: type a finger name, enroll, watch EnrollStatus, cancel."""

    def __init__(self, page):
        super().__init__()
        self.set_content_width(460)
        self.set_content_height(340)
        self.page = page
        self.username = page.username
        self._proxy = None
        self._cancelled = threading.Event()
        self._enrolling = False

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.set_title("Enroll finger")
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.set_margin_top(18)
        content.set_margin_bottom(18)

        # Error banner + raw details (no silent failures in here either)
        self.banner = Adw.Banner()
        self.banner.set_revealed(False)
        content.append(self.banner)
        self.details_expander = Gtk.Expander()
        self.details_expander.set_label("Error details")
        self.details_expander.set_visible(False)  # only when there is an error
        self.details_label = Gtk.Label(xalign=0)
        self.details_label.set_wrap(True)
        self.details_label.set_selectable(True)
        self.details_expander.set_child(self.details_label)
        content.append(self.details_expander)

        self.finger_entry = Adw.EntryRow(title="Finger name")
        self.finger_entry.set_text("")
        content.append(self.finger_entry)
        self.finger_hint = Gtk.Label(xalign=0)
        self.finger_hint.set_markup("e.g. left-middle-finger (any name fprintd accepts)")
        self.finger_hint.add_css_class("dim-label")
        self.finger_hint.add_css_class("caption")
        content.append(self.finger_hint)

        self.status_row = Adw.ActionRow()
        self.status_row.set_title("Status")
        self.status_row.set_subtitle("idle")
        content.append(self.status_row)

        self.info_label = Gtk.Label(xalign=0)
        self.info_label.set_wrap(True)
        self.info_label.set_markup(
            "Place the finger on the sensor as soon as enrollment starts. "
            "No finger on the sensor = timeout error."
        )
        self.info_label.add_css_class("dim-label")
        content.append(self.info_label)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.connect("clicked", self._on_cancel_clicked)
        self.enroll_button = Gtk.Button(label="Enroll")
        self.enroll_button.add_css_class("suggested-action")
        self.enroll_button.connect("clicked", self._on_enroll_clicked)
        buttons.append(self.cancel_button)
        buttons.append(self.enroll_button)
        content.append(buttons)

        toolbar.set_content(content)
        self.set_child(toolbar)
        # Escape or the close button must not leave an enrollment running.
        self.connect("closed", self._on_closed)

    # ---- error surfacing -------------------------------------------------

    def _set_error(self, err, hint=None):
        text = str(err)
        if hint:
            text += "\n\n" + hint
        self.banner.set_title(str(err).split(" | ")[0])
        self.banner.set_revealed(True)
        self.details_label.set_text(text)
        self.details_expander.set_visible(True)
        self.details_expander.set_expanded(True)

    def _clear_error(self):
        self.banner.set_revealed(False)
        self.details_label.set_text("")
        self.details_expander.set_expanded(False)
        self.details_expander.set_visible(False)

    # ---- enrollment ------------------------------------------------------

    def _on_enroll_clicked(self, _button):
        if self._enrolling:
            return
        finger = self.finger_entry.get_text().strip()
        if not finger:
            self._set_error(
                fprintd.FprintdError(
                    "chooser",
                    "finger name is empty - type one like left-middle-finger",
                )
            )
            return
        if finger in self.page.enrolled:
            self._set_error(
                fprintd.FprintdError(
                    "enroll",
                    f"{finger_label(finger)} is already enrolled - delete "
                    "it first or use another name",
                )
            )
            return
        self._start(finger)

    def _start(self, finger):
        self._enrolling = True
        self.page._auth_in_flight = True
        self._cancelled.clear()
        self._proxy = None
        self.finger_entry.set_sensitive(False)
        self.enroll_button.set_sensitive(False)
        self.cancel_button.set_sensitive(True)
        self.status_row.set_subtitle("claiming device...")
        self._clear_error()
        self._hint_shown = False
        GLib.timeout_add(15_000, self._no_activity_hint)
        thread = threading.Thread(
            target=self._worker, args=(finger,), daemon=True
        )
        thread.start()

    def _no_activity_hint(self):
        # fprintd on T1 can end enrollment silently when no finger is
        # present (no EnrollStatus at all). Don't leave the user staring
        # at "waiting" for the full timeout.
        if self._enrolling and not self._hint_shown:
            self._hint_shown = True
            self.status_row.set_subtitle(
                "no sensor activity for 15s - place a finger on the sensor; "
                "if nothing happens, fprintd may have given up already: "
                "Cancel and retry"
            )
        return False  # one-shot

    def _worker(self, finger):
        def on_status(status):
            GLib.idle_add(self._set_status, str(status))

        def on_claim(proxy):
            self._proxy = proxy
            GLib.idle_add(self._claim_done)

        try:
            result = fprintd.enroll(
                self.username,
                finger,
                device_path=self.page.device_path,
                status_cb=on_status,
                on_claim=on_claim,
                cancelled=self._cancelled,
            )
        except fprintd.FprintdError as e:
            low = str(e).lower()
            hint = None
            if "cancelled" in low:
                hint = "Enrollment stopped. Pick another name or retry."
            elif "keybag" in low or "unknown" in low:
                hint = ("Keybag bootstrap problem? Restart the broker and "
                        "retry: sudo systemctl restart t1-touchid-auth")
            elif "timed out" in low:
                hint = ("No finger on the sensor during the whole window, "
                        "or fprintd hung. Place a finger on the sensor and "
                        "retry.")
            elif "claim" in low or "busy" in low:
                hint = ("Another process is holding the sensor (a sudo "
                        "prompt or GNOME Settings). Close it and retry.")
            GLib.idle_add(self._finished_error, e, hint)
            return
        GLib.idle_add(self._finished_ok, finger, result)

    def _claim_done(self):
        self.status_row.set_subtitle("waiting for sensor - place your finger")
        return False

    def _set_status(self, status):
        self.status_row.set_subtitle(status)
        return False

    def _finished_ok(self, finger, result):
        self._enrolling = False
        self.page._auth_in_flight = False
        self.page._enroll_succeeded(finger, result)
        self.close()
        return False

    def _finished_error(self, err, hint):
        self._enrolling = False
        self.page._auth_in_flight = False
        self._proxy = None
        self.finger_entry.set_sensitive(True)
        self.enroll_button.set_sensitive(True)
        self.cancel_button.set_sensitive(True)
        self.status_row.set_subtitle("failed")
        self._set_error(err, hint)
        return False

    def _on_cancel_clicked(self, _button):
        if not self._enrolling:
            # Nothing running: Cancel just closes the dialog.
            self.close()
            return
        self._stop()

    def _on_closed(self, _dialog):
        if self._enrolling:
            self._stop()

    def _stop(self):
        if self._cancelled.is_set():
            return
        self.cancel_button.set_sensitive(False)
        self.status_row.set_subtitle("stopping...")
        proxy = self._proxy
        if proxy is None:
            # Sensor not claimed yet: enroll() checks this before it starts.
            self._cancelled.set()
            return
        thread = threading.Thread(
            target=self._cancel_worker, args=(proxy,), daemon=True
        )
        thread.start()

    def _cancel_worker(self, proxy):
        try:
            fprintd.cancel(proxy, self._cancelled)
        except fprintd.FprintdError as e:
            GLib.idle_add(self._set_status, f"EnrollStop FAILED: {e}")
        # enroll() sees the cancelled event and raises promptly; the
        # normal completion path reports it here as an error.


class FingerprintsPage(Adw.PreferencesPage):
    """Phase 2: enroll/list/delete via fprintd. Every failure surfaces."""

    def __init__(self):
        super().__init__(title="Fingerprints", icon_name="auth-fingerprint-symbolic")
        self.username = fprintd.current_username()
        self.device_path = None
        self.enrolled = []
        # True while an enroll/verify is in flight: sync-mirror restarts
        # fprintd and would kill it mid-auth.
        self._auth_in_flight = False

        # Page-level error banner + raw details expander
        self.banner = Adw.Banner()
        self.banner.set_revealed(False)
        self.details_expander = Gtk.Expander()
        self.details_expander.set_label("Error details")
        self.details_expander.set_visible(False)  # only when there is an error
        self.details_label = Gtk.Label(xalign=0)
        self.details_label.set_wrap(True)
        self.details_label.set_selectable(True)
        self.details_expander.set_child(self.details_label)
        self.banner_group = Adw.PreferencesGroup()
        self.banner_group.add(self.banner)
        self.banner_group.add(self.details_expander)
        self.add(self.banner_group)

        # Enrolled fingers + enroll button
        self.enrolled_group = Adw.PreferencesGroup(title="Enrolled fingerprints")
        self.enroll_row = Adw.ActionRow()
        self.enroll_row.set_title("Enroll a finger")
        self.enroll_row.set_subtitle(
            "Opens a dialog to name the finger and start enrollment"
        )
        self.enroll_button = Gtk.Button(label="Enroll finger")
        self.enroll_button.add_css_class("suggested-action")
        self.enroll_button.connect("clicked", self._on_enroll_clicked)
        self.enroll_row.add_suffix(self.enroll_button)
        self.enrolled_group.add(self.enroll_row)

        self.enrolled_placeholder = Adw.StatusPage()
        self.enrolled_placeholder.set_icon_name("auth-fingerprint-symbolic")
        self.enrolled_placeholder.set_title("No fingerprints enrolled")
        self.enrolled_placeholder.set_description(
            "Enroll a finger above. Enrollment and verification need "
            "physical contact with the sensor while the operation runs."
        )
        self.enrolled_group.add(self.enrolled_placeholder)
        self.add(self.enrolled_group)
        self._finger_rows = []

        # Last operation line (persistent; survives banner dismissal)
        self.last_op_group = Adw.PreferencesGroup()
        self.last_op_row = Adw.ActionRow()
        self.last_op_row.set_title("Last operation")
        self.last_op_row.set_subtitle("none yet")
        self.last_op_group.add(self.last_op_row)
        self.add(self.last_op_group)

        # Phase 3: repair + diagnostics (polkit-gated root actions)
        self.repair_group = RepairGroup(self)
        self.add(self.repair_group)

        # Stack status (Phase 1 detection)
        self.stack_group = stack_status_group([])
        self.add(self.stack_group)

        self._refresh_fingers()

    # ---- error surfacing -------------------------------------------------

    def _set_error(self, err, hint=None):
        text = str(err)
        if hint:
            text += "\n\n" + hint
        self.banner.set_title(str(err).split(" | ")[0])
        self.banner.set_revealed(True)
        self.details_label.set_text(text)
        self.details_expander.set_visible(True)
        self.details_expander.set_expanded(True)
        self._set_last_op(f"FAILED: {err}")

    def _clear_error(self):
        self.banner.set_revealed(False)
        self.details_label.set_text("")
        self.details_expander.set_expanded(False)
        self.details_expander.set_visible(False)

    def _set_last_op(self, text):
        self.last_op_row.set_subtitle(text)

    # ---- data ------------------------------------------------------------

    def _refresh_fingers(self, keep_error=False):
        thread = threading.Thread(target=self._list_worker,
                                  args=(keep_error,), daemon=True)
        thread.start()

    def _list_worker(self, keep_error):
        try:
            self.device_path = fprintd.get_device()
            fingers = fprintd.list_fingers(self.username, self.device_path)
        except fprintd.FprintdError as e:
            hint = None
            if e.method == "GetDevices":
                hint = ("The T1 chip is not being claimed by fprintd. Check "
                        "'sudo t1bridge status' and t1-touchid-auth.")
            GLib.idle_add(self._show_list_error, e, hint)
            return
        GLib.idle_add(self._show_fingers, fingers, keep_error)

    def _show_list_error(self, err, hint):
        self._set_error(err, hint)
        return False

    def _show_fingers(self, fingers, keep_error=False):
        if not keep_error:
            self._clear_error()
        self.enrolled = list(fingers)
        # Remove only the rows we added (iterating the group hits Adw
        # internal wrappers that are not direct children).
        for row in self._finger_rows:
            self.enrolled_group.remove(row)
        self._finger_rows = []
        if not fingers:
            self.enrolled_placeholder.set_visible(True)
        else:
            self.enrolled_placeholder.set_visible(False)
            for finger in fingers:
                row = Adw.ActionRow()
                row.set_title(finger_label(finger))
                row.set_subtitle(finger)
                delete_btn = Gtk.Button(icon_name="user-trash-symbolic")
                delete_btn.set_tooltip_text("Delete this fingerprint")
                delete_btn.connect("clicked", self._on_delete_clicked, finger)
                row.add_suffix(delete_btn)
                self.enrolled_group.add(row)
                self._finger_rows.append(row)
        return False

    # ---- enroll (modal) ----------------------------------------------------

    def _on_enroll_clicked(self, _button):
        dialog = EnrollDialog(self)
        dialog.present(self.get_root())

    def _enroll_succeeded(self, finger, result):
        self._clear_error()
        self._set_last_op(
            f"Enrolled {finger_label(finger)} (final status: {result!r})"
        )
        self._refresh_fingers()

    # ---- delete ----------------------------------------------------------

    def _on_delete_clicked(self, _button, finger):
        dialog = Adw.AlertDialog(
            heading=f"Delete {finger_label(finger)}?",
            body=("Removes this finger from the T1 chip and from the list. "
                  "To use it again you need to enroll it again."),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance(
            "delete", Adw.ResponseAppearance.DESTRUCTIVE
        )
        dialog.connect("response", self._on_delete_response, finger)
        dialog.present(self.get_root())

    def _on_delete_response(self, dialog, response, finger):
        if response != "delete":
            return
        thread = threading.Thread(
            target=self._delete_worker, args=(finger,), daemon=True
        )
        thread.start()

    def _delete_worker(self, finger):
        try:
            fprintd.delete_finger(finger, self.device_path, self.username)
        except fprintd.FprintdError as e:
            hint = None
            if "printsnotdeletedfromdevice" in str(e).lower():
                hint = ("The finger was removed from the list, but the T1 "
                        "chip did not confirm deleting it. It may still be "
                        "stored in the chip.")
            elif "noenrolledprints" in str(e).lower() or "no fingerprints" in str(e).lower():
                hint = "The list is stale - refreshing."
            GLib.idle_add(self._delete_finished_error, e, hint)
            return
        GLib.idle_add(self._delete_finished_ok, finger)

    def _delete_finished_ok(self, finger):
        self._clear_error()
        self._set_last_op(
            f"Deleted {finger_label(finger)} from the T1 chip and the list."
        )
        self._refresh_fingers()
        return False

    def _delete_finished_error(self, err, hint):
        # keep_error: the list reload would otherwise clear this at once
        self._refresh_fingers(keep_error=True)
        self._set_error(err, hint)
        return False

    # ---- phase 1 integration ---------------------------------------------

    def update_detection(self, results, stack_installed):
        self.remove(self.stack_group)
        self.stack_group = stack_status_group(results)
        self.add(self.stack_group)