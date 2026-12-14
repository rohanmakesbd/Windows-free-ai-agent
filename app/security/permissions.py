from enum import IntEnum
class Risk(IntEnum): READ_ONLY=1; MUTATING=2; CRITICAL=3
class PermissionEngine:
    def __init__(self, approval_callback, database=None): self.approval_callback, self.database = approval_callback, database
    def authorize(self, action: str, risk: Risk, target: str = "") -> bool:
        # Mutations and critical actions require a per-action dialog; no blanket grants.
        allowed = risk == Risk.READ_ONLY or bool(self.approval_callback(action, target, risk))
        if self.database: self.database.log_permission(action, "approved" if allowed else "rejected")
        return allowed
