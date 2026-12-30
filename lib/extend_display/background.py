"""Calls too slow for a loop that has to keep sending heartbeats."""

import threading


class Task:
    """Runs `call` in a thread; `result` or `error` is there once `done`."""

    def __init__(self, call):
        self.done = False
        self.result = None
        self.error = None
        threading.Thread(target=self._run, args=(call,), daemon=True).start()

    def _run(self, call):
        try:
            self.result = call()
        except Exception as error:
            self.error = error
        finally:
            self.done = True
