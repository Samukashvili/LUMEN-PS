class LumenError(Exception):
    """A problem the user can act on; the message is shown as-is in the UI."""


class Cancelled(Exception):
    """Raised inside a job when the user cancels it."""
