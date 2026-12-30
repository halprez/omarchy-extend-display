import io
import json
import unittest

from extend_display.desktop import Failed
from extend_display.hypr import Hyprland, Mismatch


def monitor(name="XD-1", **changes):
    return {
        "id": 3,
        "name": name,
        "description": f"Example {name}",
        "width": 1920,
        "height": 1080,
        "refreshRate": 60.0,
        "x": 1920,
        "y": 0,
        "scale": 1.0,
        "transform": 0,
        "availableModes": ["1920x1080@60.00Hz", "1600x900@74.97Hz"],
        "activeWorkspace": {"id": 2},
        "focused": False,
        **changes,
    }


class Fake:
    def __init__(self, monitors=(), clients=(), answer="ok\n"):
        self.monitors, self.clients, self.answer = list(monitors), list(clients), answer
        self.commands = []

    def __call__(self, argv, **kwargs):
        if argv[1:] == ["monitors", "-j"]:
            return json.dumps(self.monitors)
        if argv[1:] == ["clients", "-j"]:
            return json.dumps(self.clients)
        self.commands.append(argv[1:])
        return self.answer


def hyprland(fake):
    return Hyprland({}, run=fake, sleep=lambda seconds: None)


REQUEST = dict(resolution=(1920, 1080), refresh=60, position=(1920, 0), scale=1)


class Queries(unittest.TestCase):
    def test_reads_monitors_with_modes_and_rotation(self):
        (found,) = hyprland(Fake([monitor(transform=3)])).monitors()
        self.assertEqual(found.resolution, (1920, 1080))
        self.assertEqual(found.modes, ((1920, 1080, 60.0), (1600, 900, 74.97)))
        self.assertEqual(found.rotation, 270)

    def test_a_flipped_transform_maps_to_its_rotation(self):
        for transform, rotation in enumerate((0, 90, 180, 270, 0, 90, 180, 270)):
            (found,) = hyprland(Fake([monitor(transform=transform)])).monitors()
            self.assertEqual(found.rotation, rotation)

    def test_finds_a_physical_monitor_by_description_only_when_unambiguous(self):
        twins = [monitor("DP-1", description="Same"), monitor("DP-2", description="Same")]
        fake = Fake([monitor("DP-3"), *twins])
        self.assertEqual(hyprland(fake).monitor_described("Example DP-3").name, "DP-3")
        self.assertIsNone(hyprland(fake).monitor_described("Same"))
        self.assertIsNone(hyprland(fake).monitor_described("Absent"))

    def test_reads_windows(self):
        client = {
            "address": "0xabc",
            "pid": 5,
            "title": "t",
            "monitor": 3,
            "workspace": {"id": 2},
            "fullscreen": 2,
        }
        (window,) = hyprland(Fake(clients=[client])).windows()
        self.assertEqual((window.address, window.pid, window.workspace), ("0xabc", 5, 2))
        self.assertTrue(window.fullscreen)

    def test_a_minimized_window_has_no_workspace_number(self):
        client = {
            "address": "0xabc",
            "pid": 5,
            "title": "x",
            "monitor": 0,
            "workspace": {"name": "special:minimized"},
            "fullscreen": 0,
        }
        (window,) = hyprland(Fake(clients=[client])).windows()
        self.assertIsNone(window.workspace)


class Place(unittest.TestCase):
    def test_sends_a_lua_rule_and_returns_what_hyprland_applied(self):
        fake = Fake([monitor()])
        applied = hyprland(fake).place("XD-1", **REQUEST)
        self.assertEqual(applied.position, (1920, 0))
        self.assertEqual(
            fake.commands,
            [
                [
                    "eval",
                    'hl.monitor({ output = "XD-1", mode = "1920x1080@60", '
                    'position = "1920x0", scale = 1, transform = 0 })',
                ]
            ],
        )

    def test_reports_every_value_hyprland_changed(self):
        fake = Fake([monitor(scale=1.2, x=0)])
        with self.assertRaises(Mismatch) as caught:
            hyprland(fake).place("XD-1", **{**REQUEST, "scale": 1.25})
        self.assertEqual(caught.exception.fields, ("position", "scale"))
        self.assertEqual(caught.exception.actual.scale, 1.2)

    def test_nothing_unchecked_reaches_lua(self):
        hostile = (
            ("name", 'X" })os.exit()--'),
            ("resolution", ("1920", 1080)),
            ("refresh", float("nan")),
            ("position", (0, "0")),
            ("scale", True),
            ("transform", 8),
        )
        for field, value in hostile:
            fake = Fake([monitor()])
            request = {"name": "XD-1", **REQUEST, field: value}
            with self.subTest(field), self.assertRaises(ValueError):
                hyprland(fake).place(request.pop("name"), **request)
            self.assertEqual(fake.commands, [])


class Tolerated(unittest.TestCase):
    def test_only_the_tolerated_fields_may_differ(self):
        stale = Fake([monitor(x=0)])
        actual = hyprland(stale).place("XD-1", **REQUEST, tolerate=("position",))
        self.assertEqual(actual.position, (0, 0))
        with self.assertRaises(Mismatch):
            hyprland(Fake([monitor(x=0, scale=2.0)])).place(
                "XD-1", **REQUEST, tolerate=("position",)
            )


class Commands(unittest.TestCase):
    def test_outputs_and_window_dispatchers(self):
        fake = Fake()
        compositor = hyprland(fake)
        compositor.create_output("XD-1")
        compositor.remove_output("XD-1")
        compositor.move_window("0x1f", monitor="DP-1")
        compositor.move_window("0x1f", workspace=4)
        compositor.fullscreen("0x1f")
        compositor.close("0x1f")
        selector = 'window = "address:0x1f"'
        self.assertEqual(
            fake.commands,
            [
                ["output", "create", "headless", "XD-1"],
                ["output", "remove", "XD-1"],
                [
                    "eval",
                    f'hl.dispatch(hl.dsp.window.move({{ monitor = "DP-1", {selector}, '
                    "follow = false }))",
                ],
                [
                    "eval",
                    f'hl.dispatch(hl.dsp.window.move({{ workspace = "4", {selector}, '
                    "follow = false }))",
                ],
                [
                    "eval",
                    'hl.dispatch(hl.dsp.window.fullscreen({ mode = "fullscreen", '
                    f'action = "set", {selector} }}))',
                ],
                ["eval", f"hl.dispatch(hl.dsp.window.close({{ {selector} }}))"],
            ],
        )

    def test_bad_targets_are_refused_before_running(self):
        fake = Fake()
        compositor = hyprland(fake)
        for attempt in (
            lambda: compositor.close('0x1" })'),
            lambda: compositor.move_window("0x1", monitor="a b"),
            lambda: compositor.move_window("0x1"),
            lambda: compositor.create_output("-x"),
        ):
            with self.assertRaises(ValueError):
                attempt()
        self.assertEqual(fake.commands, [])

    def test_an_answer_other_than_ok_is_a_failure(self):
        with self.assertRaises(Failed):
            hyprland(Fake(answer="error: no such window\n")).close("0x1")


class Events(unittest.TestCase):
    def test_splits_each_line_into_name_and_data(self):
        stream = io.StringIO("configreloaded>>\nworkspace>>3\n")
        self.assertEqual(
            list(hyprland(Fake()).events(connect=lambda: stream)),
            [("configreloaded", ""), ("workspace", "3")],
        )
