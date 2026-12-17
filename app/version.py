"""Semantic version helpers for the update system.

The running version is the single source of truth for every update comparison. Keeping the
parsing and ordering helpers in one module means the updater, the release tooling, and the
tests cannot disagree about what "newer" means.

Version format: ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`` (SemVer 2.0.0).
Build metadata is ignored for ordering, as the specification requires.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

APP_VERSION = "0.1.6"
_PRERELEASE_RANK = {"alpha": 0, "a": 0, "beta": 1, "b": 1, "rc": 2, "pre": 2, "preview": 2}


@total_ordering
@dataclass(frozen=True)
class Version:
    """A parsed semantic version. Ordering follows SemVer 2.0.0 precedence."""

    major: int
    minor: int
    patch: int
    prerelease: tuple = ()
    build: str = ""
    raw: str = ""

    def __str__(self) -> str:
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(part) for part in self.prerelease)
        return text

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    @property
    def tuple(self) -> tuple:
        """Sortable key. A final release outranks any of its prereleases."""
        if self.prerelease:
            rank = _PRERELEASE_RANK.get(str(self.prerelease[0]).lower(), 1)
            tail = tuple(int(p) if str(p).isdigit() else 0 for p in self.prerelease[1:])
            return (self.major, self.minor, self.patch, 0, rank, tail)
        return (self.major, self.minor, self.patch, 1, 0, ())

    def __eq__(self, other) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self.tuple == other.tuple

    def __lt__(self, other) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self.tuple < other.tuple

    def __hash__(self) -> int:
        return hash(self.tuple)


_PATTERN = re.compile(
    r"^[vV]?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)"
    r"(?:-(?P<pre>[0-9A-Za-z.\-]+))?"
    r"(?:\+(?P<build>[0-9A-Za-z.\-]+))?$"
)


def parse(text: str) -> Version:
    """Parse ``v1.2.3-rc.1`` style tags. Raises ``ValueError`` on anything malformed."""
    if not isinstance(text, str):
        raise ValueError("Version must be text")
    match = _PATTERN.match(text.strip())
    if not match:
        raise ValueError(f"Not a semantic version: {text!r}")
    prerelease = ()
    if match.group("pre"):
        parts = []
        for part in match.group("pre").split("."):
            parts.append(int(part) if part.isdigit() else part)
        prerelease = tuple(parts)
    return Version(
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
        prerelease,
        match.group("build") or "",
        text.strip(),
    )


def try_parse(text: str) -> Version | None:
    try:
        return parse(text)
    except (ValueError, TypeError):
        return None


def current() -> Version:
    return parse(APP_VERSION)


def is_newer(candidate: str, current_version: str | None = None) -> bool:
    """True when ``candidate`` is strictly newer. Unparseable input is never an update."""
    parsed = try_parse(candidate)
    if parsed is None:
        return False
    reference = try_parse(current_version) if current_version else current()
    if reference is None:
        return False
    return parsed > reference


def normalise_tag(tag: str) -> str:
    return str(tag or "").strip().lstrip("vV")


def major_minor(text: str) -> str:
    parsed = try_parse(text)
    return f"{parsed.major}.{parsed.minor}" if parsed else ""
