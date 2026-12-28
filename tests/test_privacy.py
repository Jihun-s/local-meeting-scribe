"""프로그램이 스스로 밖으로 보내는 것이 없게 지키는 약속, 그리고 옮겨 쓴 코드의 저작권 표시."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "tools" / "win"))
import brain  # noqa: E402
import fetch_webview2  # noqa: E402
import keys  # noqa: E402
import make_release  # noqa: E402
import support  # noqa: E402
from app import connect  # noqa: E402


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = support.env(self.tmp, MEETING_SCRIBE_HOME=self.tmp / "data")
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class UsageReportTest(HomeCase):
    """onnxruntime의 공식 빌드는 사용 기록을 Microsoft로 보내는 것이 기본값이다: 불러오기 전에 환경 변수로, 불러온 뒤 함수로 끈다"""

    def load(self, module, source):
        """가짜 onnxruntime을 앞에 두고 그 모듈을 불러온 새 파이썬에서, 가짜가 본 것"""
        (self.tmp / "onnxruntime.py").write_text("import os\nseen = {'env': os.environ.get('ORT_DISABLE_TELEMETRY'), 'off': 0}\n" + source, encoding="utf-8")
        code = f"import sys, json; sys.path[:0] = [{str(self.tmp)!r}, {str(ROOT / 'scribe')!r}]; import {module}, onnxruntime; print(json.dumps(onnxruntime.seen))"
        env = {k: v for k, v in self.env.items() if k != "ORT_DISABLE_TELEMETRY"}
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def test_it_is_off_before_the_package_loads_whichever_module_comes_first(self):
        switch = "def disable_telemetry_events():\n    seen['off'] += 1\n"
        for module in ("diarize", "vad", "transcribe", "transcript", "engine_mlx" if sys.platform == "darwin" else "engine_fw"):
            with self.subTest(module=module):
                seen = self.load(module, switch)
                self.assertEqual(seen["env"], "1")
                self.assertGreaterEqual(seen["off"], 1)

    def test_a_build_without_the_switch_still_loads(self):
        self.assertEqual(self.load("diarize", "")["env"], "1")

    def test_only_one_place_loads_the_package(self):
        """새 파일이 따로 불러오면 끄기 전에 올라올 수 있다. diarize의 ort를 쓴다"""
        found = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "scribe").rglob("*.py"))
                 if re.search(r"^\s*(import|from) onnxruntime\b", p.read_text(encoding="utf-8"), re.M)]
        self.assertEqual(found, ["scribe/diarize.py"])


class DownloadReportTest(HomeCase):
    """모델을 받는 도구(huggingface_hub, hf-xet)는 받은 것에 대한 기록을 보내는 것이 기본값이다: 불러오기 전에 끈다"""

    def test_it_is_off_whichever_module_comes_first(self):
        names = ("HF_HUB_DISABLE_TELEMETRY", "HF_XET_TELEMETRY_ENABLED")
        env = {k: v for k, v in self.env.items() if k not in names}
        for module in ("models", "diarize", "vad", "transcribe", "engine_mlx" if sys.platform == "darwin" else "engine_fw"):
            with self.subTest(module=module):
                code = (f"import sys, os; sys.path.insert(0, {str(ROOT / 'scribe')!r}); import {module}; from huggingface_hub import constants; "
                        f"print(constants.HF_HUB_DISABLE_TELEMETRY, *map(os.environ.get, {names!r}))")
                done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
                self.assertEqual(done.stdout.split(), ["True", "1", "0"], done.stderr)


class FakeProxy:
    """받은 요청을 적어 두고 그럴듯한 답을 하는 프록시"""

    def __init__(self):
        fake = self
        self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                fake.seen.append((self.command, self.path, self.rfile.read(size).decode("utf-8"), self.headers.get("Authorization")))
                body = json.dumps({"message": {"content": "proxy"}, "choices": [{"message": {"content": "proxy"}}], "models": [{"name": "proxy"}], "status": "success"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _answer

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ProxyTest(HomeCase):
    """이 PC의 서버로 보내는 것(회의 내용, 키)은 시스템의 프록시를 거치지 않는다. 표준 라이브러리는 127.0.0.1도 프록시로 보낸다"""

    def setUp(self):
        super().setUp()
        self.proxy = FakeProxy()
        self.addCleanup(self.proxy.close)
        for name in [k for k in os.environ if k.lower() in ("no_proxy", "http_proxy", "https_proxy", "all_proxy")]:
            del os.environ[name]
        os.environ["http_proxy"] = os.environ["https_proxy"] = self.proxy.url

    def server(self):
        from test_app_connect import FakeOllama

        server = FakeOllama()
        self.addCleanup(server.close)
        return server

    def test_what_is_asked_of_a_model_on_this_pc(self):
        server = self.server()
        conf = {"model": "m", "timeout": 10}
        self.assertEqual(brain.make({**conf, "provider": "ollama", "base_url": server.url}).ask("s", "회의 내용"), "OK")
        keys.put(server.url, "sk-mine")
        with self.assertRaises(brain.BrainError):   # 이 가짜는 Ollama의 꼴로만 답한다. 어디로 갔는지만 본다
            brain.make({**conf, "provider": "openai", "base_url": server.url + "/v1"}).ask("s", "회의 내용")
        self.assertEqual((len(server.asked), self.proxy.seen), (2, []))

    def test_the_list_of_models(self):
        self.assertEqual(connect.ollama_models(self.server().url, timeout=5), ["gemma4:12b", "small:1b"])
        self.assertEqual(self.proxy.seen, [])

    def test_fetching_a_model(self):
        from test_app_ollama import PullServer

        server = PullServer([{"status": "pulling abc"}, {"status": "success"}])
        self.addCleanup(server.close)
        done = subprocess.run([sys.executable, str(ROOT / "scribe" / "app" / "pull.py"), "m", server.url], capture_output=True, text=True,
                              encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}, timeout=60)
        self.assertEqual((done.returncode, self.proxy.seen), (0, []), done.stdout + done.stderr)
        self.assertIn("pulling abc", done.stdout)

    def test_every_name_of_this_pc(self):
        for host in keys.LOCAL_HOSTS:
            url = f"http://[{host}]:9/x" if ":" in host else f"http://{host}:9/x"
            with self.subTest(url=url), self.assertRaises(OSError):   # 아무도 듣지 않는 자리다: 프록시로 갔다면 답이 온다
                brain.open_url(urllib.request.Request(url), 2)
        self.assertEqual(self.proxy.seen, [])

    def test_an_outside_address_still_goes_through_the_proxy(self):
        """회사의 프록시를 거쳐야만 밖에 닿는 PC가 있다: 그 길은 그대로 둔다"""
        with brain.open_url(urllib.request.Request("http://192.0.2.1/x"), 10) as res:
            self.assertEqual(res.status, 200)
        self.assertEqual([(m, path) for m, path, *_ in self.proxy.seen], [("GET", "http://192.0.2.1/x")])

    def test_nothing_else_opens_an_address_by_itself(self):
        found = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "scribe").rglob("*.py"))
                 if re.search(r"urlopen\(|build_opener\(|HTTPConnection\(|HTTPSConnection\(", p.read_text(encoding="utf-8"))]
        self.assertEqual(found, ["scribe/brain.py"])


class SharedFolderTest(HomeCase):
    """데이터 폴더는 남에게 받을 수 있다: 거기 적힌 명령은 돌지 않고, 어디에 적으면 되는지 안내가 나온다 (표마다의 확인은 test_settings.py)"""

    def test_a_command_in_a_received_folder_is_not_run(self):
        mark = self.tmp / "ran"
        data = self.tmp / "data"
        data.mkdir()
        command = [sys.executable, "-c", f"open({str(mark)!r}, 'w').close(); print('OK')"]
        (data / "config.toml").write_text(f'[brain]\nprovider = "command"\ncommand = {json.dumps(command)}\n', encoding="utf-8")
        done = subprocess.run([sys.executable, str(ROOT / "scribe" / "cli.py"), "brain", "check"], capture_output=True, text=True, encoding="utf-8",
                              env={**self.env, "PYTHONUTF8": "1"}, timeout=60)
        self.assertEqual((done.returncode, mark.exists()), (1, False), done.stdout + done.stderr)
        self.assertIn("machine.toml", done.stdout)
        self.assertNotIn("Traceback", done.stderr)


class WindowTest(unittest.TestCase):
    """Windows의 앱 창(WebView2): 여는 주소를 평판 검사(SmartScreen)로 Microsoft에 묻지 않는다"""
    SOURCE = (ROOT / "shell" / "win" / "shell.ps1").read_text(encoding="ascii")

    def test_the_reputation_check_is_off_before_the_page_opens(self):
        off = self.SOURCE.index("$core.Settings.IsReputationCheckingRequired = $false")
        self.assertLess(off, self.SOURCE.index("$core.Navigate("))
        line = next(ln for ln in self.SOURCE.splitlines() if "IsReputationCheckingRequired" in ln)
        self.assertRegex(line, r"try \{.*\} catch")   # 옛 런타임에는 없는 값이다: 끄지 못해도 창은 열린다

    @unittest.skipUnless(fetch_webview2.present(fetch_webview2.default_dir()), "받아 둔 WebView2 DLL이 있을 때만")
    def test_every_setting_it_touches_is_in_the_pinned_sdk(self):
        names = set(re.findall(r"\$core\.Settings\.(\w+)", self.SOURCE))
        self.assertIn("IsReputationCheckingRequired", names)
        dll = (fetch_webview2.default_dir() / "Microsoft.Web.WebView2.Core.dll").read_bytes()
        self.assertEqual([n for n in sorted(names) if b"set_" + n.encode() not in dll], [])


class NoticesTest(unittest.TestCase):
    """옮겨 쓴 코드의 저작권 표시와 허락 글. MIT는 복사본마다 함께 두라고 한다"""
    NAME = "THIRD-PARTY-NOTICES.md"
    ADAPTED = {"scribe/vad.py": ("SYSTRAN", "Silero Team"), "scribe/engine_fw.py": ("SYSTRAN",), "scribe/engine_mlx.py": ("Apple Inc.", "OpenAI")}

    def test_it_names_the_adapted_parts_and_carries_the_permission(self):
        text = (ROOT / self.NAME).read_text(encoding="utf-8")
        for owner in ("Copyright (c) 2023 SYSTRAN", "Copyright (c) 2020-present Silero Team", "Copyright © 2023 Apple Inc.", "Copyright (c) 2022 OpenAI"):
            self.assertIn(owner, text)
        for said in ("Permission is hereby granted, free of charge", "The above copyright notice and this permission notice shall be included in all",
                     'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND'):
            self.assertIn(said, text)
        for path, owners in self.ADAPTED.items():
            self.assertIn(f"`{path}`", text)
            head = "\n".join((ROOT / path).read_text(encoding="utf-8").splitlines()[:4])   # 우리 머리글 두 줄 바로 아래
            for said in (*owners, "MIT", self.NAME):
                self.assertIn(said, head, path)

    def test_it_names_every_model_and_every_package_that_is_downloaded(self):
        import models

        text = (ROOT / self.NAME).read_text(encoding="utf-8")
        for engine in ("mlx", "fw"):
            for item in models.items(engine):
                self.assertIn(f"https://huggingface.co/{item['repo']}", text)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", text)
        packages = {line.split("==")[0].lower() for system in ("mac", "win") for line in (ROOT / f"requirements-{system}.txt").read_text(encoding="utf-8").splitlines()
                    if "==" in line and not line.startswith("#")}
        named = {name.lower() for name in re.findall(r"[A-Za-z0-9][\w.-]*\w", text)}
        self.assertEqual(sorted(packages - named), [])

    def test_the_windows_bundle_carries_it(self):
        self.assertEqual(make_release.pick([self.NAME, "tests/test_cli.py"]), [self.NAME])

    @unittest.skipUnless(sys.platform == "darwin", "Mac의 배포 스크립트")
    def test_the_mac_bundle_carries_it(self):
        got = subprocess.run([str(ROOT / "tools" / "make-release.sh"), "--keeps"], input=f"{self.NAME}\ntests/test_cli.py\n", capture_output=True, text=True, timeout=30)
        self.assertEqual((got.returncode, got.stdout.splitlines()), (0, [self.NAME]), got.stderr)


if __name__ == "__main__":
    unittest.main()
