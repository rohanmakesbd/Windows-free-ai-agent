import pytest
from app.core.ai_engine import AIEngine
from app.providers.catalog import FALLBACK_MODELS

class Vault:
 def get(self,provider):return 'test-only'

class RecordingProvider:
 def __init__(self):self.calls=[]; self.last_usage={'available':False}
 def chat(self,messages,model=None,temperature=.2):self.calls.append((model,temperature)); return 'reply'

def test_unselected_model_uses_offline_default_not_empty_string(monkeypatch):
 provider=RecordingProvider(); monkeypatch.setattr('app.core.ai_engine.make_provider',lambda *args:provider)
 engine=AIEngine(Vault(),'Groq',None)
 assert engine.chat([{'role':'user','content':'hi'}])=='reply'
 assert provider.calls[0][0]==FALLBACK_MODELS['Groq']

def test_explicit_user_model_wins(monkeypatch):
 provider=RecordingProvider(); monkeypatch.setattr('app.core.ai_engine.make_provider',lambda *args:provider)
 AIEngine(Vault(),'OpenRouter','user/chosen-model').chat([{'role':'user','content':'hi'}])
 assert provider.calls[0][0]=='user/chosen-model'

def test_unknown_provider_name_is_rejected():
 with pytest.raises(ValueError,match='Unsupported'):AIEngine(Vault(),'Unknown')
