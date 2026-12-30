import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

from extend_display.desktop import Failed
from extend_display.moonlight import Video, is_paired, is_stream_window, pair_argv, stream_argv

Window = namedtuple("Window", "pid title")


class Argv(unittest.TestCase):
    def test_pair(self):
        self.assertEqual(
            pair_argv("host.lan", 48089, "0042"),
            ["moonlight", "pair", "host.lan:48089", "--pin", "0042"],
        )

    def test_stream_one_display_at_its_exact_size(self):
        self.assertEqual(
            stream_argv("fd00::1", 48089, resolution=(1080, 1920), fps=60),
            [
                "moonlight", "stream", "[fd00::1]:48089", "Display",
                "--resolution", "1080x1920", "--fps", "60", "--absolute-mouse",
                "--display-mode", "windowed", "--no-quit-after",
            ],
        )  # fmt: skip

    def test_bitrate_is_optional(self):
        argv = stream_argv("h", 1, resolution=(640, 480), fps=30, bitrate_kbps=8000)
        self.assertEqual(argv[-2:], ["--bitrate", "8000"])

    def test_refuses_hosts_and_pins_that_could_be_options(self):
        for host in ("-v", "a b", "", "a;b"):
            with self.subTest(host), self.assertRaises(ValueError):
                pair_argv(host, 48089, "1234")
        with self.assertRaises(ValueError):
            pair_argv("h", 48089, "--help")


class Paired(unittest.TestCase):
    def test_is_what_listing_apps_says(self):
        def refused(argv, **kwargs):
            raise Failed("moonlight exited with 255")

        self.assertTrue(is_paired("h", 48089, run=lambda argv, **kwargs: "Display\n"))
        self.assertFalse(is_paired("h", 48089, run=refused))


class StreamWindow(unittest.TestCase):
    def test_only_the_titled_window_of_that_process(self):
        self.assertTrue(is_stream_window(Window(7, "laptop XD-1 - Moonlight"), 7))
        self.assertFalse(is_stream_window(Window(7, "Moonlight"), 7))
        self.assertFalse(is_stream_window(Window(7, ""), 7))
        self.assertFalse(is_stream_window(Window(8, "laptop XD-1 - Moonlight"), 7))


class VideoArriving(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.proc = Path(directory.name)
        self.video = Video(7, proc=self.proc)

    def thread(self, tid, name, switches):
        task = self.proc / "7" / "task" / str(tid)
        task.mkdir(parents=True, exist_ok=True)
        (task / "comm").write_text(f"{name}\n")
        (task / "status").write_text(
            f"voluntary_ctxt_switches:\t{switches}\nnonvoluntary_ctxt_switches:\t999\n"
        )

    def test_follows_the_decoder_thread_alone(self):
        self.thread(1, "moonlight", 10)
        self.thread(2, "FFDecoder", 5)
        self.assertFalse(self.video.arriving(), "nothing to compare with yet")
        self.thread(2, "FFDecoder", 125)
        self.assertTrue(self.video.arriving())
        self.thread(1, "moonlight", 500)
        self.assertFalse(self.video.arriving())

    def test_no_decoder_or_no_process_is_no_video(self):
        self.assertFalse(self.video.arriving())
        self.thread(1, "moonlight", 10)
        self.assertFalse(self.video.arriving())
