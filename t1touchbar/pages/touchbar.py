from gi.repository import Adw

from t1touchbar.pages.common import not_installed_statuspage, stack_status_group


class TouchBarPage(Adw.PreferencesPage):
    """Phase 4 fills this in: service health, recovery actions."""

    def __init__(self):
        super().__init__(title="Touch Bar", icon_name="input-keyboard-symbolic")
        self.stack_group = stack_status_group([])
        self.add(self.stack_group)
        self.placeholder = Adw.StatusPage()
        self.placeholder.set_icon_name("input-keyboard-symbolic")
        self.placeholder.set_title("Touch Bar controls")
        self.placeholder.set_description(
            "Service health, brightness slots and recovery actions for the "
            "T1Bridge-rendered Touch Bar. Arrives in Phase 4."
        )
        placeholder_group = Adw.PreferencesGroup()
        placeholder_group.add(self.placeholder)
        self.add(placeholder_group)

    def update_detection(self, results, stack_installed):
        self.remove(self.stack_group)
        self.stack_group = stack_status_group(results)
        self.add(self.stack_group)
        if not stack_installed:
            self.placeholder.set_title("Stack not installed")
            self.placeholder.set_description(
                "Install the T1Bridge stack (t1bridge-ubuntu) first; setup "
                "docs live in /mnt/shared/ubuntu-setup/."
            )