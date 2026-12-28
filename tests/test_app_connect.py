"""회의록을 쓰는 모델 연결: 지금 상태 보여 주기, 바꾸기, 연결 확인."""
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
import home  # noqa: E402
import keys  # noqa: E402
import services  # noqa: E402
import settings  # noqa: E402
import translate  # noqa: E402
from app import connect  # noqa: E402
from test_app_server import ServerCase  # noqa: E402
import support  # noqa: E402


class FakeOllama:
    """/api/tags(모델 목록)와 /api/chat(답)만 아는 가짜 Ollama"""

    def __init__(self, models=("gemma4:12b", "small:1b")):
        fake = self
        self.asked = []

        class Handler(BaseHTTPRequestHandler):
            def _send(self, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._send({"models": [{"name": m} for m in models]} if self.path == "/api/tags" else {})

            def do_POST(self):
                fake.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self._send({"message": {"content": "OK"}})

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


class ConfigCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp, MEETING_SCRIBE_HOME=self.tmp / "data")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        nowhere = mock.patch.object(connect, "OLLAMA_URL", "http://127.0.0.1:9")   # 이 PC에 실제로 떠 있는 Ollama를 건드리지 않는다
        nowhere.start()
        self.addCleanup(nowhere.stop)

    def config(self, text):
        path = home.machine_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def fake(self, **kw):
        server = FakeOllama(**kw)
        self.addCleanup(server.close)
        return server


class StatusTest(ConfigCase):
    def test_nothing_set_up_yet(self):
        with mock.patch("shutil.which", return_value=None):
            s = connect.status()
        self.assertEqual((s["provider"], s["model"], s["ready"]), ("none", "", False))
        self.assertEqual(s["ollama"], {"installed": False, "running": False, "models": []})
        self.assertEqual(s["recommended"], settings.RECOMMENDED_MODEL)
        self.assertEqual(s["config"], str(home.machine_config_path()))

    def test_running_ollama_lists_its_models(self):
        server = self.fake()
        self.config(f'[brain]\nprovider = "ollama"\nmodel = "gemma4:12b"\nbase_url = "{server.url}"\n')
        s = connect.status()
        self.assertEqual(s["ollama"]["running"], True)
        self.assertEqual(s["ollama"]["models"], ["gemma4:12b", "small:1b"])
        self.assertEqual((s["ready"], s["label"]), (True, "gemma4:12b (ollama, 127.0.0.1)"))

    def test_a_setting_that_cannot_work_says_why(self):
        self.config('[brain]\nprovider = "ollama"\n')
        s = connect.status()
        self.assertEqual(s["ready"], False)
        self.assertIn("model", s["problem"])

    def test_a_command_is_shown_but_never_listed_as_editable(self):
        self.config('[brain]\nprovider = "command"\ncommand = ["agent", "-p"]\n')
        s = connect.status()
        self.assertEqual((s["command"], s["label"]), ("agent -p", "agent -p"))

    def test_models_of_an_outside_address_are_not_asked_for(self):
        self.config('[brain]\nprovider = "ollama"\nmodel = "m"\nbase_url = "http://192.0.2.1:11434"\n')
        with mock.patch.object(connect.brain, "open_url", side_effect=AssertionError("밖으로 나가면 안 된다")):
            self.assertEqual(connect.status()["ollama"]["running"], False)


class SaveTest(ConfigCase):
    def test_writes_this_pcs_settings_and_keeps_the_rest(self):
        self.config('[recording]\ndir = "~/녹화"\n\n[brain]\nprovider = "ollama"\nmodel = "old:1b"\nnum_ctx = 4096\n')
        connect.save({"model": "gemma4:12b"})
        conf = settings.load()
        self.assertEqual((conf["brain"]["provider"], conf["brain"]["model"], conf["brain"]["num_ctx"]), ("ollama", "gemma4:12b", 4096))
        self.assertEqual(conf["recording"]["dir"], "~/녹화")

    def test_provider_and_address_can_be_changed(self):
        connect.save({"provider": "openai", "model": "local-model", "base_url": "http://127.0.0.1:1234/v1"})
        brain = settings.load()["brain"]
        self.assertEqual((brain["provider"], brain["base_url"]), ("openai", "http://127.0.0.1:1234/v1"))

    def test_an_outside_address_needs_the_explicit_yes(self):
        with self.assertRaises(connect.Refused):
            connect.save({"provider": "openai", "model": "m", "base_url": "http://192.0.2.1:1234/v1"})
        self.assertEqual(settings.load()["brain"]["provider"], "none")
        connect.save({"provider": "openai", "model": "m", "base_url": "http://192.0.2.1:1234/v1", "allow_remote": True})
        self.assertEqual(settings.load()["brain"]["allow_remote"], True)

    def test_going_back_to_this_pc_takes_the_yes_away(self):
        self.config('[brain]\nprovider = "openai"\nmodel = "m"\nbase_url = "http://192.0.2.1:1234/v1"\nallow_remote = true\n')
        connect.save({"base_url": "http://127.0.0.1:1234/v1"})
        self.assertEqual(settings.load()["brain"]["allow_remote"], False)

    def test_what_makes_no_sense_is_refused(self):
        for values in ({"provider": "cloud"}, {"model": "a\nb"}, {"model": "a\u2028b"}, {"model": "a\x7f"}, {"model": "\ud800"}, {"model": "x" * 300},
                       {"base_url": "http://127.0.0.1/\x85"}, {"base_url": "ftp://127.0.0.1"},
                       {"base_url": "127.0.0.1:1234"}, {"allow_remote": "yes"}, {"command": ["rm"]}, {"provider": "command"}, {}):
            with self.assertRaises(connect.Refused, msg=values):
                connect.save(values)
        self.assertFalse(home.machine_config_path().exists())

    def test_a_strange_model_name_for_translation_does_not_reach_the_settings_file(self):
        """줄바꿈이 든 이름을 적으면 설정 파일을 다시 읽지 못한다. U+2028 같은 것은 다음에 고쳐 쓸 때 줄이 갈린다"""
        self.config('[recording]\nterms = "work"\n')
        for model in ("a\nb", "a'\n[brain]\nprovider = 'command", "a\u2028b", "a\x85b", "a\x00", "a\x7f", "\ud800", "x" * 201):
            with self.subTest(model=model), self.assertRaises(connect.Refused):
                connect.translate_save({"provider": "ollama", "model": model})
        self.assertEqual(home.machine_config(), {"recording": {"terms": "work"}})
        self.assertEqual(connect.translate_save({"provider": "ollama", "model": " it's:7b \n"})["model"], "it's:7b")   # 앞뒤의 빈칸은 뗀다

    def test_a_command_written_by_hand_can_be_chosen_again(self):
        self.config('[brain]\nprovider = "none"\ncommand = ["agent", "-p"]\n')
        connect.save({"provider": "command"})
        brain = settings.load()["brain"]
        self.assertEqual((brain["provider"], brain["command"]), ("command", ["agent", "-p"]))


class CheckTest(ConfigCase):
    def test_asks_the_model_one_short_question(self):
        server = self.fake()
        self.config(f'[brain]\nprovider = "ollama"\nmodel = "gemma4:12b"\nbase_url = "{server.url}"\n')
        result = connect.check()
        self.assertEqual((result["ok"], result["reply"], result["label"]), (True, "OK", "gemma4:12b (ollama, 127.0.0.1)"))
        self.assertEqual(len(server.asked), 1)

    def test_failure_says_what_went_wrong(self):
        self.config('[brain]\nprovider = "ollama"\nmodel = "m"\nbase_url = "http://127.0.0.1:9"\n')
        result = connect.check()
        self.assertEqual(result["ok"], False)
        self.assertIn("연결하지 못했습니다", result["error"])
        self.assertEqual(connect.check({"provider": "none"})["ok"], False)


class FakeVendor:
    """다른 회사의 도구를 찾은 것처럼, 불러 본 것처럼 꾸민다. reply가 None이면 실패한다(로그인 안 됨)."""

    def __init__(self, case, found=("/bin/tool", "app"), reply="OK"):
        import brain
        import vendors

        self.asked, self.reply = [], reply
        fake = self

        class Made:
            def __init__(self, conf):
                self.command, self.label = conf["command"], "긴 명령줄 /bin/tool"

            def ask(self, system, user, schema=None):
                fake.asked.append(self.command)
                if fake.reply is None:
                    raise brain.BrainError(f"실패 ({self.label}): Not logged in")
                return fake.reply

        for patch in (mock.patch.object(vendors, "find", return_value=found), mock.patch.object(vendors, "catalog", return_value=["m1", "m2"]),
                      mock.patch.object(vendors, "empty_folder", return_value="/e"), mock.patch.object(brain, "CommandBrain", Made),
                      mock.patch.object(vendors, "known_features", return_value={"shell_tool"})):
            patch.start()
            case.addCleanup(patch.stop)
        connect._catalogs.clear()


class CloudModelTest(ConfigCase):
    """Ollama의 클라우드 모델은 이 PC의 Ollama가 받아 Ollama의 서버로 넘긴다. 이 PC의 모델과 섞어 보이면 「로컬 LLM」으로 알고 고른다"""
    TAGS = {"models": [{"name": "gemma4:12b"}, {"name": "gpt-oss:120b-cloud", "remote_model": "gpt-oss:120b", "remote_host": "https://ollama.com:443"},
                       {"name": "내-별명:latest", "remote_host": "https://ollama.com:443"}, {"name": "qwen4:cloud"}, {"name": "cloudy:7b"}]}

    def test_they_are_not_listed_as_models_on_this_computer(self):
        import io

        import brain

        with mock.patch.object(brain, "open_url", return_value=io.BytesIO(json.dumps(self.TAGS).encode("utf-8"))):
            self.assertEqual(connect.ollama_models(), ["cloudy:7b", "gemma4:12b"])

    def test_one_named_in_the_settings_is_not_used_unless_allowed(self):
        import brain

        base = {"provider": "ollama", "base_url": "", "command": []}
        for name in ("gpt-oss:120b-cloud", "qwen4:cloud"):
            with self.subTest(name):
                with self.assertRaisesRegex(brain.BrainError, "외부 AI"):
                    brain.make({**base, "model": name})
                self.assertIsNotNone(brain.make({**base, "model": name, "allow_remote": True}))
        self.assertIsNotNone(brain.make({**base, "model": "cloudy:7b"}))


class VendorTest(ConfigCase):
    """Claude·Codex: 다른 모델과 같은 자리에서 고른다. 연결을 확인한 것만 고르는 곳들에 나온다."""

    def test_status_says_what_is_installed_and_connected(self):
        FakeVendor(self)
        s = connect.status()["vendors"]
        self.assertEqual(sorted(s), ["claude", "codex"])
        self.assertEqual((s["claude"]["name"], s["claude"]["found"], s["claude"]["connected"], s["claude"]["models"]), ("Claude", "app", False, ["haiku", "sonnet", "opus"]))
        self.assertEqual(s["codex"]["models"], [])             # 연결하기 전에는 도구에게 목록을 묻지 않는다
        self.config('[vendors]\nconnected = ["codex"]\n')
        self.assertEqual((connect.status()["vendors"]["codex"]["connected"], connect.status()["vendors"]["codex"]["models"]), (True, ["m1", "m2"]))

    def test_connecting_calls_the_tool_once_and_remembers(self):
        fake = FakeVendor(self)
        s = connect.vendor_connect("claude", True)
        self.assertEqual((s["vendors"]["claude"]["connected"], len(fake.asked), fake.asked[0][0]), (True, 1, "/bin/tool"))
        self.assertEqual(settings.load()["vendors"]["connected"], ["claude"])
        self.assertEqual(settings.load()["brain"]["provider"], "none")       # 연결만 한 것이다: 회의록 모델은 그대로
        connect.vendor_connect("codex", True)
        self.assertEqual(settings.load()["vendors"]["connected"], ["claude", "codex"])

    def test_a_failed_call_connects_nothing_and_shows_no_command_line(self):
        FakeVendor(self, reply=None)
        with self.assertRaises(connect.Refused) as e:
            connect.vendor_connect("claude", True)
        self.assertIn("로그인", str(e.exception))
        self.assertNotIn("/bin/tool", str(e.exception))
        self.assertEqual(settings.load()["vendors"]["connected"], [])
        FakeVendor(self, found=(None, None))
        self.assertRaises(connect.Refused, connect.vendor_connect, "codex", True)

    def test_the_hints_fit_the_system(self):
        """Mac에서는 데스크톱 앱에 로그인해 둔 것만으로는 명령줄 도구가 로그인되지 않는다(Claude로 실제로 봤다): 앱을 열라고 하지 않는다.
        Windows의 글은 그대로다."""
        import vendors
        import words

        FakeVendor(self, reply=None)
        for system, said, unsaid in (("mac", "터미널에서 `claude auth status`로 확인하세요", "앱을 열거나"), ("win", "Claude 앱을 열거나, 터미널에서 `claude`를 한 번 실행", "")):
            with mock.patch.object(words, "SYSTEM", system), self.assertRaises(connect.Refused) as e:
                connect.vendor_connect("claude", True)
            self.assertIn(said, str(e.exception), system)
            if unsaid:
                self.assertNotIn(unsaid, str(e.exception), system)
        for system, said in (("mac", "Codex 명령줄 도구(`codex`)를 설치하고 터미널에서 한 번 실행해 로그인하세요."),
                             ("win", "Codex 앱이나 명령줄 도구(`codex`)를 설치하고 로그인하세요.")):
            with mock.patch.object(words, "SYSTEM", system), self.assertRaises(vendors.Unavailable) as e:
                vendors.conf({}, "codex", "", finder=lambda key: (None, None))
            self.assertEqual(str(e.exception), "이 PC에서 Codex를 찾지 못했습니다. " + said, system)

    def test_on_a_mac_the_hint_names_the_tools_own_check_and_login(self):
        """터미널에서 도구를 열어 보는 것만으로는 로그인이 끝났는지 알기 어렵다(2026-12-18, Claude: 저장된 로그인이 끝나 있었다).
        그 도구의 확인 명령과 로그인 명령을 알려 준다. 「한 번 실행해 로그인」이라고 하지 않는다."""
        import words

        FakeVendor(self, reply=None)
        for key, check, login in (("claude", "`claude auth status`", "`claude auth login`"), ("codex", "`codex login status`", "`codex login`")):
            with mock.patch.object(words, "SYSTEM", "mac"), self.assertRaises(connect.Refused) as e:
                connect.vendor_connect(key, True)
            said = str(e.exception)
            self.assertIn("Not logged in", said, key)                      # 도구가 한 말은 그대로 보인다
            self.assertIn(f"터미널에서 {check}로 확인하세요", said, key)
            self.assertIn(f"{login}으로 로그인한 뒤", said, key)
            self.assertNotIn("한 번 실행해 로그인", said, key)

    def test_choosing_it_for_the_minutes_connects_it_first(self):
        fake = FakeVendor(self)
        saved = connect.save({"provider": "claude", "model": "sonnet"})
        self.assertEqual((saved["provider"], saved["model"], len(fake.asked)), ("claude", "sonnet", 1))
        self.assertEqual(settings.load()["vendors"]["connected"], ["claude"])
        connect.save({"provider": "claude", "model": "opus"})
        self.assertEqual(len(fake.asked), 1)                                # 이미 연결한 것은 다시 불러 보지 않는다
        s = connect.status()
        self.assertEqual((s["ready"], s["label"]), (True, "Claude opus"))
        self.assertRaises(connect.Refused, connect.save, {"provider": "claude", "model": "gemma4:12b"})
        self.assertEqual(connect.save({"provider": "codex", "model": ""})["provider"], "codex")
        self.assertEqual(connect.check()["ok"], True)

    def test_a_tool_that_does_not_answer_is_not_saved(self):
        FakeVendor(self, reply=None)
        self.assertRaises(connect.Refused, connect.save, {"provider": "codex", "model": ""})
        self.assertEqual(settings.load()["brain"]["provider"], "none")

    def test_disconnecting_also_stops_using_it(self):
        FakeVendor(self)
        connect.save({"provider": "claude", "model": "sonnet"})
        connect.translate_save({"provider": "claude", "model": "haiku"})
        s = connect.vendor_connect("claude", False)
        conf = settings.load()
        self.assertEqual((s["vendors"]["claude"]["connected"], conf["brain"]["provider"], conf["translate"]["provider"], conf["vendors"]["connected"]),
                         (False, "none", "same", []))


class ServiceTest(ConfigCase):
    """API 키로 쓰는 서비스: 답이 온 뒤에만 연결로 적고, 키는 보관함에만 둔다"""
    KEY = "sk-test-123"

    def setUp(self):
        super().setUp()
        off = mock.patch.object(connect, "ollama_models", return_value=None)   # 꺼져 있는 Ollama를 부를 때마다 기다리지 않는다
        off.start()
        self.addCleanup(off.stop)

    def service(self, key, *answers, **kw):
        from test_services import GOOD, FakeService
        server = FakeService(*(answers or ((200, GOOD[key]),)), **kw)
        self.addCleanup(server.close)
        patcher = mock.patch.dict(services.SERVICES[key], {"base_url": server.url})
        patcher.start()
        self.addCleanup(patcher.stop)
        return server

    def everything_written(self):
        """설정·캐시 폴더에 적힌 것 전부 (시험용 보관함 파일만 빼고)"""
        return "".join(p.read_text(encoding="utf-8", errors="replace") for p in self.tmp.rglob("*") if p.is_file() and p.name != "keys.json")

    def test_connecting_keeps_the_key_only_in_the_store(self):
        server = self.service("openai-api", models={"data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-7"}, {"id": "whisper-1"}]})
        saved = connect.save({"provider": "openai-api", "model": "", "key": f"  {self.KEY}\n"})
        self.assertEqual((saved["provider"], saved["model"], len(server.asked)), ("openai-api", "gpt-6.2-sol", 1))
        self.assertEqual(settings.load()["vendors"]["connected"], ["openai-api"])
        self.assertEqual(keys.get(server.url), self.KEY)
        self.assertIn("openai-api", self.everything_written())
        self.assertNotIn(self.KEY, self.everything_written())
        s = connect.status()
        self.assertNotIn(self.KEY, json.dumps(s))
        self.assertEqual((s["ready"], s["label"]), (True, "OpenAI API gpt-6.2-sol"))
        self.assertEqual((s["services"]["openai-api"]["connected"], s["services"]["openai-api"]["models"], s["services"]["openai-api"]["more"]), (True, ["gpt-6.2-sol"], ["gpt-7"]))
        self.assertEqual(s["services"]["grok-api"]["connected"], False)
        self.assertEqual(connect.check()["ok"], True)
        connect.save({"model": "gpt-7"})                        # 이미 연결했으면 키 없이 모델만 바꾼다
        self.assertEqual((settings.load()["brain"]["model"], len(server.asked)), ("gpt-7", 2))

    def test_a_refused_key_leaves_nothing_behind(self):
        server = self.service("grok-api", (400, {"code": "invalid-argument", "error": "Incorrect API key provided."}))
        with self.assertRaises(connect.Refused) as e:
            connect.save({"provider": "grok-api", "model": "grok-4.7", "key": self.KEY})
        self.assertIn("API 키가 맞지 않습니다", str(e.exception))
        self.assertEqual((settings.load()["brain"]["provider"], settings.load()["vendors"]["connected"], keys.get(server.url)), ("none", [], None))

    def test_a_new_key_that_fails_does_not_replace_the_old_one(self):
        from test_services import RESPONSES
        server = self.service("openai-api", (200, RESPONSES), (401, {"error": {"message": "bad", "code": "invalid_api_key"}}))
        connect.save({"provider": "openai-api", "model": "gpt-6-luna", "key": self.KEY})
        self.assertRaises(connect.Refused, connect.save, {"provider": "openai-api", "model": "gpt-6-luna", "key": "sk-other"})
        self.assertEqual((keys.get(server.url), settings.load()["brain"]["provider"]), (self.KEY, "openai-api"))

    def test_a_key_is_needed_and_must_look_like_one(self):
        server = self.service("claude-api")
        for values in ({"key": ""}, {}, {"key": "a b"}, {"key": "키"}, {"key": self.KEY, "model": "a b"}):
            with self.subTest(values=values):
                self.assertRaises(connect.Refused, connect.save, {"provider": "claude-api", "model": "", **values})
        self.assertEqual(server.asked, [])

    def test_disconnecting_forgets_the_key_and_stops_using_it(self):
        server = self.service("claude-api")
        connect.save({"provider": "claude-api", "model": "", "key": self.KEY})
        connect.translate_save({"provider": "claude-api", "model": "claude-haiku-5-5"})
        s = connect.vendor_connect("claude-api", False)
        conf = settings.load()
        self.assertEqual((s["services"]["claude-api"]["connected"], conf["brain"]["provider"], conf["translate"]["provider"], conf["vendors"]["connected"], keys.get(server.url)),
                         (False, "none", "same", [], None))

    def test_a_tool_and_a_service_are_connected_side_by_side(self):
        self.service("grok-api")
        FakeVendor(self)
        connect.save({"provider": "grok-api", "model": "", "key": self.KEY})
        connect.vendor_connect("claude", True)
        self.assertEqual(settings.load()["vendors"]["connected"], ["claude", "grok-api"])
        connect.vendor_connect("claude", False)
        self.assertEqual(settings.load()["vendors"]["connected"], ["grok-api"])

    def test_it_can_translate_while_another_model_writes_the_minutes(self):
        self.assertRaises(connect.Refused, connect.translate_save, {"provider": "gemini-api", "model": ""})   # 연결하기 전에는 고를 수 없다
        server = self.service("gemini-api")
        connect.save({"provider": "gemini-api", "model": "", "key": self.KEY})
        connect.save({"provider": "none"})
        got = connect.translate_save({"provider": "gemini-api", "model": "gemini-helium"})
        self.assertEqual((got["label"], got["problem"]), ("Gemini API gemini-helium", None))
        self.assertRaises(connect.Refused, connect.translate_save, {"provider": "gemini-api", "model": "a b"})
        self.assertEqual(translate.width(settings.load()), translate.PARALLEL)
        self.assertEqual(len(server.asked), 1)

    def test_a_server_of_ones_own_may_have_a_key_too(self):
        from test_services import CHAT, FakeService
        server = FakeService((200, CHAT))
        self.addCleanup(server.close)
        connect.save({"provider": "openai", "model": "m", "base_url": server.url, "key": self.KEY})
        self.assertEqual((server.asked[0]["headers"]["authorization"], connect.status()["key_saved"]), (f"Bearer {self.KEY}", True))
        self.assertNotIn(self.KEY, self.everything_written() + json.dumps(connect.status()))
        self.assertEqual(connect.forget_key()["key_saved"], False)
        self.assertIsNone(keys.get(server.url))

    def test_a_key_is_refused_where_it_has_no_use_or_no_https(self):
        for values in ({"provider": "ollama", "model": "m", "key": self.KEY}, {"provider": "none", "key": self.KEY},
                       {"provider": "openai", "model": "m", "base_url": "http://192.0.2.1/v1", "allow_remote": True, "key": self.KEY}):
            with self.subTest(values=values):
                self.assertRaises(connect.Refused, connect.save, values)
        self.assertEqual(settings.load()["brain"]["provider"], "none")


class ConnectApiTest(ServerCase, ConfigCase):
    def setUp(self):
        ConfigCase.setUp(self)
        ServerCase.setUp(self)
        self.addCleanup(self.app.close)
        self.login()

    def post(self, path, data=None):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data or {}).encode("utf-8"))

    def test_screen_reads_changes_and_checks_the_connection(self):
        server = self.fake()
        self.assertEqual(self.json("GET", "/api/brain")[1]["provider"], "none")
        status, saved = self.post("/api/brain", {"provider": "ollama", "model": "gemma4:12b", "base_url": server.url})
        self.assertEqual((status, saved["ready"], saved["ollama"]["models"]), (200, True, ["gemma4:12b", "small:1b"]))
        self.assertEqual(self.post("/api/brain/check")[1]["ok"], True)

    def test_another_vendors_model_is_connected_from_the_screen(self):
        FakeVendor(self)
        status, got = self.post("/api/vendors", {"name": "claude", "on": True})
        self.assertEqual((status, got["vendors"]["claude"]["connected"], got["provider"]), (200, True, "none"))
        status, got = self.post("/api/brain", {"provider": "claude", "model": "opus"})
        self.assertEqual((status, got["ready"], got["label"]), (200, True, "Claude opus"))
        status, got = self.post("/api/vendors", {"name": "claude", "on": False})
        self.assertEqual((status, got["vendors"]["claude"]["connected"], got["provider"]), (200, False, "none"))
        for bad in (b'{"name": "nope", "on": true}', b'{"name": "claude"}', b'{"name": "claude", "on": 1}', b'{"name": "openai-api", "on": true}', b'{"name": "openai", "on": true}'):
            self.assertEqual(self.request("POST", "/api/vendors", headers=self.origin(), body=bad)[0], 400, bad)

    def test_a_key_never_comes_back_to_the_screen(self):
        from test_services import RESPONSES, FakeService
        server = FakeService((200, RESPONSES))
        self.addCleanup(server.close)
        with mock.patch.dict(services.SERVICES["openai-api"], {"base_url": server.url}):
            answers = [self.post("/api/brain", {"provider": "openai-api", "model": "", "key": "sk-test-123"}), self.json("GET", "/api/brain"),
                       self.post("/api/brain/check"), self.json("GET", "/api/translate")]
            self.assertEqual([a[0] for a in answers], [200] * 4)
            self.assertNotIn("sk-test-123", json.dumps(answers))
            status, got = self.post("/api/vendors", {"name": "openai-api", "on": False})
        self.assertEqual((status, got["services"]["openai-api"]["connected"], got["provider"]), (200, False, "none"))
        self.assertEqual(self.post("/api/vendors", {"name": "openai", "on": False})[0], 200)

    def test_a_tool_installed_while_the_app_is_open_is_found_without_a_restart(self):
        """설정 화면은 찾지 못한 도구를 가볍게 다시 묻는다(Ollama는 묻지 않는다): 앱이 켜진 채 설치해도 다시 켤 필요가 없다"""
        import vendors

        with mock.patch.object(vendors, "find", return_value=(None, None)):
            status, got = self.json("GET", "/api/vendors")
        self.assertEqual((status, got["codex"]["found"]), (200, None))
        with mock.patch.object(vendors, "find", return_value=("/opt/homebrew/bin/codex", "path")):
            status, got = self.json("GET", "/api/vendors")
        self.assertEqual((status, got["codex"]["found"], set(got)), (200, "path", set(vendors.VENDORS)))

    def test_refusal_reaches_the_screen_with_its_reason(self):
        status, answer = self.post("/api/brain", {"provider": "openai", "model": "m", "base_url": "http://192.0.2.1/v1"})
        self.assertEqual(status, 409)
        self.assertIn("해당 서버를 거칩니다", answer["error"])
        self.assertEqual(self.request("POST", "/api/brain", headers=self.origin(), body=b"[1]")[0], 400)

    def test_the_explicit_yes_for_an_outside_address_can_be_sent(self):
        values = {"provider": "openai", "model": "m", "base_url": "http://192.0.2.1/v1", "allow_remote": False}
        self.assertEqual(self.post("/api/brain", values)[0], 409)
        status, saved = self.post("/api/brain", {**values, "allow_remote": True})
        self.assertEqual((status, saved["allow_remote"]), (200, True))


if __name__ == "__main__":
    unittest.main()
