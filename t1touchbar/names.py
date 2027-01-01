"""Free-text fingerprint names.

fprintd only accepts ten fixed finger names, one fingerprint each. The app
treats those as slots and keeps the name the user typed in GSettings. Other
programs still show fprintd's own name.
"""

from gi.repository import GLib

from t1touchbar import prefs

# T1Bridge's own limit per user (MAX_OWNER_IDENTITIES).
MAX_FINGERPRINTS = 3

SLOTS = [f"{side}-{finger}" for side in ("right", "left") for finger in (
    "index-finger", "thumb", "middle-finger", "ring-finger", "little-finger")]


def default_name(slot):
    return slot.replace("-", " ").capitalize()


def load():
    settings = prefs.get_settings()
    return settings.get_value("finger-names").unpack() if settings else {}


def _save(names):
    settings = prefs.get_settings()
    if settings:
        settings.set_value("finger-names", GLib.Variant("a{ss}", names))


def get(slot):
    return load().get(slot) or default_name(slot)


def put(slot, name):
    """Store a name; an empty one goes back to fprintd's."""
    names = load()
    names.pop(slot, None)
    if name.strip():
        names[slot] = name.strip()
    _save(names)


def clear():
    _save({})


def pick_slot(name, used):
    """A free slot, matching the typed finger if it names one."""
    free = [s for s in SLOTS if s not in used]
    words = name.lower().replace("-", " ").split()
    for slot in free:
        side, finger = slot.split("-")[:2]
        if side in words and finger in words:
            return slot
    return free[0]


def suggest(used):
    """An unused starting name for the text field."""
    taken = {get(s).lower() for s in used}
    n = len(used) + 1
    while f"fingerprint {n}" in taken:
        n += 1
    return f"Fingerprint {n}"
