from __future__ import annotations

from typing import Any

from app.providers.base import Provider, ProviderConfig

CONFIGS = {
    "Groq": ProviderConfig("Groq", "https://api.groq.com/openai/v1", "https://api.groq.com/openai/v1/models", ""),
    "OpenRouter": ProviderConfig("OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/models", ""),
    "Cerebras": ProviderConfig("Cerebras", "https://api.cerebras.ai/v1", "https://api.cerebras.ai/v1/models", ""),
}
# Used only when the user has not chosen a model yet. Provider catalogs change; the
# Model Manager can fetch the live list and override this. No free tier is guaranteed.
FALLBACK_MODELS = {
    "Groq": "llama-3.3-70b-versatile",
    "OpenRouter": "meta-llama/llama-3.3-70b-instruct",
    "Cerebras": "llama3.3-70b",
}

# Local, deliberately small copy: model catalogs change, but a useful one-line explanation should
# be available before the provider adds descriptions.  Family rules below cover new ids too.
MODEL_DESCRIPTIONS = {
    "llama-3.3-70b-versatile": "জটিল কাজের জন্য",
    "llama-3.1-8b-instant": "দ্রুত উত্তরের জন্য",
    "llama3.3-70b": "জটিল কাজের জন্য",
    "qwen/qwen3.8-27b": "জটিল কাজ ও যুক্তির জন্য",
    "qwen/qwen3-32b": "জটিল কাজ ও যুক্তির জন্য",
    "mixtral-8x7b-32768": "দীর্ঘ লেখা ও বিশ্লেষণের জন্য",
    "gemma2-9b-it": "সাধারণ কাজ ও লেখার জন্য",
}


def model_description(model_id: str) -> str:
    """Describe a provider model in one short Bengali line without guessing capabilities."""
    model_key = str(model_id or "")
    if model_key in MODEL_DESCRIPTIONS:
        return MODEL_DESCRIPTIONS[model_key]
    lowered = model_key.lower()
    if "qwen" in lowered:
        return "জটিল কাজ ও যুক্তির জন্য"
    if "mixtral" in lowered or "mistral" in lowered:
        return "দীর্ঘ লেখা ও বিশ্লেষণের জন্য"
    if "gemma" in lowered:
        return "সাধারণ কাজ ও লেখার জন্য"
    if "llama" in lowered:
        if any(marker in lowered for marker in ("8b", "7b", "instant", "small")):
            return "দ্রুত উত্তরের জন্য"
        return "জটিল কাজের জন্য"
    return "সাধারণ কাজের জন্য"


def _format_count(value: Any) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return str(value).strip()
    if number >= 1_000_000:
        return f"{number / 1_000_000:.0f}M"
    if number >= 1_000:
        return f"{number / 1_000:.0f}k"
    return str(number)


def model_limit_text(model: dict[str, Any]) -> str:
    """Format only limits/tier fields that a provider actually returned."""
    if not isinstance(model, dict):
        return ""
    parts: list[str] = []
    context = next((model.get(key) for key in ("context_length", "context_window", "max_context_length") if model.get(key) is not None), None)
    if context is not None:
        parts.append(f"Context {_format_count(context)}")
    output = next((model.get(key) for key in ("max_completion_tokens", "max_tokens") if model.get(key) is not None), None)
    if output is not None:
        parts.append(f"Max {_format_count(output)}")
    rate = next((model.get(key) for key in ("rate_limit", "rate_limits", "requests_per_minute") if model.get(key) is not None), None)
    if rate is not None:
        parts.append(f"Limit {rate}")
    tier = next((model.get(key) for key in ("tier", "permission", "owned_by") if model.get(key)), None)
    if tier is not None:
        parts.append(f"Tier {tier}")
    return " · ".join(parts)


def make_provider(name, credential_getter):
    if name not in CONFIGS:
        raise ValueError("Unsupported provider")
    return Provider(CONFIGS[name], credential_getter)
