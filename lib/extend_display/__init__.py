"""Pure rules and wire contract of Extend Display."""


class Rejected(Exception):
    """A request refused for a reason the other side can be told: `code` is stable."""

    def __init__(self, code, *, field=None, monitor=None, holder=None):
        super().__init__(code)
        self.code = code
        self.field = field
        self.monitor = monitor
        self.holder = holder
