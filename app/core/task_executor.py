"""Dispatch a validated plan only after each action index was approved in the UI."""

from app.core.window_binding import WINDOW_TOOLS


class TaskExecutionError(RuntimeError): pass
class TaskPartialCancellation(InterruptedError): pass


class TaskExecutor:
    """Run app-owned handlers for a plan whose every action is approved.

    ``preconditions`` maps an action index to a callable invoked immediately before that
    action's handler. It is how approval-time window identities are re-checked at execution
    time: a raised exception aborts the plan before that handler runs.
    """

    def __init__(self, handlers, preconditions=None):
        self.handlers = dict(handlers)
        self.preconditions = dict(preconditions or {})

    def execute(self, plan, task, approved_indexes):
        approved = set(approved_indexes)
        results = []
        required = set(range(len(plan.actions)))
        if not required.issubset(approved):
            raise TaskExecutionError("Plan has unapproved actions; refusing to start any action")
        for index, action in enumerate(plan.actions):
            try:
                task.checkpoint()
            except InterruptedError as exc:
                if results:
                    raise TaskPartialCancellation(
                        "Cancellation stopped the plan between actions. Completed: " + " | ".join(results)) from exc
                raise
            if index not in approved:
                raise TaskExecutionError("Action lacks its plan-specific approval; refusing execution")
            if action.tool in WINDOW_TOOLS and index not in self.preconditions:
                raise TaskExecutionError(
                    "Window action has no approved window identity; refusing execution")
            handler = self.handlers.get((index, action.tool)) or self.handlers.get(action.tool)
            if handler is None:
                raise TaskExecutionError(f"No local handler for allowlisted tool {action.tool}")
            precondition = self.preconditions.get(index)
            if precondition is not None:
                # Raises WindowIdentityError/WindowBindingError when the live window differs.
                precondition()
            result = str(handler(action, task) or "Completed")[:1000]
            results.append(result)
            cancel_event = getattr(task, "cancel_event", None)
            if cancel_event and cancel_event.is_set() and index + 1 < len(plan.actions):
                raise TaskPartialCancellation(
                    f"Cancellation arrived while action {index + 1}/{len(plan.actions)} was in progress. "
                    f"The action returned: {result}. Remaining actions were not started.")
        return "\n".join(results) if results else "No actions were requested; nothing was executed."
