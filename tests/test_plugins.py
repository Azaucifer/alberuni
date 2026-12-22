"""Optional entry-point plugins and the licensing boundary."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from freefall import catalog, licensing, plugins
from freefall.audio import local_speech
from freefall.audio.stt import make_stt
from freefall.audio.local_speech import LocalModel
from freefall.config import Config, ConfigError
from freefall.decide import get_decider
from freefall.live import make_backend
from freefall.providers import get_provider
from freefall.safety import egress


class EntryPoint:
    def __init__(self, name, value=None, error=None):
        self.name = name
        self._value = value
        self._error = error

    def load(self):
        if self._error is not None:
            raise self._error
        return self._value


def install(monkeypatch, groups):
    monkeypatch.setattr(plugins, "_entry_points", lambda group: groups.get(group, []))


def test_all_seven_groups_are_discovered():
    assert set(plugins.GROUPS) == {
        "freefall.providers",
        "freefall.deciders",
        "freefall.live",
        "freefall.stt",
        "freefall.speech_packs",
        "freefall.catalogs",
        "freefall.licensing",
    }


def test_built_ins_work_without_plugins():
    assert get_provider("fake:demo", Config()).name == "fake:demo"
    assert get_decider("local", Config()) is not None
    assert make_stt("fake:hi", Config()).name == "fake"
    assert make_backend("fake:demo", Config()) is not None
    assert local_speech.is_local("whisper:small")
    with pytest.raises(ConfigError, match="unknown provider vendor"):
        get_provider("no-such-vendor:m", Config())


def test_built_in_names_always_win_over_plugins(monkeypatch):
    install(monkeypatch, {"freefall.providers": [EntryPoint("openai", lambda *a: pytest.fail("plugin used"))]})
    merged = plugins.merged("freefall.providers", {"openai": "builtin"})
    assert merged["openai"] == "builtin"


def test_provider_plugin_factory(monkeypatch):
    made = []

    def create(model, config):
        made.append((model, config))
        return SimpleNamespace(name=f"acme:{model}")

    install(monkeypatch, {"freefall.providers": [EntryPoint("acme", create)]})
    cfg = Config()
    provider = get_provider("acme:model-1", cfg)
    assert provider.name == "acme:model-1" and made == [("model-1", cfg)]


def test_decider_live_and_stt_plugins(monkeypatch):
    install(
        monkeypatch,
        {
            "freefall.deciders": [EntryPoint("acme-decide", lambda rest, cfg: ("decided", rest))],
            "freefall.live": [EntryPoint("acme-live", lambda model, cfg, **kw: ("live", model, kw))],
            "freefall.stt": [EntryPoint("acme-stt", lambda model, cfg: SimpleNamespace(name=f"acme-stt:{model}"))],
        },
    )
    cfg = Config()
    assert get_decider("acme-decide:fast", cfg) == ("decided", "fast")
    assert make_backend("acme-live:model-1", cfg, extra=7) == ("live", "model-1", {"extra": 7})
    assert make_stt("acme-stt:model-1", cfg).name == "acme-stt:model-1"


def test_speech_pack_plugin_is_merged_without_replacing_built_ins(monkeypatch):
    pack = local_speech.LocalModel(
        "acme-pack",
        "acme/pack",
        "a" * 40,
        {"model.onnx": ("model.onnx", 1, "b" * 64)},
        "whisper",
        "int8",
    )
    install(
        monkeypatch,
        {
            "freefall.speech_packs": [
                EntryPoint("whisper:small", LocalModel("collision", "x", "y", {}, "z", "v")),
                EntryPoint("acme:v1", pack),
            ]
        },
    )
    models = local_speech.models()
    assert models["whisper:small"].folder != "collision"
    assert models["acme:v1"] == pack
    assert local_speech.is_local("acme:v1")
    monkeypatch.setenv("FREEFALL_MODELS_DIR", "/tmp/models")
    assert local_speech.model_dir("acme:v1") == Path("/tmp/models/acme-pack")


def test_catalog_plugin_parser_and_vendor(monkeypatch):
    def parse_entry(entry):
        return catalog.Model(id=entry["id"], name=entry["id"], vision=True, tools=True)

    install(monkeypatch, {"freefall.catalogs": [EntryPoint("acme", parse_entry)]})
    assert "acme" in catalog.catalog_vendors()
    got = catalog.parse("acme", {"data": [{"id": "model-1"}]})
    assert [m.id for m in got] == ["model-1"]


def test_broken_plugins_are_skipped(monkeypatch):
    install(
        monkeypatch,
        {
            "freefall.providers": [
                EntryPoint("broken", error=RuntimeError("bad plugin")),
                EntryPoint("good", lambda model, cfg: SimpleNamespace(name=f"good:{model}")),
            ]
        },
    )
    assert get_provider("good:m", Config()).name == "good:m"
    assert "broken" not in plugins.load_group("freefall.providers")


def test_licensing_is_discovery_only_and_outside_egress(monkeypatch):
    marker = object()
    install(monkeypatch, {"freefall.licensing": [EntryPoint("acme-license", marker)]})
    assert licensing.discovered() == {"acme-license": marker}
    assert licensing.names() == ["acme-license"]
    # A licensing plugin never becomes a local/allowed provider or decider.
    cfg = Config()
    assert not egress.is_local("provider", "acme-license:m", cfg)
    with pytest.raises(ValueError, match="not allowed"):
        egress.check("provider", "acme-license:m", cfg)
    # Licensing is discovery only: it has no enforcement calls and no
    # other registry or safety module reads its plugin group.
    import ast

    tree = ast.parse(Path(licensing.__file__).read_text(encoding="utf-8"))
    imported = sorted(
        (n.module or "", alias.name)
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        for alias in n.names
    )
    assert imported == [("", "plugins"), ("__future__", "annotations"), ("typing", "Any")]
    assert not any(isinstance(n, ast.Import) for n in ast.walk(tree))
    import inspect

    public = {name for name, obj in vars(licensing).items() if not name.startswith("_") and inspect.isfunction(obj)}
    assert public == {"discovered", "names"}
    for lookup in (
        lambda: get_decider("acme-license:fast", cfg),
        lambda: make_stt("acme-license:fast", cfg),
        lambda: make_backend("acme-license:fast", cfg),
    ):
        with pytest.raises((ConfigError, ValueError)):
            lookup()
    # The egress module neither imports nor names licensing.
    source = Path(egress.__file__).read_text(encoding="utf-8").lower()
    assert "licensing" not in source
    assert "acme-license" not in egress.OFFLINE_PROVIDERS | egress.SELF_HOSTED
