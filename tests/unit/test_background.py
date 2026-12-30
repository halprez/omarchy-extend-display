import threading
import time
import unittest

from extend_display.background import Task

DEADLINE = 5


class TaskTest(unittest.TestCase):
    def finished(self, task):
        deadline = time.monotonic() + DEADLINE
        while not task.done:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.001)
        return task

    def test_the_caller_does_not_wait_for_the_call(self):
        release = threading.Event()
        self.addCleanup(release.set)

        task = Task(lambda: release.wait(DEADLINE) and "answer")

        self.assertFalse(task.done)
        release.set()
        self.assertEqual((self.finished(task).result, task.error), ("answer", None))

    def test_a_failure_is_kept_for_the_caller(self):
        failure = OSError("refused")

        def call():
            raise failure

        task = self.finished(Task(call))

        self.assertEqual((task.result, task.error), (None, failure))


if __name__ == "__main__":
    unittest.main()
