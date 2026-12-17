from app.providers.catalog import model_description, model_limit_text


def test_common_model_families_have_bengali_best_for_copy():
    assert model_description("llama-3.1-8b-instant") == "দ্রুত উত্তরের জন্য"
    assert model_description("qwen/qwen3.8-27b") == "জটিল কাজ ও যুক্তির জন্য"
    assert model_description("mixtral-new") == "দীর্ঘ লেখা ও বিশ্লেষণের জন্য"
    assert model_description("gemma-unknown") == "সাধারণ কাজ ও লেখার জন্য"
    assert model_description("provider/new-model") == "সাধারণ কাজের জন্য"


def test_provider_limits_are_shown_only_when_returned():
    assert model_limit_text({"context_window": 131072, "max_completion_tokens": 8192, "tier": "free"}) == "Context 131k · Max 8k · Tier free"
    assert model_limit_text({}) == ""
