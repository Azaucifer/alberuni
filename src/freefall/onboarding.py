"""First-run onboarding for Windows and the CLI: local Ollama and BYOK keys.

Reuses the existing plumbing instead of a second config format:

- provider names, vendors, key accounts and default models come from
  ``providers.json`` next to this file;
- key environment variable names and base URLs come from ``Config``
  (``cfg.key_envs``, ``cfg.base_url``), including ``[keys]`` and
  ``[base_urls]`` overrides and the legacy ``FREEFALL_*``/``ALBERUNI_*`` names;
- vendor aliases reuse ``cli._key_vendor``;
- the first working model order, the Ollama vision model check and the
  dry-run Demo fallback reuse ``first_model``.

Secrets are never written to logs, files or git-tracked paths. ``configure_byok``
sets the key in this process's environment only (as the app does for the brain
it starts), and every report names only the environment variable, never a value.
"""

from __future__ import annotations

import ipaddress
import json
import os
from dataclasses import asdict, dataclass
from functools import lru_cache
from importlib import resources
from typing import Any, Callable

OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434
BYOK_VENDORS = ("gemini", "openrouter", "openai", "anthropic")

# Prefixes of the real keys the vendors issue. Only used to catch a pasted
# wrong value; the key itself is never echoed in an error.
_KEY_PREFIXES: dict[str, tuple[str, ...]] = {
    "gemini": ("AIza",),
    "openrouter": ("sk-or-",),
    "openai": ("sk-",),
    "anthropic": ("sk-ant-",),
}


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    """providers.json (the providers catalog), or an empty catalog when unreadable."""
    try:
        return json.loads(resources.files(__package__).joinpath("providers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, ModuleNotFoundError):
        return {}


def catalog_providers() -> dict[str, dict[str, Any]]:
    """vendor -> catalog entry from providers.json."""
    out: dict[str, dict[str, Any]] = {}
    for entry in catalog().get("providers", []):
        if isinstance(entry, dict) and entry.get("vendor"):
            out[str(entry["vendor"])] = entry
    return out


def provider_name(vendor: str) -> str:
    entry = catalog_providers().get(vendor)
    return str(entry.get("name") or vendor) if entry else vendor


def resolve_vendor(name: str) -> str | None:
    """Vendor for a user-facing provider name or alias (Gemini, Google, claude, ...)."""
    from .cli import _key_vendor
    from .config import split_spec

    text = (name or "").strip()
    if not text:
        return None
    key = text.lower()
    for entry in catalog_providers().values():
        if str(entry.get("name", "")).lower() == key:
            return str(entry["vendor"])
    spec = text if ":" in text else f"{text}:"
    vendor, _ = split_spec(spec)
    vendor = _key_vendor(spec) or vendor
    return vendor or None


def key_env(cfg: Any, vendor: str) -> str:
    """The environment variable this vendor's key is read from (name only)."""
    envs = cfg.key_envs.get(vendor) or []
    if envs:
        return envs[0]
    entry = catalog_providers().get(vendor) or {}
    return str(entry.get("key_account") or f"{vendor.upper().replace('-', '_')}_API_KEY")


def validate_key(vendor: str, key: str) -> tuple[bool, str]:
    """(ok, reason) for a key value. The reason never contains the key."""
    v = resolve_vendor(vendor) or (vendor or "").strip().lower()
    if not isinstance(key, str) or not key.strip():
        return False, f"no {v} key was given"
    if key != key.strip() or any(ch.isspace() for ch in key) or any(ord(ch) < 32 or ord(ch) == 127 for ch in key):
        return False, f"the {v} key has spaces or control characters; paste it again"
    if len(key) < 16:
        return False, f"the {v} key is too short"
    prefixes = _KEY_PREFIXES.get(v)
    if prefixes and not any(key.startswith(p) for p in prefixes):
        return False, f"the {v} key does not start with {' or '.join(prefixes)}"
    return True, "ok"


def configure_byok(cfg: Any, vendor: str, key: str) -> str:
    """Validate `key` and use it in this process only. Returns the env var name.

    Nothing is written to disk, to a log or to the config file: the key lives
    in this process's environment, where `Config.api_key` reads it, and its
    environment variable is added to the redaction list.
    """
    v = resolve_vendor(vendor) or (vendor or "").strip().lower()
    ok, why = validate_key(v, key)
    if not ok:
        raise ValueError(why)
    env = key_env(cfg, v)
    from .redact import remember_env

    os.environ[env] = key
    remember_env(env)
    return env


@dataclass
class OllamaStatus:
    reachable: bool
    base: str
    models: list[str]
    vision_model: str | None
    detail: str

    def public_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OnboardingChoice:
    spec: str
    source: str  # explicit | first_working | fallback
    reason: str
    ollama: OllamaStatus | None = None

    def public_dict(self) -> dict[str, Any]:
        out = {"spec": self.spec, "source": self.source, "reason": self.reason}
        if self.ollama is not None:
            out["ollama"] = self.ollama.public_dict()
        return out


def _loopback(host: str) -> bool:
    name = (host or "").strip().strip("[]").lower().rstrip(".")
    if name == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def probe_ollama(
    host: str = OLLAMA_HOST,
    port: int = OLLAMA_PORT,
    timeout: float = 0.6,
    transport: Any = None,
) -> OllamaStatus:
    """Check the local Ollama server at 127.0.0.1:11434 and find a vision model."""
    if not _loopback(host):
        raise ValueError("the Ollama check only uses a loopback address (127.0.0.1)")
    base = f"http://{host}:{port}"
    from . import first_model

    try:
        import httpx

        with httpx.Client(timeout=timeout, transport=transport, trust_env=False) as client:
            resp = client.get(f"{base}/api/tags")
        if resp.status_code != 200:
            return OllamaStatus(False, base, [], None, f"HTTP {resp.status_code} from {base}")
        payload = resp.json()
        models = [
            str(item.get("name") or item.get("model"))
            for item in (payload.get("models") or [])
            if isinstance(item, dict) and (item.get("name") or item.get("model"))
        ]
    except Exception as exc:
        return OllamaStatus(False, base, [], None, f"not running at {base} ({type(exc).__name__})")
    vision = first_model.vision_model(models)
    if vision:
        return OllamaStatus(True, base, models, vision, f"running at {base}, vision model {vision}")
    return OllamaStatus(True, base, models, None, f"running at {base}, no vision model pulled")


def _chatgpt_signed_in(cfg: Any) -> bool:
    try:
        from .providers import chatgpt

        codex = chatgpt.find_codex(cfg)
        return bool(codex) and chatgpt.login_status(codex) == "chatgpt"
    except Exception:
        return False


def first_run_choice(
    cfg: Any,
    explicit_provider: str | None = None,
    explicit_model: str | None = None,
    chatgpt_signed_in: Callable[[], bool] | None = None,
    probe: Callable[[], OllamaStatus] | None = None,
) -> OnboardingChoice:
    """The model to use on first run: explicit choice wins, else first_model.pick.

    The Demo fallback is the safe dry-run demo (fake:demo): no key, no network.
    """
    from . import first_model

    probed: list[OllamaStatus] = []

    def ollama_once() -> OllamaStatus:
        if not probed:
            probed.append((probe or probe_ollama)())
        return probed[0]

    def fallback(reason: str) -> OnboardingChoice:
        return OnboardingChoice(first_model.DEMO_SPEC, "fallback", reason, probed[0] if probed else None)

    if explicit_provider:
        raw = explicit_provider.strip()
        vendor = resolve_vendor(raw)
        if vendor == "fake" or raw.lower() == "demo":
            return OnboardingChoice(first_model.DEMO_SPEC, "explicit", "you chose Demo (dry run only)")
        if vendor in ("local", "ollama"):
            status = ollama_once()
            if status.vision_model:
                return OnboardingChoice(
                    f"ollama:{status.vision_model}",
                    "explicit",
                    f"you chose Local and Ollama has vision model {status.vision_model}",
                    status,
                )
            return fallback(f"Local needs a vision model in Ollama; {status.detail}; using Demo (dry run only)")
        if vendor not in BYOK_VENDORS:
            return fallback(f"unknown provider {raw!r}: choose Gemini, OpenRouter, OpenAI, Anthropic, Local or Demo")
        if cfg.api_key(vendor) is None:
            return fallback(
                f"{provider_name(vendor)} needs {key_env(cfg, vendor)}, which is not set; using Demo (dry run only)"
            )
        model = explicit_model or (raw.split(":", 1)[1] if ":" in raw else "") or first_model.default_model(vendor)
        return OnboardingChoice(f"{vendor}:{model}", "explicit", f"you chose {provider_name(vendor)}")

    picked = first_model.pick(
        lambda vendor: cfg.api_key(vendor) is not None,
        chatgpt_signed_in or (lambda: _chatgpt_signed_in(cfg)),
        lambda: ollama_once().models,
    )
    if picked == first_model.DEMO_SPEC:
        return OnboardingChoice(
            picked,
            "fallback",
            _demo_reason(cfg, first_model),
            probed[0] if probed else None,
        )
    status = probed[0] if probed else None
    return OnboardingChoice(picked, "first_working", "first provider that works on this computer", status)


def _demo_reason(cfg: Any, first_model: Any) -> str:
    """Why the first-working order ended on Demo. Names env vars only."""
    measured = set(first_model.measured_safe_order())
    skipped = []
    for vendor, _ in first_model.STATIC_DEFAULTS:
        if vendor in measured or cfg.api_key(vendor) is None:
            continue
        model = first_model.default_model(vendor)
        if model and first_model.unsafe(model):
            skipped.append(f"{provider_name(vendor)} ({model})")
    if skipped:
        return (
            f"a key is set for {', '.join(skipped)}, but the default model failed a safety check in the benchmark; "
            "no Ollama vision model is ready; using Demo (dry run only)"
        )
    return "no API key and no Ollama vision model ready; using Demo (dry run only)"


def apply_choice(cfg: Any, choice: OnboardingChoice) -> None:
    """Set the chosen provider on `cfg`; the Demo fallback is a safe dry run."""
    cfg.provider = choice.spec
    if choice.spec == "fake:demo":
        cfg.decider = "local"
        cfg.dry_run = True


def onboarding_report(
    cfg: Any,
    explicit_provider: str | None = None,
    explicit_model: str | None = None,
    probe: Callable[[], OllamaStatus] | None = None,
) -> dict[str, Any]:
    """Machine-readable first-run status. Env var names only, never key values."""
    status = (probe or probe_ollama)()
    providers = []
    for vendor in BYOK_VENDORS:
        try:
            base = cfg.base_url(vendor)
        except ValueError:
            base = "misconfigured"
        providers.append(
            {
                "provider": provider_name(vendor),
                "vendor": vendor,
                "key_env": key_env(cfg, vendor),
                "key_present": cfg.api_key_source(vendor) is not None,
                "base_url": base,
            }
        )
    choice = first_run_choice(
        cfg,
        explicit_provider=explicit_provider,
        explicit_model=explicit_model,
        probe=lambda: status,
    )
    return {
        "ollama": status.public_dict(),
        "providers": providers,
        "chosen": choice.public_dict(),
        "dry_run_fallback": choice.spec == "fake:demo",
    }


def report_lines(report: dict[str, Any]) -> list[str]:
    """Plain-word lines for the terminal. Never contains a key value."""
    lines = []
    ollama = report["ollama"]
    lines.append(f"Local Ollama: {ollama['detail']}")
    if ollama["reachable"] and ollama["vision_model"]:
        lines.append(f"  ready to use: ollama:{ollama['vision_model']}")
    lines.append("API keys (environment variable names only, values never shown):")
    for p in report["providers"]:
        state = "set" if p["key_present"] else "not set"
        lines.append(f"  {p['provider']:<10} {p['key_env']} is {state}")
    chosen = report["chosen"]
    lines.append(f"Selected model: {chosen['spec']} ({chosen['reason']})")
    return lines
