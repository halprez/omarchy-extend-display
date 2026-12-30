import random
import unittest
from unittest import mock

from extend_display import Rejected
from extend_display.ports import Ports, allocate

from .. import random_pick


class Allocation(unittest.TestCase):
    def test_one_base_per_display(self):
        self.assertEqual([p.base for p in allocate(3, set())], [48089, 48189, 48289])

    def test_a_base_with_any_busy_port_is_skipped(self):
        for port in Ports(48089).used:
            with self.subTest(port):
                self.assertEqual(allocate(1, {port})[0].base, 48189)

    def test_unrelated_busy_port_changes_nothing(self):
        self.assertEqual(allocate(1, {("udp", 48102)})[0].base, 48089)

    def test_a_port_busy_in_the_protocol_sunshine_does_not_use_there_is_free(self):
        busy = {("udp", 48110), ("udp", 48090), ("tcp", 48099)}

        self.assertEqual(allocate(1, busy)[0].base, 48089)

    def test_a_reinstalled_plugin_does_not_repeat_the_ports_moonlight_remembers(self):
        random.seed(1)
        with mock.patch("extend_display.ports.pick", random_pick):
            bases = {allocate(1, set())[0].base for _ in range(20)}

        self.assertGreater(len(bases), 10)
        self.assertLessEqual(max(Ports(max(bases)).tcp_open), 65535)

    def test_no_free_base(self):
        with self.assertRaises(Rejected) as caught:
            allocate(1, {(kind, p) for kind in ("tcp", "udp") for p in range(65536)})
        self.assertEqual(caught.exception.code, "no_free_ports")


class PortList(unittest.TestCase):
    def test_offsets(self):
        ports = Ports(48089)
        self.assertEqual(ports.tcp_open, (48084, 48089, 48110))
        self.assertEqual(ports.udp_open, (48098, 48099, 48100))
        self.assertEqual(ports.web_ui, 48090)

    def test_web_ui_is_never_opened(self):
        ports = Ports(48089)
        self.assertNotIn(ports.web_ui, ports.tcp_open + ports.udp_open)
        self.assertIn(("tcp", ports.web_ui), ports.used)


if __name__ == "__main__":
    unittest.main()
