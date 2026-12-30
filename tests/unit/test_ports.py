import unittest

from extend_display import Rejected
from extend_display.ports import Ports, allocate


class Allocation(unittest.TestCase):
    def test_one_base_per_display(self):
        self.assertEqual([p.base for p in allocate(3, set())], [48089, 48189, 48289])

    def test_a_base_with_any_busy_port_is_skipped(self):
        for port in Ports(48089).all:
            with self.subTest(port):
                self.assertEqual(allocate(1, {port})[0].base, 48189)

    def test_unrelated_busy_port_changes_nothing(self):
        self.assertEqual(allocate(1, {48102})[0].base, 48089)

    def test_no_free_base(self):
        with self.assertRaises(Rejected) as caught:
            allocate(1, set(range(65536)))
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


if __name__ == "__main__":
    unittest.main()
