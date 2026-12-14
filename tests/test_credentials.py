"""Credential storage must fail closed unless an OS-managed vault backend is active."""
import sys
import types

import pytest

from app.security.credential_manager import CredentialError, CredentialManager


class FakeVault:
    """Stands in for a keyring backend (e.g. Windows Credential Manager)."""

    __module__ = "keyring.backends.Windows"
    __name__ = "WinVaultKeyring"

    def __init__(self):
        self.values = {}

    def set_password(self, service, user, password):
        self.values[(service, user)] = password

    def get_password(self, service, user):
        return self.values.get((service, user))

    def delete_password(self, service, user):
        del self.values[(service, user)]


def install(monkeypatch, backend, *, name=None):
    """Install a fake keyring module whose backend class name is controllable."""
    if name:
        base = backend.__class__
        backend = type(name, (base,), {"__module__": backend.__module__})()
    module = types.SimpleNamespace(
        get_keyring=lambda: backend,
        set_password=backend.set_password,
        get_password=backend.get_password,
        delete_password=backend.delete_password,
        errors=types.SimpleNamespace(PasswordDeleteError=KeyError),
    )
    monkeypatch.setitem(sys.modules, "keyring", module)
    return backend


def test_credentials_only_flow_through_keyring_backend(monkeypatch):
    vault = install(monkeypatch, FakeVault(), name="WinVaultKeyring")
    manager = CredentialManager()
    manager.save("Groq", " secret-value ")
    assert manager.get("Groq") == "secret-value"
    assert ("ROHAN_DESKTOP_AI", "Groq") in vault.values
    manager.delete("Groq")
    assert manager.get("Groq") is None


def test_delete_of_missing_credential_is_idempotent(monkeypatch):
    install(monkeypatch, FakeVault(), name="WinVaultKeyring")
    CredentialManager().delete("Groq")  # must not raise


def test_empty_credentials_rejected(monkeypatch):
    install(monkeypatch, FakeVault(), name="WinVaultKeyring")
    manager = CredentialManager()
    with pytest.raises(ValueError):
        manager.save("Groq", "  ")


@pytest.mark.parametrize("module_name", ["keyring.backends.fail", "keyring.backends.null",
                                         "keyring.backends.file.PlaintextKeyring"])
def test_failing_or_plaintext_backend_is_refused(monkeypatch, module_name):
    backend = types.SimpleNamespace(__module__=module_name)
    module = types.SimpleNamespace(get_keyring=lambda: backend,
                                   errors=types.SimpleNamespace(PasswordDeleteError=KeyError))
    monkeypatch.setitem(sys.modules, "keyring", module)
    with pytest.raises(CredentialError, match="secure operating-system credential vault"):
        CredentialManager()


def test_windows_credential_manager_backend_is_accepted(monkeypatch):
    vault = install(monkeypatch, FakeVault(), name="WinVaultKeyring")
    manager = CredentialManager()
    manager.save("Cerebras", "k")
    assert manager.get("Cerebras") == "k"
    described = CredentialManager.describe_backend()
    assert "secure" in described and "Windows" in described
    assert vault.values == {("ROHAN_DESKTOP_AI", "Cerebras"): "k"}


def test_vault_errors_do_not_leak_the_secret(monkeypatch):
    class Exploding(FakeVault):
        def get_password(self, service, user):
            raise OSError("backend exploded")

    install(monkeypatch, Exploding(), name="WinVaultKeyring")
    manager = CredentialManager()
    with pytest.raises(CredentialError) as error:
        manager.get("Groq")
    assert "secret" not in str(error.value)
