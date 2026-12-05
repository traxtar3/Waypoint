"""Environment settings: HOKU_<NAME>, with the old WAYPOINT_<NAME> still honored."""

import os


def env(name, default=None):
    """The value of HOKU_<name>, else WAYPOINT_<name> (pre-rename), else default."""
    for prefix in ("HOKU_", "WAYPOINT_"):
        value = os.environ.get(prefix + name)
        if value is not None:
            return value
    return default
