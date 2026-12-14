"""GitHub Releases client used by the in-app updater.

Design rules this module enforces:

* Only the public GitHub REST API, called with ``httpx``. No browser, no web view, no external
  redirect, ever.
* Unauthenticated requests only. The app never asks for a GitHub token, because a public repo
  needs none and a token in an updater is a liability.
* Conditional requests: the last ``ETag``/``Last-Modified`` and the last successful payload are
  cached locally, so a routine check costs one 304 with no rate-limit charge.
* A minimum interval between checks (persisted), so a restart loop cannot burn the quota.
* Draft and prerelease releases are never candidates.
* Every failure degrades to "no update available, here is why". Nothing here blocks the app.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from app import version as version_mod
from app.updater import config as update_config
from app.version import Version

API_ROOT = "https://api.github.com"
# The shipped configuration is the installed-mode source of truth; see app/updater/config.py.
DEFAULT_REPO = update_config.repository()
USER_AGENT = "ROHAN-DESKTOP-AI-Updater"
CACHE_SCHEMA = 3


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str
    size: int
    content_type: str = ""
    digest: str = ""

    @property
    def is_manifest(self) -> bool:
        return self.name.endswith("update-manifest.json")

    @property
    def is_signature(self) -> bool:
        return self.name.endswith(".sig") and "manifest" in self.name

    @property
    def is_checksum(self) -> bool:
        return self.name.endswith(".sha256")

    @property
    def is_notes(self) -> bool:
        return self.name.endswith(".md")

    @property
    def is_package(self) -> bool:
        return not (self.is_manifest or self.is_signature or self.is_checksum or self.is_notes)


@dataclass
class ReleaseInfo:
    """A normalised, already-filtered release."""

    tag: str
    version: Version
    name: str
    notes: str
    published_at: str
    html_url: str
    assets: list[ReleaseAsset] = field(default_factory=list)
    prerelease: bool = False
    draft: bool = False

    def asset(self, predicate: Callable[[ReleaseAsset], bool]) -> ReleaseAsset | None:
        return next((a for a in self.assets if predicate(a)), None)

    @property
    def is_newer_than_current(self) -> bool:
        return self.version > version_mod.current()


@dataclass
class UpdateCheckResult:
    """Outcome of a check. ``status`` is the only thing callers must switch on."""

    status: str  # update | current | offline | rate_limited | no_release | error
    current_version: str
    latest: ReleaseInfo | None = None
    message: str = ""
    checked_at: str = ""
    from_cache: bool = False
    rate_limit_remaining: int | None = None

    @property
    def has_update(self) -> bool:
        return self.status == "update" and self.latest is not None

    def summary(self) -> str:
        if self.status == "update" and self.latest:
            return f"Update available: {self.latest.version} (installed {self.current_version})"
        if self.status == "current":
            return f"Up to date ({self.current_version})"
        if self.status == "rate_limited":
            return self.message or "GitHub rate limit reached; try again later."
        if self.status == "offline":
            return self.message or "No network connection. Update check skipped."
        if self.status == "no_release":
            return "No published stable release found yet."
        return self.message or "Update check failed."


def normalise_repo_slug(text: str) -> tuple[str, str]:
    """Accept owner/name, an https clone URL, or an ssh remote and return (owner, name)."""
    if not text:
        raise ValueError("Repository is empty")
    value = text.strip().rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    if value.startswith("git@"):
        value = value.split(":", 1)[-1]
    elif "://" in value:
        parts = [p for p in urlparse(value).path.split("/") if p]
        value = "/".join(parts)
    pieces = [p for p in value.split("/") if p]
    if any(piece in (".", "..") for piece in pieces):
        raise ValueError(f"Invalid repository slug: {text!r}")
    if len(pieces) < 2:
        raise ValueError(f"Cannot read owner/repository from {text!r}")
    owner, name = pieces[-2], pieces[-1]
    for part in (owner, name):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", part):
            raise ValueError(f"Invalid repository slug: {text!r}")
    return owner, name


def is_frozen() -> bool:
    """True when running as a packaged application rather than from a source checkout."""
    import sys
    return bool(getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"))


def detect_repository(explicit: str | None = None) -> tuple[str, str]:
    """Identify the repository to query, without ever requiring a ``.git`` directory.

    Order, and why:

    1. ``explicit`` — the caller (tests, tooling, a future settings field) wins.
    2. ``ROHAN_UPDATE_REPO`` — an opt-in development override.
    3. Frozen (installed) build — the **shipped configuration only**. A local ``.git`` is never
       consulted here: in an installed app that directory would be attacker-writable, and an
       updater must not be redirectable by a file it does not control.
    4. Source checkout — the local Git remote, so a developer's fork is used automatically.
    5. The shipped configuration, as the final fallback.

    A handoff ZIP contains no ``.git`` directory, so step 5 is the normal installed case and the
    updater works with no clone at all.
    """
    if explicit:
        return normalise_repo_slug(explicit)

    env = os.environ.get("ROHAN_UPDATE_REPO", "").strip()
    if env:
        try:
            return normalise_repo_slug(env)
        except ValueError:
            pass

    if is_frozen():
        # Installed mode: shipped configuration is authoritative, full stop.
        return update_config.repository()

    remote = _git_remote_repository()
    if remote is not None:
        return remote
    return update_config.repository()


def _git_remote_repository() -> tuple[str, str] | None:
    """Best-effort ``owner/name`` from the local Git remote. ``None`` when unavailable."""
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no shell, local git only
            ["git", "remote", "get-url", "origin"],
            cwd=str(Path(__file__).resolve().parents[2]),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return normalise_repo_slug(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


class UpdateCache:
    """Small JSON file holding the response cache and the last-check timestamp."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict) and raw.get("schema") == CACHE_SCHEMA:
            self.data = raw

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            pass  # A cache that cannot be written must never break the app.

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self.data["schema"] = CACHE_SCHEMA

    def seconds_since_check(self) -> float:
        stamp = self.data.get("last_check_epoch")
        if not isinstance(stamp, (int, float)):
            return float("inf")
        return max(0.0, time.time() - float(stamp))

    def mark_checked(self) -> None:
        self.set("last_check_epoch", time.time())


class GitHubReleaseClient:
    """Fetch and cache the latest stable release metadata."""

    def __init__(
        self,
        repo: tuple[str, str] | None = None,
        cache: UpdateCache | None = None,
        client: httpx.Client | None = None,
        min_interval_seconds: int = 6 * 60 * 60,
        timeout: float = 8.0,
    ):
        self.repo = repo or detect_repository()
        self.cache = cache
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=4.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
            follow_redirects=True,
        )
        self.min_interval_seconds = min_interval_seconds

    @property
    def repo_slug(self) -> str:
        return f"{self.repo[0]}/{self.repo[1]}"

    def _cached_release(self) -> ReleaseInfo | None:
        if not self.cache:
            return None
        payload = self.cache.get("last_release")
        if not isinstance(payload, dict):
            return None
        try:
            return _release_from_api(payload)
        except (ValueError, KeyError, TypeError):
            return None

    def cached_result(self) -> UpdateCheckResult | None:
        """The last known update verdict, for an instant offline-capable UI."""
        release = self._cached_release()
        if release is None:
            return None
        status = "update" if release.is_newer_than_current else "current"
        return UpdateCheckResult(
            status=status,
            current_version=version_mod.APP_VERSION,
            latest=release,
            message="Saved result from the last successful check.",
            checked_at=(self.cache.get("last_check_iso", "") if self.cache else ""),
            from_cache=True,
        )

    def check(self, force: bool = False) -> UpdateCheckResult:
        """Look for a newer stable release. Never raises for network/API problems."""
        if not force and self.cache and self.cache.seconds_since_check() < self.min_interval_seconds:
            cached = self.cached_result()
            if cached is not None:
                return cached

        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.cache and not force:
            etag = self.cache.get("etag")
            modified = self.cache.get("last_modified")
            if etag:
                headers["If-None-Match"] = etag
            if modified:
                headers["If-Modified-Since"] = modified

        url = f"{API_ROOT}/repos/{self.repo_slug}/releases/latest"
        try:
            response = self.client.get(url, headers=headers)
        except httpx.TransportError:
            return self._fallback("offline", "No network connection. Update check skipped; "
                                             "the application keeps working offline.")
        except httpx.HTTPError as exc:  # pragma: no cover - defensive
            return self._fallback("error", f"Update check failed ({type(exc).__name__}).")

        remaining = _int_or_none(response.headers.get("X-RateLimit-Remaining"))

        if response.status_code == 304:
            release = self._cached_release()
            if self.cache:
                self.cache.mark_checked()
                self.cache.save()
            if release is None:
                return UpdateCheckResult("error", version_mod.APP_VERSION,
                                         message="No cached release and GitHub returned 304.")
            return UpdateCheckResult(
                "update" if release.is_newer_than_current else "current",
                version_mod.APP_VERSION, release, from_cache=True,
                checked_at=(self.cache.get("last_check_iso", "") if self.cache else ""),
                rate_limit_remaining=remaining,
            )

        if response.status_code == 404:
            return self._fallback("no_release", "No published stable release found yet.")
        if response.status_code == 403 and remaining == 0:
            reset = _int_or_none(response.headers.get("X-RateLimit-Reset"))
            when = ""
            if reset:
                delta = max(0, reset - int(time.time()))
                when = f" Retry in about {max(1, delta // 60)} minutes."
            return self._fallback("rate_limited",
                                  "GitHub API rate limit reached." + when +
                                  " The application is unaffected.")
        if response.status_code >= 400:
            return self._fallback("error", f"GitHub returned HTTP {response.status_code}. "
                                           "The application is unaffected.")

        try:
            payload = response.json()
            release = _release_from_api(payload)
        except (ValueError, KeyError, TypeError):
            return self._fallback("error", "GitHub returned data this version cannot read.")

        if release is None:
            return self._fallback("no_release", "No published stable release found yet.")

        if self.cache:
            self.cache.set("etag", response.headers.get("ETag", ""))
            self.cache.set("last_modified", response.headers.get("Last-Modified", ""))
            self.cache.set("last_release", payload)
            self.cache.set("last_check_iso", _utc_now())
            self.cache.mark_checked()
            self.cache.save()

        return UpdateCheckResult(
            "update" if release.is_newer_than_current else "current",
            version_mod.APP_VERSION,
            release,
            checked_at=_utc_now(),
            rate_limit_remaining=remaining,
        )

    def _fallback(self, status: str, message: str) -> UpdateCheckResult:
        """Report a failure, but surface the cached release if it holds a newer version."""
        cached = self.cached_result()
        if cached is not None and cached.has_update:
            cached.message = f"{message} Showing the last saved result."
            return cached
        return UpdateCheckResult(status, version_mod.APP_VERSION, message=message)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _release_from_api(payload: dict) -> ReleaseInfo | None:
    """Normalise one API object. Returns None for drafts and prereleases."""
    if not isinstance(payload, dict):
        raise ValueError("Release payload must be an object")
    if payload.get("draft") or payload.get("prerelease"):
        return None
    tag = payload.get("tag_name") or ""
    parsed = version_mod.try_parse(version_mod.normalise_tag(tag))
    if parsed is None:
        raise ValueError("Release tag is not a semantic version")
    assets = []
    for item in payload.get("assets") or []:
        if not isinstance(item, dict):
            continue
        url = item.get("browser_download_url") or ""
        if not str(url).startswith("https://"):
            continue
        assets.append(ReleaseAsset(
            name=str(item.get("name") or ""),
            url=str(url),
            size=_int_or_none(item.get("size")) or 0,
            content_type=str(item.get("content_type") or ""),
            digest=str(item.get("digest") or ""),
        ))
    return ReleaseInfo(
        tag=tag,
        version=parsed,
        name=str(payload.get("name") or tag),
        notes=str(payload.get("body") or ""),
        published_at=str(payload.get("published_at") or ""),
        html_url=str(payload.get("html_url") or ""),
        assets=assets,
        prerelease=bool(payload.get("prerelease")),
        draft=bool(payload.get("draft")),
    )


def select_assets(release: ReleaseInfo) -> dict[str, ReleaseAsset | None]:
    """Pick the assets an update needs from a release."""
    return {
        "package": release.asset(lambda a: a.is_package and a.name.lower().endswith(".zip")),
        "manifest": release.asset(lambda a: a.is_manifest),
        "signature": release.asset(lambda a: a.is_signature),
        "checksum": release.asset(lambda a: a.is_checksum),
        "notes": release.asset(lambda a: a.is_notes),
    }
