import contextlib
import io
import os
import shutil
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import home  # noqa: E402
import record  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402

NOW = datetime(2026, 12, 10, 9, 30, 0)

FAKE = '''import os, sys
# 가짜 녹화 실행 파일: 받은 인자를 한 줄에 하나씩 적고, FAKE_EXIT의 값으로 끝난다
with open({calls!r}, "w", encoding="utf-8") as f:
    f.write("".join(a + "\\n" for a in sys.argv[1:]))
sys.exit(int(os.environ.get("FAKE_EXIT") or 0))
'''


class RecordPathTest(unittest.TestCase):
    def test_name_is_date_time_and_optional_title(self):
        self.assertEqual(record.path(NOW, out="/x").name, "2026-12-10 093000.mov")
        self.assertEqual(record.path(NOW, name="주간 회의", out="/x").name, "2026-12-10 093000 주간 회의.mov")

    def test_title_cannot_escape_the_folder(self):
        p = record.path(NOW, name="../a/b:c", out="/x")
        self.assertEqual(p.parent, Path("/x"))
        self.assertNotIn("/", p.name)
        self.assertNotIn(":", p.name)

    def test_folder_comes_from_option_then_setting_then_default(self):
        self.assertEqual(record.path(NOW, out="/opt", configured="/conf").parent, Path("/opt"))
        self.assertEqual(record.path(NOW, configured="/conf").parent, Path("/conf"))
        self.assertEqual(record.path(NOW).parent, Path.home() / support.MOVIES / "meeting-scribe")


class CommandLineTest(unittest.TestCase):
    """녹화 도구를 부르는 명령줄: 실행 파일은 그대로, 파이썬 스크립트(Windows의 녹화 도구)는 지금의 파이썬으로"""

    def test_an_executable_is_run_directly(self):
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(Path("/x/scribe-record"))}):
            self.assertEqual(record.command("--out", Path("/a/b.mov"), "--seconds", 5),
                             [str(Path("/x/scribe-record")), "--out", str(Path("/a/b.mov")), "--seconds", "5"])

    def test_a_python_script_is_run_by_this_python(self):
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(Path("/x/scribe_record.py"))}):
            self.assertEqual(record.command("--check"), [sys.executable, str(Path("/x/scribe_record.py")), "--check"])

    def test_a_script_is_available_without_the_executable_bit(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        script, plain = tmp / "scribe_record.py", tmp / "scribe-record"
        for f in (script, plain):
            f.write_text("", encoding="utf-8")
            f.chmod(0o644)
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(script)}):
            self.assertTrue(record.available())
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(tmp / "nope.py")}):
            self.assertFalse(record.available())
        if os.name == "posix":   # Windows에는 실행 비트가 없다
            with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(plain)}):
                self.assertFalse(record.available())


class RecordCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = self.tmp / "calls.txt"
        fake = support.executable(self.tmp / "fake-record", FAKE.format(calls=str(self.calls)))
        env = support.env(self.tmp, drop=("FAKE_EXIT",), SCRIBE_RECORD_BIN=fake)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        home.write_data_dir(self.tmp / "data")
        with open(home.machine_config_path(), "a", encoding="utf-8") as f:
            f.write(f'\n[recording]\ndir = {support.toml_string(self.tmp / "rec")}\n')

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_records_sound_only_into_the_configured_folder(self):
        code, out = self.run_cli("record", "--name", "주간")
        self.assertEqual(code, 0, out)
        args = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[0], "--out")
        self.assertEqual(Path(args[1]).parent, self.tmp / "rec" / Path(args[1]).stem[:7] / Path(args[1]).stem)   # <연-월>/<이름>/
        self.assertTrue(args[1].endswith(" 주간.mov"))
        self.assertEqual(args[2:], [])
        self.assertTrue((self.tmp / "rec").is_dir())
        self.assertIn(words.run("transcribe"), out)   # Mac은 ./transcribe.sh, Windows는 transcribe.cmd
        self.assertIn(args[1], out)

    def test_video_and_no_mic_are_passed_on(self):
        self.run_cli("record", "--video", "--no-mic", "--out", self.tmp / "else")
        args = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(Path(args[1]).parent, self.tmp / "else")
        self.assertEqual(args[2:], ["--video", "--no-mic"])

    def test_check_only_asks_the_recorder(self):
        code, _ = self.run_cli("record", "--check")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls.read_text(encoding="utf-8").splitlines(), ["--check"])
        self.assertFalse((self.tmp / "rec").exists())

    def test_failure_is_passed_on_without_the_next_step_hint(self):
        with mock.patch.dict(os.environ, {"FAKE_EXIT": "2"}):
            code, out = self.run_cli("record")
        self.assertEqual(code, 2)
        self.assertNotIn(words.run("transcribe"), out)   # Mac은 ./transcribe.sh, Windows는 transcribe.cmd
        self.assertEqual(list((self.tmp / "rec").iterdir()), [])   # 녹화가 없으면 빈 폴더도 남기지 않는다

    def test_with_a_library_the_recording_lies_in_the_recording_folder(self):
        home.write_table("library", {"dir": str(self.tmp / "shelf")})
        self.run_cli("record")
        self.assertEqual(Path(self.calls.read_text(encoding="utf-8").splitlines()[1]).parent, self.tmp / "rec")

    def follow(self, *argv, settings=""):
        """녹화 뒤 이어지는 처리를 실제로 돌리지 않고, 무엇을 부르는지만 잡는다."""
        if settings:
            with open(home.machine_config_path(), "a", encoding="utf-8") as f:
                f.write(settings)
        with mock.patch.object(record, "launch", return_value=0) as launch:
            code, out = self.run_cli("record", *argv)
        recorded = self.calls.read_text(encoding="utf-8").splitlines()[1]
        return code, out, launch, recorded

    @unittest.skipUnless(os.name == "posix", "신호로 죽은 것을 종료 코드로 아는 것은 Mac·Linux뿐이다 (Windows의 녹화 도구는 test_recorder_win.py가 시험한다)")
    def test_a_recorder_that_dies_is_reported_with_where_the_recording_may_be(self):
        dying = self.tmp / "dying-record"
        dying.write_text("#!/bin/sh\nkill -KILL $$\n", encoding="utf-8")   # TRAP 같은 신호는 돌릴 때마다 macOS 충돌 기록을 남긴다
        dying.chmod(dying.stat().st_mode | stat.S_IXUSR)
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(dying)}):
            code, out = self.run_cli("record", "--name", "주간")
        self.assertEqual(code, 1)
        self.assertIn("비정상", out)
        self.assertIn(str(self.tmp / "rec"), out)
        self.assertNotIn("[다음]", out)

    def test_then_minutes_runs_transcription_speakers_and_minutes_on_the_recording(self):
        code, out, launch, recorded = self.follow("--then", "minutes", "--terms", "proj", "--lang", "ja", "--speakers", "3")
        self.assertEqual(code, 0, out)
        argv = launch.call_args.args[0]
        self.assertEqual(Path(argv[1]).name, "transcribe.py")
        self.assertEqual(argv[2:], [recorded, "--diarize", "--minutes", "--terms", "proj", "--lang", "ja", "--speakers", "3"])
        self.assertNotIn("[다음]", out)

    def test_results_go_to_the_library_when_one_is_set(self):
        shelf = self.tmp / "보관함"
        with open(home.machine_config_path(), "a", encoding="utf-8") as f:
            f.write(f'\n[library]\ndir = {support.toml_string(shelf)}\n')
        _, _, launch, recorded = self.follow("--then", "transcribe")
        self.assertEqual(launch.call_args.args[0][2:], [recorded, "--diarize", "--out", str(shelf / Path(recorded).stem[:7] / Path(recorded).stem)])

    def test_then_transcribe_stops_before_minutes(self):
        _, _, launch, recorded = self.follow("--then", "transcribe")
        self.assertEqual(launch.call_args.args[0][2:], [recorded, "--diarize"])

    def test_what_follows_a_recording_can_be_a_setting(self):
        _, _, launch, recorded = self.follow(settings='then = "minutes"\nterms = "proj"\n')
        self.assertEqual(launch.call_args.args[0][2:], [recorded, "--diarize", "--minutes", "--terms", "proj"])

    def test_option_beats_the_setting(self):
        _, out, launch, _ = self.follow("--then", "none", settings='then = "minutes"\n')
        launch.assert_not_called()
        self.assertIn("[다음]", out)

    def test_nothing_follows_a_failed_recording(self):
        with mock.patch.dict(os.environ, {"FAKE_EXIT": "2"}):
            code, _, launch, _ = self.follow("--then", "minutes")
        self.assertEqual(code, 2)
        launch.assert_not_called()

    def test_a_failed_follow_up_is_reported_and_the_recording_is_named(self):
        with mock.patch.object(record, "launch", return_value=1):
            code, out = self.run_cli("record", "--then", "transcribe")
        self.assertEqual(code, 1)
        self.assertIn(self.calls.read_text(encoding="utf-8").splitlines()[1], out)
        self.assertIn(words.run("transcribe"), out)   # Mac은 ./transcribe.sh, Windows는 transcribe.cmd

    def test_unknown_follow_up_in_settings_is_refused_before_recording(self):
        with open(home.machine_config_path(), "a", encoding="utf-8") as f:
            f.write('then = "upload"\n')
        code, out = self.run_cli("record")
        self.assertEqual(code, 1)
        self.assertIn("then", out)
        self.assertFalse(self.calls.exists())

    def test_missing_recorder_says_to_run_the_installer(self):
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(self.tmp / "nope")}):
            code, out = self.run_cli("record")
        self.assertEqual(code, 1)
        self.assertIn(words.reinstall(), out)   # Mac은 ./install.sh, Windows는 「설치를 다시 실행하세요」


if __name__ == "__main__":
    unittest.main()
