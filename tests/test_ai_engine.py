import json
from app.core.ai_engine import AIEngine

class Credentials:
 def get(self,provider):return 'mock-only'
class FakeProvider:
 last_usage={'prompt_tokens':3,'completion_tokens':9,'total_tokens':12,'available':True}
 def __init__(self,response):self.response=response; self.call=None
 def chat(self,messages,model,temperature=0.2):self.call=(messages,model,temperature);return self.response

def test_planner_validates_structured_json_without_execution(monkeypatch):
 fake=FakeProvider(json.dumps({'summary':'Open page','actions':[{'tool':'browser.navigate','args':{'url':'https://example.test'}}]}))
 monkeypatch.setattr('app.core.ai_engine.make_provider',lambda name,credential_getter:fake)
 engine=AIEngine(Credentials(),'Groq','unit-model'); plan=engine.plan('Open the example site')
 assert plan.actions[0].tool=='browser.navigate'
 assert fake.call[1]=='unit-model' and fake.call[2]==0
 assert engine.last_usage['total_tokens']==12

def test_planner_does_not_return_invalid_plan(monkeypatch):
 import pytest
 from app.core.command_parser import PlanValidationError
 fake=FakeProvider('{not-json}')
 monkeypatch.setattr('app.core.ai_engine.make_provider',lambda name,credential_getter:fake)
 with pytest.raises(PlanValidationError):AIEngine(Credentials(),'Groq','m').plan('execute command')
