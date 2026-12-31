"""Unprivileged detection of the T1Bridge stack.

Each probe returns a dict:
    key:    stable id
    label:  human name
    state:  'ok' | 'warn' | 'fail' | 'info'
    detail: one-line human string

Nothing here requires root; root-only paths are reported as such and
deferred to the polkit actions in Phase 3.
"""

import glob
import os
import shutil
import stat as stat_module
import subprocess

IBRIDGE_VID = "05ac"
IBRIDGE_PID = "8600"

UNITS = [
    "touchbar-t1.service",
    "t1-touchbar-hw.service",
    "t1-touchid-auth.service",
    "t1bridge-import.service",
]

CATACOMBS_DIR = "/var/lib/t1bridge/touch-id/catacombs"
FPRINTD_BUS_NAME = "net.reactivated.Fprint"


def _run(cmd, timeout=5):
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
        return p.returncode, p.stdout.strip()
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except OSError as e:
        return None, str(e)


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def probe_ibridge():
    """USB 05ac:8600 present? Which config (2 = T1Bridge active)?"""
    for dev in sorted(glob.glob("/sys/bus/usb/devices/*")):
        vid = _read(os.path.join(dev, "idVendor"))
        pid = _read(os.path.join(dev, "idProduct"))
        if vid == IBRIDGE_VID and pid == IBRIDGE_PID:
            cfg = _read(os.path.join(dev, "bConfigurationValue"))
            if cfg == "2":
                return {
                    "key": "ibridge",
                    "label": "iBridge (05ac:8600)",
                    "state": "ok",
                    "detail": "present, USB config 2 (T1Bridge active)",
                }
            return {
                "key": "ibridge",
                "label": "iBridge (05ac:8600)",
                "state": "warn",
                "detail": f"present, USB config {cfg or '?'} (expect 2; "
                "T1Bridge switches config at cold boot only)",
            }
    return {
        "key": "ibridge",
        "label": "iBridge (05ac:8600)",
        "state": "fail",
        "detail": "not found - no T1 Mac hardware or iBridge not enumerated",
    }


def probe_t1bridge():
    """t1bridge binary + t1bridge-ubuntu package present?"""
    binary = shutil.which("t1bridge")
    if not binary:
        return {
            "key": "t1bridge",
            "label": "T1Bridge stack",
            "state": "fail",
            "detail": "t1bridge binary not found - stack not installed",
        }
    rc, version = _run(["dpkg-query", "-W", "-f=${Version}", "t1bridge-ubuntu"])
    pkg = version if rc == 0 else "version unknown"
    rc, out = _run(["t1bridge", "--version"])
    binver = out.splitlines()[0] if rc == 0 and out else ""
    detail = f"installed ({pkg})"
    if binver:
        detail += f", {binver}"
    return {
        "key": "t1bridge",
        "label": "T1Bridge stack",
        "state": "ok",
        "detail": detail,
    }


def probe_units():
    """The four T1 systemd units: active/inactive/missing."""
    parts = []
    states = []
    missing = 0
    for unit in UNITS:
        rc, out = _run(["systemctl", "show", "-p", "LoadState", "-p",
                        "ActiveState", "--no-pager", unit])
        load = active = None
        for line in out.splitlines():
            if line.startswith("LoadState="):
                load = line.split("=", 1)[1]
            elif line.startswith("ActiveState="):
                active = line.split("=", 1)[1]
        if load != "loaded":
            states.append("missing")
            missing += 1
            parts.append(f"{unit}: missing")
        else:
            states.append(active or "unknown")
            parts.append(f"{unit}: {active or 'unknown'}")
    if missing == len(UNITS):
        state, detail = "fail", "no T1 units installed"
    elif missing:
        state, detail = "warn", "; ".join(parts)
    else:
        state = "ok" if all(s == "active" for s in states) else "warn"
        detail = "; ".join(parts)
    return {
        "key": "units",
        "label": "systemd units",
        "state": state,
        "detail": detail,
    }


def probe_fprintd():
    """fprintd D-Bus name. It is dbus-activated, so 'no owner' is normal
    idle state, not a failure."""
    from gi.repository import Gio, GLib

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        proxy = Gio.DBusProxy.new_sync(
            bus,
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
            None,
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            None,
        )
        result = proxy.call_sync(
            "NameHasOwner",
            GLib.Variant("(s)", (FPRINTD_BUS_NAME,)),
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
    except Exception as e:
        return {
            "key": "fprintd",
            "label": "fprintd",
            "state": "fail",
            "detail": f"D-Bus error: {e}",
        }

    has_owner = result.unpack()[0] if result else False
    if has_owner:
        return {
            "key": "fprintd",
            "label": "fprintd",
            "state": "ok",
            "detail": "running",
        }
    return {
        "key": "fprintd",
        "label": "fprintd",
        "state": "info",
        "detail": "not running (dbus-activated; starts on use)",
    }


def probe_catacombs():
    """Catacomb store existence + readability (root-700 is expected)."""
    try:
        st = os.stat(CATACOMBS_DIR)
    except FileNotFoundError:
        return {
            "key": "catacombs",
            "label": "Catacomb store",
            "state": "fail",
            "detail": f"{CATACOMBS_DIR} missing",
        }
    except PermissionError:
        # Parent dir is root-700; the store may still exist.
        return {
            "key": "catacombs",
            "label": "Catacomb store",
            "state": "info",
            "detail": "present behind root-only parent (Phase 3 polkit "
            "actions read it)",
        }
    if not stat_module.S_ISDIR(st.st_mode):
        return {
            "key": "catacombs",
            "label": "Catacomb store",
            "state": "fail",
            "detail": f"{CATACOMBS_DIR} exists but is not a directory",
        }
    if os.access(CATACOMBS_DIR, os.R_OK):
        try:
            active = _read(os.path.join(CATACOMBS_DIR, "active"))
            detail = "readable"
            if active:
                detail += f", active generation: {active}"
        except OSError:
            detail = "readable"
        return {
            "key": "catacombs",
            "label": "Catacomb store",
            "state": "ok",
            "detail": detail,
        }
    return {
        "key": "catacombs",
        "label": "Catacomb store",
        "state": "info",
        "detail": "present, root-only (Phase 3 polkit actions read it)",
    }


PROBES = [probe_ibridge, probe_t1bridge, probe_units, probe_fprintd,
          probe_catacombs]


def detect_all():
    results = []
    for probe in PROBES:
        try:
            results.append(probe())
        except Exception as e:  # a broken probe must not kill detection
            results.append({
                "key": probe.__name__,
                "label": probe.__name__,
                "state": "fail",
                "detail": f"probe error: {e}",
            })
    by_key = {r["key"]: r for r in results}
    stack_installed = (
        by_key.get("ibridge", {}).get("state") != "fail"
        and by_key.get("t1bridge", {}).get("state") != "fail"
    )
    return results, stack_installed