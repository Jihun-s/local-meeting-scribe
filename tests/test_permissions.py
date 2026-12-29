"""녹화 권한 안내 흐름. macOS에 실제로 묻지 않는다: 가짜 녹화 실행 파일이 권한 상태를 흉내 낸다."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import permissions  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "recorder" / "mac" / "scribe-record"

FAKE = r'''import os, shutil, sys
# 권한 상태는 파일 하나에 있다. --ask는 "ask-<종류>" 파일이 있으면 그 내용으로 상태를 바꾼다(사용자가 허용을 누른 것).
d, a = {dir!r}, sys.argv[1:]
at = lambda name: os.path.join(d, name)
def note(line):
    with open(at("calls"), "a", encoding="utf-8") as f: f.write(line + "\n")
def state():
    sys.stdout.write(open(at("state"), encoding="utf-8").read())
if a[:1] == ["--permissions"]:
    note("permissions"); state(); sys.exit(0)
if a[:1] == ["--ask"]:
    note("ask " + a[1])
    if os.path.isfile(at("ask-" + a[1])): shutil.copyfile(at("ask-" + a[1]), at("state"))
    state(); sys.exit(0)
if a[:1] == ["--check"]:
    note("check"); sys.exit(2)
note("record " + " ".join(a))
if os.path.isfile(at("trial.mov")):
    shutil.copyfile(at("trial.mov"), a[1])
    print("[녹화 끝] 00:00:05 / 0.1MB / 트랙: " + (os.environ.get("FAKE_TRACKS") or "system, mic"))
sys.exit(int(os.environ.get("FAKE_EXIT") or 0))
'''


class AppNameTest(unittest.TestCase):
    def test_app_is_the_bundle_the_command_lives_in(self):
        self.assertEqual(permissions.app_name("/Applications/iTerm.app/Contents/MacOS/iTerm2"), "iTerm")
        self.assertEqual(permissions.app_name("/Applications/Visual Studio Code.app/Contents/MacOS/Electron"), "Visual Studio Code")
        self.assertEqual(permissions.app_name("/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"), "Terminal")
        self.assertIsNone(permissions.app_name("/bin/zsh"))
        self.assertIsNone(permissions.app_name("-zsh"))

    def test_helper_apps_inside_an_app_count_as_the_outer_app(self):
        inner = "/Applications/Some Editor.app/Contents/Frameworks/Some Editor Helper.app/Contents/MacOS/Some Editor Helper"
        self.assertEqual(permissions.app_name(inner), "Some Editor")

    def test_host_app_is_the_nearest_ancestor_that_is_an_app(self):
        table = {
            400: (300, "/opt/venv/bin/python"),
            300: (200, "/bin/zsh"),
            200: (100, "/usr/bin/login"),
            100: (1, "/Applications/iTerm.app/Contents/MacOS/iTerm2"),
        }
        self.assertEqual(permissions.host_app(400, lookup=table.get), "iTerm")

    def test_the_folder_of_the_host_app_is_known_so_it_can_be_shown_in_finder(self):
        """설정의 권한 목록에 앱이 없으면 사용자가 + 로 골라야 한다. 그 앱이 어디 있는지 보여 줄 수 있어야 한다."""
        table = {400: (300, "/x/prog/.venv/bin/python"), 300: (1, "/Users/a/Applications/Meeting Scribe.app/Contents/MacOS/MeetingScribe")}
        self.assertEqual(permissions.host_app_path(400, lookup=table.get), "/Users/a/Applications/Meeting Scribe.app")
        nested = {400: (1, "/Applications/iTerm.app/Contents/MacOS/iTermServer.app/Contents/MacOS/iTermServer")}
        self.assertEqual(permissions.host_app_path(400, lookup=nested.get), "/Applications/iTerm.app")
        self.assertIsNone(permissions.host_app_path(400, lookup={400: (1, "/sbin/launchd")}.get))

    def test_showing_the_host_app_selects_it_in_finder_and_changes_nothing(self):
        with mock.patch.object(permissions.subprocess, "call") as call:
            self.assertTrue(permissions.reveal_host("/Users/a/Applications/Meeting Scribe.app"))
            self.assertEqual(call.call_args[0][0], ["open", "-R", "/Users/a/Applications/Meeting Scribe.app"])
        with mock.patch.object(permissions.subprocess, "call") as call, mock.patch.object(permissions, "host_app_path", lambda: None):
            self.assertFalse(permissions.reveal_host())
            call.assert_not_called()

    def test_host_app_is_unknown_when_no_ancestor_is_an_app(self):
        table = {400: (300, "/bin/zsh"), 300: (1, "tmux")}
        self.assertIsNone(permissions.host_app(400, lookup=table.get))
        self.assertIsNone(permissions.host_app(400, lookup={}.get))


class ForgetTest(unittest.TestCase):
    """이전 권한 기록 지우기: 앱을 업데이트한 뒤 목록에는 켜져 있는데 「안 됨」인 Mac을 사용자가 앱 안에서 풀 수 있게 한다.

    실제 tccutil은 돌리지 않는다(가짜로 바꿔 끼운다).
    """

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="scribe-forget-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        p = mock.patch.object(words, "SYSTEM", "mac")
        p.start()
        self.addCleanup(p.stop)

    def app(self, identifier="io.example.scribe", name="Meeting Scribe.app"):
        import plistlib
        app = self.dir / name
        (app / "Contents").mkdir(parents=True, exist_ok=True)
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": identifier} if identifier is not None else {}))
        return str(app)

    def run_with(self, code=0):
        ran = []

        def run(command, **kwargs):
            ran.append((command, kwargs))
            return subprocess.CompletedProcess(command, code, "", "")
        return ran, mock.patch.object(permissions.subprocess, "run", run)

    def test_the_identifier_is_read_from_the_app_itself(self):
        self.assertEqual(permissions.bundle_id(self.app()), "io.example.scribe")

    def test_an_app_that_does_not_say_who_it_is_has_no_identifier(self):
        self.assertIsNone(permissions.bundle_id(self.app(identifier=None)))
        self.assertIsNone(permissions.bundle_id(str(self.dir / "없는.app")))
        self.assertIsNone(permissions.bundle_id(None))
        broken = self.dir / "Broken.app" / "Contents"
        broken.mkdir(parents=True)
        (broken / "Info.plist").write_text("plist가 아니다", encoding="utf-8")
        self.assertIsNone(permissions.bundle_id(str(broken.parent)))

    def test_an_identifier_with_anything_but_plain_letters_is_not_used(self):
        for bad in ("io.example scribe", "io.example;rm", "-rf", "io/example", ""):
            self.assertIsNone(permissions.bundle_id(self.app(identifier=bad)), bad)

    def test_only_that_apps_screen_recording_record_is_reset(self):
        ran, patched = self.run_with()
        with patched:
            self.assertIs(permissions.forget("screen", self.app()), True)
        self.assertEqual([c for c, _ in ran], [["/usr/bin/tccutil", "reset", "ScreenCapture", "io.example.scribe"]])
        self.assertNotIn("shell", ran[0][1])   # 셸을 거치지 않는다

    def test_the_app_that_runs_this_is_the_one_by_default(self):
        ran, patched = self.run_with()
        with patched, mock.patch.object(permissions, "host_app_path", lambda *a, **k: self.app("io.example.host")):
            self.assertIs(permissions.forget("screen"), True)
        self.assertEqual(ran[0][0][-1], "io.example.host")

    def test_nothing_runs_for_another_permission_or_an_unknown_app(self):
        ran, patched = self.run_with()
        with patched:
            self.assertIs(permissions.forget("mic", self.app()), False)        # 마이크는 macOS가 묻는 창으로 풀린다
            self.assertIs(permissions.forget("camera", self.app()), False)
            self.assertIs(permissions.forget("screen", self.app(identifier=None)), False)
            with mock.patch.object(permissions, "host_app_path", lambda *a, **k: None):
                self.assertIs(permissions.forget("screen"), False)
        self.assertEqual(ran, [])

    def test_nothing_runs_on_windows(self):
        ran, patched = self.run_with()
        with patched, mock.patch.object(words, "SYSTEM", "win"):
            self.assertIs(permissions.forget("screen", self.app()), False)
        self.assertEqual(ran, [])

    def test_a_reset_that_fails_is_reported(self):
        ran, patched = self.run_with(code=1)
        with patched:
            self.assertIs(permissions.forget("screen", self.app()), False)
        self.assertEqual(len(ran), 1)

        def missing(command, **kwargs):
            raise FileNotFoundError(command[0])
        with mock.patch.object(permissions.subprocess, "run", missing):
            self.assertIs(permissions.forget("screen", self.app()), False)

        def slow(command, **kwargs):
            raise subprocess.TimeoutExpired(command, 1)
        with mock.patch.object(permissions.subprocess, "run", slow):
            self.assertIs(permissions.forget("screen", self.app()), False)


class StatusLineTest(unittest.TestCase):
    def test_reads_the_recorders_one_line_answer(self):
        self.assertEqual(permissions.parse("screen=granted mic=unasked\n"), {"screen": "granted", "mic": "unasked"})

    def test_anything_else_is_no_answer(self):
        self.assertEqual(permissions.parse(""), {})
        self.assertEqual(permissions.parse("사용법: scribe-record --out <파일.mov>"), {})


class FlowCase(unittest.TestCase):
    SYSTEM = "mac"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        fake = support.executable(self.tmp / "fake-record", FAKE.format(dir=str(self.tmp)))
        env = support.env(self.tmp, drop=("FAKE_EXIT", "FAKE_TRACKS"), SCRIBE_RECORD_BIN=fake)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.opened = []
        self.slept = []
        for name, value in (("open_settings", self.opened.append), ("host_app", lambda *a, **k: "iTerm"),
                            ("play_sound", lambda: None), ("interactive", lambda: True)):
            p = mock.patch.object(permissions, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(words, "SYSTEM", self.SYSTEM)   # 어느 OS에서 돌려도 같은 흐름을 본다
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(permissions.time, "sleep", self.sleep)
        p.start()
        self.addCleanup(p.stop)
        self.on_sleep = None

    def sleep(self, seconds):
        if seconds < 0.1:   # time.sleep 전체를 바꿔 끼웠으므로, 표준 라이브러리가 자식 프로세스를 기다리며 자는 짧은 잠(PC가 바쁠 때만 생긴다)도 온다: 세지 않는다
            return
        self.slept.append(seconds)
        if self.on_sleep:
            self.on_sleep(len(self.slept))

    def state(self, line):
        (self.tmp / "state").write_text(line + "\n", encoding="utf-8")

    def calls(self):
        f = self.tmp / "calls"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def capture(self, fn, *a, **k):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = fn(*a, **k)
        return result, out.getvalue()

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()


class ScreenStepTest(FlowCase):
    def test_already_allowed_asks_nothing_and_opens_nothing(self):
        self.state("screen=granted mic=granted")
        ok, out = self.capture(permissions.ensure_screen)
        self.assertTrue(ok)
        self.assertEqual(self.calls(), ["permissions"])
        self.assertEqual(self.opened, [])

    def test_missing_asks_macos_once_opens_settings_names_the_app_and_waits(self):
        self.state("screen=missing mic=unasked")
        self.on_sleep = lambda n: self.state("screen=granted mic=unasked") if n == 3 else None  # 사용자가 켰다
        ok, out = self.capture(permissions.ensure_screen)
        self.assertTrue(ok, out)
        self.assertEqual(self.calls()[:2], ["permissions", "ask screen"])
        self.assertEqual(self.opened, ["screen"])
        self.assertIn("iTerm", out)
        self.assertIn("화면 및 시스템 오디오 녹음", out)
        self.assertEqual(len(self.slept), 3)

    def test_allowing_in_the_macos_prompt_is_enough(self):
        self.state("screen=missing mic=unasked")
        (self.tmp / "ask-screen").write_text("screen=granted mic=unasked\n", encoding="utf-8")
        ok, _ = self.capture(permissions.ensure_screen)
        self.assertTrue(ok)
        self.assertEqual(self.opened, [])
        self.assertEqual(self.slept, [])

    def test_gives_up_after_the_time_limit_and_says_how_to_continue(self):
        self.state("screen=missing mic=unasked")
        ok, out = self.capture(permissions.ensure_screen, timeout=10, every=2)
        self.assertFalse(ok)
        self.assertEqual(sum(self.slept), 10)
        self.assertIn("--setup", out)

    def test_does_not_wait_when_nobody_is_watching(self):
        self.state("screen=missing mic=unasked")
        with mock.patch.object(permissions, "interactive", lambda: False):
            ok, out = self.capture(permissions.ensure_screen)
        self.assertFalse(ok)
        self.assertEqual(self.slept, [])
        self.assertEqual(self.opened, [])
        self.assertIn("화면 및 시스템 오디오 녹음", out)

    def test_ctrl_c_while_waiting_stops_quietly(self):
        self.state("screen=missing mic=unasked")

        def interrupt(n):
            raise KeyboardInterrupt

        self.on_sleep = interrupt
        ok, out = self.capture(permissions.ensure_screen)
        self.assertFalse(ok)

    def test_a_recorder_that_cannot_report_is_left_to_decide_for_itself(self):
        self.state("사용법: scribe-record --out <파일.mov>")
        ok, out = self.capture(permissions.ensure_screen)
        self.assertTrue(ok)
        self.assertEqual(self.opened, [])


class MicStepTest(FlowCase):
    def test_unasked_lets_macos_ask(self):
        self.state("screen=granted mic=unasked")
        (self.tmp / "ask-mic").write_text("screen=granted mic=granted\n", encoding="utf-8")
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual(got, "granted")
        self.assertIn("ask mic", self.calls())
        self.assertEqual(self.opened, [])

    def test_denied_opens_the_microphone_settings_and_waits(self):
        self.state("screen=granted mic=denied")
        self.on_sleep = lambda n: self.state("screen=granted mic=granted") if n == 2 else None
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual(got, "granted")
        self.assertEqual(self.opened, ["mic"])
        self.assertIn("iTerm", out)

    def test_denied_can_be_skipped_because_recording_works_without_it(self):
        self.state("screen=granted mic=denied")

        def interrupt(n):
            raise KeyboardInterrupt

        self.on_sleep = interrupt
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual(got, "denied")
        self.assertIn("마이크 없이", out)


@unittest.skipUnless(sys.platform == "darwin" and REAL.is_file(), "녹화 실행 파일이 없다 (./install.sh)")
class LevelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_peak_level_of_each_track(self):
        # 자체 시험: PC 소리는 앞 3초만 소리(뒤는 무음), 마이크는 계속 소리
        out = self.tmp / "t.mov"
        subprocess.run([str(REAL), "--selftest", str(out), "--seconds", "2"], check=True, capture_output=True)
        levels = permissions.levels(out)
        self.assertEqual(len(levels), 2)
        for db in levels:
            self.assertGreater(db, -20)
            self.assertLess(db, 0)

    def test_a_silent_track_reads_as_silence(self):
        out = self.tmp / "t.mov"
        subprocess.run([str(REAL), "--selftest", str(out), "--seconds", "2", "--silent-system"], check=True, capture_output=True)
        system, mic = permissions.levels(out)
        self.assertLess(system, permissions.SILENT_DB)
        self.assertGreater(mic, -20)

    def test_real_recorder_answers_in_the_agreed_form_without_asking_anyone(self):
        done = subprocess.run([str(REAL), "--permissions"], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = permissions.parse(done.stdout)
        self.assertIn(got.get("screen"), ("granted", "missing"))
        self.assertIn(got.get("mic"), ("granted", "denied", "unasked"))


class TrialTest(FlowCase):
    def make_trial(self, *flags):
        if not (sys.platform == "darwin" and REAL.is_file()):
            self.skipTest("녹화 실행 파일이 없다 (./install.sh)")
        subprocess.run([str(REAL), "--selftest", str(self.tmp / "trial.mov"), "--seconds", "2", *flags], check=True, capture_output=True)

    def test_reports_sound_on_both_tracks_and_removes_the_trial_file(self):
        self.make_trial()
        ok, out = self.capture(permissions.trial, seconds=5)
        self.assertTrue(ok, out)
        self.assertIn("PC 소리: 담김", out)
        self.assertIn("마이크: 담김", out)
        record_call = [c for c in self.calls() if c.startswith("record ")][0]
        self.assertIn("--seconds 5", record_call)
        path = record_call.split()[2]
        self.assertFalse(Path(path).exists())
        self.assertFalse(Path(path).parent.exists())

    def test_silence_on_the_pc_track_fails_the_trial_and_says_what_to_check(self):
        self.make_trial("--silent-system")
        ok, out = self.capture(permissions.trial, seconds=5)
        self.assertFalse(ok)
        self.assertIn("PC 소리: 소리가 담기지 않았습니다", out)
        self.assertIn("마이크: 담김", out)

    def test_a_missing_microphone_track_is_a_warning_not_a_failure(self):
        self.make_trial("--no-mic")
        with mock.patch.dict(os.environ, {"FAKE_TRACKS": "system"}):
            ok, out = self.capture(permissions.trial, seconds=5)
        self.assertTrue(ok, out)
        self.assertIn("PC 소리: 담김", out)
        self.assertIn("마이크: 트랙이 없습니다", out)

    def test_a_recorder_that_fails_fails_the_trial(self):
        with mock.patch.dict(os.environ, {"FAKE_EXIT": "1"}):
            ok, out = self.capture(permissions.trial, seconds=5)
        self.assertFalse(ok)
        self.assertIn("시험 녹음을 하지 못했습니다", out)


    def test_the_same_result_as_values_for_the_screen(self):
        self.make_trial("--no-mic")
        with mock.patch.dict(os.environ, {"FAKE_TRACKS": "system"}):
            got, out = self.capture(permissions.trial_result, seconds=5)
        self.assertEqual((got["ok"], got["error"], got["mic"]), (True, None, None))
        self.assertGreater(got["system"], permissions.SILENT_DB)
        self.assertEqual(out, "")   # 값만 돌려주고 아무것도 찍지 않는다

    def test_a_recorder_that_fails_gives_the_reason_as_a_value(self):
        with mock.patch.dict(os.environ, {"FAKE_EXIT": "1"}):
            got, out = self.capture(permissions.trial_result, seconds=5)
        self.assertEqual((got["ok"], got["system"], got["mic"]), (False, None, None))
        self.assertTrue(got["error"])


class SetupCommandTest(FlowCase):
    def test_setup_walks_the_three_steps(self):
        self.state("screen=granted mic=granted")
        with mock.patch.object(permissions, "trial", lambda **k: True) as _:
            code, out = self.run_cli("record", "--setup")
        self.assertEqual(code, 0, out)
        for step in ("1/3", "2/3", "3/3"):
            self.assertIn(step, out)
        self.assertIn("./record.sh", out)
        self.assertFalse([c for c in self.calls() if c.startswith("record ")])

    def test_setup_stops_at_the_first_step_that_is_not_done(self):
        self.state("screen=missing mic=unasked")
        code, out = self.run_cli("record", "--setup")
        self.assertEqual(code, 2)
        self.assertIn("1/3", out)
        self.assertNotIn("2/3", out)

    def test_setup_fails_when_the_trial_fails(self):
        self.state("screen=granted mic=granted")
        with mock.patch.object(permissions, "trial", lambda **k: False):
            code, out = self.run_cli("record", "--setup")
        self.assertEqual(code, 1)

    def test_recording_starts_the_guide_itself_when_the_permission_is_missing(self):
        self.state("screen=missing mic=unasked")
        self.on_sleep = lambda n: self.state("screen=granted mic=unasked") if n == 1 else None
        code, out = self.run_cli("record", "--out", self.tmp / "rec")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.opened, ["screen"])
        self.assertTrue([c for c in self.calls() if c.startswith("record --out")])

    def test_recording_does_not_start_without_the_permission(self):
        self.state("screen=missing mic=unasked")
        code, out = self.run_cli("record", "--out", self.tmp / "rec")
        self.assertEqual(code, 2)
        self.assertFalse([c for c in self.calls() if c.startswith("record ")])

    def test_a_time_limit_is_passed_to_the_recorder(self):
        self.state("screen=granted mic=granted")
        code, out = self.run_cli("record", "--out", self.tmp / "rec", "--seconds", "30")
        self.assertEqual(code, 0, out)
        self.assertTrue([c for c in self.calls() if c.startswith("record --out") and c.endswith("--seconds 30")], self.calls())

    def test_check_points_to_setup_when_something_is_missing(self):
        code, out = self.run_cli("record", "--check")
        self.assertEqual(code, 2)
        self.assertIn("--setup", out)

    def test_mac_keeps_no_mark_of_the_first_trial(self):
        self.assertIsNone(permissions.tried())
        permissions.mark_tried()
        self.assertIsNone(permissions.tried())
        self.assertFalse(list(self.tmp.rglob("setup-tried")))


class WindowsFlowTest(FlowCase):
    """Windows: PC 소리는 묻지 않는다. 마이크는 granted · denied · nodevice이고 묻는 창이 없다. 걸음은 둘이다."""
    SYSTEM = "win"

    def test_the_pc_sound_needs_no_permission_and_nothing_is_said(self):
        self.state("screen=granted mic=nodevice")
        ok, out = self.capture(permissions.ensure_screen)
        self.assertTrue(ok)
        self.assertEqual((out, self.calls(), self.opened), ("", [], []))

    def test_a_working_microphone_is_reported(self):
        self.state("screen=granted mic=granted")
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual((got, self.opened), ("granted", []))

    def test_no_recording_device_is_said_and_nothing_is_opened_or_waited_for(self):
        self.state("screen=granted mic=nodevice")
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual(got, "nodevice")
        self.assertIn("녹음 장치", out)
        self.assertIn("마이크 없이", out)
        self.assertEqual((self.opened, self.slept), ([], []))
        self.assertNotIn("ask mic", self.calls())

    def test_a_blocked_microphone_opens_the_windows_settings_and_waits(self):
        self.state("screen=granted mic=denied")
        self.on_sleep = lambda n: self.state("screen=granted mic=granted") if n == 2 else None
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual((got, self.opened), ("granted", ["mic"]))
        self.assertIn("데스크톱 앱", out)
        self.assertNotIn("iTerm", out)   # Windows는 앱마다 켜지 않는다
        self.assertNotIn("ask mic", self.calls())

    def test_a_blocked_microphone_can_be_skipped(self):
        self.state("screen=granted mic=denied")

        def interrupt(n):
            raise KeyboardInterrupt

        self.on_sleep = interrupt
        got, out = self.capture(permissions.ensure_mic)
        self.assertEqual(got, "denied")
        self.assertIn("마이크 없이", out)
        self.assertIn(words.run("record") + " --setup", out)

    def test_setup_walks_two_steps(self):
        self.state("screen=granted mic=granted")
        with mock.patch.object(permissions, "trial", lambda **k: True):
            code, out = self.run_cli("record", "--setup")
        self.assertEqual(code, 0, out)
        for step in ("1/2", "2/2"):
            self.assertIn(step, out)
        for mac_only in ("/3", "화면 및 시스템 오디오", "macOS", "Mac"):
            self.assertNotIn(mac_only, out)
        self.assertIn(words.run("record"), out)
        self.assertFalse([c for c in self.calls() if c.startswith("record ")])

    def test_setup_goes_on_to_the_trial_without_a_microphone(self):
        self.state("screen=granted mic=nodevice")
        with mock.patch.object(permissions, "trial", lambda **k: True):
            code, out = self.run_cli("record", "--setup")
        self.assertEqual(code, 0, out)
        self.assertIn("2/2", out)

    def test_recording_starts_without_any_talk_of_permissions(self):
        self.state("screen=granted mic=nodevice")
        code, out = self.run_cli("record", "--out", self.tmp / "rec", "--no-mic")
        self.assertEqual(code, 0, out)
        self.assertNotIn("허용됨", out)
        self.assertEqual(self.opened, [])
        self.assertTrue([c for c in self.calls() if c.startswith("record --out")])

    def test_the_trial_talks_about_this_pc(self):
        quiet = {"ok": False, "error": None, "system": -90.0, "mic": None}
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: quiet):
            ok, out = self.capture(permissions.trial)
        self.assertFalse(ok)
        self.assertIn("PC의 소리", out)
        self.assertNotIn("Mac", out)

    def test_the_first_trial_is_remembered_on_this_pc(self):
        self.assertIs(permissions.tried(), False)
        quiet = {"ok": False, "error": None, "system": -90.0, "mic": None}   # 소리가 안 담겼어도 결과는 봤다
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: quiet):
            self.capture(permissions.trial)
        self.assertIs(permissions.tried(), True)

    def test_a_trial_that_could_not_run_is_not_remembered(self):
        broken = {"ok": False, "error": "장치를 열지 못했습니다", "system": None, "mic": None}
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: broken):
            self.capture(permissions.trial)
        self.assertIs(permissions.tried(), False)


class MacSettingsTest(unittest.TestCase):
    def test_the_settings_pages_are_opened_by_their_mac_address(self):
        with mock.patch.object(words, "SYSTEM", "mac"), mock.patch.object(permissions.subprocess, "call") as call:
            permissions.open_settings("mic")
            permissions.open_settings("sound")   # 녹음 장치가 없을 때: 소리 설정의 입력
        self.assertEqual([c.args[0] for c in call.call_args_list],
                         [["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"],
                          ["open", "x-apple.systempreferences:com.apple.Sound-Settings.extension"]])


class WindowsPiecesTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(words, "SYSTEM", "win")
        p.start()
        self.addCleanup(p.stop)

    def test_no_app_is_looked_for_because_windows_does_not_allow_per_app(self):
        with mock.patch.object(permissions.subprocess, "run", side_effect=AssertionError("ps를 돌리면 안 된다")), \
                mock.patch.object(permissions.subprocess, "call", side_effect=AssertionError("아무것도 열면 안 된다")):
            self.assertIsNone(permissions.host_app())
            self.assertIsNone(permissions.host_app_path())
            self.assertFalse(permissions.reveal_host())

    def test_the_settings_pages_are_opened_by_their_windows_address(self):
        with mock.patch.object(permissions.os, "startfile", create=True) as start, \
                mock.patch.object(permissions.subprocess, "call", side_effect=AssertionError("open은 Mac의 명령이다")):
            permissions.open_settings("mic")
            permissions.open_settings("sound")
        self.assertEqual([c.args[0] for c in start.call_args_list], ["ms-settings:privacy-microphone", "ms-settings:sound"])

    def test_the_trial_sound_is_a_beep_played_in_the_background(self):
        played = threading.Event()
        with mock.patch.object(permissions, "_beep", played.set), \
                mock.patch.object(permissions.subprocess, "Popen", side_effect=AssertionError("afplay는 Mac의 명령이다")):
            permissions.play_sound()
            self.assertTrue(played.wait(5))


if __name__ == "__main__":
    unittest.main()
