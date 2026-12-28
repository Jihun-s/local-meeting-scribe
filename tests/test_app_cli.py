import os
import shutil
import signal
import subprocess
import sys
import time
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
from test_app_library import SRT, TXT  # noqa: E402
import support  # noqa: E402


# 서버만 골라 끝내는 신호. Windows에서는 Ctrl-C를 다른 프로세스에 보낼 수 없다: 새 프로세스 그룹으로 띄우고 Ctrl-Break를 보낸다
STOP = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT
GROUP = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}


class AppCommandCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = support.env(self.tmp, MEETING_SCRIBE_HOME=self.tmp / "data", PYTHONUTF8="1")
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self, text):
        path = self.tmp / "cfg" / "local-meeting-scribe" / "machine.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class RootsTest(AppCommandCase):
    def test_default_is_the_recording_folder(self):
        self.assertEqual(cli.app_roots(), [self.tmp / "home" / support.MOVIES / "meeting-scribe"])

    def test_library_comes_first_then_recordings_then_extra(self):
        self.config('[library]\ndir = "~/보관함"\n[recording]\ndir = "~/녹화"\n')
        home_dir = self.tmp / "home"
        self.assertEqual(cli.app_roots(["/tmp/더"]), [home_dir / "보관함", home_dir / "녹화", Path("/tmp/더")])


    def test_more_folders_can_be_searched_for_recordings(self):
        self.config('[recording]\ndir = "~/녹화"\nsearch = ["~/옛 녹화", "/Volumes/외장/회의"]\n')
        home_dir = self.tmp / "home"
        self.assertEqual(cli.app_roots(), [home_dir / "녹화", home_dir / "옛 녹화", Path("/Volumes/외장/회의")])

    def test_new_results_go_to_the_library_only_when_one_is_set(self):
        self.assertIsNone(cli.app_library())
        self.config('[library]\ndir = "~/보관함"\n')
        self.assertEqual(cli.app_library(), self.tmp / "home" / "보관함")


    def test_a_damaged_settings_file_does_not_keep_the_app_from_opening(self):
        self.config('[library]\ndir = "~/보관함"\n[recording]\ndir = "~/녹')   # 쓰다가 끊겼다
        self.assertEqual(cli.app_roots(), [self.tmp / "home" / "보관함", self.tmp / "home" / support.MOVIES / "meeting-scribe"])


class QuitTest(AppCommandCase):
    def test_whether_to_stop_the_ollama_the_app_started(self):
        ask_yes, ask_no, never = (lambda: True), (lambda: False), (lambda: self.fail("묻지 말아야 한다"))
        self.assertEqual(cli.stop_ollama(True, "no", never), True)      # 화면에서 고른 것이 먼저
        self.assertEqual(cli.stop_ollama(False, "yes", never), False)
        self.assertEqual(cli.stop_ollama(None, "yes", never), True)     # 「항상 이렇게」로 적어 둔 설정
        self.assertEqual(cli.stop_ollama(None, "no", never), False)
        self.assertEqual(cli.stop_ollama(None, "ask", ask_yes), True)   # 그 밖에는 묻는다
        self.assertEqual(cli.stop_ollama(None, "ask", ask_no), False)
        self.assertEqual(cli.stop_ollama(None, "이상한 값", ask_no), False)


class RunTest(AppCommandCase):
    def test_command_prints_the_address_and_serves_until_stopped(self):
        library = self.tmp / "회의"
        library.mkdir()
        (library / "회의.srt").write_text(SRT, encoding="utf-8")
        (library / "회의.txt").write_text(TXT, encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "scribe" / "cli.py"), "app", "--no-browser", "--library", str(library)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=self.env, **GROUP)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        line = proc.stdout.readline()
        self.assertRegex(line, r"^\[앱\] http://127\.0\.0\.1:\d+/\?key=\S+$")
        address = line.split()[1]
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        with opener.open(address, timeout=10) as page:  # 열쇠 → 쿠키 → 화면
            self.assertEqual(page.status, 200)
            self.assertIn("text/html", page.headers["Content-Type"])
        with opener.open(address.split("?")[0] + "api/meetings", timeout=10) as answer:
            self.assertIn('"회의"', answer.read().decode("utf-8"))
        proc.send_signal(STOP)
        self.assertEqual(proc.wait(10), 0)


    def start(self, *extra, **how):
        proc = subprocess.Popen([sys.executable, str(ROOT / "scribe" / "cli.py"), "app", "--no-browser", *extra],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=self.env, **GROUP, **how)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        self.assertRegex(proc.stdout.readline(), r"^\[앱\] http://127\.0\.0\.1:\d+/")
        return proc

    def test_with_stop_on_eof_it_ends_when_whoever_started_it_goes_away(self):
        """셸 앱이 죽어도 서버가 뒤에 남지 않는다: 입력이 닫히면 Ctrl-C 때와 같은 길로 끝낸다."""
        proc = self.start("--stop-on-eof", stdin=subprocess.PIPE)
        time.sleep(0.5)
        self.assertIsNone(proc.poll())   # 입력이 열려 있는 동안에는 돈다
        proc.stdin.close()
        self.assertEqual(proc.wait(10), 0)

    def test_with_stop_on_eof_it_still_ends_cleanly_when_stopped_another_way(self):
        proc = self.start("--stop-on-eof", stdin=subprocess.PIPE)   # 입력은 열려 있는 채로 끝내 달라는 신호가 온다
        self.addCleanup(proc.stdin.close)
        time.sleep(0.5)
        proc.send_signal(STOP)
        self.assertEqual(proc.wait(10), 0)

    def test_without_it_a_closed_input_changes_nothing(self):
        proc = self.start(stdin=subprocess.DEVNULL)
        time.sleep(1.0)
        self.assertIsNone(proc.poll())
        proc.send_signal(STOP)
        self.assertEqual(proc.wait(10), 0)


if __name__ == "__main__":
    unittest.main()
