"""The PyInstaller spec must load and stay data-free without needing a Windows build here."""
from pathlib import Path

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
    assert kwargs["datas"] == []  # no database, profile, model, or key material
    assert kwargs["binaries"] == []
    assert "keyring.backends.Windows" in kwargs["hiddenimports"]
    assert "pytest" in kwargs["excludes"]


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
