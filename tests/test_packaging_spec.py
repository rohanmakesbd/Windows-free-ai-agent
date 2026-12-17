"""Check the PyInstaller spec's narrow public-key data exception without a Windows build."""
from pathlib import Path

import pytest

from scripts.check_packaged_update_key import check_packaged_update_key

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "rohan_desktop_ai.spec"


class Stub:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


def run_spec():
    captured = {}

    class Analysis(Stub):
        def __init__(self, scripts, **kwargs):
            captured["scripts"] = scripts
            captured["analysis_kwargs"] = kwargs
            self.pure = []
            self.scripts = []
            self.binaries = []
            self.datas = []

    env = {
        "SPECPATH": str(ROOT),
        "Analysis": Analysis,
        "PYZ": Stub,
        "EXE": Stub,
        "COLLECT": Stub,
        "sys": __import__("sys"),
    }
    exec(compile(SPEC.read_text(encoding="utf-8"), str(SPEC), "exec"), env)
    return captured, env


def test_spec_targets_main_entry_and_bundles_no_user_data():
    captured, env = run_spec()
    assert captured["scripts"] == [str(ROOT / "main.py")]
    kwargs = captured["analysis_kwargs"]
    assert kwargs["datas"] == [
        (str(ROOT / "app" / "updater" / "keys" / "update-signing-key.pub"),
         "app/updater/keys"),
    ]  # only the public update verification key; no user data or secrets
    assert kwargs["binaries"] == []
    assert "keyring.backends.Windows" in kwargs["hiddenimports"]
    assert "pytest" in kwargs["excludes"]


def test_packaged_update_key_check_requires_key_in_output(tmp_path):
    dist_dir = tmp_path / "ROHAN_DESKTOP_AI"
    with pytest.raises(FileNotFoundError, match="missing the bundled update signing public key"):
        check_packaged_update_key(dist_dir)

    key_path = dist_dir / "app" / "updater" / "keys" / "update-signing-key.pub"
    key_path.parent.mkdir(parents=True)
    key_path.write_text("public key", encoding="ascii")
    assert check_packaged_update_key(dist_dir) == key_path


def test_spec_does_not_embed_secrets_or_models():
    text = SPEC.read_text(encoding="utf-8")
    for forbidden in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "CEREBRAS_API_KEY",
                      "api_key=", "password="):
        assert forbidden not in text


def test_packaging_docs_exist_and_state_windows_requirement():
    readme = (ROOT / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")
    assert "playwright install chromium" in readme
    spec = SPEC.read_text(encoding="utf-8")
    assert "Windows 11" in spec
    assert (ROOT / "scripts" / "build_windows_exe.ps1").is_file()
