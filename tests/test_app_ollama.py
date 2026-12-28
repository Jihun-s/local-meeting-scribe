"""앱이 Ollama를 대신 띄우고, 모델을 받고, 끝낼 때 자기가 띄운 것만 끈다."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402
from app import connect, ollama  # noqa: E402
from test_app_connect import ConfigCase, FakeOllama  # noqa: E402
from test_app_server import ServerCase  # noqa: E402

FAKE_SERVE = '''import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
assert sys.argv[1:] == ["serve"], sys.argv
host, port = os.environ["OLLAMA_HOST"].split(":")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"models": []}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer((host, int(port)), H).serve_forever()
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PullServer:
    """/api/pull에 정해 둔 줄들을 흘려 주는 가짜 Ollama"""

    def __init__(self, lines):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for line in lines:
                    self.wfile.write((json.dumps(line) + "\n").encode("utf-8"))
                    self.wfile.flush()

            def do_GET(self):
                body = b'{"models": []}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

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


class LocalServerTest(ConfigCase):
    def fake_exe(self, source=None):
        exe = support.executable(self.tmp / "ollama", source or FAKE_SERVE.format())
        if support.WINDOWS:   # Windows는 스크립트를 직접 실행하지 못한다(진짜 ollama는 exe다). 이 테스트 동안만 파이썬으로 돌리게 끼운다
            real = subprocess.Popen
            patcher = mock.patch.object(ollama.subprocess, "Popen", lambda argv, **how: real([sys.executable, *argv], **how))
            patcher.start()
            self.addCleanup(patcher.stop)
        return exe

    def test_starts_the_server_and_stops_only_what_it_started(self):
        url = f"http://127.0.0.1:{free_port()}"
        local = ollama.Local(exe=self.fake_exe(), url=url)
        self.addCleanup(local.stop)
        self.assertEqual((local.started, connect.ollama_models(url)), (False, None))
        local.start()
        self.assertEqual((local.started, connect.ollama_models(url)), (True, []))
        local.stop()
        self.assertEqual((local.started, connect.ollama_models(url)), (False, None))

    def test_a_server_that_was_already_running_is_left_alone(self):
        already = self.fake()
        local = ollama.Local(exe=self.fake_exe(), url=already.url)
        local.start()
        self.assertEqual(local.started, False)
        local.stop()
        self.assertIsNotNone(connect.ollama_models(already.url))

    def test_without_ollama_it_says_so(self):
        local = ollama.Local(exe=None, url=f"http://127.0.0.1:{free_port()}")
        with mock.patch("shutil.which", return_value=None), mock.patch.object(words, "SYSTEM", "mac"), self.assertRaises(ollama.Refused) as said:
            local.start()
        self.assertIn("brew install ollama", str(said.exception))

    def test_on_windows_it_does_not_send_people_to_homebrew(self):
        local = ollama.Local(exe=None, url=f"http://127.0.0.1:{free_port()}")
        with mock.patch("shutil.which", return_value=None), mock.patch.object(words, "SYSTEM", "win"), self.assertRaises(ollama.Refused) as said:
            local.start()
        self.assertIn("https://ollama.com", str(said.exception))
        self.assertNotIn("brew", str(said.exception))

    def test_a_server_that_never_comes_up_is_reported_and_cleaned_up(self):
        dud = self.fake_exe("import sys\nsys.exit(3)\n")
        local = ollama.Local(exe=dud, url=f"http://127.0.0.1:{free_port()}")
        with self.assertRaises(ollama.Refused):
            local.start(wait=2)
        self.assertEqual(local.started, False)


class PullTest(ConfigCase):
    def pull(self, lines, model="gemma4:12b"):
        server = PullServer(lines)
        self.addCleanup(server.close)
        done = subprocess.run([sys.executable, str(ROOT / "scribe" / "app" / "pull.py"), model, server.url], capture_output=True,
                              text=True, encoding="utf-8", env={**os.environ, "SCRIBE_PROGRESS": "1", "PYTHONUTF8": "1"}, timeout=30)
        return done.returncode, done.stdout

    def test_download_progress_becomes_progress_lines(self):
        code, out = self.pull([{"status": "pulling manifest"}, {"status": "pulling abc", "total": 200, "completed": 50},
                               {"status": "pulling abc", "total": 200, "completed": 200}, {"status": "success"}])
        self.assertEqual(code, 0, out)
        marks = [json.loads(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("@progress")]
        self.assertEqual(marks[0], {"stage": "pull"})
        self.assertIn({"stage": "pull", "done": 50, "total": 200}, marks)
        self.assertEqual(marks[-1], {"stage": "pull", "done": 200, "total": 200})

    def test_an_error_from_the_server_fails_with_its_words(self):
        code, out = self.pull([{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}], model="nope:1b")
        self.assertEqual(code, 1)
        self.assertIn("file does not exist", out)

    def test_an_address_outside_this_pc_is_refused(self):
        done = subprocess.run([sys.executable, str(ROOT / "scribe" / "app" / "pull.py"), "m", "http://192.0.2.1:11434"],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 1)


class OllamaApiTest(ServerCase, ConfigCase):
    def setUp(self):
        ConfigCase.setUp(self)
        ServerCase.setUp(self)
        self.addCleanup(self.app.close)
        self.login()

    def post(self, path, data=None):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data or {}).encode("utf-8"))

    def test_a_model_is_fetched_as_a_job_the_screen_can_follow(self):
        server = PullServer([{"status": "pulling abc", "total": 10, "completed": 10}, {"status": "success"}])
        self.addCleanup(server.close)
        self.config(f'[brain]\nprovider = "ollama"\nbase_url = "{server.url}"\n')
        status, job = self.post("/api/brain/ollama/pull", {"model": "gemma4:12b"})
        self.assertEqual((status, job["kind"], job["title"]), (202, "pull", "gemma4:12b"))
        for _ in range(300):
            pull = self.json("GET", "/api/brain")[1]["pull"]
            if pull["state"] not in ("queued", "running"):
                break
            time.sleep(0.03)
        self.assertEqual((pull["state"], pull["done"], pull["total"]), ("done", 10, 10))

    def test_model_names_that_are_not_names_are_refused(self):
        for model in ("", "-rf", "a b", "x" * 300, "../x"):
            self.assertEqual(self.post("/api/brain/ollama/pull", {"model": model})[0], 409, model)

    def test_start_reports_why_it_could_not(self):
        with mock.patch("shutil.which", return_value=None):
            status, answer = self.post("/api/brain/ollama/start")
        self.assertEqual(status, 409)
        self.assertIn("Ollama", answer["error"])

    def test_quitting_from_the_screen_stops_the_server_and_carries_the_answer(self):
        self.assertEqual(self.json("GET", "/api/brain")[1]["started"], False)
        status, answer = self.post("/api/quit", {"stop_ollama": True, "remember": True})
        self.assertEqual((status, answer), (200, {"bye": True}))
        self.assertEqual(self.app.quit_choice, True)
        self.assertEqual(settings.load()["app"]["stop_ollama"], "yes")
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive(), "서버가 멈추지 않았다")
