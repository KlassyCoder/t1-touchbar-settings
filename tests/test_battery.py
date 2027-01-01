"""Battery page text and the helper's checks. Never touches the SMC."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), os.pardir))

from t1touchbar.pages import battery  # noqa: E402
from t1touchbar.pages.common import explain  # noqa: E402
import test_t1_repair  # noqa: E402


class TextTest(unittest.TestCase):
    def test_describe(self):
        for args, text in (
                ((70, "Discharging", False, 80), "On battery."),
                ((70, "Charging", True, 80), "It will stop at 80%"),
                ((80, "Charging", True, 80), "It will stop at 80%"),
                ((85, "Charging", True, 80), "should stop shortly"),
                ((70, "Charging", True, 100), "Charging."),
                ((70, "Charging", True, None), "Charging."),
                ((80, "Full", True, 80), "stopped at your limit"),
                ((78, "Not charging", True, 80), "stopped at your limit"),
                ((82, "Full", True, 80), "stopped at your limit"),
                ((83, "Full", True, 80), "Above your limit. It will stay"),
                ((70, "Not charging", True, 80), "but not charging"),
                ((95, "Discharging", True, 80), "still using the battery"),
                ((100, "Full", True, 100), "Fully charged."),
                ((97, "Full", True, 100), "Fully charged."),
                ((90, "Full", True, None), "but not charging"),
                ((50, "", True, 100), "but not charging")):
            with self.subTest(args=args):
                self.assertIn(text, battery.describe(*args))

    def test_snap(self):
        self.assertEqual([battery.snap(v) for v in (0, 52.4, 52.5, 88, 120)],
                         [50, 50, 55, 90, 100])

    def test_errors(self):
        self.assertIn("changed", explain("t1-repair battery-limit 80 exited "
                                         "-1: timed out after 90 seconds"))
        self.assertIn("read", explain("t1-repair battery exited 1: timed out"))

    def test_read_battery(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(battery.read_battery(root))
            for name, files in (
                    ("ADP1", {"type": "Mains", "online": "1"}),
                    ("BAT0", {"type": "Battery", "status": "Full",
                              "capacity": "87", "charge_now": "3780000",
                              "charge_full": "4209000"}),
                    ("mouse", {"type": "Battery", "scope": "Device",
                               "capacity": "5"})):
                os.mkdir(os.path.join(root, name))
                for f, text in files.items():
                    with open(os.path.join(root, name, f), "w") as h:
                        h.write(text + "\n")
            self.assertEqual(battery.read_battery(root), (90, "Full", True))


class HelperTest(test_t1_repair.OverwriteTest):
    # Only the setup and call() are wanted from the parent.
    for _name in dir(test_t1_repair.OverwriteTest):
        if _name.startswith("test_"):
            locals()[_name] = None
    del _name

    def setUp(self):
        super().setUp()
        root = os.path.dirname(self.r.CATACOMBS)
        self.r.PRODUCT_NAME = os.path.join(root, "product")
        self.model("MacBookPro13,2")
        p = mock.patch.object(self.r.os, "access", return_value=True)
        p.start()
        self.addCleanup(p.stop)
        self.smc = mock.Mock(returncode=0, stdout="80\n", stderr="")

        def run(cmd, **_):
            if cmd[0] == "systemctl":
                return mock.Mock(stdout="enabled\n" if self.unit in cmd
                                 else "not-found\n")
            return self.smc

        self.unit = None
        self.run.side_effect = run

    def model(self, name):
        with open(self.r.PRODUCT_NAME, "w") as h:
            h.write(name + "\n")

    def test_read(self):
        self.assertEqual(self.call("battery"), (0, {
            "supported": True, "limit": 80, "other_service": None}))
        self.unit = "mbp-charge-limit.service"
        self.assertEqual(self.call("battery")[1]["other_service"], self.unit)

    def test_set(self):
        for value in ("50", "80", "100"):
            self.assertEqual(self.call("battery-limit", value),
                             (0, {"limit": 80}))
            self.assertEqual(self.run.call_args[0][0][1:], ["set", value])

    def test_refused_without_running_anything(self):
        for value in ("49", "101", "80.5", "-1", "abc", "", "\u0668\u0660"):
            self.assertEqual(self.call("battery-limit", value)[0], 1)
        self.model("MacBookPro15,1")
        self.assertEqual(self.call("battery-limit", "80")[0], 1)
        self.assertEqual(self.call("battery"), (0, {
            "supported": False, "limit": None, "other_service": None}))
        self.run.assert_not_called()

    def test_failure_is_reported(self):
        self.smc = mock.Mock(returncode=1, stdout="", stderr="Failed: x\n")
        for args in (("battery",), ("battery-limit", "80")):
            self.assertEqual(self.call(*args), (1, {"error": "Failed: x"}))

    def test_no_password_needed(self):
        self.assertFalse({"battery", "battery-limit"}
                         & set(self.r.ADMIN_COMMANDS))


if __name__ == "__main__":
    unittest.main()
