"""First-run onboarding: local Ollama check, BYOK validation and plumbing reuse."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from freefall import cli, first_model, onboarding
from freefall.config import Config

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "src/freefall/providers.json").read_text(encoding="utf-8"))
SYNTHETIC = {
    "gemini": "AIza" + "x" * 32,
    "openrouter": "sk-or-v1-" + "x" * 24,
    "openai": "sk-" + "y" * 24,
    "anthropic": "sk-ant-" + "z" * 24,
}


def _clear_keys(monkeypatch):
    for envs in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "CLAUDE_API_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(envs, raising=False)


def _ollama_transport(names, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(status, json={"models": [{"name": n} for n in names]})

    return httpx.MockTransport(handler)


def test_packaging_keeps_providers_json_and_the_msi_checks_staging():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    data_line = next(ln for ln in pyproject.splitlines() if ln.strip().startswith("freefall = ["))
    for name in ("providers.json", "model_picks.json", "tested_models.json", "update_keys.json"):
        assert f'"{name}"' in data_line, name
    build = (ROOT / "clients/windows/packaging/build-msi.ps1").read_text(encoding="utf-8")
    assert 'foreach ($Data in @("providers.json", "model_picks.json"))' in build
    assert 'Join-Path $SitePackages "freefall\\$Data"' in build
    # check_msi.py has no JSON allowlist that could drop the catalog.
    check = (ROOT / "scripts/ci/check_msi.py").read_text(encoding="utf-8")
    assert "providers.json" not in check and "allowlist" not in check.lower()


def test_vendor_names_and_aliases_reuse_the_existing_maps():
    for entry in CATALOG["providers"]:
        if entry["vendor"] in onboarding.BYOK_VENDORS:
            assert onboarding.resolve_vendor(entry["name"]) == entry["vendor"]
            assert onboarding.provider_name(entry["vendor"]) == entry["name"]
    assert onboarding.resolve_vendor("google") == "gemini"
    assert onboarding.resolve_vendor("claude") == "anthropic"
    assert onboarding.resolve_vendor("gemini-live") == "gemini"
    assert onboarding.resolve_vendor("Local") == "ollama"
    assert onboarding.resolve_vendor("Demo") == "fake"
    assert onboarding.resolve_vendor("unknown-vendor") == "unknown-vendor"


def test_key_env_and_base_url_reuse_config_overrides(monkeypatch):
    _clear_keys(monkeypatch)
    cfg = Config()
    cfg.set_key_env("anthropic", "MY_CLAUDE_KEY")
    cfg.base_urls["openai"] = "https://gateway.example/v1"
    assert onboarding.key_env(cfg, "anthropic") == "MY_CLAUDE_KEY"
    assert onboarding.key_env(cfg, "gemini") == "GEMINI_API_KEY"
    monkeypatch.setenv("MY_CLAUDE_KEY", SYNTHETIC["anthropic"])
    report = onboarding.onboarding_report(
        cfg, probe=lambda: onboarding.OllamaStatus(False, "http://127.0.0.1:11434", [], None, "not running")
    )
    rows = {p["vendor"]: p for p in report["providers"]}
    assert rows["anthropic"]["key_env"] == "MY_CLAUDE_KEY" and rows["anthropic"]["key_present"]
    assert rows["openai"]["base_url"] == "https://gateway.example/v1"


@pytest.mark.parametrize("vendor", onboarding.BYOK_VENDORS)
def test_validate_key_accepts_real_shape_and_never_echoes_the_key(vendor):
    assert onboarding.validate_key(vendor, SYNTHETIC[vendor]) == (True, "ok")
    ok, why = onboarding.validate_key(vendor, "bad key value with spaces")
    assert not ok and "spaces" in why and "bad key" not in why
    ok, why = onboarding.validate_key(vendor, "abc")
    assert not ok and "too short" in why and "abc" not in why
    ok, why = onboarding.validate_key(vendor, "x" * 24)
    assert not ok and "does not start with" in why and "x" * 24 not in why
    assert onboarding.validate_key(vendor, "")[0] is False


def test_configure_byok_sets_env_only_and_marks_redaction(monkeypatch):
    _clear_keys(monkeypatch)
    cfg = Config()
    key = SYNTHETIC["openrouter"]
    env = onboarding.configure_byok(cfg, "OpenRouter", key)
    assert env == "OPENROUTER_API_KEY" and cfg.api_key("openrouter") == key
    from freefall.redact import redact

    assert key not in redact(f"provider said: {key}")
    with pytest.raises(ValueError) as exc:
        onboarding.configure_byok(cfg, "gemini", "not-a-key")
    assert "not-a-key" not in str(exc.value)
    # Config never stores the key value.
    assert key not in json.dumps(cfg.public_dict())


def test_probe_ollama_finds_a_pulled_vision_model():
    status = onboarding.probe_ollama(transport=_ollama_transport(["llama3:8b", "qwen3-vl:4b-instruct"]))
    assert status.reachable and status.vision_model == "qwen3-vl:4b-instruct"
    assert status.models == ["llama3:8b", "qwen3-vl:4b-instruct"]
    assert "vision model" in status.detail


def test_probe_ollama_without_a_vision_model_and_when_down():
    text_only = onboarding.probe_ollama(transport=_ollama_transport(["llama3:8b"]))
    assert text_only.reachable and text_only.vision_model is None
    assert "no vision model" in text_only.detail

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    down = onboarding.probe_ollama(transport=httpx.MockTransport(boom))
    assert not down.reachable and down.models == [] and "not running at http://127.0.0.1:11434" in down.detail
    with pytest.raises(ValueError, match="loopback"):
        onboarding.probe_ollama(host="10.0.0.5")


def test_explicit_choice_wins_over_first_working_order(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", SYNTHETIC["openai"])
    monkeypatch.setenv("ANTHROPIC_API_KEY", SYNTHETIC["anthropic"])
    cfg = Config()
    choice = onboarding.first_run_choice(cfg, explicit_provider="Anthropic", probe=lambda: None)
    assert choice.spec == f"anthropic:{first_model.default_model('anthropic')}"
    assert choice.source == "explicit"
    onboarding.apply_choice(cfg, choice)
    assert cfg.provider == choice.spec


def test_explicit_choice_without_its_key_falls_back_to_dry_run_demo(monkeypatch):
    _clear_keys(monkeypatch)
    cfg = Config()
    choice = onboarding.first_run_choice(cfg, explicit_provider="Gemini", probe=lambda: None)
    assert choice.spec == "fake:demo" and choice.source == "fallback"
    assert "GEMINI_API_KEY" in choice.reason and SYNTHETIC["gemini"] not in choice.reason
    onboarding.apply_choice(cfg, choice)
    assert cfg.provider == "fake:demo" and cfg.decider == "local" and cfg.dry_run is True


def test_explicit_local_needs_an_ollama_vision_model():
    vision = onboarding.OllamaStatus(
        True, "http://127.0.0.1:11434", ["qwen3-vl:4b-instruct"], "qwen3-vl:4b-instruct", "ready"
    )
    cfg = Config()
    choice = onboarding.first_run_choice(cfg, explicit_provider="Local", probe=lambda: vision)
    assert choice.spec == "ollama:qwen3-vl:4b-instruct" and choice.source == "explicit"

    text_only = onboarding.OllamaStatus(True, "http://127.0.0.1:11434", ["llama3:8b"], None, "no vision model")
    fallback = onboarding.first_run_choice(cfg, explicit_provider="Local", probe=lambda: text_only)
    assert fallback.spec == "fake:demo" and fallback.source == "fallback"


def test_first_working_order_and_safe_demo_fallback(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", SYNTHETIC["openrouter"])
    monkeypatch.setenv("OPENAI_API_KEY", SYNTHETIC["openai"])
    cfg = Config()
    choice = onboarding.first_run_choice(cfg, chatgpt_signed_in=lambda: False, probe=lambda: None)
    assert choice.spec == "openai:gpt-6-luna" and choice.source == "first_working"

    _clear_keys(monkeypatch)
    down = onboarding.OllamaStatus(False, "http://127.0.0.1:11434", [], None, "not running")
    choice = onboarding.first_run_choice(Config(), chatgpt_signed_in=lambda: False, probe=lambda: down)
    assert choice.spec == "fake:demo" and choice.source == "fallback"

    vision = onboarding.OllamaStatus(
        True, "http://127.0.0.1:11434", ["qwen3-vl:4b-instruct"], "qwen3-vl:4b-instruct", "ready"
    )
    choice = onboarding.first_run_choice(Config(), chatgpt_signed_in=lambda: False, probe=lambda: vision)
    assert choice.spec == "ollama:qwen3-vl:4b-instruct" and choice.source == "first_working"


def test_gemini_key_alone_falls_back_with_an_accurate_reason(monkeypatch):
    _clear_keys(monkeypatch)
    # The env var is non-empty, so key_present is true even though the value is
    # not a real Gemini key. The demo reason must say why the key was skipped.
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-check")
    cfg = Config()
    down = onboarding.OllamaStatus(False, "http://127.0.0.1:11434", [], None, "not running")
    report = onboarding.onboarding_report(cfg, probe=lambda: down)
    rows = {p["vendor"]: p for p in report["providers"]}
    assert rows["gemini"]["key_present"] is True
    assert rows["gemini"]["key_env"] == "GEMINI_API_KEY"
    assert report["chosen"]["spec"] == "fake:demo"
    assert report["dry_run_fallback"] is True
    reason = report["chosen"]["reason"]
    # Gemini's default model failed a safety check in the benchmark.
    assert "Gemini" in reason and "safety check" in reason
    assert "no API key" not in reason
    assert "test-key-check" not in json.dumps(report)


def test_onboard_command_prints_names_only_and_json_has_no_key(monkeypatch, capsys):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", SYNTHETIC["openai"])
    down = onboarding.OllamaStatus(False, "http://127.0.0.1:11434", [], None, "not running at http://127.0.0.1:11434")
    monkeypatch.setattr(onboarding, "probe_ollama", lambda *a, **k: down)
    assert cli.main(["onboard"]) == 0
    out = capsys.readouterr().out
    assert "OPENAI_API_KEY is set" in out and "GEMINI_API_KEY is not set" in out
    assert "Selected model: openai:" in out
    assert SYNTHETIC["openai"] not in out

    assert cli.main(["onboard", "--provider", "Gemini", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["providers"][0]["provider"] == "Gemini"
    assert {p["key_env"] for p in payload["providers"]} == {
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
    }
    assert payload["chosen"]["spec"] == "fake:demo" and payload["chosen"]["source"] == "fallback"
    assert payload["dry_run_fallback"] is True
    text = json.dumps(payload)
    for value in SYNTHETIC.values():
        assert value not in text
