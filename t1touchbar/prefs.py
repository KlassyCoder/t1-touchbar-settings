"""GSettings wrapper with a graceful no-schema fallback."""

from gi.repository import Gio, GLib

SCHEMA_ID = "com.klass.t1touchbar"


def get_settings():
    """Return Gio.Settings, or None if the schema isn't compiled/installed.

    Dev runs without `meson install` need
    GSETTINGS_SCHEMA_DIR pointed at data/; the app must still work without
    it (fingerprint names are then not kept).
    """
    try:
        return Gio.Settings.new(SCHEMA_ID)
    except GLib.Error:
        return None