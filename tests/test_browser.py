"""Browser safety: URL validation, explicit launch, and no silent credential/download paths."""
import pytest

from app.automation.browser import BrowserAutomation, BrowserUnavailable, validate_http_url


class FakePage:
    def __init__(self):
        self.handlers = {}
        self.goto_calls = []
        self.text = "hello page"

    def on(self, event, handler):
        self.handlers[event] = handler

    def set_default_navigation_timeout(self, ms):
        self.timeout = ms

    def goto(self, url, wait_until=None):
        self.goto_calls.append((url, wait_until))

    def locator(self, selector):
        class Locator:
            def __init__(self, text): self._text = text
            def inner_text(self, timeout=None): return self._text
        return Locator(self.text)


class FakeContext:
    def __init__(self):
        self.pages = [FakePage()]
        self.closed = False
        self.timeout = None

    def set_default_timeout(self, ms): self.timeout = ms
    def new_page(self):
        page = FakePage(); self.pages.append(page); return page
    def on(self, event, handler): pass
    def close(self): self.closed = True


def test_url_validation_rejects_non_web_and_credentials():
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "https://u:p@example.test",
                "ftp://example.test", "not a url", "", "https://example.test\n Host: evil",
                "http://example.test:99999"):
        with pytest.raises(ValueError):
            validate_http_url(bad)
    assert validate_http_url("https://example.test/path?q=1") == "https://example.test/path?q=1"


def test_navigation_requires_explicit_isolated_launch():
    browser = BrowserAutomation()
    with pytest.raises(BrowserUnavailable, match="Launch"):
        browser.open_url("https://example.test")
    with pytest.raises(BrowserUnavailable, match="Launch"):
        browser.read_text()


def test_launch_reports_missing_playwright_clearly(monkeypatch):
    import builtins
    original = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("no playwright")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    with pytest.raises(BrowserUnavailable, match="Install Playwright"):
        BrowserAutomation().launch("/tmp/profile")


def test_open_url_and_read_are_bounded_and_hardened():
    browser = BrowserAutomation()
    context = FakeContext()
    browser._context = context
    browser.open_url("https://example.test")
    page = context.pages[0]
    assert page.goto_calls == [("https://example.test", "domcontentloaded")]
    assert page.timeout == 15000
    assert browser.read_text(limit=50) == "hello page"
    assert browser.current_url() in ("", None) or isinstance(browser.current_url(), str)


def test_download_and_file_chooser_are_blocked_on_each_page():
    browser = BrowserAutomation()
    browser._context = FakeContext()
    browser._harden_page(browser._context.pages[0])
    page = browser._context.pages[0]
    assert "download" in page.handlers and "filechooser" in page.handlers
    cancelled = []
    page.handlers["download"](type("D", (), {"cancel": lambda self: cancelled.append(True)})())
    assert cancelled == [True]
    choices = []
    page.handlers["filechooser"](type("F", (), {"set_files": lambda self, v: choices.append(v)})())
    assert choices == [[]]


def test_close_is_idempotent_and_clears_state():
    browser = BrowserAutomation()
    context = FakeContext()
    browser._context = context
    browser.close()
    assert context.closed and browser._context is None
    browser.close()  # must not raise
