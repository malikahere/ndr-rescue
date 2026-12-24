"""Wake the worker without a database poll.

A free serverless Postgres sleeps when nobody queries it. So an idle worker looks at the database only
every few minutes, and the web process touches this file when something happens (same container)."""
import tempfile
from pathlib import Path

_FILE = Path(tempfile.gettempdir()) / "ndr-rescue-nudge"


def wake_worker():
    try:
        _FILE.touch()
    except OSError:
        pass  # the worker still wakes up on its own schedule


def last():
    try:
        return _FILE.stat().st_mtime
    except OSError:
        return 0
