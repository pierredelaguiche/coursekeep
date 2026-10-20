"""LLM providers (standard library only).

Two providers cover what the plan needs:
  ClaudeProvider        Anthropic Messages API
  OpenAICompatProvider  any OpenAI-style /chat/completions endpoint (Ollama, LM Studio, llama.cpp server, ...)
Both return a Result with real token usage when the API reports it. CachedProvider wraps either one and stores
answers on disk keyed by (provider, model, system, prompt, max_tokens), so re-running an unchanged job costs nothing.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class LLMError(RuntimeError):
    pass


@dataclass
class Result:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    truncated: bool = False      # the model stopped because it hit max_tokens
    cached: bool = False


def estimate_tokens(text):
    """Rough size: ~4 characters per token. Good to about +/-30% for English prose; code and maths run higher."""
    return (len(text) + 3) // 4 if text else 0


_sleep = time.sleep              # replaced in tests


def _post_json(url, headers, body, timeout=300, retries=3):
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                _sleep(2 ** attempt)
                continue
            raise LLMError(f"HTTP {e.code} from {urlparse(url).netloc}: {detail}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < retries:
                _sleep(2 ** attempt)
                continue
            raise LLMError(f"could not reach {urlparse(url).netloc}: {e}")


class Provider:
    name = "base"
    model = ""
    remote = True
    base_url = ""

    @property
    def destination(self):
        host = urlparse(self.base_url).netloc or self.base_url
        return f"{self.name} ({host}), model {self.model}" + ("" if self.remote else " [local, text stays on this machine]")

    def complete(self, system, prompt, max_tokens):
        raise NotImplementedError


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self, model, api_key, base_url="https://api.anthropic.com"):
        if not api_key:
            raise LLMError("No API key for Claude. Set ANTHROPIC_API_KEY or put the key in the file named by llm.key_file.")
        self.model, self.api_key, self.base_url = model, api_key, base_url.rstrip("/")

    def complete(self, system, prompt, max_tokens):
        out = _post_json(f"{self.base_url}/v1/messages",
                         {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                         {"model": self.model, "max_tokens": max_tokens, "system": system,
                          "messages": [{"role": "user", "content": prompt}]})
        text = "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
        if not text.strip():
            raise LLMError(f"empty answer (stop_reason={out.get('stop_reason')})")
        u = out.get("usage") or {}
        return Result(text, u.get("input_tokens", 0), u.get("output_tokens", 0), out.get("stop_reason") == "max_tokens")


class OpenAICompatProvider(Provider):
    name = "openai_compat"

    def __init__(self, model, base_url, api_key=""):
        if not model or not base_url:
            raise LLMError("openai_compat needs llm.model and llm.base_url (e.g. http://localhost:11434/v1 for Ollama).")
        self.model, self.base_url, self.api_key = model, base_url.rstrip("/"), api_key
        self.remote = urlparse(self.base_url).hostname not in ("localhost", "127.0.0.1", "::1")

    def complete(self, system, prompt, max_tokens):
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        out = _post_json(f"{self.base_url}/chat/completions", headers,
                         {"model": self.model, "max_tokens": max_tokens,
                          "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        try:
            choice = out["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected response shape: {str(out)[:200]}")
        if not text.strip():
            raise LLMError("empty answer")
        u = out.get("usage") or {}
        return Result(text, u.get("prompt_tokens", 0), u.get("completion_tokens", 0), choice.get("finish_reason") == "length")


class CachedProvider(Provider):
    def __init__(self, inner, cache_dir):
        self.inner, self.cache_dir = inner, Path(cache_dir)
        self.name, self.model, self.remote, self.base_url = inner.name, inner.model, inner.remote, inner.base_url

    def complete(self, system, prompt, max_tokens):
        h = hashlib.sha256(json.dumps([self.name, self.model, system, prompt, max_tokens]).encode()).hexdigest()
        f = self.cache_dir / f"{h}.json"
        if f.exists():
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                return Result(d["text"], d.get("input_tokens", 0), d.get("output_tokens", 0), False, True)
            except (OSError, ValueError, KeyError):
                pass
        res = self.inner.complete(system, prompt, max_tokens)
        if not res.truncated:                       # never cache a cut-off answer
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"text": res.text, "input_tokens": res.input_tokens, "output_tokens": res.output_tokens}),
                         encoding="utf-8")
        return res


def _read_key(llm_cfg, key_dir, env_names):
    for n in env_names:
        if os.environ.get(n):
            return os.environ[n].strip()
    kf = llm_cfg.get("key_file")
    if kf:
        p = Path(kf).expanduser()
        p = p if p.is_absolute() else Path(key_dir) / p
        if p.exists():
            return p.read_text().strip()
    return ""


def make_provider(llm_cfg, key_dir, cache_dir=None):
    """Build the provider named in config key `llm`. Keys come from the environment or a git-ignored key file, never config."""
    llm_cfg = llm_cfg or {}
    kind = llm_cfg.get("provider")
    if kind == "claude":
        p = ClaudeProvider(llm_cfg.get("model") or "claude-sonnet-5-5",
                           _read_key(llm_cfg, key_dir, ("ANTHROPIC_API_KEY", "LLM_API_KEY")),
                           llm_cfg.get("base_url") or "https://api.anthropic.com")
    elif kind == "openai_compat":
        p = OpenAICompatProvider(llm_cfg.get("model"), llm_cfg.get("base_url"),
                                 _read_key(llm_cfg, key_dir, ("OPENAI_API_KEY", "LLM_API_KEY")))
    else:
        raise LLMError('Set "llm": {"provider": "claude" | "openai_compat", ...} in moodle_sync.config.json (see README).')
    return CachedProvider(p, cache_dir) if cache_dir else p
