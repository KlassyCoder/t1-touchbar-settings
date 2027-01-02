"""The status messages shown in the app. Needs GTK, but no display."""
import copy
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(__file__), os.pardir))

from t1touchbar import repair  # noqa: E402
from t1touchbar.pages import touchbar  # noqa: E402

TOUCH_ID = {
    "active": "pair-a",
    "generations": [{"dir": "/x/pair-a", "no_template": False},
                    {"dir": "/x/pair-old", "no_template": True}],
    "chip": {"identities": [{"finger": 10}]},
    "mirror": {"files": [{"name": "a", "fp3_valid": True}]},
}
TOUCH_BAR = {
    "ibridge": {"path": "/p", "config": 2},
    "dri_touchbar": {"exists": True},
    "services": {"t1-touchbar-hw.service": {"active": "active"}},
    "touchbar_t1_unit": {"ok": True},
}


class TouchIdTest(unittest.TestCase):
    def check(self, **changes):
        return repair.check({**TOUCH_ID, **changes})

    def test_healthy(self):
        self.assertEqual(self.check(), ("No problems found.", False))

    def test_repair_offered_only_when_it_can_help(self):
        bad = {"files": [{"name": "a", "fp3_valid": False}]}
        self.assertTrue(self.check(mirror={"files": []})[1])
        self.assertTrue(self.check(mirror=bad)[1])
        self.assertFalse(self.check(chip={"identities": []})[1])
        self.assertFalse(self.check(chip={"error": "x"})[1])

    def test_key_relay(self):
        def relay(active, restarts=0):
            return self.check(relay={"active": active, "restarts": restarts})

        for state in (("activating", 22), ("failed", 0)):
            self.assertIn("stopped working", relay(*state)[0])
        # A restart comes first, so no list repair is offered.
        self.assertFalse(self.check(
            mirror={"files": []},
            relay={"active": "activating", "restarts": 22})[1])
        self.assertIn("starting", relay("activating", 1)[0])
        # Stopped during a scan, recovered after retries, or not installed.
        for state in (("inactive", 0), ("active", 5), ("unknown", 0)):
            self.assertEqual(relay(*state), ("No problems found.", False))

    def test_empty_data_in_use(self):
        gens = [{"dir": "/x/pair-a", "no_template": True}]
        self.assertIn("empty", self.check(generations=gens)[0])


class TouchBarTest(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(touchbar.check(TOUCH_BAR), [])

    def test_problems(self):
        for path, value, text in (
                (("ibridge", "path"), None, "wasn't found"),
                (("ibridge", "config"), 0, "Set up again"),
                (("dri_touchbar", "exists"), False, "Set up again"),
                (("services", "t1-touchbar-hw.service"),
                 {"active": "failed"}, "Restart"),
                (("touchbar_t1_unit", "ok"), False, "two minutes")):
            with self.subTest(path=path):
                tb = copy.deepcopy(TOUCH_BAR)
                tb[path[0]][path[1]] = value
                problems = touchbar.check(tb)
                self.assertEqual(len(problems), 1)
                self.assertIn(text, problems[0])


if __name__ == "__main__":
    unittest.main()
