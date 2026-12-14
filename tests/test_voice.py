import pytest
from app.voice.voice_manager import OfflineVoice, VoiceUnavailable

def test_voice_requires_user_installed_local_model(tmp_path):
    voice=OfflineVoice(tmp_path/'missing-vosk-model')
    with pytest.raises(VoiceUnavailable,match='model not found'):
        voice.listen(1)

def test_speak_empty_text_does_not_initialize_audio_engine(monkeypatch):
    import builtins,sys
    original=builtins.__import__
    def guarded(name,*args,**kwargs):
        if name=='pyttsx3':raise AssertionError('must not initialize engine for empty input')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',guarded)
    monkeypatch.setitem(sys.modules,'pyttsx3',None)
    assert OfflineVoice.speak('   ')=='No text to speak'

def test_tts_stop_is_cooperative_at_sentence_boundary(monkeypatch):
    import sys,types
    from threading import Event
    cancel=Event()
    class Engine:
        def __init__(self):self.spoken=[]
        def setProperty(self,*args):pass
        def say(self,text):self.spoken.append(text)
        def runAndWait(self):cancel.set()
        def stop(self):pass
    engine=Engine(); monkeypatch.setitem(sys.modules,'pyttsx3',types.SimpleNamespace(init=lambda:engine))
    assert OfflineVoice.speak('First sentence. Second sentence.',cancel_event=cancel)=='Speech stopped'
    assert len(engine.spoken)==1
