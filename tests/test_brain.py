import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import brain  # noqa: E402
import keys  # noqa: E402

_tmp = tempfile.mkdtemp()
_env = mock.patch.dict(os.environ, {"SCRIBE_KEYS_FILE": str(Path(_tmp) / "keys.json")})   # 진짜 비밀번호 보관함을 읽지 않는다


def setUpModule():
    _env.start()


def tearDownModule():
    _env.stop()
    shutil.rmtree(_tmp, True)


class FakeServer:
    """요청을 기록하고 정해 둔 답을 돌려주는 로컬 서버 (실제 HTTP 경로를 시험한다)"""

    def __init__(self, content="ok", status=200, delay=0):
        outer = self
        self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
                payload = json.dumps({"choices": [{"message": {"content": content}}], "message": {"content": content}}).encode()
                time.sleep(delay)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def conf(**kw):
    base = {"provider": "openai", "base_url": "", "model": "m1", "options": {}, "command": [], "allow_remote": False,
            "timeout": 10, "num_ctx": 8192, "think": False}
    base.update(kw)
    return base


class OpenAIBrainTest(unittest.TestCase):
    def serve(self, **kw):
        server = FakeServer(**kw)
        self.addCleanup(server.close)
        return server

    def test_sends_a_chat_completion_request_without_any_key(self):
        server = self.serve()
        b = brain.make(conf(base_url=server.url))
        self.assertEqual(b.ask("시스템", "사용자"), "ok")
        req = server.requests[0]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["body"]["model"], "m1")
        self.assertEqual(req["body"]["messages"], [
            {"role": "system", "content": "시스템"},
            {"role": "user", "content": "사용자"},
        ])
        self.assertFalse(req["body"]["stream"])
        self.assertNotIn("Authorization", req["headers"])
        self.assertNotIn("response_format", req["body"])

    def test_a_key_kept_for_this_address_is_sent_and_only_there(self):
        server, other = self.serve(), self.serve()
        keys.put(server.url, "sk-mine")
        self.addCleanup(keys.drop, server.url)
        for one in (server, other):
            brain.make(conf(base_url=one.url)).ask("s", "u")
        self.assertEqual(server.requests[0]["headers"].get("Authorization"), "Bearer sk-mine")
        self.assertNotIn("Authorization", other.requests[0]["headers"])

    def test_a_server_that_wants_a_key_says_so(self):
        server = self.serve(status=401)
        with self.assertRaises(brain.BrainError) as e:
            brain.make(conf(base_url=server.url)).ask("s", "u")
        self.assertIn("API 키가 필요합니다", str(e.exception))
        with self.assertRaises(brain.BrainError) as e:
            brain.make(conf(base_url=server.url), secret="sk-wrong").ask("s", "u")
        self.assertIn("API 키가 맞지 않습니다", str(e.exception))

    def test_a_value_the_server_does_not_take_is_changed_once(self):
        """생각하는 모델은 temperature와 max_tokens를 거절한다: 이름을 대며 거절한 것만 빼거나 바꿔 다시 묻는다"""
        made = brain.make(conf(base_url="http://127.0.0.1:9/v1"))
        asked, refusals = [], ["Unsupported parameter: 'max_tokens'", "Unsupported value: 'temperature'", "response_format is not supported"]

        def post(url, body, *rest):
            asked.append(body)
            if refusals:
                e = brain.BrainError("거절")
                e.code, e.detail = 400, refusals.pop(0)
                raise e
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.object(brain, "_post", post):
            self.assertEqual(made.ask("s", "u", schema={"type": "object"}), "ok")
            self.assertFalse({"max_tokens", "temperature", "response_format"} & set(asked[-1]))
            self.assertEqual(asked[-1]["max_completion_tokens"], 3000)
            self.assertIn("JSON Schema", asked[-1]["messages"][1]["content"])
            refusals.append("max_tokens again")
            self.assertRaises(brain.BrainError, made.ask, "s", "u")   # 바꿔도 같은 말을 하면 그만둔다
        self.assertEqual(len(asked), 5)

    def test_schema_becomes_a_json_schema_response_format(self):
        server = self.serve()
        schema = {"type": "object", "properties": {"a": {"type": "string"}}}
        brain.make(conf(base_url=server.url)).ask("s", "u", schema=schema)
        fmt = server.requests[0]["body"]["response_format"]
        self.assertEqual(fmt["type"], "json_schema")
        self.assertEqual(fmt["json_schema"]["schema"], schema)

    def test_options_are_merged_into_the_request(self):
        server = self.serve()
        brain.make(conf(base_url=server.url, options={"reasoning_effort": "none"})).ask("s", "u")
        self.assertEqual(server.requests[0]["body"]["reasoning_effort"], "none")

    def test_thinking_block_is_removed_from_the_reply(self):
        server = self.serve(content="<think>생각 중…</think>\n答え")
        self.assertEqual(brain.make(conf(base_url=server.url)).ask("s", "u"), "答え")

    def test_server_error_is_reported(self):
        server = self.serve(status=500)
        with self.assertRaises(brain.BrainError):
            brain.make(conf(base_url=server.url)).ask("s", "u")

    def test_answer_length_is_capped_so_a_runaway_answer_ends(self):
        server = self.serve()
        brain.make(conf(base_url=server.url)).ask("s", "u")
        brain.make(conf(base_url=server.url, max_tokens=500)).ask("s", "u")
        self.assertEqual([r["body"]["max_tokens"] for r in server.requests], [3000, 500])

    def test_a_slow_answer_is_reported_as_too_slow_not_as_unreachable(self):
        server = self.serve(delay=1.0)
        with self.assertRaises(brain.BrainError) as cm:
            brain.make(conf(base_url=server.url, timeout=0.2)).ask("s", "u")
        self.assertIn("제한 시간", str(cm.exception))
        self.assertNotIn("연결하지 못했습니다", str(cm.exception))

    def test_unreachable_server_is_reported(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(base_url="http://127.0.0.1:9/v1", timeout=2)).ask("s", "u")

    def test_non_local_address_is_refused_by_default(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(base_url="https://api.example.com/v1"))

    def test_address_is_required(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(base_url=""))

    def test_non_local_address_needs_allow_remote(self):
        b = brain.make(conf(base_url="https://api.example.com/v1", allow_remote=True))
        self.assertIn("api.example.com", b.label)

    def test_label_names_the_model(self):
        self.assertIn("m1", brain.make(conf(base_url="http://localhost:11434/v1")).label)


class OllamaBrainTest(unittest.TestCase):
    def serve(self, **kw):
        server = FakeServer(**kw)
        self.addCleanup(server.close)
        return server

    def make(self, server, **kw):
        return brain.make(conf(provider="ollama", base_url=server.url.removesuffix("/v1"), **kw))

    def test_uses_the_native_chat_api_with_context_size_and_no_thinking(self):
        server = self.serve()
        schema = {"type": "object"}
        self.assertEqual(self.make(server).ask("시스템", "사용자", schema=schema), "ok")
        req = server.requests[0]
        self.assertEqual(req["path"], "/api/chat")
        body = req["body"]
        self.assertEqual((body["model"], body["stream"], body["think"], body["format"]), ("m1", False, False, schema))
        self.assertEqual(body["options"]["num_ctx"], 8192)
        self.assertEqual(body["messages"][1], {"role": "user", "content": "사용자"})

    def test_answer_length_is_capped_so_a_runaway_answer_ends(self):
        server = self.serve()
        brain.make(conf(provider="ollama", base_url=server.url[:-3])).ask("s", "u")
        brain.make(conf(provider="ollama", base_url=server.url[:-3], max_tokens=500)).ask("s", "u")
        self.assertEqual([r["body"]["options"]["num_predict"] for r in server.requests], [3000, 500])

    def test_options_override_the_defaults(self):
        server = self.serve()
        self.make(server, options={"temperature": 0.7, "num_predict": 100}, num_ctx=4096, think=True).ask("s", "u")
        body = server.requests[0]["body"]
        self.assertEqual(body["options"], {"num_ctx": 4096, "temperature": 0.7, "num_predict": 100})
        self.assertTrue(body["think"])
        self.assertNotIn("format", body)

    def test_default_address_is_this_pc(self):
        self.assertIn("127.0.0.1", brain.make(conf(provider="ollama")).label)

    def test_missing_model_error_says_how_to_get_it(self):
        server = self.serve(status=404)
        with self.assertRaises(brain.BrainError) as cm:
            self.make(server).ask("s", "u")
        self.assertIn("ollama pull m1", str(cm.exception))

    def test_non_local_address_is_refused_by_default(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(provider="ollama", base_url="http://10.0.0.5:11434"))


class CommandBrainTest(unittest.TestCase):
    def test_prompt_goes_to_stdin_and_stdout_comes_back(self):
        echo = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"]
        out = brain.make(conf(provider="command", command=echo)).ask("abc", "def")
        self.assertIn("ABC", out)
        self.assertIn("DEF", out)

    def test_schema_is_described_in_the_prompt(self):
        echo = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read())"]
        out = brain.make(conf(provider="command", command=echo)).ask("s", "u", schema={"type": "object"})
        self.assertIn('"type": "object"', out)

    def test_failing_command_is_reported(self):
        fail = [sys.executable, "-c", "import sys; sys.stderr.write('bo' + 'om'); sys.exit(3)"]
        with self.assertRaises(brain.BrainError) as cm:
            brain.make(conf(provider="command", command=fail)).ask("s", "u")
        self.assertIn("boom", str(cm.exception))

    def test_failure_reported_on_stdout_is_shown_too(self):
        fail = [sys.executable, "-c", "import sys; print('token ' + 'expired'); sys.exit(1)"]
        with self.assertRaises(brain.BrainError) as cm:
            brain.make(conf(provider="command", command=fail)).ask("s", "u")
        self.assertIn("token expired", str(cm.exception))

    def test_empty_command_is_refused(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(provider="command", command=[]))


class MakeTest(unittest.TestCase):
    def test_none_means_no_brain(self):
        self.assertIsNone(brain.make(conf(provider="none")))

    def test_unknown_provider_is_an_error(self):
        with self.assertRaises(brain.BrainError):
            brain.make(conf(provider="magic"))

    def test_another_vendors_tool_is_found_and_called_as_a_command(self):
        import vendors

        with mock.patch.object(vendors, "find", return_value=("/bin/claude", "path")):
            made = brain.make(conf(provider="claude", model="opus"))
        self.assertEqual((made.label, made.command[:4]), ("Claude opus", ["/bin/claude", "-p", "--model", "opus"]))   # 이름은 짧게(긴 명령줄을 화면에 내지 않는다)
        with mock.patch.object(vendors, "find", return_value=("/bin/codex", "app")), mock.patch.object(vendors, "empty_folder", return_value="/e"), \
                mock.patch.object(vendors, "known_features", return_value={"shell_tool"}):
            made = brain.make(conf(provider="codex", model=""))
        self.assertEqual((made.label, made.command[:2], made.command[-1]), ("Codex", ["/bin/codex", "exec"], "-"))
        with mock.patch.object(vendors, "find", return_value=(None, None)), self.assertRaises(brain.BrainError) as e:
            brain.make(conf(provider="claude", model="opus"))
        self.assertIn("Claude", str(e.exception))
        with mock.patch.object(vendors, "find", return_value=("/bin/claude", "path")), self.assertRaises(brain.BrainError):
            brain.make(conf(provider="claude", model="gemma4:12b"))   # 다른 연결 방식의 모델 이름이 남아 있다


if __name__ == "__main__":
    unittest.main()
