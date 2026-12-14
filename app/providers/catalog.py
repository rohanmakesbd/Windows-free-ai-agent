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
def make_provider(name, credential_getter):
    if name not in CONFIGS: raise ValueError("Unsupported provider")
    return Provider(CONFIGS[name], credential_getter)
