import queue
import unittest
from unittest import mock

from extend_display import Rejected, server
from extend_display.desktop import Failed

from .lender_case import KEY


class SupervisionTest(unittest.TestCase):
    environ = {"SSH_CONNECTION": "192.0.2.7 50000 192.0.2.1 22"}

    def test_the_session_runs_in_a_unit_that_always_cleans_up(self):
        argv = server.supervised_argv(KEY, self.environ, python="/usr/bin/python3")

        self.assertEqual(argv[:6], ["systemd-run", "--user", "--pipe", "--wait", "--collect", "--quiet"])
        self.assertIn(f"--unit=extend-display-lend-{KEY}.service", argv)
        self.assertIn(
            "--property=ExecStopPost=/usr/bin/python3 -P -m extend_display.server "
            f"cleanup {KEY}",
            argv,
        )
        self.assertEqual(argv[-6:], ["/usr/bin/python3", "-P", "-m", "extend_display.server", "session", KEY])

    def test_only_our_opaque_keys_name_units(self):
        with self.assertRaises(ValueError):
            server.supervised_argv("../x", self.environ)

    def test_serve_becomes_systemd_run_only_under_ssh(self):
        executed = []
        server.serve(dict(self.environ), execute=lambda *call: executed.append(call))
        program, argv, env = executed[0]
        self.assertEqual((program, argv[0]), ("systemd-run", "systemd-run"))
        self.assertIn("XDG_RUNTIME_DIR", env)

        with self.assertRaises(Failed):
            server.serve({}, execute=lambda *call: executed.append(call))
        self.assertEqual(len(executed), 1)

class ReloadTest(unittest.TestCase):
    def test_only_reloads_reach_the_session_as_reloads(self):
        lender, session, inbox = mock.Mock(), mock.Mock(), queue.Queue()
        lender.hyprland.events.return_value = [("workspace", "3"), ("configreloaded", "")]

        server._watch_reloads(lender, inbox)
        inbox.put(None)
        while not inbox.empty():
            server._deliver(session, inbox.get())

        self.assertEqual(session.mock_calls, [mock.call.reload(), mock.call.receive(None)])

    def test_without_events_the_session_goes_on(self):
        for error in (Failed("no socket"), Rejected("no_graphical_session")):
            lender = mock.Mock()
            lender.hyprland.events.side_effect = error
            with self.subTest(error=error), self.assertLogs(server.log, "WARNING"):
                server._watch_reloads(lender, queue.Queue())


if __name__ == "__main__":
    unittest.main()
