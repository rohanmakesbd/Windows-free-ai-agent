"""Fail-closed credential storage backed by the OS credential vault.

No plaintext fallback exists. On Windows the expected backend is Windows Credential Manager
(``keyring.backends.Windows.WinVaultKeyring``); the app reports the active backend so a user can
confirm it, and refuses to store anything when only an insecure backend is available.
"""
import logging

LOG = logging.getLogger("rohan.credentials")

# Backends that write secrets to disk unencrypted or refuse to work.
_INSECURE_MARKERS = ("plaintext", "fail", "null", "file")
# Backends accepted as an OS-managed vault.
_SECURE_MARKERS = (
    "winvault",              # Windows Credential Manager
    "macos",                 # macOS Keychain
    "secretstorage", "libsecret", "kwallet",  # Linux desktop keyrings
    "chainer",               # delegates to one of the above
)


class CredentialError(RuntimeError):
    pass


class CredentialManager:
    SERVICE = "ROHAN_DESKTOP_AI"

    def __init__(self):
        try:
            import keyring
            self._keyring = keyring
        except ImportError as exc:
            raise CredentialError("Install keyring and configure a secure OS credential vault.") from exc
        backend = keyring.get_keyring()
        if not self.is_secure_backend(backend):
            raise CredentialError(
                "A secure operating-system credential vault is unavailable "
                f"(active backend: {type(backend).__name__}). Credentials were not stored.")

    @staticmethod
    def backend_name(backend=None):
        if backend is None:
            import keyring
            backend = keyring.get_keyring()
        module = getattr(backend, "__module__", "") or ""
        return f"{type(backend).__name__} ({module})" if module else type(backend).__name__

    @classmethod
    def is_secure_backend(cls, backend):
        name = f"{type(backend).__name__} {getattr(backend, '__module__', '')}".lower()
        if any(marker in name for marker in _INSECURE_MARKERS):
            return False
        return any(marker in name for marker in _SECURE_MARKERS)

    @classmethod
    def describe_backend(cls) -> str:
        """Human-readable backend description, safe to show in the UI."""
        try:
            import keyring
            backend = keyring.get_keyring()
        except ImportError:
            return "keyring not installed"
        state = "secure" if cls.is_secure_backend(backend) else "UNSUPPORTED/insecure"
        return f"{cls.backend_name(backend)} — {state}"

    def save(self, provider: str, secret: str) -> None:
        if not secret.strip():
            raise ValueError("API key cannot be empty")
        try:
            self._keyring.set_password(self.SERVICE, provider, secret.strip())
        except Exception as exc:
            LOG.warning("Credential save failed for provider %s (%s)", provider, type(exc).__name__)
            raise CredentialError("Could not save credential to the secure vault.") from exc

    def get(self, provider: str) -> str | None:
        try:
            return self._keyring.get_password(self.SERVICE, provider)
        except Exception as exc:
            raise CredentialError("Could not access the secure credential vault.") from exc

    def delete(self, provider: str) -> None:
        try:
            self._keyring.delete_password(self.SERVICE, provider)
        except self._keyring.errors.PasswordDeleteError:
            pass
        except Exception as exc:
            raise CredentialError("Could not remove credential from the secure vault.") from exc
