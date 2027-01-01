"""Shared by all pages: messages, errors, and the "not installed" notice."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

# (text found in the raw error, lower case) -> what to tell the user.
# First match wins.
EXPLANATIONS = (
    ("printsnotdeletedfromdevice",
     "The finger was removed from the list, but the Touch ID chip didn't "
     "confirm it. It may still be stored in the chip."),
    ("exited 126", "Cancelled. Nothing was changed."),
    ("exited 127", "Permission was refused. Nothing was changed."),
    ("battery-limit", "The charge limit couldn't be changed. Try again."),
    ("t1-repair battery",
     "The charge limit couldn't be read. Select Check again at the top."),
    ("enroll-duplicate",
     "Touch ID already recognises this finger, so it can't be added again."),
    ("enroll-data-full",
     "Touch ID is full. Delete a fingerprint before adding another."),
    ("timed out",
     "Touch ID didn't respond in time. Keep your finger on the sensor and "
     "try again."),
    ("alreadyinuse",
     "Something else is using Touch ID, such as a password prompt. Close it "
     "and try again."),
    ("already claimed",
     "Something else is using Touch ID, such as a password prompt. Close it "
     "and try again."),
    ("permissiondenied", "Permission was refused."),
    ("getdevices",
     "Touch ID isn't available. Turn the Mac fully off, then on again."),
    ("enroll",
     "Your finger couldn't be added. Try again. If it keeps failing, use "
     "Start over under Troubleshooting."),
)


def explain(err):
    raw = str(err).lower()
    for needle, text in EXPLANATIONS:
        if needle in raw:
            return text
    return "Something went wrong. The technical details are below."


class Page(Adw.PreferencesPage):
    """A page with one message line, an error banner and its raw details."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.banner = Adw.Banner(use_markup=False)
        self.details_label = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.details_label.add_css_class("caption")
        self.details = Gtk.Expander(label="Technical details",
                                    child=self.details_label,
                                    margin_top=6)
        self.message = Gtk.Label(xalign=0, wrap=True)
        self.notice = Adw.ActionRow(
            title="T1Bridge isn't installed or the T1 chip wasn't found",
            subtitle="This app needs T1Bridge and a MacBook Pro with a T1 "
                     "chip. If it worked before, turn the Mac fully off, then "
                     "on again.")
        # A group hides itself from the layout only as a whole.
        self.message_group = Adw.PreferencesGroup()
        for w in (self.banner, self.details, self.message):
            self.message_group.add(w)
        self.notice_group = Adw.PreferencesGroup()
        self.notice_group.add(self.notice)
        self.notice_group.set_visible(False)
        self.add(self.notice_group)
        self.add(self.message_group)
        self.clear_error()

    def show_error(self, err):
        self.banner.set_title(explain(err))
        self.banner.set_revealed(True)
        self.details_label.set_text(str(err))
        self.details.set_visible(True)
        self.message.set_visible(False)
        self.message_group.set_visible(True)

    def show_message(self, text):
        self.message.set_text(text)
        self.message.set_visible(True)
        self.message_group.set_visible(True)

    def clear_error(self):
        self.banner.set_revealed(False)
        self.details.set_visible(False)
        self.details.set_expanded(False)
        self.message.set_visible(False)
        self.message_group.set_visible(False)

    def set_installed(self, installed):
        self.notice_group.set_visible(not installed)
