"""Local, one-shot state for free-text approval of a proposed action plan."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Callable, Generic, TypeVar


_APPROVE = frozenset({"yes", "হ্যাঁ", "অনুমোদন করেছি", "ok", "approved", "go ahead", "করো"})
_CANCEL = frozenset({"না", "বাতিল", "cancel", "no"})
T = TypeVar("T")


def approval_decision(text: str) -> str:
    """Return ``approve``, ``cancel``, or ```` for an unrelated message."""
    normalised = unicodedata.normalize("NFKC", str(text or "")).casefold().strip()
    normalised = re.sub(r"[\s.,!?;:。,，！؟]+$", "", normalised)
    normalised = " ".join(normalised.split())
    if normalised in _APPROVE:
        return "approve"
    if normalised in _CANCEL:
        return "cancel"
    return ""


@dataclass
class PendingActionSession(Generic[T]):
    """A one-shot pending action that clears before either callback can run."""

    action: T | None = None

    def store(self, action: T) -> None:
        self.action = action

    def clear(self) -> None:
        self.action = None

    def consume(
        self,
        text: str,
        on_approve: Callable[[T], None],
        on_cancel: Callable[[T], None],
    ) -> bool:
        """Consume a recognised response; unrelated text clears stale state and returns False."""
        if self.action is None:
            return False
        decision = approval_decision(text)
        if not decision:
            self.action = None
            return False
        pending = self.action
        self.action = None
        if decision == "approve":
            on_approve(pending)
        else:
            on_cancel(pending)
        return True


__all__ = ["PendingActionSession", "approval_decision"]
