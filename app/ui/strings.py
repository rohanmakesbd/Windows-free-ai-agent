"""Text of the chat-first interface in Bengali and English.

This module is deliberately Qt-free so it can be unit-tested anywhere.  ``tr`` falls back to
English and then to the key itself, so a missing translation can never crash the window.
"""
from __future__ import annotations

import unicodedata

# The value the Language box in Settings stores.  The app is Bengali-first.
DEFAULT_LANGUAGE_SETTING = "বাংলা"

BN = {
    # sidebar
    "new_chat": "নতুন চ্যাট",
    "search_chats": "চ্যাট খুঁজুন",
    "chats": "চ্যাট",
    "no_chats": "এখনো কোনো চ্যাট নেই",
    "no_matches": "কিছু পাওয়া যায়নি",
    "settings": "সেটিংস",
    "back": "ফিরে যান",
    "emergency_stop": "জরুরি থামান",
    "emergency_tip": "চলতে থাকা সব কাজ, মাইক্রোফোন আর ব্রাউজার এখনই থামিয়ে দেয়",
    "rename": "নাম বদলান",
    "delete": "মুছে ফেলুন",
    "rename_title": "চ্যাটের নাম বদলান",
    "rename_prompt": "নতুন নাম লিখুন:",
    "delete_title": "চ্যাট মুছবেন?",
    "delete_text": "“{title}” মুছে ফেললে আর ফিরে পাওয়া যাবে না।",
    "toggle_sidebar": "সাইডবার খুলুন বা বন্ধ করুন",
    "guest": "অতিথি",
    # greeting
    "greet_morning": "সুপ্রভাত",
    "greet_noon": "শুভ দুপুর",
    "greet_afternoon": "শুভ বিকেল",
    "greet_evening": "শুভ সন্ধ্যা",
    "greet_night": "স্বাগতম",
    # composer
    "placeholder_chat": "আজ আমি আপনাকে কীভাবে সাহায্য করতে পারি?",
    "placeholder_action": "কম্পিউটারে কী করাতে চান? যেমন: Notepad খুলুন",
    "placeholder_listening": "শুনছি… এখন বলুন",
    "mode_chat": "চ্যাট",
    "mode_action": "কম্পিউটারে কাজ",
    "mode_chat_hint": "প্রশ্ন করুন, লেখা বা গল্প বানিয়ে নিন",
    "mode_action_hint": "অ্যাপ খোলা, ফাইল, ব্রাউজার — প্রতিটি ধাপে আপনার অনুমতি লাগবে",
    "plus": "কী করতে চান?",
    "attach_file": "ফাইল যুক্ত করুন",
    "attach_file_title": "ফাইল যুক্ত করুন",
    "attach_file_filter": "সমর্থিত ফাইল (*.txt *.md *.csv *.pdf *.docx *.png *.jpg *.jpeg)",
    "reading_files": "ফাইল পড়া হচ্ছে…",
    "attachment_error": "কিছু ফাইল পড়া যায়নি:\n{errors}",
    "mic": "মুখে বলে লিখুন",
    "mic_stop": "শোনা বন্ধ করুন",
    "send": "পাঠান",
    "privacy": "আপনার লেখা বেছে নেওয়া AI সেবার কাছে নিরাপদ সংযোগে (HTTPS) পাঠানো হয়। কোনো ফাইল নিজে থেকে যুক্ত হয় না।",
    "banner_no_key": "{provider}-এর API কী এখনো দেওয়া হয়নি। চ্যাট শুরু করতে কী যোগ করুন।",
    "add_key": "কী যোগ করুন",
    "key_ok": "কী আছে",
    "key_none": "কী নেই",
    "provider_tip": "কোন AI সেবা ব্যবহার হবে",
    "model_tip": "মডেল বদলাতে এখানে চাপুন",
    "default_model": "ডিফল্ট মডেল",
    # conversation
    "thinking": "{provider} ভাবছে",
    "model_picker_title": "মডেল বেছে নিন",
    "model_loading": "মডেলের তালিকা আনা হচ্ছে…",
    "model_no_models": "কোনো মডেল পাওয়া যায়নি।",
    "model_fetch_failed": "মডেল তালিকা আনা যায়নি: {error}",
    "model_switched": "এই সেশনের মডেল: {model}",
    "copy": "কপি করুন",
    "read_aloud": "জোরে পড়ে শোনান",
    "plan_prefix": "প্রস্তাবিত কাজ: ",
    "plan_preparing": "প্রস্তাব তৈরি হচ্ছে — এখনো কিছুই চালানো হচ্ছে না।",
    "busy": "আগের অনুরোধের উত্তর আসা পর্যন্ত অপেক্ষা করুন, অথবা “জরুরি থামান” চাপুন।",
    "no_key_status": "{provider}-এর API কী নেই। সেটিংস › API কী থেকে যোগ করুন।",
    "voice_failed": "ভয়েস চালু করা যায়নি: {error}",
    "voice_install_missing": "মাইক্রোফোন চালাতে এই প্যাকেজগুলো দরকার: {packages}",
    "voice_install_ready": "ভয়েস প্যাকেজ প্রস্তুত। এখনই মাইক্রোফোন ব্যবহার করা যাবে।",
    "voice_install_tts_missing": "মাইক্রোফোন প্রস্তুত, তবে স্থানীয় text-to-speech-এর জন্য pyttsx3 এখনো নেই।",
    "voice_install_button": "ইনস্টল করুন",
    "voice_installing": "ভয়েস প্যাকেজ ইনস্টল হচ্ছে…",
    "voice_install_success": "ইনস্টল সফল। অ্যাপ রিস্টার্ট ছাড়াই ভয়েস চালু হয়েছে।",
    "voice_install_partial": "ইনস্টল শেষ, কিন্তু এই সেশনে প্যাকেজ লোড হয়নি। অ্যাপ রিস্টার্ট করে আবার চেষ্টা করুন।",
    "voice_install_failed": "ভয়েস প্যাকেজ ইনস্টল ব্যর্থ হয়েছে।",
    "voice_install_details": "বিস্তারিত দেখুন",
    "voice_install_hide_details": "বিস্তারিত লুকান",
    # settings
    "settings_title": "সেটিংস",
    "nav:Dashboard": "সারসংক্ষেপ",
    "nav:API Manager": "API কী",
    "nav:Models": "মডেল",
    "nav:Tasks": "কাজের তালিকা",
    "nav:Permissions": "অনুমতি",
    "nav:Voice": "ভয়েস",
    "nav:Desktop Control": "ডেস্কটপ কন্ট্রোল",
    "nav:Browser": "ব্রাউজার",
    "nav:Update Center": "আপডেট",
    "nav:History & Settings": "সাধারণ ও ডেটা",
    "nav:AI Chat": "চ্যাট",
}

EN = {
    "new_chat": "New chat",
    "search_chats": "Search chats",
    "chats": "Chats",
    "no_chats": "No chats yet",
    "no_matches": "Nothing found",
    "settings": "Settings",
    "back": "Back",
    "emergency_stop": "Emergency stop",
    "emergency_tip": "Stops every running task, the microphone and the isolated browser right now",
    "rename": "Rename",
    "delete": "Delete",
    "rename_title": "Rename chat",
    "rename_prompt": "New name:",
    "delete_title": "Delete chat?",
    "delete_text": "“{title}” will be gone for good.",
    "toggle_sidebar": "Show or hide the sidebar",
    "guest": "Guest",
    "greet_morning": "Good morning",
    "greet_noon": "Good afternoon",
    "greet_afternoon": "Good afternoon",
    "greet_evening": "Good evening",
    "greet_night": "Hello",
    "placeholder_chat": "How can I help you today?",
    "placeholder_action": "What should I do on your computer? For example: open Notepad",
    "placeholder_listening": "Listening… speak now",
    "mode_chat": "Chat",
    "mode_action": "Computer task",
    "mode_chat_hint": "Ask questions, get writing or story help",
    "mode_action_hint": "Open apps, files, the browser — every step needs your approval",
    "plus": "What do you want to do?",
    "attach_file": "Attach file",
    "attach_file_title": "Attach file",
    "attach_file_filter": "Supported files (*.txt *.md *.csv *.pdf *.docx *.png *.jpg *.jpeg)",
    "reading_files": "Reading files…",
    "attachment_error": "Some files could not be read:\n{errors}",
    "mic": "Speak instead of typing",
    "mic_stop": "Stop listening",
    "send": "Send",
    "privacy": "Your message is sent over a secure connection (HTTPS) to the AI service you chose. No files are attached automatically.",
    "banner_no_key": "No API key for {provider} yet. Add one to start chatting.",
    "add_key": "Add key",
    "key_ok": "key saved",
    "key_none": "no key",
    "provider_tip": "Which AI service to use",
    "model_tip": "Click to change the model",
    "default_model": "Default model",
    "thinking": "{provider} is thinking",
    "model_picker_title": "Choose a model",
    "model_loading": "Loading models…",
    "model_no_models": "No models were returned.",
    "model_fetch_failed": "Could not load models: {error}",
    "model_switched": "Session model: {model}",
    "copy": "Copy",
    "read_aloud": "Read aloud",
    "plan_prefix": "Proposed task: ",
    "plan_preparing": "Preparing a structured proposal; no action is executing.",
    "busy": "A chat request is already in progress; wait for it to finish or use Emergency stop.",
    "no_key_status": "No API key for {provider}. Add one in Settings › API keys.",
    "voice_failed": "Voice unavailable: {error}",
    "voice_install_missing": "These packages are needed for the microphone: {packages}",
    "voice_install_ready": "Voice packages are ready. The microphone can be used now.",
    "voice_install_tts_missing": "The microphone is ready, but pyttsx3 is still missing for local text-to-speech.",
    "voice_install_button": "Install",
    "voice_installing": "Installing voice packages…",
    "voice_install_success": "Install succeeded. Voice is active without restarting the app.",
    "voice_install_partial": "Install finished, but this session could not load the packages. Restart the app and try again.",
    "voice_install_failed": "Voice package installation failed.",
    "voice_install_details": "Show details",
    "voice_install_hide_details": "Hide details",
    "settings_title": "Settings",
    "nav:Dashboard": "Overview",
    "nav:API Manager": "API keys",
    "nav:Models": "Models",
    "nav:Tasks": "Tasks",
    "nav:Permissions": "Permissions",
    "nav:Voice": "Voice",
    "nav:Desktop Control": "Desktop control",
    "nav:Browser": "Browser",
    "nav:Update Center": "Updates",
    "nav:History & Settings": "General & data",
    "nav:AI Chat": "Chat",
}

STRINGS = {"bn": BN, "en": EN}

_GENERIC_NAMES = {"administrator", "admin", "user", "owner", "default", "guest", "root", "pc", "home", "student"}


def language_code(setting) -> str:
    """Map the stored Language setting ("English" / "বাংলা") to "en" / "bn"."""
    return "en" if str(setting or "").strip().lower() in ("english", "en") else "bn"


def tr(lang: str, key: str, **values) -> str:
    text = STRINGS.get(lang, BN).get(key) or EN.get(key) or key
    return text.format(**values) if values else text


def nav_label(lang: str, page_name: str) -> str:
    return STRINGS.get(lang, BN).get("nav:" + page_name) or EN.get("nav:" + page_name) or page_name


def greeting(hour: int, name: str, lang: str) -> str:
    """Time-of-day greeting, with the person's name when one is known."""
    if 4 <= hour < 12:
        key = "greet_morning"
    elif 12 <= hour < 15:
        key = "greet_noon"
    elif 15 <= hour < 18:
        key = "greet_afternoon"
    elif 18 <= hour < 22:
        key = "greet_evening"
    else:
        key = "greet_night"
    base = tr(lang, key)
    return f"{base}, {name}" if name else base


def guess_name(username: str) -> str:
    """A friendly first name from the OS user name, or "" when it is not a real-looking name."""
    name = (username or "").strip()
    # Letters plus combining marks, so Bengali names (vowel signs are marks) count as names too.
    only_letters = bool(name) and all(ch.isalpha() or unicodedata.category(ch).startswith("M") for ch in name)
    if not only_letters or name.lower() in _GENERIC_NAMES or len(name) > 24:
        return ""
    return name.capitalize() if name.islower() or name.isupper() else name
