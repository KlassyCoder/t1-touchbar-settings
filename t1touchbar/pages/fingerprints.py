from gi.repository import Adw

from t1touchbar.pages.common import not_installed_statuspage, stack_status_group


class FingerprintsPage(Adw.PreferencesPage):
    """Phase 2 fills this in: enroll/list/delete via fprintd."""

    def __init__(self):
        super().__init__(title="Fingerprints", icon_name="fingerprint-symbolic")
        self.stack_group = stack_status_group([])
        self.add(self.stack_group)
        self.placeholder = Adw.StatusPage()
        self.placeholder.set_icon_name("auth-fingerprint-symbolic")
        self.placeholder.set_title("Fingerprint management")
        self.placeholder.set_description(
            "Enroll, list and delete fingerprints from the T1 chip. "
            "Arrives in Phase 2."
        )
        placeholder_group = Adw.PreferencesGroup()
        placeholder_group.add(self.placeholder)
        self.add(placeholder_group)

    def update_detection(self, results, stack_installed):
        # Replace the static empty group with live rows.
        self.remove(self.stack_group)
        self.stack_group = stack_status_group(results)
        self.add(self.stack_group)
        if not stack_installed:
            self.placeholder.set_title("Stack not installed")
            self.placeholder.set_description(
                "Install the T1Bridge stack first; see the Touch Bar page "
                "or /mnt/shared/ubuntu-setup/."
            )