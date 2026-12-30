import json
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from extend_display.desktop import Failed
from extend_display.sunshine import Api, Instance, check_version, stop


class Sunshine:
    """The web API as far as we use it: status and JSON per request."""

    def __init__(self, *, has_password=True, pairings=(), refuse_connections=0):
        self.has_password = has_password
        self.pairings = list(pairings)
        self.refuse_connections = refuse_connections
        self.requests = []

    def __call__(self, timeout):
        return _Connection(self)

    def answer(self, method, path, body):
        if path == "/api/password":
            self.has_password = True
            return 200, {"status": True}
        if not self.has_password:
            return 307, None
        if path == "/api/csrf-token":
            return 200, {"csrf_token": "token"}
        if method == "GET":
            return 200, {"pairings": self.pairings}
        return 200, {"status": True}


class _Connection:
    def __init__(self, server):
        self.server = server

    def request(self, method, path, body, headers):
        if self.server.refuse_connections:
            self.server.refuse_connections -= 1
            raise ConnectionRefusedError
        self.body = body and json.loads(body)
        self.server.requests.append((method, path, self.body, headers))
        self.method, self.path = method, path

    def getresponse(self):
        self.status, self.data = self.server.answer(self.method, self.path, self.body)
        return self

    def read(self):
        return json.dumps(self.data).encode()

    def close(self):
        pass


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class InstanceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "instance"
        self.instance = Instance(self.directory, name="laptop XD-1", output="XD-1", port=48089)
        self.instance.prepare()

    def read(self, name):
        return (self.directory / name).read_text()

    def api(self, server):
        clock = Clock()
        return Api(self.instance, connect=server, clock=clock, sleep=clock.sleep)


class Prepare(InstanceTest):
    def test_state_is_private(self):
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        for name in ("state.json", "password", "apps.json", "sunshine.conf"):
            mode = stat.S_IMODE((self.directory / name).stat().st_mode)
            self.assertEqual(mode, 0o600, name)

    def test_identity_and_password_survive_another_run(self):
        before = self.read("state.json"), self.read("password")
        Instance(self.directory, name="other", output="XD-2", port=48189).prepare()
        self.assertEqual((self.read("state.json"), self.read("password")), before)
        self.assertIn("port = 48189\n", self.read("sunshine.conf"))

    def test_config_captures_the_output_with_wlr_and_stays_in_its_directory(self):
        config = dict(
            line.split(" = ", 1) for line in self.read("sunshine.conf").splitlines()
        )
        self.assertEqual(config["capture"], "wlr")
        self.assertEqual(config["output_name"], "XD-1")
        self.assertEqual(config["origin_web_ui_allowed"], "pc")
        for key in ("file_state", "credentials_file", "file_apps", "pkey", "cert", "log_path"):
            self.assertTrue(Path(config[key]).is_relative_to(self.directory), key)

    def test_argv_holds_no_secret(self):
        self.assertEqual(
            self.instance.argv(), ["sunshine", str(self.directory / "sunshine.conf")]
        )

    def test_refuses_values_that_would_add_config_lines(self):
        for name, output in (("a\nport = 1", "XD-1"), ("a", "XD-1\n")):
            with self.assertRaises(ValueError):
                Instance(self.directory, name=name, output=output, port=48089)


class WaitReady(InstanceTest):
    def test_waits_for_the_port_and_sets_the_password_once(self):
        server = Sunshine(has_password=False, refuse_connections=2)
        self.api(server).wait_ready()
        posts = [body for method, _, body, _ in server.requests if method == "POST"]
        self.assertEqual([body["newPassword"] for body in posts], [self.instance.password])

    def test_gives_up(self):
        with self.assertRaises(Failed):
            self.api(Sunshine(refuse_connections=1000)).wait_ready(timeout=3)

    def test_a_missing_certificate_means_not_ready_yet(self):
        clock = Clock()
        api = Api(self.instance, clock=clock, sleep=clock.sleep)
        with self.assertRaises(Failed):
            api.wait_ready(timeout=1)


class Pairing(InstanceTest):
    def test_submits_the_pin_for_the_single_request_with_token_and_origin(self):
        server = Sunshine(pairings=[{"id": "ab" * 16}])
        self.assertTrue(self.api(server).submit_pin("1234", "desk"))
        method, path, body, headers = server.requests[-1]
        self.assertEqual((method, path), ("POST", "/api/pin"))
        self.assertEqual(body, {"pairing_id": "ab" * 16, "pin": "1234", "name": "desk"})
        self.assertEqual(headers["X-CSRF-Token"], "token")
        self.assertEqual(headers["Origin"], "https://localhost:48090")

    def test_nothing_is_sent_without_a_request(self):
        server = Sunshine()
        self.assertFalse(self.api(server).submit_pin("1234", "desk"))
        self.assertEqual([method for method, *_ in server.requests], ["GET"])

    def test_two_requests_are_refused(self):
        server = Sunshine(pairings=[{"id": "a"}, {"id": "b"}])
        with self.assertRaises(Failed):
            self.api(server).submit_pin("1234", "desk")

    def test_unpair(self):
        server = Sunshine()
        self.api(server).unpair()
        self.assertEqual(server.requests[-1][:2], ("POST", "/api/clients/unpair-all"))


class Stop(unittest.TestCase):
    def test_a_process_that_will_not_end_is_killed(self):
        process = mock.Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("sunshine", 3), 0]
        stop(process)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()


class Version(unittest.TestCase):
    def test_accepts_the_tried_version_and_newer_only(self):
        def says(version):
            return lambda argv: f"[t]: Info: Sunshine version: {version} commit: x\n"

        check_version(says("2026.914.233613"))
        check_version(says("2027.1.0"))
        for old in ("2025.924.1", "unknown"):
            with self.subTest(old), self.assertRaises(Failed):
                check_version(says(old))
