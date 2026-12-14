"""Bind approval-time window identities to plan actions and re-check them before execution.

The UI resolves a concrete window while preparing a plan. That identity (HWND + PID + title)
travels with the plan into the task queue; this module lets the executor refuse an action when
the live window no longer matches, independently of the UI.
"""
from dataclasses import dataclass

from app.automation.window_manager import WindowIdentity, WindowInfo

WINDOW_TOOLS = frozenset(
    {"desktop.window.focus", "desktop.window.close", "desktop.shortcut", "desktop.type_text"}
)


class WindowBindingError(RuntimeError):
    """A window action has no approved identity, or the live window no longer matches it."""


def as_window_identity(value):
    """Accept a WindowInfo/WindowIdentity/3-tuple and return an immutable identity."""
    if isinstance(value, WindowIdentity):
        return value
    if isinstance(value, WindowInfo):
        return value.identity()
    if isinstance(value, (tuple, list)) and len(value) == 3:
        handle, title, process_id = value
        return WindowIdentity(int(handle), int(process_id), str(title))
    raise WindowBindingError("A window action needs an approved HWND, PID, and title")


@dataclass(frozen=True)
class WindowBinding:
    action_index: int
    identity: WindowIdentity

    def verify_live(self, window_manager):
        """Confirm the live window still matches; return a fresh identity for the handler."""
        current = window_manager.verify(self.identity)
        return current.identity()


def bind_window_actions(plan, resolve_target):
    """Resolve one user-confirmed window per window action before approval.

    ``resolve_target(action, index)`` must return the WindowInfo the user selected; it is never
    derived from model output. Refusing early keeps an unbound window action out of the queue.
    """
    bindings = {}
    for index, action in enumerate(plan.actions):
        if action.tool not in WINDOW_TOOLS:
            continue
        resolved = resolve_target(action, index)
        if resolved is None:
            raise WindowBindingError(
                "No window was confirmed for this action; nothing was queued")
        try:
            identity = as_window_identity(resolved)
        except (TypeError, ValueError) as exc:
            raise WindowBindingError("The confirmed window identity is invalid") from exc
        if identity.process_id == 0:
            raise WindowBindingError(
                "The confirmed window has no process identity; the action was refused")
        bindings[index] = WindowBinding(index, identity)
    return bindings


def make_window_preconditions(bindings, window_manager):
    """Build executor preconditions that re-verify each bound window right before its action.

    The returned mapping is index -> callable. A callable raises ``WindowIdentityError`` when the
    live window no longer matches what the user approved, which aborts the plan before the
    handler runs (the handler would otherwise send input).
    """

    def verifier(binding):
        def check():
            window_manager.verify(binding.identity)
            return True

        return check

    return {index: verifier(binding) for index, binding in bindings.items()}
