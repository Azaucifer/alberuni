"""Optional plugin discovery through installed package entry points.

The built-in registries are always the default. A plugin can only add a new
name; a built-in name always wins. Discovery reads installed package metadata
only: nothing is installed at runtime, and a broken plugin is skipped so it
cannot stop the brain from starting.

Entry point groups:
  freefall.providers     vendor name -> factory(model, config) or module with create()
  freefall.deciders      decider name -> factory(rest, config) or module with create()
  freefall.live          vendor name -> factory(model, config, **kw) or module with create()
  freefall.stt           vendor name -> factory(model, config) or object with create()
  freefall.speech_packs  spec name -> LocalModel, its kwargs dict, or a callable returning one
  freefall.catalogs      vendor name -> parser(entry) -> Model | None (or object with parse)
  freefall.licensing     discovery only; licensing is never part of safety/egress
"""

from __future__ import annotations

import importlib.metadata
from typing import Any

GROUPS = (
    "freefall.providers",
    "freefall.deciders",
    "freefall.live",
    "freefall.stt",
    "freefall.speech_packs",
    "freefall.catalogs",
    "freefall.licensing",
)


def _entry_points(group: str):
    """The installed entry points for `group` (a seam for tests)."""
    return importlib.metadata.entry_points(group=group)


# Installed packages do not change while the brain runs, and reading package
# metadata is slow on some filesystems: discover each group once per
# `_entry_points` function (tests replace that function, so they get a fresh
# scan).
_cache: dict[tuple[str, object], dict[str, Any]] = {}


def load_group(group: str) -> dict[str, Any]:
    """Loaded entry points of `group`, name -> object. Broken ones are skipped."""
    key = (group, _entry_points)
    cached = _cache.get(key)
    if cached is not None:
        return dict(cached)
    found: dict[str, Any] = {}
    eps = _entry_points(group)
    if hasattr(eps, "select"):
        eps = eps.select(group=group)
    for ep in eps:
        try:
            found[ep.name] = ep.load()
        except Exception:
            continue
    _cache[key] = dict(found)
    return found


def merged(group: str, builtins: dict[str, Any]) -> dict[str, Any]:
    """`builtins` plus plugin entries whose names are not already built in."""
    out = dict(builtins)
    for name, value in load_group(group).items():
        if name not in out:
            out[name] = value
    return out


def factory(plugin: Any, *args: Any, **kwargs: Any) -> Any:
    """Call `plugin.create(...)` when it has one, else call `plugin(...)`."""
    create = getattr(plugin, "create", None)
    if callable(create):
        return create(*args, **kwargs)
    if callable(plugin):
        return plugin(*args, **kwargs)
    raise TypeError(f"plugin {plugin!r} is not callable and has no create()")
