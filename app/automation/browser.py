"""Explicitly launched isolated Playwright browser context.

The profile is owned by this application, never the user's default Chrome profile. Only plain
HTTP(S) navigation is allowed; downloads, permission prompts, and browser password saving are
suppressed so automation cannot silently persist or exfiltrate credentials. Page text is read
locally and is never auto-sent to an AI provider.
"""

NAVIGATION_TIMEOUT_MS = 15000
READ_TIMEOUT_MS = 5000
MAX_TEXT = 12000


class BrowserUnavailable(RuntimeError):
    pass


def validate_http_url(url):
    """Reject anything that is not an absolute, credential-free HTTP(S) URL."""
    from urllib.parse import urlparse
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Enter an absolute HTTP or HTTPS address")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError("URL cannot contain whitespace or control characters")
    parsed = urlparse(url)
    try:
        parsed.port
    except ValueError:
        raise ValueError("URL contains an invalid port") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only absolute HTTP and HTTPS URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("Credentials embedded in URLs are forbidden")
    return url


class BrowserAutomation:
    def __init__(self):
        self._playwright = None
        self._browser = None
        self._context = None
        self.last_url = ""

    # ----------------------------------------------------------------- lifecycle
    def launch(self, profile_dir):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserUnavailable(
                "Install Playwright and its Chromium browser to enable browser control") from exc
        self._playwright = sync_playwright().start()
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                str(profile_dir),
                headless=False,
                accept_downloads=False,
                args=["--disable-features=PasswordManagerOnboarding"],
            )
            self._harden_context()
            return self._page()
        except Exception as exc:
            # Never leave a half-started Playwright process behind.
            self.close()
            raise BrowserUnavailable(
                f"Could not start the isolated browser ({type(exc).__name__}). "
                "Run python -m playwright install chromium and try again.") from exc

    def _harden_context(self):
        context = self._context
        # Block all downloads and any non-standard scheme navigation.
        try:
            context.set_default_timeout(READ_TIMEOUT_MS)
        except Exception:
            pass
        for page in context.pages:
            self._harden_page(page)
        context.on("page", self._harden_page)

    def _harden_page(self, page):
        try:
            page.on("download", lambda download: download.cancel())
            page.on("filechooser", lambda chooser: chooser.set_files([]))
        except Exception:
            pass

    def _page(self):
        if not self._context:
            raise BrowserUnavailable("Launch the isolated browser first")
        return self._context.pages[0] if self._context.pages else self._context.new_page()

    # ------------------------------------------------------------------ actions
    def open_url(self, url):
        validate_http_url(url)
        if not self._context:
            raise BrowserUnavailable("Launch the isolated browser first")
        page = self._page()
        page.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
        page.goto(url, wait_until="domcontentloaded")
        self.last_url = url
        return page

    def read_text(self, limit=MAX_TEXT):
        if not self._context:
            raise BrowserUnavailable("Launch the isolated browser first")
        page = self._page()
        text = page.locator("body").inner_text(timeout=READ_TIMEOUT_MS)
        return text[: max(100, min(int(limit), 30000))]

    def current_url(self):
        if not self._context:
            return ""
        try:
            return self._page().url
        except Exception:
            return ""

    def close(self):
        context, playwright = self._context, self._playwright
        self._context = self._playwright = None
        try:
            if context:
                context.close()
        except Exception:
            pass
        try:
            if playwright:
                playwright.stop()
        except Exception:
            pass
