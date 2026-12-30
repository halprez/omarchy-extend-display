import hashlib
import json
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from extend_display.desktop import Failed
from extend_display.sunshine import (
    Api,
    Instance,
    check_version,
    password_hash,
    stop,
    with_credentials,
    without_screen,
)


class Sunshine:
    """The web API as far as we use it: status and JSON per request."""

    def __init__(
        self, *, has_password=True, pairings=(), refuse_connections=0, paired=True, clients=1
    ):
        self.has_password = has_password
        self.paired = paired  # what a PIN attempt answers
        self.clients = clients  # how many are paired afterwards
        self.pairings = list(pairings)
        self.refuse_connections = refuse_connections
        self.requests = []

    def __call__(self, timeout):
        return _Connection(self)

    def answer(self, method, path, body):
        if path == "/api/clients/list":
            return 200, {"named_certs": [{}] * self.clients}
        if not self.has_password:
            return 307, None
        if path == "/api/csrf-token":
            return 200, {"csrf_token": "token"}
        if method == "GET":
            return 200, {"pairings": self.pairings}
        if path == "/api/pin" and self.paired is None:
            return 500, None
        return 200, {"status": self.paired if path == "/api/pin" else True}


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

    def test_every_kind_of_input_is_stated(self):
        for control, expected in ((True, "enabled"), (False, "disabled")):
            with self.subTest(control=control):
                Instance(
                    self.directory, name="desk", output="XD-1", port=48089, control=control
                ).prepare()
                config = dict(
                    line.split(" = ", 1) for line in self.read("sunshine.conf").splitlines()
                )
                self.assertEqual(
                    (config["keyboard"], config["mouse"], config["controller"]),
                    (expected, expected, "disabled"),
                )

    def test_argv_holds_no_secret(self):
        self.assertEqual(
            self.instance.argv(), ["sunshine", str(self.directory / "sunshine.conf")]
        )

    def test_refuses_values_that_would_add_config_lines(self):
        for name, output in (("a\nport = 1", "XD-1"), ("a", "XD-1\n")):
            with self.assertRaises(ValueError):
                Instance(self.directory, name=name, output=output, port=48089)


class Credentials(InstanceTest):
    def state(self):
        return json.loads(self.read("state.json"))

    def assert_credentials(self, state):
        digest = hashlib.sha256((self.instance.password + state["salt"]).encode()).digest()
        self.assertEqual(state["username"], "extend-display")
        self.assertEqual(state["password"], bytes(reversed(digest)).hex().upper())

    def test_the_first_state_file_already_has_them(self):
        state = self.state()
        self.assert_credentials(state)
        self.assertEqual(state["root"]["named_devices"], [])

    def test_the_format_is_sunshines(self):
        # util::hex(crypto::hash(password + salt)) of v2026.914.233613: SHA-256("ab"),
        # last byte first
        digest = "fb8e20fc2e4c3f248c60c39bd652f3c1347298bb977b8b4d5903b85055620603"
        self.assertEqual(password_hash("a", "b"), bytes.fromhex(digest)[::-1].hex().upper())

    def test_matching_credentials_are_left_alone_and_others_replaced(self):
        data = {"root": {}, **with_credentials({}, "secret", "salt")}
        self.assertIs(with_credentials(data, "secret", "other"), data)
        replaced = with_credentials(data, "changed", "other")
        self.assertEqual((replaced["salt"], replaced["root"]), ("other", {}))

    def test_a_state_file_without_them_gets_them_and_keeps_the_rest(self):
        root = {"uniqueid": "X", "named_devices": [{"name": "desk"}]}
        (self.directory / "state.json").write_text(json.dumps({"root": root}))

        self.instance.prepare()

        self.assertEqual(self.state()["root"], root)
        self.assert_credentials(self.state())

    def test_a_pin_that_was_not_confirmed_leaves_nobody_paired(self):
        state = self.state()
        state["root"]["named_devices"] = [{"name": "intruder"}]
        (self.directory / "state.json").write_text(json.dumps(state))
        self.instance.prepare()
        self.assertEqual(self.state(), state)

        state["root"]["named_devices"] = []
        (self.directory / "state.json").write_text(json.dumps(state))
        self.instance.mark_unconfirmed()
        state["root"]["named_devices"] = [{"name": "intruder"}]
        (self.directory / "state.json").write_text(json.dumps(state))
        self.instance.prepare()

        self.assertEqual(self.state()["root"]["named_devices"], [])
        self.assertEqual(self.state()["root"]["uniqueid"], state["root"]["uniqueid"])

    def paired(self, *names):
        state = self.state()
        state["root"]["named_devices"] = [{"name": name} for name in names]
        (self.directory / "state.json").write_text(json.dumps(state))

    def after_a_failed_delivery(self, *names_afterwards):
        self.instance.prepare()
        self.paired("desk")
        self.instance.mark_unconfirmed()
        self.paired(*names_afterwards)
        self.instance.prepare()
        return [device["name"] for device in self.state()["root"]["named_devices"]]

    def test_a_delivery_that_paired_nobody_keeps_the_earlier_pairing(self):
        self.assertEqual(self.after_a_failed_delivery("desk"), ["desk"])

    def test_a_list_that_changed_after_a_delivery_is_emptied(self):
        for names in (("desk", "intruder"), ("intruder",)):
            with self.subTest(names=names):
                self.assertEqual(self.after_a_failed_delivery(*names), [])

    def test_a_list_that_could_not_be_read_before_delivering_is_emptied(self):
        self.instance.prepare()
        self.paired("desk")
        state = (self.directory / "state.json").read_text()
        (self.directory / "state.json").write_text("{")
        self.instance.mark_unconfirmed()
        (self.directory / "state.json").write_text(state)

        self.instance.prepare()

        self.assertEqual(self.state()["root"]["named_devices"], [])

    def test_a_damaged_state_file_keeps_sunshine_from_starting(self):
        (self.directory / "state.json").write_text("{")
        with self.assertRaises(Failed):
            self.instance.prepare()


class WaitReady(InstanceTest):
    def test_waits_for_the_port_and_sends_nothing_but_the_question(self):
        server = Sunshine(refuse_connections=2)
        self.api(server).wait_ready()
        self.assertEqual([method for method, *_ in server.requests], ["GET"])

    def test_sunshine_without_credentials_is_not_given_any_over_the_network(self):
        server = Sunshine(has_password=False)
        with self.assertRaises(Failed):
            self.api(server).wait_ready()
        self.assertEqual([method for method, *_ in server.requests], ["GET"])

    def test_gives_up(self):
        with self.assertRaises(Failed):
            self.api(Sunshine(refuse_connections=1000)).wait_ready(timeout=3)

    def test_a_missing_certificate_means_not_ready_yet(self):
        clock = Clock()
        api = Api(self.instance, clock=clock, sleep=clock.sleep)
        with self.assertRaises(Failed):
            api.wait_ready(timeout=1)


class Pairing(InstanceTest):
    def submit(self, server):
        return self.api(server).submit_pin("1234", "desk")

    def posts(self, server):
        return [request for request in server.requests if request[0] == "POST"]

    def test_submits_the_pin_for_the_single_request_with_token_and_origin(self):
        server = Sunshine(pairings=[{"id": "ab" * 16}])
        self.assertIs(self.submit(server), True)
        ((method, path, body, headers),) = self.posts(server)
        self.assertEqual((method, path), ("POST", "/api/pin"))
        self.assertEqual(body, {"pairing_id": "ab" * 16, "pin": "1234", "name": "desk"})
        self.assertEqual(headers["X-CSRF-Token"], "token")
        self.assertEqual(headers["Origin"], "https://localhost:48090")

    def test_nothing_is_sent_without_a_request(self):
        server = Sunshine()
        self.assertIsNone(self.submit(server))
        self.assertEqual([method for method, *_ in server.requests], ["GET"])

    def test_two_requests_get_no_pin(self):
        server = Sunshine(pairings=[{"id": "a"}, {"id": "b"}])
        self.assertIs(self.submit(server), False)
        self.assertEqual(self.posts(server), [])

    def test_a_delivery_that_fails_in_any_way_is_not_nothing_pending(self):
        for case, server in (
            ("refused", Sunshine(pairings=[{"id": "a"}], paired=False)),
            ("error", Sunshine(pairings=[{"id": "a"}], paired=None)),
            ("somebody else too", Sunshine(pairings=[{"id": "a"}], clients=2)),
            ("nobody", Sunshine(pairings=[{"id": "a"}], clients=0)),
        ):
            with self.subTest(case):
                self.assertIs(self.submit(server), False)
                self.assertTrue((self.directory / "unconfirmed").exists())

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


class Stopping(unittest.TestCase):
    def test_every_process_is_told_before_any_is_waited_for(self):
        calls = mock.Mock()
        first, second = calls.first, calls.second
        first.poll.return_value = second.poll.return_value = None

        stop(first, second)

        names = [name for name, *_ in calls.mock_calls if not name.endswith("poll")]
        self.assertEqual(names, ["first.terminate", "second.terminate", "first.wait", "second.wait"])


class WithoutScreen(unittest.TestCase):
    def test_only_the_display_variables_are_removed(self):
        env = {"DISPLAY": ":0", "WAYLAND_DISPLAY": "w", "XDG_RUNTIME_DIR": "/r"}
        self.assertEqual(without_screen(env), {"XDG_RUNTIME_DIR": "/r"})


class Version(unittest.TestCase):
    def test_accepts_the_tried_version_and_newer_only(self):
        def says(version):
            return lambda argv: f"[t]: Info: Sunshine version: {version} commit: x\n"

        check_version(says("2026.914.233613"))
        check_version(says("2027.1.0"))
        for old in ("2025.924.1", "unknown"):
            with self.subTest(old), self.assertRaises(Failed):
                check_version(says(old))
