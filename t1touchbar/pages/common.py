"""Shared UI bits for the stub pages."""

import os

from gi.repository import Adw, Gio, Gtk

STATE_ICONS = {
    "ok": "emblem-ok-symbolic",
    "warn": "dialog-warning-symbolic",
    "fail": "window-close-symbolic",
    "info": "dialog-information-symbolic",
}

SETUP_DOCS_DIR = "/mnt/shared/ubuntu-setup"


def stack_status_group(results):
    """Adw.PreferencesGroup listing the detection probes."""
    group = Adw.PreferencesGroup(title="Stack status")
    for r in results:
        row = Adw.ActionRow()
        row.set_title(r["label"])
        row.set_subtitle(r["detail"])
        icon = Gtk.Image.new_from_icon_name(STATE_ICONS.get(r["state"], "dialog-information-symbolic"))
        row.add_suffix(icon)
        group.add(row)
    return group


def not_installed_statuspage():
    """StatusPage shown when the T1Bridge stack isn't detected."""
    page = Adw.StatusPage()
    page.set_icon_name("computer-symbolic")
    page.set_title("T1Bridge stack not detected")
    page.set_description(
        "No iBridge hardware or no T1Bridge installation found. Install the "
        "T1Bridge stack first (standardagents/t1bridge + t1bridge-ubuntu); "
        "setup documentation lives in /mnt/shared/ubuntu-setup/ on this "
        "machine. Use Re-check after installing."
    )
    if os.path.isdir(SETUP_DOCS_DIR):
        button = Gtk.Button(label="Open setup docs")
        button.set_halign(Gtk.Align.CENTER)

        def _open(_b):
            Gio.AppInfo.launch_default_for_uri(
                "file://" + SETUP_DOCS_DIR, None
            )

        button.connect("clicked", _open)
        page.set_child(button)
    return page