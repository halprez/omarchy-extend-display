import unittest

from extend_display import server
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


if __name__ == "__main__":
    unittest.main()
