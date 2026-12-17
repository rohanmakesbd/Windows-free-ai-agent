import subprocess

from app.voice import voice_manager


def test_optional_voice_imports_are_reported_not_raised():
    status = voice_manager.voice_dependency_status()
    assert isinstance(status.missing, tuple)
    assert isinstance(status.tts_missing, tuple)
    assert voice_manager.voice_dependencies_available() is status.available


def test_voice_install_uses_running_interpreter_and_captures_output(monkeypatch):
    captured = {}

    class Completed:
        returncode = 0
        stdout = "stdout from pip"
        stderr = "stderr from pip"

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return Completed()

    monkeypatch.setattr(voice_manager.subprocess, "run", fake_run)
    monkeypatch.setattr(voice_manager, "refresh_voice_dependencies", lambda: voice_manager.voice_dependency_status())
    output = voice_manager.install_voice_dependencies()

    assert captured["command"][:3] == [voice_manager.sys.executable, "-m", "pip"]
    assert captured["command"][3:] == ["install", "vosk", "sounddevice", "pyttsx3"]
    assert captured["kwargs"]["capture_output"] is True
    assert "stdout from pip" in output and "stderr from pip" in output


def test_voice_install_failure_preserves_raw_pip_output(monkeypatch):
    class Failed:
        returncode = 7
        stdout = "raw standard output"
        stderr = "raw standard error"

    monkeypatch.setattr(voice_manager.subprocess, "run", lambda *args, **kwargs: Failed())
    try:
        voice_manager.install_voice_dependencies()
    except voice_manager.VoiceInstallError as exc:
        assert "raw standard output" in str(exc)
        assert "raw standard error" in str(exc)
        assert "exit code 7" in str(exc)
    else:
        raise AssertionError("installation failure should be surfaced")
