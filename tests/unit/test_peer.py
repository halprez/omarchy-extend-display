import io
import unittest

from extend_display import Rejected
from extend_display.desktop import Failed
from extend_display.peer import (
    REMOTE_COMMAND,
    Channel,
    address_of,
    client_address,
    ssh_argv,
)
from extend_display.protocol import MAX_LINE

MESSAGE = {"v": 1, "type": "hello", "session": "0" * 32, "name": "laptop"}


class Ssh(unittest.TestCase):
    def test_runs_a_constant_command_unattended_and_without_forwarding(self):
        argv = ssh_argv("user@desk.lan")
        self.assertEqual(argv[-3:], ["--", "user@desk.lan", REMOTE_COMMAND])
        for option in (
            "BatchMode=yes",
            "StrictHostKeyChecking=yes",
            "ServerAliveInterval=2",
            "ClearAllForwardings=yes",
            "ForwardAgent=no",
        ):
            self.assertIn(option, argv)

    def test_refuses_destinations_that_are_not_a_plain_host(self):
        for destination in (
            "-oProxyCommand=x",
            "user@-host",
            "-u@host",
            "a b",
            "a;b",
            "a@b@c",
            "host\n",
            "",
            "h" * 256,
        ):
            with self.subTest(destination), self.assertRaises(Rejected):
                ssh_argv(destination)


class Framing(unittest.TestCase):
    def test_what_is_sent_is_received_then_end_of_stream(self):
        wire = io.BytesIO()
        Channel(None, wire).send(MESSAGE)
        channel = Channel(io.BytesIO(wire.getvalue()), None)
        self.assertEqual(channel.receive(), MESSAGE)
        self.assertIsNone(channel.receive())

    def test_truncated_and_oversized_lines_are_refused(self):
        for name, data in (("truncated", b'{"v":1'), ("oversized", b"x" * (MAX_LINE + 10))):
            with self.subTest(name), self.assertRaises(Rejected):
                Channel(io.BytesIO(data), None).receive()

    def test_writing_to_a_closed_channel_fails(self):
        wire = io.BytesIO()
        wire.close()
        with self.assertRaises(Failed):
            Channel(None, wire).send(MESSAGE)


class Addresses(unittest.TestCase):
    def test_client_of_the_ssh_connection(self):
        environ = {"SSH_CONNECTION": "::ffff:192.0.2.7 5000 192.0.2.1 22"}
        self.assertEqual(client_address(environ), "192.0.2.7")
        for environ in ({}, {"SSH_CONNECTION": ""}, {"SSH_CONNECTION": "x 1 y 2"}):
            with self.assertRaises(Failed):
                client_address(environ)

    def test_resolves_the_host_ssh_would_use(self):
        def run(argv, **kwargs):
            if argv[0] == "ssh":
                return "user someone\nhostname desk.lan\n"
            self.assertEqual(argv, ["getent", "ahosts", "desk.lan"])
            return "192.0.2.7 STREAM desk.lan\n"

        self.assertEqual(address_of("desk", run=run), "192.0.2.7")
