"""Installed vs portable data location; credentials must never move to disk in portable mode."""
import sys

from app.utils import paths


def test_installed_mode_uses_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ROHAN_PORTABLE", raising=False)
    monkeypatch.setattr(paths, "is_portable", lambda: False)
    path = paths.data_dir()
    assert path == tmp_path / "ROHAN_DESKTOP_AI"
    for sub in ("database/backups", "logs", "cache", "browser_profiles",
                "voice_models", "temporary", "exports", "config"):
        assert (path / sub).is_dir()


def test_portable_mode_uses_folder_next_to_app(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "is_portable", lambda: True)
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    path = paths.data_dir()
    assert path == tmp_path / "user-data"
    assert (path / "database").is_dir()


def test_portable_marker_file_is_detected(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    monkeypatch.delenv("ROHAN_PORTABLE", raising=False)
    assert paths.is_portable() is False
    (tmp_path / paths.PORTABLE_MARKER).write_text("portable")
    assert paths.is_portable() is True


def test_portable_env_flag_overrides_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    (tmp_path / paths.PORTABLE_MARKER).write_text("portable")
    monkeypatch.setenv("ROHAN_PORTABLE", "0")
    assert paths.is_portable() is False
    monkeypatch.setenv("ROHAN_PORTABLE", "1")
    assert paths.is_portable() is True


def test_mode_description_names_the_path(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "is_portable", lambda: True)
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    assert paths.describe_mode().startswith("portable")


def test_credentials_stay_in_the_os_vault_in_portable_mode(tmp_path, monkeypatch):
    """Portable data must not become a place to write secrets."""
    monkeypatch.setattr(paths, "is_portable", lambda: True)
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path)
    from app.security import credential_manager

    class WinVaultKeyring:
        __module__ = "keyring.backends.Windows"
        def __init__(self): self.store = {}
        def set_password(self, s, u, p): self.store[(s, u)] = p
        def get_password(self, s, u): return self.store.get((s, u))
        def delete_password(self, s, u): self.store.pop((s, u), None)

    vault = WinVaultKeyring()
    module = type(sys)("keyring")
    module.get_keyring = lambda: vault
    module.set_password = vault.set_password
    module.get_password = vault.get_password
    module.delete_password = vault.delete_password
    module.errors = type(sys)("errors")
    module.errors.PasswordDeleteError = KeyError
    monkeypatch.setitem(sys.modules, "keyring", module)
    manager = credential_manager.CredentialManager()
    manager.save("Groq", "portable-test-key")
    assert manager.get("Groq") == "portable-test-key"
    for file in (tmp_path / "user-data").rglob("*"):
        if file.is_file():
            assert b"portable-test-key" not in file.read_bytes()
