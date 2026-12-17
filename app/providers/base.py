from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time
import math
import httpx

class ProviderError(RuntimeError):
    def __init__(self,message,status_code=None,retry_after=None):
        super().__init__(message); self.status_code=status_code; self.retry_after=retry_after

@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    models_url: str
    default_model: str

class Provider:
    def __init__(self, config: ProviderConfig, credential_getter, client=None):
        self.config, self.credential_getter = config, credential_getter
        self.client = client or httpx.Client(timeout=httpx.Timeout(8, connect=4))
        self.last_usage={"prompt_tokens":0,"completion_tokens":0,"total_tokens":0,"available":False}
    def _headers(self):
        key = self.credential_getter(self.config.name)
        if not key: raise RuntimeError(f"Configure an API key for {self.config.name} in API Manager.")
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    @staticmethod
    def _retry_seconds(value):
        if not value:return None
        try:
            seconds=float(value)
            return max(0.0,seconds) if math.isfinite(seconds) else None
        except (TypeError,ValueError):
            try:return max(0.0,(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds())
            except (TypeError,ValueError,OverflowError):return None
    def _request(self,method,url,**kwargs):
        for attempt in range(3):
            try:
                response=getattr(self.client,method)(url,**kwargs)
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                status=exc.response.status_code
                retry_after=self._retry_seconds(exc.response.headers.get("Retry-After"))
                retryable=method.lower()=="get" and status in (429,500,502,503,504)
                if retryable and attempt<2:
                    delay=retry_after if retry_after is not None else 0.5*(2**attempt)
                    if delay<=10:
                        time.sleep(delay)
                        continue
                if status==401: message="Provider rejected the API credential (HTTP 401). Verify the key in API Manager."
                elif status==429: message=(f"Provider rate limit reached (HTTP 429); retry after about {int(retry_after)} seconds." if retry_after is not None else "Provider rate limit reached (HTTP 429); wait before retrying manually.")
                else: message=f"Provider request failed (HTTP {status}). Response details were omitted to protect sensitive data."
                raise ProviderError(message,status,retry_after) from None
            except httpx.TransportError:
                if method.lower()=="get" and attempt<2:
                    time.sleep(0.5*(2**attempt)); continue
                raise ProviderError("Provider connection failed after retries. Check network availability and try again.") from None
        raise ProviderError("Provider request failed after retry attempts.")
    # Markers for models a provider's /models endpoint lists but that are not usable
    # through /chat/completions (speech-to-text and text-to-speech models). Selecting
    # one of these in the UI previously caused Groq/OpenRouter/Cerebras to reject the
    # chat request with HTTP 400.
    _NON_CHAT_MODEL_MARKERS = ("whisper", "tts")
    @classmethod
    def _is_chat_model(cls, model_id: str) -> bool:
        lowered = model_id.lower()
        return not any(marker in lowered for marker in cls._NON_CHAT_MODEL_MARKERS)

    def model_catalog(self):
        """Fetch model ids and preserve provider-supplied limit metadata for the UI."""
        response = self._request("get",self.config.models_url,headers=self._headers())
        try: data=response.json().get("data",[])
        except (ValueError,AttributeError): raise ProviderError("Provider returned an invalid model-list response.") from None
        if not isinstance(data,list):raise ProviderError("Provider returned an invalid model-list response.")
        catalog=[]
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("id"),str) or not item.get("id"):
                continue
            if not self._is_chat_model(item["id"]):
                continue
            # Keep only the provider's model record.  The caller formats a small, non-sensitive
            # subset of it for display; this lets Groq/OpenRouter/Cerebras expose context/tier data
            # when their model endpoint actually returns it without inventing limits.
            catalog.append(dict(item))
        return catalog
    def models(self):
        """Backward-compatible id-only model list used by existing callers."""
        return [item["id"] for item in self.model_catalog()]
    def chat(self, messages, model=None, temperature=0.2):
        selected=model or self.config.default_model
        if not selected: raise ProviderError("No model selected. Fetch the provider's live model list and select a model first.")
        response = self._request("post",self.config.base_url + "/chat/completions",headers=self._headers(),json={"model": selected, "messages": messages, "temperature": temperature})
        try:
            body=response.json(); usage=body.get("usage") or {}
            self.last_usage={"prompt_tokens":int(usage.get("prompt_tokens") or 0),"completion_tokens":int(usage.get("completion_tokens") or 0),"total_tokens":int(usage.get("total_tokens") or 0),"available":bool(usage)}
            content=body["choices"][0]["message"]["content"]
            if not isinstance(content,str):raise TypeError
            return content
        except (ValueError,KeyError,IndexError,TypeError):raise ProviderError("Provider returned an unexpected chat response format.") from None
