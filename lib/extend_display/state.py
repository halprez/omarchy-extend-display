"""What Extend Display remembers on disk, shared by both sides.

Small private JSON files. A missing or damaged one reads as empty.
"""

import contextlib
import copy
import fcntl
import json
import os
from pathlib import Path

# Connector names of the headless outputs this plugin creates; they are never lent.
OUTPUT_PREFIX = "EXTD-"


class Store:
    def __init__(self, directory=None):
        self.directory = Path(directory or Path.home() / ".local/state/extend-display")

    def load(self, name):
        try:
            data = json.loads(self._path(name).read_bytes())
        except (OSError, ValueError, RecursionError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, name, data):
        """Replace the file in one step: readers see the old content or the new one."""
        path = self._path(name)
        partial = path.with_name(f"{path.name}.{os.getpid()}.part")
        with os.fdopen(self._open(partial, os.O_TRUNC), "w") as file:
            json.dump(data, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(partial, path)

    @contextlib.contextmanager
    def update(self, name):
        """Exclusive read-modify-write: what is left in the yielded dict is saved."""
        lock = self._open(self.directory / f"{name}.lock")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.load(name)
            before = copy.deepcopy(data)
            yield data
            if data != before:
                self.save(name, data)
        finally:
            os.close(lock)

    def hold(self, name):
        """Mark this process as alive under `name` until it ends, however it ends."""
        descriptor = self._open(self.directory / f"{name}.alive")
        fcntl.flock(descriptor, fcntl.LOCK_EX)  # waits out a `held` looking at it
        return descriptor

    def held(self, name):
        try:
            descriptor = os.open(self.directory / f"{name}.alive", os.O_RDWR)
        except OSError:
            return False
        try:
            # Shared, so that two readers never take each other for the holder.
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        finally:
            os.close(descriptor)
        return False

    def forget(self, name):
        (self.directory / f"{name}.alive").unlink(missing_ok=True)

    def open_log(self, name):
        return self._open(self.directory / f"{name}.log", os.O_APPEND)

    def _path(self, name):
        return self.directory / f"{name}.json"

    def _open(self, path, flags=0):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | flags, 0o600)
        os.fchmod(descriptor, 0o600)
        return descriptor
