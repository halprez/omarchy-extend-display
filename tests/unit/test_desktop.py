import json
import subprocess
import traceback
import unittest

from extend_display import Rejected
from extend_display.desktop import Failed, run, session_environment

INSTANCE = {"instance": "abc_1_2", "wl_socket": "wayland-1"}


def answering(instances):
    return lambda argv, **kwargs: json.dumps(instances)


class SessionEnvironment(unittest.TestCase):
    def test_points_at_the_only_live_instance(self):
        env = session_environment(
            {"XDG_RUNTIME_DIR": "/run/user/7", "HOME": "/h"}, run=answering([INSTANCE])
        )
        self.assertEqual(env["HYPRLAND_INSTANCE_SIGNATURE"], "abc_1_2")
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-1")
        self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/user/7/bus")
        self.assertEqual(env["HOME"], "/h")

    def test_finds_the_runtime_directory_when_ssh_gives_none(self):
        env = session_environment({}, run=answering([INSTANCE]))
        self.assertRegex(env["XDG_RUNTIME_DIR"], r"^/run/user/\d+$")

    def test_refuses_zero_several_or_unreadable_instances(self):
        def broken(argv, **kwargs):
            raise Failed("hyprctl exited with 1")

        for name, fake in (
            ("none", answering([])),
            ("two", answering([INSTANCE, INSTANCE])),
            ("garbage", lambda argv, **kwargs: "nope"),
            ("failing", broken),
        ):
            with self.subTest(name), self.assertRaises(Rejected) as caught:
                session_environment({}, run=fake)
            self.assertEqual(caught.exception.code, "no_graphical_session")


class Run(unittest.TestCase):
    def test_returns_output_and_always_sets_a_timeout_without_a_shell(self):
        seen = {}

        def runner(argv, **kwargs):
            seen.update(kwargs, argv=argv)
            return subprocess.CompletedProcess(argv, 0, "out", "")

        self.assertEqual(run(["tool", "a b"], runner=runner), "out")
        self.assertEqual(seen["argv"], ["tool", "a b"])
        self.assertGreater(seen["timeout"], 0)
        self.assertNotIn("shell", seen)

    def test_failures_show_the_arguments_nowhere_in_the_traceback(self):
        def timing_out(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 1)

        def failing(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "4821", "4821")

        def missing(argv, **kwargs):
            raise FileNotFoundError(2, "No such file")

        for runner in (timing_out, failing, missing):
            with self.subTest(runner.__name__):
                try:
                    run(["tool", "4821"], runner=runner)
                except Failed as error:
                    shown = "".join(traceback.format_exception(error))
                    self.assertNotIn("'4821'", shown)
                    self.assertNotIn("tool 4821", str(error))
                else:
                    self.fail("did not fail")
