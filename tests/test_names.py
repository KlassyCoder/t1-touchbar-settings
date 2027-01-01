import os
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(__file__), os.pardir))

from t1touchbar import names  # noqa: E402


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        for name, fn in (("load", lambda: dict(self.store)),
                         ("_save", self._save)):
            p = mock.patch.object(names, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def _save(self, new):
        self.store = new

    def test_slots(self):
        pick = names.pick_slot
        self.assertEqual(pick("Left thumb", []), "left-thumb")
        self.assertEqual(pick("right index 1", []), "right-index-finger")
        self.assertEqual(pick("right index 2", ["right-index-finger"]),
                         "right-thumb")
        self.assertEqual(pick("caf\u00e9", ["right-index-finger"]),
                         "right-thumb")
        self.assertEqual(len(set(names.SLOTS)), 10)

    def test_rename_and_reset(self):
        names.put("left-thumb", "  Work  ")
        self.assertEqual(names.get("left-thumb"), "Work")
        names.put("left-thumb", " ")
        self.assertEqual(names.get("left-thumb"), "Left thumb")
        self.assertEqual(self.store, {})

    def test_suggestion_is_unused(self):
        names.put("left-thumb", "Fingerprint 2")
        self.assertEqual(names.suggest(["left-thumb"]), "Fingerprint 3")


if __name__ == "__main__":
    unittest.main()
