"""Which operating system Kapici runs on.

Every platform branch goes through here, so tests can pretend to be on Windows or Linux.
"""

from __future__ import annotations

import sys


def is_windows() -> bool:
    return sys.platform == "win32"
