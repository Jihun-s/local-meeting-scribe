"""API 키로 쓰는 외부 AI: 서비스마다 문서에 적힌 꼴로 보내고, 답과 오류를 읽는다. 진짜 서비스에는 묻지 않는다(가짜 서버)."""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain  # noqa: E402
import keys  # noqa: E402
import minutes  # noqa: E402
import services  # noqa: E402
import support  # noqa: E402
import translate  # noqa: E402

KEY = "sk-test-123"
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}

# 문서에 적힌 답의 꼴 (2026-12-24에 읽음)
RESPONSES = {"status": "completed", "output": [{"type": "reasoning", "summary": []}, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]}]}
MESSAGES = {"type": "message", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "OK"}]}
CHAT = {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}]}
GOOD = {"openai-api": RESPONSES, "claude-api": MESSAGES, "gemini-api": CHAT, "grok-api": RESPONSES}


class FakeService:
    """정해 둔 답들을 차례로 돌려주는 서버. 답: (상태, 본문) 또는 (상태, 본문, 머리글). 마지막 답은 거듭 쓴다."""

    def __init__(self, *answers, models=None):
        fake = self
        self.asked, self.listed, self.answers = [], [], list(answers)

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code, data, extra=None):
                body = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
                self.send_response(code)
                for k, v in {"Content-Length": str(len(body)), **(extra or {})}.items():
                    self.send_header(k, v)
                self.close_connection = True
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                fake.listed.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                self._send(200, models) if models is not None else self._send(404, {})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.asked.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                self._send(*(fake.answers.pop(0) if len(fake.answers) > 1 else fake.answers[0]))

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for patcher in (mock.patch.dict(os.environ, support.env(self.tmp, MEETING_SCRIBE_HOME=self.tmp / "data"), clear=True),
                        mock.patch.object(brain, "_sleep", lambda s: self.slept.append(s))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.slept = []

    def fake(self, key, *answers, **kw):
        """key 서비스의 주소를 가짜 서버로 돌리고 키를 넣어 둔다"""
        server = FakeService(*(answers or ((200, GOOD[key]),)), **kw)
        self.addCleanup(server.close)
        patcher = mock.patch.dict(services.SERVICES[key], {"base_url": server.url})
        patcher.start()
        self.addCleanup(patcher.stop)
        keys.put(server.url, KEY)
        return server

    def make(self, key, model="", **kw):
        return brain.make({"provider": key, "model": model, "max_tokens": 3000, "timeout": 10, "options": {}}, **kw)


class RequestTest(ServiceCase):
    def test_real_addresses_are_https(self):
        for key, s in services.SERVICES.items():
            self.assertTrue(s["base_url"].startswith("https://"), key)
            self.assertTrue(keys.may_send(s["base_url"]), key)
            self.assertTrue(s["key_page"].startswith("https://"), key)
            self.assertIn(s["default"], s["models"], key)

    def test_openai_and_grok_use_the_responses_api_and_ask_not_to_be_stored(self):
        for key in ("openai-api", "grok-api"):
            with self.subTest(key=key):
                server = self.fake(key)
                self.assertEqual(self.make(key, "m-1").ask("시스템", "사용자", schema=SCHEMA), "OK")
                got = server.asked[0]
                self.assertEqual((got["path"], got["headers"]["authorization"]), ("/v1/responses", f"Bearer {KEY}"))
                body = got["body"]
                self.assertEqual((body["model"], body["instructions"], body["input"], body["store"]), ("m-1", "시스템", "사용자", False))
                self.assertEqual(body["text"]["format"], {"type": "json_schema", "name": "reply", "strict": True, "schema": {**SCHEMA, "additionalProperties": False}})
                self.assertGreaterEqual(body["max_output_tokens"], 28000 if key == "openai-api" else 3000)   # OpenAI는 생각도 상한에 넣는다
                self.assertFalse({"temperature", "reasoning", "max_tokens"} & set(body))                     # 거절하는 모델이 있다

    def test_claude_uses_its_own_api(self):
        server = self.fake("claude-api")
        self.assertEqual(self.make("claude-api", "m-1").ask("시스템", "사용자", schema=SCHEMA), "OK")
        got = server.asked[0]
        self.assertEqual((got["path"], got["headers"]["x-api-key"], got["headers"]["anthropic-version"]), ("/v1/messages", KEY, "2026-10-21"))
        self.assertNotIn("authorization", got["headers"])
        body = got["body"]
        self.assertEqual((body["system"], body["messages"]), ([{"type": "text", "text": "시스템"}], [{"role": "user", "content": "사용자"}]))
        self.assertEqual(body["output_config"], {"format": {"type": "json_schema", "schema": {**SCHEMA, "additionalProperties": False}}})
        self.assertGreater(body["max_tokens"], 3000)
        self.assertFalse({"temperature", "thinking", "stream"} & set(body))

    def test_gemini_uses_the_compatible_chat_api(self):
        server = self.fake("gemini-api")
        self.assertEqual(self.make("gemini-api", "m-1").ask("시스템", "사용자", schema=SCHEMA), "OK")
        got = server.asked[0]
        self.assertEqual((got["path"], got["headers"]["authorization"]), ("/v1/chat/completions", f"Bearer {KEY}"))
        self.assertEqual(got["body"]["messages"][0], {"role": "system", "content": "시스템"})
        self.assertEqual(got["body"]["response_format"]["json_schema"]["schema"]["additionalProperties"], False)
        self.assertNotIn("temperature", got["body"])

    def test_no_schema_means_no_format(self):
        for key, field in (("openai-api", "text"), ("claude-api", "output_config"), ("gemini-api", "response_format")):
            server = self.fake(key)
            self.make(key).ask("s", "u")
            self.assertNotIn(field, server.asked[0]["body"], key)
            self.assertEqual(server.asked[0]["body"]["model"], services.SERVICES[key]["default"])

    def test_every_schema_in_use_fits_the_strict_rules(self):
        """strict 형식: 모든 객체에 additionalProperties: false, 모든 항목이 required"""
        def look(node, where):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(node["additionalProperties"], False, where)
                    self.assertEqual(sorted(node["required"]), sorted(node["properties"]), where)
                for k, v in node.items():
                    look(v, f"{where}.{k}")

        for name, schema in (("notes", minutes.NOTES_SCHEMA), ("summary", minutes.SUMMARY_SCHEMA), ("translate", translate.SCHEMA)):
            before = json.dumps(schema)
            look(services.closed(schema), name)
            self.assertEqual(json.dumps(schema), before)   # 원래 것은 그대로 (로컬 서버에는 전과 같이 보낸다)

    def test_options_written_for_another_model_are_not_sent(self):
        """[brain] options는 Ollama나 내 서버에 맞춰 적은 것이다. 모델을 화면에서 바꿔도 설정 파일에 남는다"""
        server = self.fake("claude-api")
        brain.make({"provider": "claude-api", "options": {"temperature": 0.1, "top_k": 5}, "timeout": 10}).ask("s", "u")
        self.assertEqual(set(server.asked[0]["body"]), {"model", "max_tokens", "system", "messages"})

    def test_the_label_names_the_service(self):
        self.assertEqual(self.make("grok-api", "grok-9").label, "Grok API grok-9")

    def test_a_strange_model_name_is_refused(self):
        for model in ("a b", "-x", "x" * 101, "a\nb"):
            self.assertRaises(brain.BrainError, self.make, "openai-api", model)


class AnswerTest(ServiceCase):
    def test_a_refusal_is_told(self):
        refusals = {"openai-api": {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]},
                    "claude-api": {"stop_reason": "refusal", "content": []},
                    "gemini-api": {"choices": [{"finish_reason": "content_filter", "message": {"content": None}}]}}
        for key, answer in refusals.items():
            with self.subTest(key=key):
                self.fake(key, (200, answer))
                with self.assertRaises(brain.BrainError) as e:
                    self.make(key).ask("s", "u")
                self.assertIn("거부", str(e.exception))

    def test_an_answer_cut_short_is_kept_if_there_is_any(self):
        """끊긴 글은 부르는 쪽이 읽지 못하면 작게 나눠 다시 묻는다. 아무 글도 없이 끊겼으면 그 까닭을 말한다."""
        cut = {"openai-api": lambda text: {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}] if text else []},
               "claude-api": lambda text: {"stop_reason": "max_tokens", "content": [{"type": "text", "text": text}] if text else []},
               "gemini-api": lambda text: {"choices": [{"finish_reason": "length", "message": {"content": text or None}}]}}
        for key, answer in cut.items():
            with self.subTest(key=key):
                self.fake(key, (200, answer("{half")))
                self.assertEqual(self.make(key).ask("s", "u"), "{half")
                self.fake(key, (200, answer("")))
                with self.assertRaises(brain.BrainError) as e:
                    self.make(key).ask("s", "u")
                self.assertIn("길이 제한", str(e.exception))

    def test_an_answer_of_another_shape_is_an_error_not_a_crash(self):
        for key in services.SERVICES:
            for odd in ({}, [], {"output": None}, {"content": "x"}, {"choices": []}, {"output": [1, {"type": "message", "content": None}]}):
                with self.subTest(key=key, odd=odd):
                    self.fake(key, (200, odd))
                    self.assertRaises(brain.BrainError, self.make(key).ask, "s", "u")


class RefusedTest(ServiceCase):
    """서비스가 거절했을 때 무엇을 하면 되는지 말한다. 본문은 진짜 서비스가 보낸 것과 문서에 적힌 것이다."""

    def said(self, key, *answer):
        server = self.fake(key, answer)
        with self.assertRaises(brain.BrainError) as e:
            self.make(key, "m-1").ask("s", "u")
        self.assertNotIn(KEY, str(e.exception))
        return str(e.exception), server

    def test_a_wrong_key(self):
        for key, code, body in (
                ("openai-api", 401, {"error": {"message": "Incorrect API key provided: sk-t***123.", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}}),
                ("claude-api", 401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}, "request_id": "req_1"}),
                ("gemini-api", 400, {"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}),
                ("gemini-api", 400, [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}]),
                ("grok-api", 400, {"code": "invalid-argument", "error": "Incorrect API key provided. You can obtain an API key from https://console.x.ai."})):
            with self.subTest(key=key, code=code):
                text, server = self.said(key, code, body)
                self.assertIn("API 키가 맞지 않습니다", text)
                self.assertEqual(len(server.asked), 1)

    def test_no_credit_left_is_not_asked_again(self):
        for key, code, body in (
                ("openai-api", 429, {"error": {"message": "You exceeded your current quota", "type": "insufficient_quota", "code": "credit_balance_exhausted"}}),
                ("claude-api", 402, {"type": "error", "error": {"type": "billing_error", "message": "billing"}}),
                ("gemini-api", 402, {"error": {"code": "payment_required", "message": "Your Prepay credit balance is depleted."}}),
                ("grok-api", 403, {"code": "permission-denied", "error": "Your team has used all available credits."})):
            with self.subTest(key=key):
                text, server = self.said(key, code, body)
                self.assertIn("결제 화면", text)
                self.assertEqual(len(server.asked), 1)

    def test_a_model_that_is_gone(self):
        for key, code, body in (("openai-api", 404, {"error": {"message": "The model `m-1` does not exist", "code": "model_not_found"}}),
                                ("claude-api", 404, {"type": "error", "error": {"type": "not_found_error", "message": "model: m-1"}}),
                                ("grok-api", 400, {"code": "invalid-argument", "error": "Model not found: m-1"})):
            with self.subTest(key=key):
                self.assertIn("그런 모델이 없습니다: m-1", self.said(key, code, body)[0])

    def test_a_claude_key_without_a_workspace(self):
        body = {"type": "error", "error": {"type": "invalid_request_error", "message": "This API key is not scoped to a workspace, so this request must include the anthropic-workspace-id header"}}
        self.assertIn("작업 공간", self.said("claude-api", 400, body)[0])

    def test_anything_else_is_shown_as_it_came_without_the_key(self):
        text, _ = self.said("openai-api", 400, {"error": {"message": f"odd thing about {KEY}", "param": "input"}})
        self.assertIn("odd thing about", text)
        self.assertIn("odd", self.said("openai-api", 418, b"odd <html>")[0])

    def test_no_key_is_told_before_anything_is_sent(self):
        server = self.fake("openai-api")
        keys.drop(server.url)
        with self.assertRaises(brain.BrainError) as e:
            self.make("openai-api").ask("s", "u")
        self.assertIn("저장된 API 키가 없습니다", str(e.exception))
        self.assertEqual(server.asked, [])


class AskAgainTest(ServiceCase):
    def test_a_busy_service_is_asked_again_after_the_time_it_says(self):
        busy = {"error": {"message": "Rate limit reached", "code": "rate_limit_exceeded"}}
        server = self.fake("openai-api", (429, busy, {"Retry-After": "3"}), (503, {}), (200, RESPONSES))
        self.assertEqual(self.make("openai-api").ask("s", "u"), "OK")
        self.assertEqual((len(server.asked), self.slept), (3, [3, 8]))

    def test_it_gives_up_after_two_more_tries_and_never_waits_long(self):
        server = self.fake("claude-api", (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, {"Retry-After": "9999"}))
        with self.assertRaises(brain.BrainError):
            self.make("claude-api").ask("s", "u")
        self.assertEqual((len(server.asked), max(self.slept) <= 30), (3, True))

    def test_a_limit_that_passes_soon_is_waited_for(self):
        """Gemini는 1분당 한도에도 「quota」와 「billing」을 적는다. 몇 초 뒤에 다시 하라고 하면 돈 이야기가 아니다"""
        body = {"error": {"code": 429, "message": "You exceeded your current quota, please check your plan and billing details. Please retry in 12.4s.", "status": "RESOURCE_EXHAUSTED"}}
        server = self.fake("gemini-api", (429, body), (200, CHAT))
        self.assertEqual(self.make("gemini-api").ask("s", "u"), "OK")
        self.assertEqual((len(server.asked), self.slept), (2, [13]))

    def test_an_answer_cut_off_on_the_way_is_an_error_not_a_crash(self):
        self.fake("openai-api", (200, b'{"status": "comp', {"Content-Length": "5000", "Connection": "close"}))
        self.assertRaises(brain.BrainError, self.make("openai-api").ask, "s", "u")

    def test_the_connection_test_does_not_wait(self):
        server = self.fake("openai-api", (429, {"error": {"message": "slow down"}}))
        with self.assertRaises(brain.BrainError) as e:
            self.make("openai-api", secret=KEY, retries=0).ask("s", "u")
        self.assertEqual((len(server.asked), self.slept), (1, []))
        self.assertIn("요청이 많아", str(e.exception))

    def test_a_value_the_service_does_not_take_is_left_out(self):
        """문서와 실제가 다를 때: 우리가 보낸 값의 이름을 대며 거절하면 그것만 빼고 다시 묻는다. 형식은 글로 적는다. 다음부터는 처음부터 뺀다."""
        server = self.fake("gemini-api", (400, [{"error": {"code": 400, "message": 'Invalid JSON payload received. Unknown name "max_completion_tokens"', "status": "INVALID_ARGUMENT"}}]),
                           (400, {"error": {"message": "response_format is not supported"}}), (200, CHAT))
        made = self.make("gemini-api")
        self.assertEqual(made.ask("s", "u", schema=SCHEMA), "OK")
        last = server.asked[-1]["body"]
        self.assertFalse({"max_completion_tokens", "response_format"} & set(last))
        self.assertIn("JSON Schema", last["messages"][1]["content"])
        made.ask("s", "u", schema=SCHEMA)
        self.assertEqual(len(server.asked), 4)

    def test_the_request_not_to_store_is_never_taken_back(self):
        """저장하지 말라는 부탁을 거절하면, 그 부탁을 빼고 회의 내용을 다시 보내지 않는다. 서비스가 한 말을 보여 준다"""
        for key, answer in (("openai-api", {"error": {"message": "Unknown parameter: 'store'.", "param": "store"}}), ("grok-api", {"code": "invalid-argument", "error": "store is not supported"})):
            with self.subTest(key=key):
                server = self.fake(key, (400, answer), (200, RESPONSES))
                with self.assertRaises(brain.BrainError) as e:
                    self.make(key).ask("s", "u")
                self.assertIn("store", str(e.exception))
                self.assertEqual([one["body"]["store"] for one in server.asked], [False])

    def test_the_length_claude_must_have_is_made_smaller_instead(self):
        server = self.fake("claude-api", (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "max_tokens: 28000 > 8192, which is the maximum"}}), (200, MESSAGES))
        self.assertEqual(self.make("claude-api").ask("s", "u"), "OK")
        self.assertEqual(server.asked[1]["body"]["max_tokens"], 3000)

    def test_it_does_not_go_round_in_circles(self):
        server = self.fake("openai-api", (400, {"error": {"message": "store max_output_tokens json_schema", "param": "store"}}))
        with self.assertRaises(brain.BrainError):
            self.make("openai-api").ask("s", "u", schema=SCHEMA)
        self.assertLessEqual(len(server.asked), 4)
        self.assertEqual({one["body"]["store"] for one in server.asked}, {False})


class LeakTest(ServiceCase):
    def test_a_redirect_is_not_followed(self):
        """표준 라이브러리는 머리글(키)까지 들고 다른 주소로 따라간다"""
        other = FakeService((200, RESPONSES), models={})
        self.addCleanup(other.close)
        for code in (301, 302, 303, 307, 308):
            self.fake("openai-api", (code, {}, {"Location": other.url + "/responses"}))
            self.assertRaises(brain.BrainError, self.make("openai-api").ask, "s", "u")
        self.assertEqual((other.asked, other.listed), ([], []))

    def test_a_key_is_not_sent_without_https(self):
        with mock.patch.dict(services.SERVICES["openai-api"], {"base_url": "http://192.0.2.1/v1"}):
            with self.assertRaises(brain.BrainError) as e:
                self.make("openai-api", secret=KEY).ask("s", "u")
        self.assertIn("https", str(e.exception))


class ModelListTest(ServiceCase):
    LISTS = {
        "openai-api": ({"object": "list", "data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-7"}, {"id": "text-embedding-3-large"}, {"id": "gpt-image-3"}, {"id": "gpt-realtime"}, {"id": "whisper-1"}]},
                       "/v1/models", ["gpt-6.2-sol", "gpt-7"]),
        "claude-api": ({"data": [{"type": "model", "id": "claude-opus-5-6", "display_name": "x"}], "has_more": False}, "/v1/models?limit=100", ["claude-opus-5-6"]),
        "gemini-api": ({"object": "list", "data": [{"id": "models/gemini-3.8-flash"}, {"id": "models/gemini-embedding-001"}, {"id": "gemini-helium"}]}, "/v1/models", ["gemini-3.8-flash", "gemini-helium"]),
        "grok-api": ({"models": [{"id": "grok-4.7", "output_modalities": ["text"]}, {"id": "grok-draw", "output_modalities": ["image"]}]}, "/v1/language-models", ["grok-4.7"]),
    }

    def test_text_models_are_listed_with_the_key(self):
        for key, (answer, path, names) in self.LISTS.items():
            with self.subTest(key=key):
                server = self.fake(key, models=answer)
                self.assertEqual(brain.service_models(key, KEY), names)
                self.assertEqual(server.listed[0][0], path)
                self.assertIn(KEY, server.listed[0][1].get("x-api-key" if key == "claude-api" else "authorization", ""))

    def test_a_list_that_cannot_be_read_is_empty(self):
        self.fake("openai-api")
        self.assertEqual(brain.service_models("openai-api", KEY), [])
        self.fake("openai-api", models=[1, {"id": 3}])
        self.assertEqual(brain.service_models("openai-api", KEY), [])


if __name__ == "__main__":
    unittest.main()
