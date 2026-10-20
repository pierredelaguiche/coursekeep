import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from moodle_tool import llm


class Srv:
    def __init__(self, replies):
        self.replies, self.seen = list(replies), []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                code, obj = outer.replies.pop(0)
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.s = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def close(self):
        self.s.shutdown()
        self.s.server_close()


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(llm, "_sleep", lambda s: None)


def test_claude_request_shape_and_usage():
    s = Srv([(200, {"content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 12, "output_tokens": 3}, "stop_reason": "end_turn"})])
    try:
        r = llm.ClaudeProvider("m1", "KEY", s.url).complete("SYS", "PROMPT", 99)
    finally:
        s.close()
    path, headers, body = s.seen[0]
    assert path == "/v1/messages" and headers["x-api-key"] == "KEY" and headers["anthropic-version"] == "2023-06-01"
    assert body == {"model": "m1", "max_tokens": 99, "system": "SYS", "messages": [{"role": "user", "content": "PROMPT"}]}
    assert (r.text, r.input_tokens, r.output_tokens, r.truncated) == ("hi", 12, 3, False)


def test_claude_truncation_flag():
    s = Srv([(200, {"content": [{"type": "text", "text": "cut"}], "stop_reason": "max_tokens"})])
    try:
        assert llm.ClaudeProvider("m", "k", s.url).complete("s", "p", 5).truncated
    finally:
        s.close()


def test_openai_compat_shape_and_local_detection():
    s = Srv([(200, {"choices": [{"message": {"content": "yo"}, "finish_reason": "length"}], "usage": {"prompt_tokens": 4, "completion_tokens": 2}})])
    try:
        p = llm.OpenAICompatProvider("qwen", s.url + "/v1")
        r = p.complete("S", "P", 10)
    finally:
        s.close()
    path, headers, body = s.seen[0]
    assert path == "/v1/chat/completions" and "authorization" not in {k.lower() for k in headers}
    assert body["messages"] == [{"role": "system", "content": "S"}, {"role": "user", "content": "P"}]
    assert r.truncated and r.input_tokens == 4 and not p.remote
    assert llm.OpenAICompatProvider("m", "https://api.example.com/v1", "k").remote


def test_retry_on_429_then_success_and_hard_failure():
    s = Srv([(429, {"error": "slow"}), (200, {"content": [{"type": "text", "text": "ok"}]})])
    try:
        assert llm.ClaudeProvider("m", "k", s.url).complete("s", "p", 5).text == "ok"
    finally:
        s.close()
    s = Srv([(401, {"error": "bad key"})])
    try:
        with pytest.raises(llm.LLMError, match="HTTP 401"):
            llm.ClaudeProvider("m", "k", s.url).complete("s", "p", 5)
    finally:
        s.close()


def test_cache_hits_skip_the_network_and_truncated_is_not_cached(tmp_path):
    s = Srv([(200, {"content": [{"type": "text", "text": "one"}], "usage": {"input_tokens": 1, "output_tokens": 1}}),
             (200, {"content": [{"type": "text", "text": "cut"}], "stop_reason": "max_tokens"}),
             (200, {"content": [{"type": "text", "text": "full"}]})])
    try:
        c = llm.CachedProvider(llm.ClaudeProvider("m", "k", s.url), tmp_path / "c")
        assert c.complete("s", "p", 5).text == "one"
        again = c.complete("s", "p", 5)
        assert again.text == "one" and again.cached and len(s.seen) == 1
        assert c.complete("s", "other", 5).truncated
        assert c.complete("s", "other", 5).text == "full"      # the cut-off answer was not cached
    finally:
        s.close()


def test_make_provider_key_sources(tmp_path, monkeypatch):
    for n in ("ANTHROPIC_API_KEY", "LLM_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(n, raising=False)
    with pytest.raises(llm.LLMError, match="API key"):
        llm.make_provider({"provider": "claude"}, tmp_path)
    (tmp_path / ".llm_key").write_text("filekey\n")
    assert llm.make_provider({"provider": "claude", "key_file": ".llm_key"}, tmp_path).api_key == "filekey"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "envkey")
    assert llm.make_provider({"provider": "claude", "key_file": ".llm_key"}, tmp_path).api_key == "envkey"
    with pytest.raises(llm.LLMError, match="provider"):
        llm.make_provider({}, tmp_path)
    assert "local" in llm.make_provider({"provider": "openai_compat", "model": "m", "base_url": "http://localhost:11434/v1"}, tmp_path).destination
