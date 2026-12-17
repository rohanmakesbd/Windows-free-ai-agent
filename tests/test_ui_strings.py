"""The chat-first interface text: both languages stay in step and the greeting follows the clock."""
import string

import pytest

from app.ui import strings

PAGES = ("Dashboard", "AI Chat", "API Manager", "Models", "Tasks", "Permissions", "Voice",
         "Desktop Control", "Browser", "Update Center", "History & Settings")


def _fields(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_both_languages_define_exactly_the_same_keys():
    assert set(strings.BN) == set(strings.EN)


def test_format_placeholders_match_between_languages():
    for key in strings.BN:
        assert _fields(strings.BN[key]) == _fields(strings.EN[key]), key


def test_every_settings_page_has_a_label_in_both_languages():
    for page in PAGES:
        assert f"nav:{page}" in strings.BN and f"nav:{page}" in strings.EN, page
    assert strings.nav_label("bn", "Voice") == "ভয়েস" and strings.nav_label("en", "Voice") == "Voice"
    assert strings.nav_label("bn", "Some Future Page") == "Some Future Page"


def test_a_missing_translation_falls_back_to_english_then_to_the_key(monkeypatch):
    monkeypatch.delitem(strings.BN, "send")
    assert strings.tr("bn", "send") == strings.EN["send"]
    assert strings.tr("en", "no-such-key") == "no-such-key"
    assert strings.tr("bn", "banner_no_key", provider="Groq").startswith("Groq")


@pytest.mark.parametrize("hour, lang, name, expected", [
    (8, "en", "Rohan", "Good morning, Rohan"),
    (13, "en", "", "Good afternoon"),
    (16, "en", "", "Good afternoon"),
    (19, "bn", "রোহান", "শুভ সন্ধ্যা, রোহান"),
    (2, "bn", "", "স্বাগতম"),
    (4, "bn", "", "সুপ্রভাত"),
    (11, "bn", "", "সুপ্রভাত"),
    (12, "bn", "", "শুভ দুপুর"),
    (15, "bn", "", "শুভ বিকেল"),
    (22, "bn", "", "স্বাগতম"),
])
def test_greeting_follows_the_hour_and_adds_the_name(hour, lang, name, expected):
    assert strings.greeting(hour, name, lang) == expected


def test_language_setting_maps_to_a_code():
    assert strings.language_code("English") == "en"
    assert strings.language_code("বাংলা") == "bn"
    assert strings.language_code("") == "bn" and strings.language_code(None) == "bn"


@pytest.mark.parametrize("username, expected", [
    ("rohan", "Rohan"), ("ROHAN", "Rohan"), ("Rohan", "Rohan"), ("রোহান", "রোহান"),
    ("Administrator", ""), ("user", ""), ("user123", ""), ("rohan.makes", ""), ("", ""),
])
def test_guess_name_only_returns_real_looking_first_names(username, expected):
    assert strings.guess_name(username) == expected
