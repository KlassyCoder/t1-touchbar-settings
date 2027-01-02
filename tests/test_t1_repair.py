"""Run: /usr/bin/python3 -m unittest discover tests

Uses a temporary fake store; never touches /var/lib or the services."""
import ast
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HELPER = os.path.join(os.path.dirname(__file__), os.pardir, "data", "t1-repair")
ACTIVE, OTHER, FOREIGN = "pair-aa-1f-1", "pair-bb-2f-0", "pair-cc-3f-0"


def load():
    sys.dont_write_bytecode = True
    loader = SourceFileLoader("t1_repair", HELPER)
    mod = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("t1_repair", loader))
    loader.exec_module(mod)
    return mod


def meta(user, fill):
    u = user.encode()
    return b"T1IM\x01\x01\0\0" + bytes([len(u)]) + u + bytes([fill]) * 16 + b"\x07"


class OverwriteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r = load()
        self.r.CATACOMBS = os.path.join(tmp.name, "catacombs")
        self.r.BACKUPS = os.path.join(tmp.name, "backups")
        self.r.FPRINT_STORE = os.path.join(tmp.name, "fprint")
        for name, user, fill in ((ACTIVE, "me", 1), (OTHER, "me", 2),
                                 (FOREIGN, "you", 3)):
            d = os.path.join(self.r.CATACOMBS, name)
            os.makedirs(d)
            for f, data in (("identities.meta", meta(user, fill)),
                            ("master.raw", b"m%d" % fill),
                            ("user.raw", b"u%d" % fill)):
                with open(os.path.join(d, f), "wb") as h:
                    h.write(data)
        with open(os.path.join(self.r.CATACOMBS, "active"), "w") as h:
            h.write(ACTIVE + "\n")
        with open(os.path.join(tmp.name, "keybag.state"), "w") as h:
            h.write("key")
        p = mock.patch.object(self.r.subprocess, "run")
        self.run = p.start()
        self.addCleanup(p.stop)

    def tree(self, root=None):
        root = root or self.r.CATACOMBS
        out = {}
        for d, _, files in os.walk(root):
            for f in files:
                p = os.path.join(d, f)
                with open(p, "rb") as h:
                    out[os.path.relpath(p, root)] = h.read()
        return out

    def call(self, *args):
        buf, code = io.StringIO(), 0
        with mock.patch.object(sys, "argv", ["t1-repair", *args]), \
                contextlib.redirect_stdout(buf):
            try:
                self.r.main()
            except SystemExit as e:
                code = e.code
        return code, json.loads(buf.getvalue())

    def test_refusals_change_nothing(self):
        before = self.tree()
        for cmd in ("fix-active-meta", "restore-keybag"):
            for args in ((OTHER,), (OTHER, "--yes"), (ACTIVE, "--confirm"),
                         (FOREIGN, "--confirm"), ("../x", "--confirm"),
                         ("pair-dd-4f-0", "--confirm")):
                with self.subTest(cmd=cmd, args=args):
                    code, out = self.call(cmd, *args)
                    self.assertEqual(code, 1)
                    self.assertIn("error", out)
        self.assertEqual(self.tree(), before)
        self.assertFalse(os.path.exists(self.r.BACKUPS))
        self.run.assert_not_called()

    def test_confirmed_backs_up_then_copies(self):
        for cmd, names in (("fix-active-meta", ["identities.meta"]),
                           ("restore-keybag", ["master.raw", "user.raw"])):
            with self.subTest(cmd=cmd):
                before = self.tree()
                code, out = self.call(cmd, OTHER, "--confirm")
                self.assertEqual(code, 0, out)
                self.assertEqual(
                    self.tree(os.path.join(out["backup"], "catacombs")), before)
                self.assertTrue(os.path.exists(
                    os.path.join(out["backup"], "keybag.state")))
                want = dict(before)
                for n in names:
                    want[f"{ACTIVE}/{n}"] = before[f"{OTHER}/{n}"]
                self.assertEqual(self.tree(), want)
                mode = os.stat(os.path.join(
                    self.r.CATACOMBS, ACTIVE, names[0])).st_mode
                self.assertEqual(mode & 0o777, 0o600)

    def test_failed_copy_is_rolled_back(self):
        before, real, calls = self.tree(), os.replace, []

        def flaky(src, dst):
            calls.append(dst)
            if len(calls) == 2:
                raise OSError("disk")
            real(src, dst)

        with mock.patch.object(self.r.os, "replace", flaky):
            code, _ = self.call("restore-keybag", OTHER, "--confirm")
        self.assertEqual(code, 1)
        self.assertEqual(self.tree(), before)
        self.run.assert_not_called()

    def test_wipe_moves_the_mirror_too(self):
        mdir = self.r.mirror_dir_for("me")
        os.makedirs(mdir)
        with open(os.path.join(mdir, "7"), "w") as h:
            h.write("FP3x")
        before = self.tree()
        code, out = self.call("wipe")
        self.assertEqual(code, 0, out)
        self.assertEqual(os.listdir(self.r.CATACOMBS), [])
        self.assertEqual(os.listdir(mdir), [])
        self.assertEqual(self.tree(out["moved_to"]),
                         {**before, "fprintd-mirror/me/7": b"FP3x"})
        units = [c.args[0][-1] for c in self.run.call_args_list]
        self.assertEqual(units, [self.r.BROKER_UNIT, self.r.FPRINTD_UNIT])

    def test_passwordless_helper_refuses_admin_commands(self):
        before = self.tree()
        real = os.path.realpath(HELPER)
        with mock.patch.object(self.r, "PASSWORDLESS_PATH", real), \
                mock.patch.dict(os.environ, {"PKEXEC_UID": "1000"}):
            for cmd in self.r.ADMIN_COMMANDS:
                code, out = self.call(cmd, OTHER, "--confirm")
                self.assertEqual(code, 1)
                self.assertIn("t1-repair-admin", out["error"])
        self.assertEqual(self.tree(), before)
        self.run.assert_not_called()

    def test_admin_lists_match(self):
        app = os.path.join(os.path.dirname(HELPER), os.pardir,
                           "t1touchbar", "repair.py")
        with open(app) as h:
            tree = ast.parse(h.read())
        lists = [ast.literal_eval(n.value) for n in tree.body
                 if isinstance(n, ast.Assign)
                 and n.targets[0].id == "ADMIN_COMMANDS"]
        self.assertEqual(lists, [self.r.ADMIN_COMMANDS])

    def test_template_detected_from_user_raw(self):
        d = os.path.join(self.r.CATACOMBS, ACTIVE)
        for size, missing in ((9800, False), (120, True)):
            with open(os.path.join(d, "master.raw"), "wb") as h:
                h.write(b"LTFC" + bytes(148))
            with open(os.path.join(d, "user.raw"), "wb") as h:
                h.write(bytes(size))
            st = self.r.gen_state(d, ACTIVE)
            self.assertEqual(st["no_template"], missing)
            self.assertFalse(st["orphaned"])

    def test_sync_mirror_uses_hex_finger_names(self):
        d = os.path.join(self.r.CATACOMBS, ACTIVE, "identities.meta")
        with open(d, "wb") as h:
            h.write(meta("me", 1)[:-1] + bytes([10]))

        def fake_run(cmd, **_):
            if cmd[0] == "fp3gen":
                with open(cmd[1], "w") as h:
                    h.write("x")
            return mock.Mock(returncode=0, stdout="", stderr="")

        self.run.side_effect = fake_run
        with mock.patch.object(self.r, "find_fp3gen", lambda: "fp3gen"), \
                mock.patch.object(self.r, "t1list_query", dict):
            code, out = self.call("sync-mirror")
        self.assertEqual(code, 0, out)
        self.assertEqual(os.listdir(self.r.mirror_dir_for("me")), ["a"])

    def test_relay_state(self):
        for text, want in (
                ("LoadState=loaded\nActiveState=activating\n"
                 "SubState=auto-restart\nNRestarts=22\n",
                 {"load": "loaded", "active": "activating",
                  "sub": "auto-restart", "restarts": 22}),
                ("", {"load": "unknown", "active": "unknown", "sub": "",
                      "restarts": 0})):
            self.run.return_value = mock.Mock(stdout=text)
            self.assertEqual(self.r.relay_state(), want)

    def test_touch_bar_brightness(self):
        root = os.path.dirname(self.r.CATACOMBS)
        self.r.TB_BACKLIGHT = os.path.join(root, "bl")
        self.r.TB_SAVED = os.path.join(root, "state", "brightness")

        def level(new=None):
            if new is not None:
                with open(self.r.TB_BACKLIGHT, "w") as h:
                    h.write(new)
            with open(self.r.TB_BACKLIGHT) as h:
                return h.read()

        level("2")
        self.assertEqual(self.call("tb-brightness-apply")[0], 0)
        self.assertEqual(level(), "2")  # nothing saved: left alone
        for bad in ("off", "0", ""):
            self.assertEqual(self.call("tb-brightness", bad)[0], 1)
        self.assertFalse(os.path.exists(self.r.TB_SAVED))
        self.assertEqual(self.call("tb-brightness", "dim")[0], 0)
        self.assertEqual(level(), "1")
        level("2")  # what startup does
        self.assertEqual(self.call("tb-brightness-apply")[0], 0)
        self.assertEqual(level(), "1")
        os.unlink(self.r.TB_BACKLIGHT)  # no Touch Bar: not an error
        self.assertEqual(self.call("tb-brightness-apply")[0], 0)
        self.assertFalse(os.path.exists(self.r.TB_BACKLIGHT))


if __name__ == "__main__":
    unittest.main()
