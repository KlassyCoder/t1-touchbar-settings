"""Synchronous fprintd D-Bus wrapper with full error capture.

Every call logs to stderr and ~/.cache/t1-touchbar-settings/fprintd.log.
FprintdError carries the method name, the raw GLib.Error message, and the
D-Bus error name so the UI can show all three.

fprintd 1.94 API (verified against this machine):
  Manager  /net/reactivated/Fprint/Manager  GetDevices() -> ao
  Device   Claim(s username)            (void; claim is per-connection)
           Release()                    (void)
           ListEnrolledFingers(s username) -> as
           DeleteEnrolledFinger(s finger_name)  (void, claimed user)
           EnrollStart(s finger_name)   (void; progress via EnrollStatus)
           EnrollStop()                 (void)
           EnrollStatus(s result, b done) signal
  No SupportedFingers property on this version - callers fall back to
  DEFAULT_FINGERS.

Claim is per-D-Bus-connection: claim() returns the proxy and every
subsequent call on that device (including Release) must go through the
same proxy object.
"""

import os
import threading
import time

import gi

gi.require_version("Gio", "2.0")

from gi.repository import Gio, GLib  # noqa: E402

BUS_NAME = "net.reactivated.Fprint"
MANAGER_PATH = "/net/reactivated/Fprint/Manager"
MANAGER_IFACE = "net.reactivated.Fprint.Manager"
DEVICE_IFACE = "net.reactivated.Fprint.Device"

LOG_DIR = os.path.join(GLib.get_user_cache_dir(), "t1-touchbar-settings")
LOG_PATH = os.path.join(LOG_DIR, "fprintd.log")

# Generous: fprintd is dbus-activated, first call may block on activation.
CALL_TIMEOUT_MS = 15_000
ENROLL_TIMEOUT_MS = 120_000

DEFAULT_FINGERS = [
    "left-thumb", "left-index-finger", "left-middle-finger",
    "left-ring-finger", "left-pinky-finger",
    "right-thumb", "right-index-finger", "right-middle-finger",
    "right-ring-finger", "right-pinky-finger",
]


class FprintdError(Exception):
    def __init__(self, method, message, dbus_name=None):
        self.method = method
        self.dbus_name = dbus_name
        super().__init__(message)

    def __str__(self):
        parts = [self.method]
        if self.dbus_name:
            parts.append(self.dbus_name)
        parts.append(super().__str__())
        return " | ".join(parts)


def _log(msg):
    import sys

    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(line, file=sys.stderr, flush=True)


def _call_error(e):
    """Extract (raw message, dbus error name) from a GLib.Error."""
    name = None
    try:
        if e.domain == Gio.IO_ERROR_QUARK:
            name = e.message.split(":", 1)[0].strip() or None
    except AttributeError:
        pass
    return str(e), name


def _system_bus():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def get_device():
    """Return the first fprintd device path, or raise FprintdError."""
    _log("GetDevices()")
    try:
        proxy = Gio.DBusProxy.new_sync(
            _system_bus(),
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
            None,
            BUS_NAME,
            MANAGER_PATH,
            MANAGER_IFACE,
            None,
        )
    except GLib.Error as e:
        # Proxy construction triggers dbus activation; a blocked/failed
        # activation (e.g. masked fprintd.service) lands here.
        msg, name = _call_error(e)
        _log(f"GetDevices proxy FAILED: {msg} ({name})")
        raise FprintdError("GetDevices", msg, name) from e
    try:
        result = proxy.call_sync(
            "GetDevices", None, Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None
        )
    except GLib.Error as e:
        msg, name = _call_error(e)
        raise FprintdError("GetDevices", msg, name) from e
    devices = result.unpack()[0]
    _log(f"GetDevices() -> {devices}")
    if not devices:
        raise FprintdError(
            "GetDevices",
            "no fingerprint device registered with fprintd - the T1 chip "
            "is not being claimed (check t1-touchid-auth / T1Bridge stack)",
        )
    return devices[0]


def device_proxy(device_path):
    try:
        return Gio.DBusProxy.new_sync(
            _system_bus(),
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
            None,
            BUS_NAME,
            device_path,
            DEVICE_IFACE,
            None,
        )
    except GLib.Error as e:
        msg, name = _call_error(e)
        raise FprintdError("DBusProxy", msg, name) from e


def _call(proxy, method, variant=None, timeout_ms=CALL_TIMEOUT_MS):
    try:
        return proxy.call_sync(
            method,
            variant,
            Gio.DBusCallFlags.NONE,
            timeout_ms,
            None,
        )
    except GLib.Error as e:
        msg, name = _call_error(e)
        _log(f"{method} FAILED: {msg} ({name})")
        raise FprintdError(method, msg, name) from e


def list_fingers(username, device_path=None):
    _log(f"ListEnrolledFingers({username!r})")
    device_path = device_path or get_device()
    result = _call(
        device_proxy(device_path),
        "ListEnrolledFingers",
        GLib.Variant("(s)", (username,)),
    )
    fingers = list(result.unpack()[0])
    _log(f"ListEnrolledFingers({username!r}) -> {fingers}")
    return fingers


def get_supported_fingers(device_path=None):
    """SupportedFingers property; absent on fprintd 1.94 -> fall back."""
    device_path = device_path or get_device()
    bus = _system_bus()
    proxy = Gio.DBusProxy.new_sync(
        bus,
        Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
        None,
        BUS_NAME,
        device_path,
        "org.freedesktop.DBus.Properties",
        None,
    )
    try:
        result = _call(
            proxy,
            "Get",
            GLib.Variant("(ss)", (DEVICE_IFACE, "SupportedFingers")),
        )
    except FprintdError as e:
        _log(f"SupportedFingers unavailable ({e}) - using DEFAULT_FINGERS")
        return list(DEFAULT_FINGERS)
    fingers = list(result.unpack()[1].unpack())
    _log(f"SupportedFingers -> {fingers}")
    return fingers


def claim(username, device_path=None):
    """Claim the device for this connection. Returns the device proxy -
    keep using it for Release and every device call."""
    _log(f"Claim({username!r})")
    device_path = device_path or get_device()
    proxy = device_proxy(device_path)
    _call(proxy, "Claim", GLib.Variant("(s)", (username,)))
    _log(f"Claim({username!r}) -> ok")
    return proxy


def release(proxy):
    _log("Release()")
    try:
        _call(proxy, "Release")
        _log("Release() -> ok")
    except FprintdError:
        raise


def cancel(proxy, cancelled_event=None):
    """Abort an in-progress enrollment (EnrollStop).

    fprintd emits NO final EnrollStatus after EnrollStop (verified on
    1.94.5), so if cancelled_event is given it must be set by the caller
    to unblock enroll()'s wait.
    """
    _log("EnrollStop()")
    try:
        _call(proxy, "EnrollStop")
        _log("EnrollStop() -> ok")
    except FprintdError as e:
        # NoActionInProgress: enrollment already ended on its own (e.g.
        # fprintd gave up with no finger on the sensor). Nothing to stop.
        if "NoActionInProgress" in str(e):
            _log("EnrollStop: no action in progress (already ended)")
        else:
            if cancelled_event is not None:
                cancelled_event.set()
            raise
    if cancelled_event is not None:
        cancelled_event.set()


def enroll(username, finger, device_path=None, status_cb=None,
           proxy_out=None, on_claim=None, cancelled=None):
    """Enroll a finger. Blocking.

    Claim -> EnrollStart(finger) -> wait for EnrollStatus(done=True)
    -> Release on the same proxy. status_cb(str) receives raw EnrollStatus
    result strings (called on the GLib main thread). If proxy_out is a
    list, the claimed device proxy is stored in proxy_out[0] right after
    Claim; on_claim(proxy) is also invoked right after Claim (for wiring
    a Cancel button). If `cancelled` (a threading.Event) is set, enroll
    aborts promptly with a cancellation error - fprintd sends no final
    status after EnrollStop, so without this the wait would run out the
    full timeout. Returns the final status string. Raises FprintdError on
    any failure, including a non-success final status.
    """
    _log(f"enroll({username!r}, {finger!r})")
    device_path = device_path or get_device()
    proxy = claim(username, device_path=device_path)
    if proxy_out is not None:
        proxy_out.append(proxy)
    if on_claim is not None:
        on_claim(proxy)

    finished = threading.Event()
    final = [None]

    def _on_signal(_proxy, _sender, signal_name, params):
        if signal_name != "EnrollStatus":
            return
        result, done = params.unpack()
        _log(f"EnrollStatus: {result!r} done={done}")
        if status_cb is not None:
            status_cb(result)
        if done:
            final[0] = result
            finished.set()

    proxy.connect("g-signal", _on_signal)

    def _raise_cancelled():
        raise FprintdError(
            "EnrollStart", "enrollment cancelled by user (EnrollStop)")

    if cancelled is not None and cancelled.is_set():
        _log("enroll cancelled before EnrollStart")
        try:
            release(proxy)
        except FprintdError as e:
            _log(f"post-cancel Release failed (non-fatal): {e}")
        _raise_cancelled()

    try:
        _call(proxy, "EnrollStart", GLib.Variant("(s)", (finger,)))
    except FprintdError:
        try:
            release(proxy)
        except FprintdError:
            pass
        raise

    deadline = time.monotonic() + ENROLL_TIMEOUT_MS / 1000
    while not finished.is_set():
        if cancelled is not None and cancelled.is_set():
            _log("enroll cancelled by caller")
            # The cancel may have arrived while EnrollStart was in progress,
            # so make sure it is stopped; harmless if it already is.
            for step in (cancel, release):
                try:
                    step(proxy)
                except FprintdError as e:
                    _log(f"post-cancel cleanup failed (non-fatal): {e}")
            _raise_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _log("Enroll timed out waiting for EnrollStatus(done)")
            try:
                cancel(proxy)
            except FprintdError:
                pass
            try:
                release(proxy)
            except FprintdError:
                pass
            raise FprintdError(
                "EnrollStart",
                f"enrollment timed out after {ENROLL_TIMEOUT_MS // 1000}s "
                "waiting for the sensor (no finger on the sensor, or "
                "fprintd hung)",
            )
        finished.wait(timeout=min(0.5, remaining))

    result = final[0]
    try:
        release(proxy)
    except FprintdError as e:
        _log(f"post-enroll Release failed (non-fatal): {e}")

    _log(f"enroll({finger!r}) finished: {result!r}")
    r = str(result).lower()
    if not ("complete" in r or r in ("success", "ok", "added")):
        raise FprintdError(
            "EnrollStart",
            f"enrollment finished with status {result!r} - raw "
            "EnrollStatus string; see fprintd.log for the full sequence",
        )
    return result


def delete_finger(finger, device_path=None, username=None):
    """Delete a finger for the claimed user (DeleteEnrolledFinger(s))."""
    username = username or current_username()
    _log(f"DeleteEnrolledFinger({finger!r}) for {username!r}")
    device_path = device_path or get_device()
    proxy = claim(username, device_path=device_path)
    try:
        _call(proxy, "DeleteEnrolledFinger", GLib.Variant("(s)", (finger,)))
    except FprintdError:
        try:
            release(proxy)
        except FprintdError:
            pass
        raise
    try:
        release(proxy)
    except FprintdError as e:
        _log(f"post-delete Release failed (non-fatal): {e}")
    _log(f"DeleteEnrolledFinger({finger!r}) -> ok")


def current_username():
    return GLib.get_user_name()