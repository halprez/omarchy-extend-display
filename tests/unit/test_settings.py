import unittest

from extend_display import Rejected
from extend_display.settings import Monitor, Overrides, Settings, allowed_fps, resolve

MONITOR = Monitor(
    resolution=(1920, 1080),
    rotation=270,
    scale=1,
    refresh=59.94,
    modes=((1920, 1080, 59.94), (1920, 1080, 74.97), (5120, 1440, 60.0)),
)
NONE = Overrides()


class Precedence(unittest.TestCase):
    def test_current_mode_when_nobody_chose(self):
        self.assertEqual(
            resolve(MONITOR, NONE, NONE, allow_changes=True),
            Settings((1920, 1080), 270, 1, 60),
        )

    def test_server_default_beats_current_mode(self):
        result = resolve(MONITOR, Overrides(rotation=0, fps=30), NONE, allow_changes=True)
        self.assertEqual((result.rotation, result.fps), (0, 30))

    def test_client_choice_beats_server_default(self):
        result = resolve(
            MONITOR,
            Overrides(resolution=(1280, 720), scale=1.5),
            Overrides(resolution=(1600, 900)),
            allow_changes=True,
        )
        self.assertEqual((result.resolution, result.scale), ((1600, 900), 1.5))

    def test_rotation_zero_is_a_choice(self):
        result = resolve(MONITOR, NONE, Overrides(rotation=0), allow_changes=True)
        self.assertEqual(result.rotation, 0)

    def test_current_values_outside_the_options_move_to_the_nearest(self):
        monitor = Monitor((2880, 1800), 0, 1.6, 50.0, ((2880, 1800, 50.0),))
        result = resolve(monitor, NONE, NONE, allow_changes=True)
        self.assertEqual((result.scale, result.fps), (1.5, 60))


class Locked(unittest.TestCase):
    def test_changing_any_locked_value_is_rejected(self):
        changes = {"resolution": (1280, 720), "rotation": 0, "scale": 2, "fps": 30}
        for field, value in changes.items():
            with self.subTest(field), self.assertRaises(Rejected) as caught:
                resolve(MONITOR, NONE, Overrides(**{field: value}), allow_changes=False)
            self.assertEqual((caught.exception.code, caught.exception.field), ("locked", field))

    def test_asking_for_the_locked_value_is_not_a_change(self):
        defaults = Overrides(resolution=(1280, 720))
        result = resolve(MONITOR, defaults, defaults, allow_changes=False)
        self.assertEqual(result.resolution, (1280, 720))

    def test_resolution_as_decoded_from_json(self):
        defaults = Overrides(resolution=(1280, 720))
        choice = Overrides(resolution=[1280, 720])
        result = resolve(MONITOR, defaults, choice, allow_changes=False)
        self.assertEqual(result.resolution, (1280, 720))


class Ranges(unittest.TestCase):
    def assert_invalid(self, **choice):
        with self.assertRaises(Rejected) as caught:
            resolve(MONITOR, NONE, Overrides(**choice), allow_changes=True)
        self.assertEqual(caught.exception.code, "invalid_value")
        self.assertEqual(caught.exception.field, next(iter(choice)))

    def test_resolution_limits(self):
        for resolution in ((640, 480), (3840, 2160), (5120, 1440)):
            with self.subTest(resolution):
                resolve(MONITOR, NONE, Overrides(resolution=resolution), allow_changes=True)
        for resolution in ((639, 480), (640, 479), (3841, 2160), (3840, 2161)):
            with self.subTest(resolution):
                self.assert_invalid(resolution=resolution)

    def test_values_outside_the_options(self):
        self.assert_invalid(rotation=45)
        self.assert_invalid(scale=1.1)
        self.assert_invalid(fps=50)
        self.assert_invalid(fps=144)

    def test_high_frame_rates_only_if_the_monitor_has_them(self):
        self.assertEqual(allowed_fps(MONITOR), (30, 60, 75))

    def test_invalid_server_default_is_rejected_too(self):
        with self.assertRaises(Rejected):
            resolve(MONITOR, Overrides(scale=3), NONE, allow_changes=True)


if __name__ == "__main__":
    unittest.main()
