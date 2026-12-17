"""Explicit, offline-only voice helpers.

Vosk, sounddevice, and pyttsx3 are optional.  They are imported behind one guarded availability
boundary so an installation without audio packages can still open and use the rest of the app.
No audio or transcript is sent to a network service.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from app.utils.paths import data_dir


class VoiceUnavailable(RuntimeError):
    """Raised when a local voice feature cannot run in the current environment."""


class VoiceInstallError(RuntimeError):
    """Raised with the raw pip output when optional voice installation fails."""


@dataclass(frozen=True)
class VoiceDependencyStatus:
    """Current import status for microphone recognition and local text-to-speech."""

    missing: tuple[str, ...]
    tts_missing: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def available(self) -> bool:
        return not self.missing

    @property
    def tts_available(self) -> bool:
        return not self.tts_missing

    @property
    def all_available(self) -> bool:
        return self.available and self.tts_available


_vosk: Any | None = None
_sounddevice: Any | None = None
_pyttsx3: Any | None = None
_voice_import_errors: dict[str, str] = {}


def _try_import(module_name: str) -> Any | None:
    """Import an optional module without allowing import/linker errors to reach Qt startup."""
    try:
        if module_name == "vosk":
            import vosk
            return vosk
        if module_name == "sounddevice":
            import sounddevice
            return sounddevice
        if module_name == "pyttsx3":
            import pyttsx3
            return pyttsx3
        raise ValueError(f"Unsupported optional voice module: {module_name}")
    except Exception as exc:  # ImportError plus native PortAudio/driver load errors
        _voice_import_errors[module_name] = f"{type(exc).__name__}: {exc}"
        return None


def refresh_voice_dependencies() -> VoiceDependencyStatus:
    """Re-check optional imports after an in-app installation attempt."""
    global _vosk, _sounddevice, _pyttsx3
    _voice_import_errors.clear()
    _vosk = _try_import("vosk")
    _sounddevice = _try_import("sounddevice")
    _pyttsx3 = _try_import("pyttsx3")
    return voice_dependency_status()


def voice_dependency_status() -> VoiceDependencyStatus:
    """Return a reusable, side-effect-free snapshot of optional voice availability."""
    missing = tuple(name for name, module in (("vosk", _vosk), ("sounddevice", _sounddevice)) if module is None)
    tts_missing = ("pyttsx3",) if _pyttsx3 is None else ()
    errors = tuple(f"{name}: {message}" for name, message in sorted(_voice_import_errors.items()))
    return VoiceDependencyStatus(missing=missing, tts_missing=tts_missing, errors=errors)


def voice_dependencies_available(refresh: bool = False) -> bool:
    """Return whether the microphone recognition dependencies can be used right now.

    Other parts of the app call this before opening a microphone.  ``refresh=True`` is useful just
    after pip has installed packages into the running interpreter.
    """
    status = refresh_voice_dependencies() if refresh else voice_dependency_status()
    return status.available


def _require_voice_dependencies() -> VoiceDependencyStatus:
    status = voice_dependency_status()
    if not status.available:
        missing = ", ".join(status.missing)
        raise VoiceUnavailable(f"Install optional voice dependencies: {missing}")
    return status


def voice_install_command() -> list[str]:
    """Use the interpreter running the desktop app, not an unrelated system pip."""
    return [sys.executable, "-m", "pip", "install", "vosk", "sounddevice", "pyttsx3"]


def _output_piece(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def install_voice_dependencies(timeout: int = 900) -> str:
    """Install the optional local voice stack and return captured stdout/stderr.

    This function is called by the existing QThread worker, so pip never blocks the GUI thread.
    """
    command = voice_install_command()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _output_piece(exc.stdout)
        stderr = _output_piece(exc.stderr)
        raw = "\n".join(part for part in (stdout, stderr) if part).strip()
        raise VoiceInstallError(
            f"Voice dependency installation timed out after {timeout} seconds.\n{raw}"
        ) from None
    except Exception as exc:
        raise VoiceInstallError(f"Could not start voice dependency installation: {type(exc).__name__}: {exc}") from exc

    output = "\n".join(part for part in (_output_piece(completed.stdout), _output_piece(completed.stderr)) if part).strip()
    if completed.returncode != 0:
        raise VoiceInstallError(
            f"Command failed with exit code {completed.returncode}: {' '.join(command)}\n{output or '(no output)'}"
        )
    refresh_voice_dependencies()
    return output or "Voice dependencies installed successfully."


# Do the guarded check once at import time.  A missing/native-broken optional module is now only a
# status value, never an exception from importing app.voice.voice_manager.
refresh_voice_dependencies()


class OfflineVoice:
    def __init__(self, model_path: Path | None = None):
        self.model_path = model_path or data_dir() / "voice_models" / "vosk"
        self._model = None

    def _load_model(self):
        if self._model is not None:
            return self._model
        if not self.model_path.is_dir():
            raise VoiceUnavailable(f"Offline Vosk model not found. Install a compatible model in: {self.model_path}")
        _require_voice_dependencies()
        try:
            self._model = _vosk.Model(str(self.model_path))
            return self._model
        except Exception as exc:
            raise VoiceUnavailable("The configured offline speech model could not be loaded.") from exc

    @staticmethod
    def input_devices():
        _require_voice_dependencies()
        try:
            return [
                (index, str(device.get("name", "Microphone")))
                for index, device in enumerate(_sounddevice.query_devices())
                if int(device.get("max_input_channels", 0)) > 0
            ]
        except Exception as exc:
            raise VoiceUnavailable(
                "Microphone devices could not be enumerated. Check OS microphone permissions."
            ) from exc

    def listen(self, seconds: int = 7, cancel_event: Event | None = None, device=None) -> str:
        """Record only while called; stream is closed on timeout, error, or cancellation."""
        seconds = max(1, min(int(seconds), 20))
        model = self._load_model()
        _require_voice_dependencies()
        import json
        import queue
        import time

        audio = queue.Queue()

        def callback(indata, _frames, _timing, status):
            if status:
                return
            audio.put(bytes(indata))

        recognizer = _vosk.KaldiRecognizer(model, 16000)
        deadline = time.monotonic() + seconds
        try:
            with _sounddevice.RawInputStream(
                samplerate=16000,
                blocksize=8000,
                dtype="int16",
                channels=1,
                device=device,
                callback=callback,
            ):
                while time.monotonic() < deadline:
                    if cancel_event and cancel_event.is_set():
                        raise InterruptedError("Listening cancelled")
                    try:
                        chunk = audio.get(timeout=0.15)
                    except queue.Empty:
                        continue
                    recognizer.AcceptWaveform(chunk)
            result = json.loads(recognizer.FinalResult()).get("text", "").strip()
            return result
        except InterruptedError:
            raise
        except Exception as exc:
            raise VoiceUnavailable(
                "Microphone capture or offline recognition failed. Check device permissions and model compatibility."
            ) from exc

    @staticmethod
    def speak(text: str, rate: int = 175, volume: float = 1.0, cancel_event: Event | None = None) -> str:
        if not text.strip():
            return "No text to speak"
        global _pyttsx3
        # Re-check so an in-process test or an in-app pip install is reflected even if a previous
        # optional import populated the module cache.
        refresh_voice_dependencies()
        if _pyttsx3 is None:
            raise VoiceUnavailable("Install optional pyttsx3 for system text-to-speech")
        engine = None
        try:
            import re

            engine = _pyttsx3.init()
            engine.setProperty("rate", max(100, min(int(rate), 250)))
            engine.setProperty("volume", max(0.0, min(float(volume), 1.0)))
            # Chunk at sentence/word boundaries so Stop Speaking is cooperative and responsive.
            chunks = []
            for sentence in re.split(r"(?<=[.!?।])\s+", text[:4000]):
                words = sentence.split()
                current = ""
                for word in words:
                    if len(current) + len(word) + 1 > 180 and current:
                        chunks.append(current)
                        current = word
                    else:
                        current = (current + " " + word).strip()
                if current:
                    chunks.append(current)
            for chunk in chunks:
                if cancel_event and cancel_event.is_set():
                    engine.stop()
                    return "Speech stopped"
                engine.say(chunk)
                engine.runAndWait()
            return "Speech finished"
        except Exception as exc:
            raise VoiceUnavailable("System text-to-speech failed or is unavailable on this platform.") from exc
        finally:
            if engine:
                try:
                    engine.stop()
                except Exception:
                    pass
