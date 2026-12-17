from app.providers.base import Provider,ProviderConfig,ProviderError
import httpx
class Response:
 def raise_for_status(self): pass
 def json(self): return {"choices":[{"message":{"content":"ok"}}],"usage":{"prompt_tokens":4,"completion_tokens":3,"total_tokens":7}}
class Client:
 def post(self,*a,**kw): self.payload=kw; return Response()
def test_provider_chat_uses_configured_credential_and_model():
 client=Client(); provider=Provider(ProviderConfig("test","https://example.test/v1","https://example.test/v1/models","demo"),lambda _:"secret",client)
 assert provider.chat([{"role":"user","content":"hi"}])=="ok"
 assert provider.last_usage=={"prompt_tokens":4,"completion_tokens":3,"total_tokens":7,"available":True}
 assert client.payload["json"]["model"]=="demo"
 assert client.payload["headers"]["Authorization"]=="Bearer secret"

def test_provider_requires_user_selected_live_model():
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models',''),lambda _:'key',Client())
 try:provider.chat([{'role':'user','content':'hello'}])
 except ProviderError as exc:assert 'select a model' in str(exc)
 else:raise AssertionError('must not invent a model')

def test_retry_after_rejects_nonfinite_values():
 from app.providers.base import Provider
 assert Provider._retry_seconds('NaN') is None
 assert Provider._retry_seconds('Infinity') is None
 assert Provider._retry_seconds('3')==3

def test_model_catalog_rejects_malformed_payload():
 class Malformed:
  def get(self,*args,**kwargs):return type('R',(),{'raise_for_status':lambda self:None,'json':lambda self:{'data':None}})()
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _:'key',Malformed())
 try:provider.models()
 except ProviderError as exc:assert 'invalid model-list' in str(exc)
 else:raise AssertionError('expected invalid model error')

def test_unauthorized_error_is_sanitized():
 class Unauthorized:
  def get(self,*args,**kwargs): return httpx.Response(401,request=httpx.Request('GET','https://unit.test/models'))
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _: 'super-secret',Unauthorized())
 try:provider.models()
 except ProviderError as exc:
  assert 'super-secret' not in str(exc); assert '401' in str(exc)
 else:raise AssertionError('expected sanitized auth error')

def test_transport_retries_only_idempotent_model_get(monkeypatch):
 class Failing:
  def __init__(self):self.gets=0; self.posts=0
  def get(self,*a,**k):self.gets+=1; raise httpx.ReadTimeout('timeout')
  def post(self,*a,**k):self.posts+=1; raise httpx.ReadTimeout('timeout')
 client=Failing(); delays=[]; monkeypatch.setattr('app.providers.base.time.sleep',delays.append)
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _:'secret',client)
 try:provider.models()
 except ProviderError as exc:assert 'connection failed' in str(exc)
 else:raise AssertionError('expected timeout')
 assert client.gets==3 and delays==[0.5,1.0]
 try:provider.chat([{'role':'user','content':'hello'}])
 except ProviderError as exc:assert 'connection failed' in str(exc)
 else:raise AssertionError('expected timeout')
 assert client.posts==1

def test_chat_post_is_not_retried_on_ambiguous_rate_limit(monkeypatch):
 class Limited:
  def __init__(self):self.calls=0
  def post(self,*args,**kwargs):
   self.calls+=1
   return httpx.Response(429,headers={'Retry-After':'9'},request=httpx.Request('POST','https://unit.test/chat/completions'))
 client=Limited(); sleeps=[]; monkeypatch.setattr('app.providers.base.time.sleep',sleeps.append)
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _:'key',client)
 try:provider.chat([{'role':'user','content':'hi'}])
 except ProviderError as exc:assert exc.retry_after==9
 else:raise AssertionError('expected rate-limit error')
 assert client.calls==1 and sleeps==[]

def test_model_catalog_excludes_audio_only_models():
 class Listing:
  def get(self,*args,**kwargs):
   return httpx.Response(200,json={'data':[{'id':'llama-3.3-70b-versatile'},{'id':'whisper-large-v3-turbo'},{'id':'playai-tts'},{'id':'distil-whisper-large-v3-en'}]},request=httpx.Request('GET','https://unit.test/models'))
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _:'key',Listing())
 assert provider.models()==['llama-3.3-70b-versatile']

def test_rate_limit_retry_honors_retry_after(monkeypatch):
 class Retrying:
  def __init__(self):self.calls=0
  def get(self,*args,**kwargs):
   self.calls+=1
   if self.calls==1:return httpx.Response(429,headers={'Retry-After':'0'},request=httpx.Request('GET','https://unit.test/models'))
   return httpx.Response(200,json={'data':[{'id':'model-a'}]},request=httpx.Request('GET','https://unit.test/models'))
 client=Retrying(); delays=[]; monkeypatch.setattr('app.providers.base.time.sleep',delays.append)
 provider=Provider(ProviderConfig('test','https://unit.test/v1','https://unit.test/models','m'),lambda _: 'key',client)
 assert provider.models()==['model-a']; assert client.calls==2; assert delays==[0.0]
