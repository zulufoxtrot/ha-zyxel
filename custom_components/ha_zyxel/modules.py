"""Which parts of the router to poll.

Each module costs one request to the router on every poll. Leaving out the
ones nobody uses makes each poll shorter and lighter on a modem that struggles.
The keys match the top-level keys of the coordinator data (see api._ENDPOINTS)
and the entity unique IDs built from them.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

CONF_MODULES = "modules"

# Status pages: their scalars become sensors. Order matches api._ENDPOINTS.
STATUS_MODULES = (
    "cellular",
    "traffic",
    "cardpage",
    "lan",
    "lanhosts",
    "wifi_mesh",
    "one_connect",
    "device",
)
# Objects that become switches.
SWITCH_MODULES = ("nat", "wlan")
ALL_MODULES = STATUS_MODULES + SWITCH_MODULES


def selected_modules(options: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the modules to poll, in poll order; everything when unset.

    Unknown names (from a newer or older version) are dropped. A selection
    without a status module cannot work (the poll needs one to tell a live
    session from a dead one), so it falls back to everything.
    """
    chosen = options.get(CONF_MODULES)
    if chosen is None:
        return ALL_MODULES
    wanted = set(chosen)
    modules = tuple(m for m in ALL_MODULES if m in wanted)
    if not has_status_module(modules):
        return ALL_MODULES
    return modules


def has_status_module(modules: Iterable[str]) -> bool:
    """True when at least one status page is selected."""
    return any(m in STATUS_MODULES for m in modules)


def module_of_unique_id(entry_id: str, unique_id: str) -> str | None:
    """Return the module an entity belongs to, or None (reboot button, other).

    Sensors: ``<entry>_<section>.<path>``; switches: ``<entry>_nat_<n>`` and
    ``<entry>_wlan_<n>``.
    """
    prefix = f"{entry_id}_"
    if not unique_id.startswith(prefix):
        return None
    rest = unique_id[len(prefix):]
    if "." in rest:
        section = rest.split(".", 1)[0]
        return section if section in STATUS_MODULES else None
    for module in SWITCH_MODULES:
        if rest.startswith(f"{module}_"):
            return module
    return None
