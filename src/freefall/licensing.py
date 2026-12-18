"""Optional licensing plugin discovery.

Licensing is strictly outside the safety/egress allowlist: nothing here (or
from the `freefall.licensing` entry point group) can allow a provider, decider,
Live backend or speech backend that `safety.egress` would refuse. This module
only discovers installed licensing entry points; it enforces nothing, and
`safety/egress.py` never imports or references it.
"""

from __future__ import annotations

from typing import Any

from . import plugins

GROUP = "freefall.licensing"


def discovered() -> dict[str, Any]:
    """Installed `freefall.licensing` entry points, name -> loaded object."""
    return plugins.load_group(GROUP)


def names() -> list[str]:
    """Sorted names of the installed licensing plugins."""
    return sorted(discovered())
