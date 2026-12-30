import json
import re
import unittest
from pathlib import Path

from extend_display import Rejected
from extend_display.protocol import MAX_LINE, encode, opaque_id, parse

SESSION = "0" * 32
MONITOR = "a" * 16
HOSTILE_NAME = '<img src=x>"; touch /tmp/x'
DOC = (Path(__file__).parents[2] / "docs" / "protocol.md").read_text(encoding="utf-8")


def message(kind="hello", **fields):
    if kind == "hello":
        fields = {"name": "laptop", **fields}
    return {"v": 1, "type": kind, "session": SESSION, **fields}


def line(value):
    return json.dumps(value).encode()


class Parsing(unittest.TestCase):
    def assert_rejected(self, raw, code="bad_message"):
        with self.assertRaises(Rejected) as caught:
            parse(raw)
        self.assertEqual(caught.exception.code, code)

    def test_round_trip(self):
        self.assertEqual(parse(encode(message())), message())

    def test_hostile_name_is_accepted_as_plain_text(self):
        self.assertEqual(parse(line(message(name=HOSTILE_NAME)))["name"], HOSTILE_NAME)

    def test_unknown_version(self):
        self.assert_rejected(line({**message(), "v": 2}), "bad_version")

    def test_not_a_message(self):
        for raw in (b"", b"nope", b"[]", b"1", b"\xff", b"[" * 60000,
                    b'{"v":' + b"9" * 5000 + b"}"):
            with self.subTest(raw[:20]):
                self.assert_rejected(raw)

    def test_closed_schema(self):
        cases = {
            "unknown type": message("run"),
            "type not a string": {**message(), "type": []},
            "unknown field": message(extra=1),
            "missing field": {"v": 1, "type": "hello", "session": SESSION},
            "boolean version": {**message(), "v": True},
            "wrong type": message(name=7),
            "forgotten not a boolean": message(forgotten="yes"),
            "empty string": message(name=""),
            "oversized string": message(name="x" * 129),
            "newline": message(name="a\nb"),
            "escape": message(name="a\x1b[0m"),
            "bidi override": message(name="a\u202eb"),
            "lone surrogate": message(name="a\ud800"),
            "unsafe session": {**message(), "session": "../" + "0" * 29},
            "unsafe monitor id": message("paired", monitor="../../etc/passwd"),
            "boolean port": message("pair", monitor=MONITOR, port=True, pin="0000"),
            "bad pin": message("pair", monitor=MONITOR, port=48089, pin="00000"),
            "boolean scale": message(
                "reserve", monitors=[{"monitor": MONITOR, "choices": {"scale": True}}]),
            "unknown choice": message(
                "reserve", monitors=[{"monitor": MONITOR, "choices": {"exec": "x"}}]),
            "no monitors": message("reserve", monitors=[]),
            "too many monitors": message("heartbeat", video=[MONITOR] * 17),
            "unknown code": message("error", code="oops"),
        }
        for name, value in cases.items():
            with self.subTest(name):
                self.assert_rejected(line(value))

    def test_duplicate_keys_and_non_finite_numbers(self):
        valid = line(message()).decode()
        self.assert_rejected(valid.replace('"v": 1', '"v": 1, "v": 1').encode())
        self.assert_rejected(valid.replace('"v": 1', '"v": NaN').encode())

    def test_size_limit(self):
        self.assert_rejected(line(message()).ljust(MAX_LINE + 1))

    def test_nothing_invalid_is_sent(self):
        with self.assertRaises(Rejected):
            encode(message(extra=1))


class OpaqueId(unittest.TestCase):
    def test_stable_and_safe_for_paths(self):
        identifier = opaque_id("host", "../; rm -rf")
        self.assertEqual(identifier, opaque_id("host", "../; rm -rf"))
        self.assertRegex(identifier, r"^[0-9a-f]{16}$")

    def test_depends_on_every_part_and_their_boundaries(self):
        ids = {opaque_id("a", "bc"), opaque_id("ab", "c"), opaque_id("z", "bc")}
        self.assertEqual(len(ids), 3)


class Documentation(unittest.TestCase):
    def test_every_message_example_is_valid(self):
        examples = [
            example
            for block in re.findall(r"```jsonl\n(.*?)```", DOC, re.S)
            for example in block.splitlines()
        ]
        kinds = {parse(example.encode())["type"] for example in examples}
        self.assertEqual(kinds, {
            "hello", "offer", "preferences", "accepted", "pair", "paired", "reserve",
            "reserved", "show", "shown", "heartbeat", "reclaim", "close", "error",
        })

    def test_status_examples_are_json(self):
        blocks = re.findall(r"```json\n(.*?)```", DOC, re.S)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertEqual(json.loads(block)["v"], 1)


if __name__ == "__main__":
    unittest.main()
