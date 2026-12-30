import fcntl
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from extend_display.state import Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.store = Store(Path(self._directory.name) / "state")

    def mode(self, name):
        return stat.S_IMODE((self.store.directory / name).stat().st_mode)

    def test_what_is_saved_is_private_and_read_back(self):
        self.store.save("choices", {"a": 1})

        self.assertEqual(self.store.load("choices"), {"a": 1})
        self.assertEqual(self.mode("choices.json"), 0o600)
        self.assertEqual(stat.S_IMODE(self.store.directory.stat().st_mode), 0o700)
        self.assertEqual(list(self.store.directory.glob("*.part")), [])

    def test_a_missing_or_damaged_file_reads_as_empty(self):
        self.assertEqual(self.store.load("choices"), {})
        self.store.save("choices", {})
        for content in (b"{", b"[1]", b"\xff"):
            (self.store.directory / "choices.json").write_bytes(content)
            self.assertEqual(self.store.load("choices"), {})

    def test_update_saves_the_changes(self):
        with self.store.update("choices") as data:
            data["a"] = 1

        self.assertEqual(self.store.load("choices"), {"a": 1})

    def test_update_that_fails_changes_nothing(self):
        self.store.save("choices", {"a": 1})
        with self.assertRaises(KeyError), self.store.update("choices") as data:
            data["a"] = 2
            raise KeyError

        self.assertEqual(self.store.load("choices"), {"a": 1})

    def test_a_name_is_held_until_its_descriptor_closes(self):
        self.assertFalse(self.store.held("k"))
        descriptor = self.store.hold("k")
        self.assertTrue(self.store.held("k"))

        os.close(descriptor)
        self.assertFalse(self.store.held("k"))

    def test_holding_waits_out_a_reader_that_is_looking(self):
        os.close(self.store.hold("k"))
        probe = os.open(self.store.directory / "k.alive", os.O_RDWR)
        fcntl.flock(probe, fcntl.LOCK_SH)
        threading.Timer(0.05, os.close, [probe]).start()

        self.addCleanup(os.close, self.store.hold("k"))

        self.assertTrue(self.store.held("k"))


if __name__ == "__main__":
    unittest.main()
