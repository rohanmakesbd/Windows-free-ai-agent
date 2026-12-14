"""Explicit, offline-only voice helpers. No audio or transcript is sent to a network service."""
from pathlib import Path
from threading import Event
from app.utils.paths import data_dir

class VoiceUnavailable(RuntimeError):
    pass

class OfflineVoice:
    def __init__(self, model_path: Path | None = None):
        self.model_path = model_path or data_dir() / "voice_models" / "vosk"
        self._model = None
    def _load_model(self):
        if self._model is not None: return self._model
        if not self.model_path.is_dir():
            raise VoiceUnavailable(f"Offline Vosk model not found. Install a compatible model in: {self.model_path}")
        try:
            from vosk import Model
            self._model = Model(str(self.model_path))
            return self._model
        except ImportError as exc: raise VoiceUnavailable("Install optional voice dependencies: vosk and sounddevice") from exc
        except Exception as exc: raise VoiceUnavailable("The configured offline speech model could not be loaded.") from exc
    @staticmethod
    def input_devices():
        try:import sounddevice as sd
        except ImportError as exc:raise VoiceUnavailable("Install optional sounddevice to list microphone devices") from exc
        try:return [(index,str(device.get("name","Microphone"))) for index,device in enumerate(sd.query_devices()) if int(device.get("max_input_channels",0))>0]
        except Exception as exc:raise VoiceUnavailable("Microphone devices could not be enumerated. Check OS microphone permissions.") from exc
    def listen(self, seconds: int = 7, cancel_event: Event | None = None, device=None) -> str:
        """Record only while called; stream is closed on timeout, error, or cancellation."""
        seconds=max(1,min(int(seconds),20))
        model=self._load_model()
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer
        except ImportError as exc: raise VoiceUnavailable("Install optional voice dependencies: vosk and sounddevice") from exc
        import json, queue, time
        audio=queue.Queue()
        def callback(indata, _frames, _timing, status):
            if status: return
            audio.put(bytes(indata))
        recognizer=KaldiRecognizer(model,16000)
        deadline=time.monotonic()+seconds
        try:
            with sd.RawInputStream(samplerate=16000,blocksize=8000,dtype="int16",channels=1,device=device,callback=callback):
                while time.monotonic()<deadline:
                    if cancel_event and cancel_event.is_set(): raise InterruptedError("Listening cancelled")
                    try: chunk=audio.get(timeout=0.15)
                    except queue.Empty: continue
                    recognizer.AcceptWaveform(chunk)
            result=json.loads(recognizer.FinalResult()).get("text","").strip()
            return result
        except InterruptedError: raise
        except Exception as exc: raise VoiceUnavailable("Microphone capture or offline recognition failed. Check device permissions and model compatibility.") from exc
    @staticmethod
    def speak(text: str, rate: int = 175, volume: float = 1.0, cancel_event: Event | None = None) -> str:
        if not text.strip(): return "No text to speak"
        try: import pyttsx3
        except ImportError as exc: raise VoiceUnavailable("Install optional pyttsx3 for system text-to-speech") from exc
        engine=None
        try:
            import re
            engine=pyttsx3.init()
            engine.setProperty("rate",max(100,min(int(rate),250)))
            engine.setProperty("volume",max(0.0,min(float(volume),1.0)))
            # Chunk at sentence/word boundaries so Stop Speaking is cooperative and responsive.
            chunks=[]
            for sentence in re.split(r"(?<=[.!?।])\s+",text[:4000]):
                words=sentence.split()
                current=""
                for word in words:
                    if len(current)+len(word)+1>180 and current:chunks.append(current); current=word
                    else:current=(current+" "+word).strip()
                if current:chunks.append(current)
            for chunk in chunks:
                if cancel_event and cancel_event.is_set():engine.stop(); return "Speech stopped"
                engine.say(chunk); engine.runAndWait()
            return "Speech finished"
        except Exception as exc: raise VoiceUnavailable("System text-to-speech failed or is unavailable on this platform.") from exc
        finally:
            if engine:
                try:engine.stop()
                except Exception:pass
