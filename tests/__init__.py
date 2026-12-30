import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from extend_display import ports  # noqa: E402

random_pick = ports.pick
ports.pick = lambda free, count: free[:count]  # the first ones, so that tests can name them
