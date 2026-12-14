"""Shipped update configuration.

This is the *installed-mode* source of truth for which GitHub repository the updater talks to.
It is deliberately plain, reviewable data in the application tree rather than something read from
Git: a handoff ZIP or an installed EXE has no ``.git`` directory, and an updater must never
depend on the presence of a repository clone.

Resolution order (see ``app.updater.github.detect_repository``):

1. An explicit value passed by a caller (tests, tooling).
2. ``ROHAN_UPDATE_REPO`` environment variable, for development experiments.
3. In a *frozen* build (installed EXE): this module, always. A local ``.git`` remote is never
   consulted, because in an installed build a writable ``.git`` would be a tamper vector.
4. In a *source* checkout: the local Git remote, so development tracks its own fork.
5. This module, as the final fallback.

Only public identifiers live here. No token, no credential, no private URL.
"""
from __future__ import annotations

UPDATE_REPOSITORY_OWNER = "rohanmakesbd"
UPDATE_REPOSITORY_NAME = "Windows-free-ai-agent"
UPDATE_REPOSITORY_URL = f"https://github.com/{UPDATE_REPOSITORY_OWNER}/{UPDATE_REPOSITORY_NAME}"

#: The exact ``owner/name`` the updater should query.
UPDATE_REPOSITORY_SLUG = f"{UPDATE_REPOSITORY_OWNER}/{UPDATE_REPOSITORY_NAME}"

#: Where release assets are published. Recorded for documentation and tests only.
RELEASE_API_TEMPLATE = (
    "https://api.github.com/repos/{owner}/{name}/releases/latest"
)
ASSET_URL_TEMPLATE = (
    "https://github.com/{owner}/{name}/releases/download/{tag}/{asset}"
)

#: Minimum interval between real API requests, in seconds (6 hours).
CHECK_INTERVAL_SECONDS = 6 * 60 * 60


def repository() -> tuple[str, str]:
    """Return ``(owner, name)`` from the shipped configuration."""
    return UPDATE_REPOSITORY_OWNER, UPDATE_REPOSITORY_NAME
