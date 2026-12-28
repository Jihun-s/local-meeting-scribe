"""화면에서 하는 녹화: 실행 파일을 띄우고, 소리 크기를 읽고, 멈추면 파일을 마무리한다 (가짜 실행 파일로 시험한다)"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import record  # noqa: E402
from app import recording  # noqa: E402
from test_app_server import ServerCase  # noqa: E402
from test_targets import LISTING  # noqa: E402
import support  # noqa: E402

FAKE = r'''# 가짜 녹화 실행 파일. 입력이 닫히면(멈추라는 뜻) 파일을 쓰고 끝낸다. 동작은 폴더의 파일로 바꾼다.
import json, os, sys, threading, time
d, a = {dir!r}, sys.argv[1:]
have = lambda name: os.path.exists(os.path.join(d, name))
read = lambda name: open(os.path.join(d, name), encoding="utf-8").read()
if a[:1] == ["--permissions"]:
    print(read("state").strip()); sys.exit(0)
if a[:1] == ["--ask"]:   # 사용자가 묻는 창에 답한 것: ask-<종류> 파일이 있으면 그 내용이 새 상태다
    with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("ask " + a[1] + "\n")
    if have("ask-" + a[1]): open(os.path.join(d, "state"), "w", encoding="utf-8").write(read("ask-" + a[1]))
    print(read("state").strip()); sys.exit(0)
if a[:1] == ["--targets"]:
    if have("targets.json"): print(read("targets.json")); sys.exit(0)
    sys.stderr.write("화면 및 시스템 오디오 녹음 권한이 없습니다.\n"); sys.exit(2)
if a[:1] == ["--flash"]:   # 고른 것을 화면에 깜빡여 보인다: 부른 것만 적는다
    with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("flash " + " ".join(a[1:]) + "\n")
    sys.exit(0)
if a[:1] == ["--inputs"]:   # 녹음 입력 기기 목록. 이것을 모르는 녹화 도구(Windows, 옛 판)는 사용법 오류로 끝난다
    with open(os.path.join(d, "asked"), "a", encoding="utf-8") as f: f.write("inputs\n")
    if have("inputs.json"): print(read("inputs.json")); sys.exit(0)
    sys.stderr.write("사용법: scribe-record --out <파일.mov>\n"); sys.exit(64)
if a[:1] == ["--outputs"]:   # 출력 기기 목록과 듣기를 할 수 있는가. 모르는 녹화 도구(Mac, 옛 판)는 사용법 오류로 끝난다
    with open(os.path.join(d, "asked"), "a", encoding="utf-8") as f: f.write("outputs\n")
    if have("outputs.json"): print(read("outputs.json")); sys.exit(0)
    sys.stderr.write("사용법: scribe-record --out <파일.mov>\n"); sys.exit(64)
if a[:1] == ["--listen"]:   # 녹화 전 소리 확인: 파일 없이 크기만 내고, tone · keep에 답한다
    with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("listen " + " ".join(a[1:]) + "\n")
    print("@listen " + json.dumps({{"mic": None if "--no-mic" in a else "USB 마이크", "system": "스피커"}}), flush=True)
    done = threading.Event()
    def answer():
        try:
            while True:
                line = os.read(0, 4096)
                if not line: break
                for word in line.decode("utf-8").split():
                    with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("say " + word + "\n")
                    print("@play " + json.dumps({{"state": word}}), flush=True); time.sleep(0.1)
                    print("@play " + json.dumps({{"state": "done"}}), flush=True)
        except OSError: pass
        done.set()
    threading.Thread(target=answer, daemon=True).start()
    n = 0
    while not done.wait(0.05):
        n += 1
        print("@level " + json.dumps({{"t": round(n * 0.2, 1), "system": -50.0, "mic": None if "--no-mic" in a else -20.0}}), flush=True)
    with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("listen-end\n")
    sys.exit(0)
with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("record " + " ".join(a) + "\n")
if have("fail"):
    sys.stderr.write(read("fail")); sys.exit(2)
out = a[a.index("--out") + 1]
print("[녹화 중] 소리만 + 마이크 — 끝내려면 Ctrl-C", flush=True)
print("  " + out, flush=True)
off = {{"system": False, "mic": False}}
if have("can-mute"):   # 녹음 중에 끄고 켤 수 있는 녹화 도구는 시작할 때 지금 상태를 한 줄로 알린다
    print("@mute " + json.dumps(off), flush=True)
for said in (json.loads(read("mic.json")) if have("mic.json") else []):   # 녹음하는 마이크 기기의 상태(시작할 때와 바뀔 때)
    print("@mic " + json.dumps(said), flush=True)
names = {{x["id"]: x["name"] for x in json.loads(read("inputs.json"))["inputs"]}} if have("inputs.json") else {{}}
mic_now = {{"state": "on", "name": "USB 마이크", "id": "usb-1", "default": None, "available": None, "switch": True}}
if have("can-switch") and "--no-mic" not in a:   # 녹음 중에 마이크를 바꿀 수 있는 녹화 도구: 지금 기기와 고를 수 있는 기기를 알린다
    print("@mic " + json.dumps(mic_now), flush=True)
    if have("inputs.json"): print("@inputs " + read("inputs.json").strip(), flush=True)
levels = json.loads(read("levels.json")) if have("levels.json") else []
closed = threading.Event()   # 입력이 닫혔다. 글자가 들어오는 것은 멈추라는 뜻이 아니다
def watch():
    pending = b""
    try:
        while True:   # sys.stdin으로 읽으면 끝날 때 이 스레드가 쥔 잠금 때문에 파이썬이 비정상 종료할 수 있다
            chunk = os.read(0, 4096)
            if not chunk: break
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                words = line.decode("utf-8").split()
                with open(os.path.join(d, "calls"), "a", encoding="utf-8") as f: f.write("say " + " ".join(words) + "\n")
                if have("can-mute") and not have("deaf") and len(words) == 2 and words[0] in ("mute", "unmute") and words[1] in off:
                    off[words[1]] = words[0] == "mute"
                    print("@mute " + json.dumps(off), flush=True)
                if have("can-switch") and not have("deaf") and len(words) == 2 and words[0] == "mic":
                    mic_now.pop("error", None)
                    if have("switch-fails") or words[1] not in names:   # 못 바꾸면 그대로 녹음하고 까닭을 붙여 답한다
                        mic_now["error"] = read("switch-fails") if have("switch-fails") else "그 기기를 찾지 못했습니다."
                    else:
                        mic_now.update(id=words[1], name=names[words[1]])
                    print("@mic " + json.dumps(mic_now), flush=True)
    except OSError: pass
    closed.set()
threading.Thread(target=watch, daemon=True).start()
t, gone, hidden = 0, False, False
while not have("die"):
    if closed.wait(0.03): break
    if "--levels" in a and t < len(levels):
        print("@level " + json.dumps({{"t": t + 1, **levels[t]}}), flush=True); t += 1
    if have("screen-gone") and not gone:   # 찍던 창이 닫혔다(화면만 멈추고 소리는 계속 녹음한다)
        print("[화면 중단] 창이 닫혔습니다 — 소리는 계속 녹음합니다.", flush=True)
        print("@screen " + json.dumps({{"state": "gone"}}), flush=True); gone = True
    if have("screen-hidden") != hidden and not gone:   # 찍던 창을 최소화했다 / 되돌렸다
        hidden = not hidden
        print("@screen " + json.dumps({{"state": "hidden" if hidden else "on"}}), flush=True)
if have("nfd"):   # 실제 녹화 도구처럼: 한글 이름을 자모 분리형으로 저장한다
    import unicodedata
    out = os.path.join(os.path.dirname(out), unicodedata.normalize("NFD", os.path.basename(out)))
if have("before"): print(read("before"), flush=True)   # 끝나기 전에 한 다른 말들 (마이크 이름, 알림)
if have("nofile") and read("nofile"):   # 첫 조각도 쓰지 못하고 디스크가 가득 찼다: 읽을 수 없는 파일은 남기지 않는다
    print("[녹화 중단] " + read("nofile"), flush=True); sys.exit(1)
if have("nofile") or have("die"):
    print("[녹화 끝] 소리가 한 번도 들어오지 않아 파일을 만들지 않았습니다.", flush=True); sys.exit(1)
open(out, "wb").write(b"mov")
if have("cut"):   # 도중에 스스로 끝난 녹화(macOS가 캡처를 멈췄다, 디스크가 찼다): 그때까지의 파일은 있다
    print("[녹화 중단] " + read("cut"), flush=True)
print("[녹화 끝] 00:00:03 / 0.1MB / 트랙: system, mic", flush=True)
print("  " + out, flush=True)
if have("cut"): sys.exit(1)
'''


def until(test, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = test()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("기다렸지만 일어나지 않았다")


class FakeRecorder:
    """가짜 실행 파일을 두고 그 동작을 바꾼다"""

    def install(self, case, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        fake = support.executable(self.dir / "fake-record", FAKE.format(dir=str(self.dir)))
        self.put("state", "screen=granted mic=granted")
        return fake

    def put(self, name, text=""):
        (self.dir / name).write_text(text, encoding="utf-8")

    def calls(self):
        f = self.dir / "calls"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def asked(self):
        """입력 기기 목록을 물은 횟수"""
        f = self.dir / "asked"
        return len(f.read_text(encoding="utf-8").splitlines()) if f.exists() else 0


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = FakeRecorder()
        patcher = mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(self.fake.install(self, self.tmp / "fake"))})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = self.tmp / "rec"
        self.done = []
        self.rec = recording.Recording(on_done=lambda path, ok, options: self.done.append((path, ok, options)),
                                       now=lambda: datetime(2026, 1, 2, 3, 4, 5))
        self.addCleanup(self.rec.close)

    def recording(self):
        return until(lambda: self.rec.status()["state"] == "recording" and self.rec.status())

    def idle(self):
        return until(lambda: self.rec.status()["state"] == "idle" and self.rec.status())

    def test_starts_the_recorder_and_names_the_file_by_the_time(self):
        first = self.rec.start(self.folder)
        self.assertIn(first["state"], ("starting", "recording"))
        now = self.recording()
        self.assertEqual((now["file"], now["video"], now["mic"]), ("2026-01-02 030405.mov", False, True))
        self.assertEqual(self.fake.calls(), [f"record --out {self.folder / '2026-01-02 030405.mov'} --levels --stop-on-eof"])

    def test_what_was_chosen_reaches_the_recorder(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"], mic=False, name="주간/회의")
        now = self.recording()
        self.assertEqual((now["file"], now["video"], now["mic"]), ("2026-01-02 030405 주간 회의.mov", True, False))
        self.assertTrue(self.fake.calls()[0].endswith("--levels --stop-on-eof --video --window 14 --no-mic"))

    def test_stopping_finishes_the_file_and_tells_whoever_asked(self):
        self.rec.start(self.folder, options={"then": "minutes"})
        self.recording()
        self.assertIn(self.rec.stop()["state"], ("stopping", "idle"))
        last = self.idle()["last"]
        self.assertEqual((last["ok"], last["file"]), (True, "2026-01-02 030405.mov"))
        self.assertIn("00:00:03", last["message"])
        self.assertTrue((self.folder / "2026-01-02 030405.mov").exists())
        self.assertEqual(self.done, [(self.folder / "2026-01-02 030405.mov", True, {"then": "minutes"})])

    def test_levels_are_the_latest_second_and_silence_is_counted(self):
        self.fake.put("levels.json", json.dumps([{"system": -12.5, "mic": -30.0}, {"system": -120.0, "mic": None},
                                                 {"system": -75.0, "mic": None}, {"system": -61.0, "mic": -20.0}]))
        self.rec.start(self.folder)
        now = until(lambda: self.rec.status()["levels"].get("t") == 4 and self.rec.status())
        self.assertEqual(now["levels"], {"t": 4, "system": -61.0, "mic": -20.0})
        self.assertEqual(now["quiet"], {"system": 3, "mic": 0})

    def test_sound_coming_back_ends_the_silence(self):
        self.fake.put("levels.json", json.dumps([{"system": -120.0, "mic": None}, {"system": -20.0, "mic": None}]))
        self.rec.start(self.folder)
        now = until(lambda: self.rec.status()["levels"].get("t") == 2 and self.rec.status())
        self.assertEqual(now["quiet"], {"system": 0, "mic": 2})

    def test_a_second_recording_cannot_start_while_one_is_running(self):
        self.rec.start(self.folder)
        self.recording()
        with self.assertRaises(recording.Refused):
            self.rec.start(self.folder)
        self.assertEqual(len(self.fake.calls()), 1)

    def test_a_recorder_that_refuses_to_start_is_reported_with_its_reason(self):
        self.fake.put("fail", "화면 및 시스템 오디오 녹음 권한이 없습니다.\n  시스템 설정 → …\n")
        self.rec.start(self.folder)
        last = self.idle()["last"]
        self.assertFalse(last["ok"])
        self.assertIn("권한이 없습니다", last["message"])
        self.assertEqual(self.done, [(self.folder / "2026-01-02 030405.mov", False, {})])

    def test_a_recording_that_ends_without_a_file_is_not_a_success(self):
        self.fake.put("nofile")
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        last = self.idle()["last"]
        self.assertFalse(last["ok"])
        self.assertIn("파일을 만들지 않았습니다", last["message"])

    def test_a_recorder_that_dies_by_itself_is_noticed(self):
        self.rec.start(self.folder)
        self.recording()
        self.fake.put("die")
        self.assertFalse(self.idle()["last"]["ok"])

    def test_a_recording_that_was_cut_short_is_told_as_kept_with_its_reason(self):
        self.fake.put("cut", "디스플레이가 꺼졌습니다")
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        last = self.idle()["last"]
        self.assertEqual((last["ok"], last["ended"]), (False, "cut"))
        self.assertEqual(last["message"], "디스플레이가 꺼졌습니다. 00:00:03 / 0.1MB / 트랙: system, mic")

    def test_the_recorders_word_for_no_sound_is_the_one_that_is_translated(self):
        root = Path(__file__).resolve().parents[1] / "recorder"
        for file in ("mac/main.swift", "win/scribe_record.py"):
            self.assertIn(f"[녹화 끝] {recording.NOTHING}", (root / file).read_text(encoding="utf-8"), file)

    def test_nothing_kept_is_not_told_as_kept(self):
        self.fake.put("nofile")
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        self.assertNotIn("ended", self.idle()["last"])
        self.fake.put("nofile", "디스크가 가득 찼습니다.")
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        self.assertEqual(self.idle()["last"]["message"], "디스크가 가득 찼습니다.")

    def test_the_reason_nothing_was_kept_is_not_pushed_out_by_what_was_said_before(self):
        """녹화 도구는 시작하며 「마이크: …」 같은 줄을 먼저 말한다. 앞의 두 줄만 보이면 까닭이 그 줄들에 밀려 빠졌다"""
        self.fake.put("before", "  마이크: 내장 마이크\n[PC 소리] 고른 스피커가 없어 기본 출력의 소리를 녹음합니다.")
        self.fake.put("nofile", "파일을 쓰지 못했습니다: 디스크 공간이 부족합니다.")
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        last = self.idle()["last"]
        self.assertNotIn("ended", last)
        self.assertEqual(last["message"], "파일을 쓰지 못했습니다: 디스크 공간이 부족합니다.")

    def test_quitting_does_not_wait_for_the_timer_that_guards_the_stop(self):
        """멈춘 뒤 25초를 재는 타이머가 끝나야 파이썬이 끝났다: 녹화 중에 앱을 끝내면 그동안 멈춘 것처럼 보였다"""
        self.rec.start(self.folder)
        self.recording()
        self.rec.stop()
        waiting = [t for t in threading.enumerate() if isinstance(t, threading.Timer)]
        self.assertTrue(waiting)
        self.assertTrue(all(t.daemon for t in waiting))

    def test_stopping_when_nothing_is_recording_changes_nothing(self):
        self.assertEqual(self.rec.stop()["state"], "idle")
        self.assertIsNone(self.rec.status()["last"])

    def test_closing_the_app_finishes_the_recording(self):
        self.rec.start(self.folder)
        self.recording()
        self.rec.close()
        self.assertEqual(self.rec.status()["state"], "idle")
        self.assertTrue((self.folder / "2026-01-02 030405.mov").exists())

    def test_without_the_recorder_nothing_starts(self):
        import words
        from app import said

        for system, told in (("mac", "install.sh"), ("win", "설치를 다시 실행하세요.")):   # Windows 묶음에는 install.sh가 없다
            with self.subTest(system), mock.patch.object(words, "SYSTEM", system), mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(self.tmp / "nope")}):
                with self.assertRaises(recording.Refused) as c:
                    self.rec.start(self.folder)
                self.assertEqual(str(c.exception), f"녹화 실행 파일이 없습니다. {words.reinstall()}")
                self.assertIn(told, str(c.exception))
                self.assertEqual("install.sh" in str(c.exception), system == "mac")
                self.assertIsNone(said.HANGUL.search(said.tell(str(c.exception), "en")))

    def test_sound_can_be_turned_off_and_on_while_recording(self):
        self.fake.put("can-mute")
        self.rec.start(self.folder)
        self.assertEqual(self.recording()["muted"], {"system": False, "mic": False})
        self.assertEqual(self.rec.mute("mic", True)["muted"], {"system": False, "mic": True})
        self.assertEqual(self.rec.mute("system", True)["muted"], {"system": True, "mic": True})
        self.assertEqual(self.rec.mute("mic", False)["muted"], {"system": True, "mic": False})
        self.assertEqual([c for c in self.fake.calls() if c.startswith("say ")], ["say mute mic", "say mute system", "say unmute mic"])
        self.assertEqual(self.rec.status()["muted"], {"system": True, "mic": False})

    def test_asking_for_what_is_already_so_sends_nothing(self):
        self.fake.put("can-mute")
        self.rec.start(self.folder)
        self.recording()
        self.assertEqual(self.rec.mute("system", False)["muted"], {"system": False, "mic": False})
        self.assertFalse([c for c in self.fake.calls() if c.startswith("say ")])

    def test_it_is_not_shown_as_off_until_the_recorder_says_so(self):
        # 끈 줄 알았는데 녹음되는 일이 없게: 녹화 도구가 답하지 않으면 꺼진 것으로 보이지 않는다
        self.fake.put("can-mute")
        self.fake.put("deaf")
        self.rec.start(self.folder)
        self.recording()
        with mock.patch.object(recording, "MUTE_WAIT", 0.3), self.assertRaises(recording.Refused) as c:
            self.rec.mute("mic", True)
        self.assertIn("녹음", str(c.exception))
        self.assertEqual(self.rec.status()["muted"], {"system": False, "mic": False})

    def test_a_recorder_that_cannot_turn_sound_off_offers_nothing(self):
        self.rec.start(self.folder)
        self.assertIsNone(self.recording()["muted"])
        with self.assertRaises(recording.Refused):
            self.rec.mute("mic", True)
        self.assertFalse([c for c in self.fake.calls() if c.startswith("say ")])

    def test_a_recording_without_the_microphone_has_no_microphone_to_turn_off(self):
        self.fake.put("can-mute")
        self.rec.start(self.folder, mic=False)
        self.recording()
        with self.assertRaises(recording.Refused):
            self.rec.mute("mic", True)
        self.assertEqual(self.rec.mute("system", True)["muted"]["system"], True)

    def test_nothing_can_be_turned_off_when_nothing_is_recording(self):
        with self.assertRaises(recording.Refused):
            self.rec.mute("mic", True)
        self.assertIsNone(self.rec.status()["muted"])

    def test_a_track_that_was_turned_off_is_not_counted_as_silent(self):
        self.fake.put("can-mute")
        self.fake.put("levels.json", json.dumps([{"system": -120.0, "mic": -20.0}] * 150))
        self.rec.start(self.folder)
        self.recording()
        self.rec.mute("system", True)
        now = until(lambda: self.rec.status()["levels"].get("t") == 150 and self.rec.status())
        self.assertEqual(now["quiet"]["system"], 0)

    def test_the_state_of_the_last_recording_does_not_carry_over(self):
        self.fake.put("can-mute")
        self.rec.start(self.folder)
        self.recording()
        self.rec.mute("mic", True)
        self.rec.stop()
        self.assertIsNone(self.idle()["muted"])

    def test_elapsed_time_counts_from_the_start(self):
        self.rec.start(self.folder)
        self.recording()
        time.sleep(0.25)
        self.assertGreaterEqual(self.rec.status()["seconds"], 0.2)


INPUTS = {"inputs": [{"id": "usb-1", "name": "USB 마이크", "virtual": False}, {"id": "usb-2", "name": "다른 마이크", "virtual": False},
                     {"id": "teams-1", "name": "Teams Audio", "virtual": True}], "default": "usb-1"}


class ScreenGoneTest(RecordingTest):
    """찍던 창(또는 앱)이 닫히면: 녹화 도구가 @screen gone을 알리고, 서버는 SCREEN_GRACE초 뒤 녹화를 끝내 저장한다.
    그 사이에 「계속 녹음」을 고르면 소리만 계속 녹음한다. 화면 포함 녹화에서만 센다."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(recording, "SCREEN_GRACE", 1.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nothing_is_counted_while_the_picture_is_there(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.assertIsNone(self.recording()["screen"])

    def test_when_the_window_closes_the_recording_ends_by_itself_and_is_kept(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        self.fake.put("screen-gone")
        gone = until(lambda: self.rec.status()["screen"])
        self.assertEqual(gone["state"], "gone")
        self.assertFalse(gone["keep"])
        self.assertLessEqual(gone["left"], 1.0)
        last = self.idle()["last"]
        self.assertEqual((last["ok"], last["file"], last["ended"]), (True, "2026-01-02 030405.mov", "screen"))
        self.assertEqual(len(self.done), 1)

    def test_keeping_on_records_the_sound_until_stopped(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        self.fake.put("screen-gone")
        until(lambda: self.rec.status()["screen"])
        now = self.rec.keep_going()
        self.assertEqual((now["screen"]["state"], now["screen"]["keep"], now["screen"]["left"]), ("gone", True, None))
        time.sleep(1.5)
        self.assertEqual(self.rec.status()["state"], "recording")
        self.rec.stop()
        last = self.idle()["last"]
        self.assertEqual((last["ok"], last.get("ended")), (True, None))

    def test_a_minimized_window_is_told_until_it_is_back_and_the_recording_goes_on(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        self.fake.put("screen-hidden")
        self.assertEqual(until(lambda: self.rec.status()["screen"]), {"state": "hidden"})
        with self.assertRaises(recording.Refused):   # 닫힌 것이 아니다: 저절로 끝나지 않으니 고를 것도 없다
            self.rec.keep_going()
        time.sleep(1.3)
        self.assertEqual(self.rec.status()["state"], "recording")
        (self.fake.dir / "screen-hidden").unlink()
        self.assertTrue(until(lambda: self.rec.status()["screen"] is None))
        self.rec.stop()
        self.assertIsNone(self.idle()["last"].get("ended"))

    def test_a_window_closed_while_minimized_counts_as_closed(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        self.fake.put("screen-hidden")
        until(lambda: self.rec.status()["screen"])
        self.fake.put("screen-gone")
        self.assertTrue(until(lambda: self.rec.status()["screen"]["state"] == "gone"))
        self.assertEqual(self.idle()["last"]["ended"], "screen")

    def test_the_next_recording_starts_without_the_last_ones_notice(self):
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        self.fake.put("screen-hidden")
        until(lambda: self.rec.status()["screen"])
        self.rec.stop()
        (self.folder / self.idle()["last"]["file"]).unlink()   # 시험은 시각이 고정돼 있어 이름이 같다
        (self.fake.dir / "screen-hidden").unlink()
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.assertIsNone(self.recording()["screen"])

    def test_a_sound_only_recording_ignores_it(self):
        self.rec.start(self.folder)
        self.recording()
        self.fake.put("screen-hidden")
        self.fake.put("screen-gone")
        time.sleep(1.5)
        self.assertEqual(self.rec.status()["state"], "recording")
        self.assertIsNone(self.rec.status()["screen"])

    def test_keeping_on_without_a_closed_window_is_refused(self):
        with self.assertRaises(recording.Refused):
            self.rec.keep_going()
        self.rec.start(self.folder, args=["--video", "--window", "14"])
        self.recording()
        with self.assertRaises(recording.Refused):
            self.rec.keep_going()


class MicSwitchTest(RecordingTest):
    """녹음 중에 마이크 바꾸기와, 다른 마이크에서 소리가 크게 들릴 때 알리기"""

    def setUp(self):
        super().setUp()
        self.fake.put("can-switch")
        self.fake.put("inputs.json", json.dumps(INPUTS))

    def test_the_microphone_can_be_switched_while_recording(self):
        self.rec.start(self.folder)
        first = until(lambda: (self.rec.status()["input"] or {}).get("inputs") and self.rec.status()["input"])
        self.assertEqual((first["id"], first["switch"], [x["id"] for x in first["inputs"]]), ("usb-1", True, ["usb-1", "usb-2", "teams-1"]))
        now = self.rec.switch_mic("usb-2")["input"]
        self.assertEqual((now["id"], now["name"], now["error"]), ("usb-2", "다른 마이크", None))
        self.assertIn("say mic usb-2", self.fake.calls())

    def test_a_switch_the_recorder_could_not_make_is_refused_and_keeps_the_microphone(self):
        self.fake.put("switch-fails", "기기를 열지 못했습니다.")
        self.rec.start(self.folder)
        until(lambda: self.rec.status()["input"])
        with self.assertRaises(recording.Refused) as c:
            self.rec.switch_mic("usb-2")
        self.assertIn("기기를 열지 못했습니다.", str(c.exception))
        now = self.rec.status()["input"]
        self.assertEqual((now["id"], now["error"]), ("usb-1", "기기를 열지 못했습니다."))

    def test_a_recorder_that_does_not_answer_is_not_taken_as_switched(self):
        self.fake.put("deaf")
        self.rec.start(self.folder)
        until(lambda: self.rec.status()["input"])
        with mock.patch.object(recording, "MIC_WAIT", 0.3), self.assertRaises(recording.Refused):
            self.rec.switch_mic("usb-2")
        self.assertEqual(self.rec.status()["input"]["id"], "usb-1")

    def test_a_recorder_that_cannot_switch_is_not_asked(self):
        (self.fake.dir / "can-switch").unlink()
        self.fake.put("mic.json", json.dumps([{"state": "on", "name": "USB 마이크", "default": None, "available": None}]))
        self.rec.start(self.folder)
        self.assertFalse(until(lambda: self.rec.status()["input"])["switch"])
        with self.assertRaises(recording.Refused):
            self.rec.switch_mic("usb-2")
        self.assertFalse([c for c in self.fake.calls() if c.startswith("say ")])

    def test_nothing_is_switched_without_a_microphone_or_a_recording(self):
        with self.assertRaises(recording.Refused):
            self.rec.switch_mic("usb-2")
        self.rec.start(self.folder, mic=False)
        self.recording()
        with self.assertRaises(recording.Refused):
            self.rec.switch_mic("usb-2")
        self.assertFalse([c for c in self.fake.calls() if c.startswith("say ")])

    def test_the_reasons_written_in_the_server_are_the_ones_the_recorder_sends(self):
        source = (Path(__file__).resolve().parents[1] / "recorder" / "mac" / "main.swift").read_text(encoding="utf-8")
        for reason in recording.RECORDER_REASONS:   # 화면 언어로 옮기는 표의 열쇠라 글자까지 같아야 한다
            self.assertIn(f'refuse("{reason}")', source)

    def louder(self, levels, mute=False):
        self.fake.put("can-mute")
        self.fake.put("levels.json", json.dumps(levels * 40))
        self.rec.start(self.folder)
        until(lambda: self.rec.status()["input"])
        if mute:
            self.rec.mute("mic", True)
        until(lambda: self.rec.status()["levels"].get("t", 0) >= 10 * len(levels))
        return self.rec.status()

    def test_another_microphone_heard_much_louder_is_pointed_out(self):
        now = self.louder([{"system": -30.0, "mic": -70.0, "others": {"usb-2": -20.0}}])
        self.assertEqual(now["input"]["louder"], "usb-2")
        self.assertEqual(now["levels"]["others"], {"usb-2": -20.0})

    def test_nothing_is_pointed_out_when_the_chosen_microphone_hears_it_too(self):
        self.assertIsNone(self.louder([{"system": -30.0, "mic": -25.0, "others": {"usb-2": -20.0}}])["input"]["louder"])

    def test_a_faint_sound_on_another_microphone_is_not_pointed_out(self):
        self.assertIsNone(self.louder([{"system": -30.0, "mic": -90.0, "others": {"usb-2": -50.0}}])["input"]["louder"])

    def test_a_single_loud_second_is_not_pointed_out(self):
        quiet = {"system": -30.0, "mic": -70.0, "others": {"usb-2": -90.0}}
        self.assertIsNone(self.louder([quiet, quiet, {**quiet, "others": {"usb-2": -20.0}}])["input"]["louder"])

    def test_nothing_is_pointed_out_while_the_microphone_is_turned_off(self):
        now = self.louder([{"system": -30.0, "mic": -120.0, "others": {"usb-2": -20.0}}], mute=True)
        self.assertIsNone(now["input"]["louder"])


class ListeningTest(unittest.TestCase):
    """녹화 전 소리 확인(듣기): 녹화 도구 --listen을 띄우고, 크기와 시험의 차례를 읽는다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = FakeRecorder()
        patcher = mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(self.fake.install(self, self.tmp / "fake"))})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ear = recording.Listening()
        self.addCleanup(self.ear.close)

    def listens(self):
        return [c for c in self.fake.calls() if c.startswith("listen") and c != "listen-end"]

    def test_it_listens_to_the_chosen_devices_and_reads_the_levels(self):
        self.ear.start(mic_device="usb-1", output_device="out-2")
        now = until(lambda: self.ear.status()["levels"].get("t", 0) >= 0.4 and self.ear.status())
        self.assertEqual(now["state"], "on")
        self.assertEqual(now["devices"], {"mic": "USB 마이크", "system": "스피커"})
        self.assertEqual((now["levels"]["system"], now["levels"]["mic"]), (-50.0, -20.0))
        self.assertEqual(self.listens(), ["listen --mic-device usb-1 --output-device out-2"])

    def test_without_the_microphone_only_the_speaker_is_heard(self):
        self.ear.start(mic=False)
        now = until(lambda: self.ear.status()["devices"] and self.ear.status())
        self.assertIsNone(now["devices"]["mic"])
        self.assertEqual(self.listens(), ["listen --no-mic"])

    def test_starting_again_replaces_the_one_that_was_listening(self):
        self.ear.start(mic_device="usb-1")
        until(lambda: self.ear.status()["devices"])
        self.ear.start(mic_device="usb-2")
        until(lambda: "listen-end" in self.fake.calls())
        until(lambda: len(self.listens()) == 2 and self.ear.status()["devices"])
        self.assertEqual(self.listens(), ["listen --mic-device usb-1", "listen --mic-device usb-2"])
        self.assertEqual(self.ear.status()["state"], "on")

    def test_the_tests_are_passed_on_and_their_progress_read(self):
        with self.assertRaises(recording.Refused):
            self.ear.do("tone")   # 듣고 있지 않다
        self.ear.start()
        until(lambda: self.ear.status()["devices"])
        self.ear.do("keep")
        until(lambda: self.ear.status()["play"] == {"state": "done"})
        self.assertIn("say keep", self.fake.calls())
        with self.assertRaises(recording.Refused):
            self.ear.do("dance")

    def test_it_stops_when_nobody_looks_any_more(self):
        """화면을 닫거나 다른 데로 가면 묻는 사람이 없다: 마이크를 붙잡고 있지 않게 스스로 끝낸다"""
        with mock.patch.object(recording, "LISTEN_IDLE", 0.5):
            self.ear.start()
            until(lambda: self.ear.status()["devices"])
            until(lambda: "listen-end" in self.fake.calls(), seconds=5)
        self.assertEqual(self.ear.status()["state"], "idle")

    def test_stop_ends_it(self):
        self.ear.start()
        until(lambda: self.ear.status()["devices"])
        self.ear.stop()
        self.assertEqual(self.ear.status(), {"state": "idle", "levels": {}, "devices": None, "play": None})
        until(lambda: "listen-end" in self.fake.calls())

    def test_the_answers_the_recorder_gives_are_known_to_the_server(self):
        source = (Path(__file__).resolve().parents[1] / "recorder" / "win" / "scribe_record.py").read_text(encoding="utf-8")
        for reason in recording.LISTEN_REASONS:   # 화면 언어로 옮기는 표의 열쇠라 글자까지 같아야 한다
            self.assertIn(f'error="{reason}"', source)


class RecordingServerCase(ServerCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeRecorder()
        env = support.env(self.root, MEETING_SCRIBE_HOME=self.root / "data",
                          SCRIBE_RECORD_BIN=self.fake.install(self, self.root / "fake"))
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rec = self.root / "rec"
        self.app.recording = self.rec
        self.app.roots.append(self.rec)
        self.app.data_dir = self.root / "data"
        self.ran = []
        self.app.command = lambda m, steps, folder, **kw: (self.ran.append((m.base, steps, kw.get("terms"))) or
                                                           ("transcribe", [sys.executable, "-c", "print('ok')"]))
        self.addCleanup(self.app.close)
        self.login()

    def post(self, path, data=None):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data or {}).encode("utf-8"))

    def status(self):
        return self.json("GET", "/api/record")[1]

    def state(self, want):
        return until(lambda: self.status()["state"] == want and self.status())


class RecordingServerTest(RecordingServerCase):
    def test_the_input_devices_come_from_the_recorder(self):
        listing = {"inputs": [{"id": "usb-1", "name": "USB 마이크", "virtual": False},
                              {"id": "teams-1", "name": "Teams Audio", "virtual": True}], "default": "usb-1"}
        self.fake.put("inputs.json", json.dumps(listing))
        self.assertEqual(self.json("GET", "/api/record/inputs"), (200, listing))

    def test_a_recorder_that_cannot_list_input_devices_gives_none(self):
        self.assertEqual(self.json("GET", "/api/record/inputs"), (200, {"inputs": None, "default": None}))
        self.fake.put("inputs.json", "not json")
        self.assertEqual(self.json("GET", "/api/record/inputs"), (200, {"inputs": None, "default": None}))

    def test_a_recorder_that_does_not_know_the_list_is_asked_only_once(self):
        """준비 화면은 2초마다 상태를 읽는다: 목록을 모르는 녹화 도구(Windows)를 그때마다 띄우지 않는다"""
        for _ in range(3):
            self.assertEqual(self.json("GET", "/api/record/inputs"), (200, {"inputs": None, "default": None}))
        self.assertEqual(self.fake.asked(), 1)

    def test_a_recorder_that_knows_the_list_is_asked_each_time(self):
        """꽂고 뽑는 것을 따라가야 하므로 목록을 아는 녹화 도구에는 매번 묻는다"""
        self.fake.put("inputs.json", json.dumps({"inputs": [], "default": None}))
        self.json("GET", "/api/record/inputs")
        self.json("GET", "/api/record/inputs")
        self.assertEqual(self.fake.asked(), 2)

    def test_a_replaced_recorder_is_asked_again(self):
        """업데이트로 녹화 도구가 바뀌면(고친 시각이 다르면) 다시 묻는다"""
        self.json("GET", "/api/record/inputs")
        listing = {"inputs": [{"id": "usb-1", "name": "USB 마이크", "virtual": False}], "default": "usb-1"}
        self.fake.put("inputs.json", json.dumps(listing))
        exe = record.binary()
        st = exe.stat()
        os.utime(exe, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.assertEqual(self.json("GET", "/api/record/inputs"), (200, listing))
        self.assertEqual(self.fake.asked(), 2)

    def test_the_output_devices_come_from_a_recorder_that_can_listen(self):
        listing = {"outputs": [{"id": "out-1", "name": "스피커"}], "default": "out-1", "listen": True}
        self.fake.put("outputs.json", json.dumps(listing))
        self.assertEqual(self.json("GET", "/api/record/outputs"), (200, listing))

    def test_a_recorder_that_cannot_listen_is_asked_only_once(self):
        for _ in range(3):
            self.assertEqual(self.json("GET", "/api/record/outputs"), (200, {"outputs": None, "default": None, "listen": False}))
        self.assertEqual(self.fake.asked(), 1)

    def test_listening_on_the_new_recording_screen(self):
        status, now = self.post("/api/record/listen", {"mic": True, "mic_device": "usb-1", "output_device": "out-1"})
        self.assertEqual(status, 200, now)
        now = until(lambda: self.json("GET", "/api/record/listen")[1]["devices"] and self.json("GET", "/api/record/listen")[1])
        self.assertEqual(now["devices"]["mic"], "USB 마이크")
        self.assertEqual(self.post("/api/record/listen/do", {"what": "tone"})[0], 200)
        until(lambda: self.json("GET", "/api/record/listen")[1]["play"] == {"state": "done"})
        self.assertEqual(self.post("/api/record/listen/do", {"what": "sing"})[0], 409)
        self.assertEqual(self.request("POST", "/api/record/listen", headers=self.origin(), body=b'{"mic_device": "-x"}')[0], 400)
        self.assertEqual(self.post("/api/record/listen/stop")[0], 200)
        self.assertEqual(self.json("GET", "/api/record/listen")[1]["state"], "idle")

    def test_the_microphone_is_not_heard_before_it_is_allowed(self):
        """Mac에서 마이크를 아직 묻지 않았으면 듣기만 해도 macOS가 묻는 창을 띄운다: 스피커만 듣는다"""
        self.fake.put("state", "screen=granted mic=unasked")
        self.assertEqual(self.post("/api/record/listen", {"mic": True})[0], 200)
        until(lambda: [c for c in self.fake.calls() if c.startswith("listen ")])
        self.assertEqual([c for c in self.fake.calls() if c.startswith("listen ")], ["listen --no-mic"])

    def test_starting_a_recording_ends_the_listening_and_takes_the_speaker(self):
        self.post("/api/record/listen", {"mic": True})
        until(lambda: self.json("GET", "/api/record/listen")[1]["devices"])
        self.assertEqual(self.post("/api/record/start", {"mic": True, "output_device": "out-2"})[0], 200)
        self.assertEqual(self.json("GET", "/api/record/listen")[1]["state"], "idle")
        self.state("recording")
        self.assertEqual(self.post("/api/record/listen", {"mic": True})[0], 409)   # 녹화하는 동안에는 듣지 않는다
        self.post("/api/record/stop")
        self.state("idle")
        calls = self.fake.calls()
        self.assertLess(calls.index("listen-end"), next(i for i, c in enumerate(calls) if c.startswith("record ")))
        self.assertIn("--output-device out-2", next(c for c in calls if c.startswith("record ")))

    def test_the_chosen_microphone_goes_to_the_recorder(self):
        self.assertEqual(self.post("/api/record/start", {"mic": True, "mic_device": "usb-1"})[0], 200)
        self.state("recording")
        self.post("/api/record/stop")
        self.state("idle")
        call = self.fake.calls()[0].split()
        self.assertEqual(call[call.index("--mic-device") + 1], "usb-1")

    def test_without_the_microphone_no_device_is_passed(self):
        self.post("/api/record/start", {"mic": False, "mic_device": "usb-1"})
        self.state("recording")
        self.post("/api/record/stop")
        self.state("idle")
        call = self.fake.calls()[0].split()
        self.assertIn("--no-mic", call)
        self.assertNotIn("--mic-device", call)

    def test_a_device_that_reads_as_an_option_is_refused(self):
        for bad in ("--video", "", "usb\n1", "x" * 301, 7):
            status, _, said = self.request("POST", "/api/record/start", headers=self.origin(),
                                           body=json.dumps({"mic": True, "mic_device": bad}).encode("utf-8"))
            self.assertEqual(status, 400, (bad, said))
        self.assertEqual(self.fake.calls(), [])

    def test_the_microphone_device_state_shows_while_recording(self):
        gone = {"state": "gone", "name": "USB 마이크", "default": None, "available": None}
        self.fake.put("mic.json", json.dumps([{"state": "on", "name": "USB 마이크", "default": None, "available": None},
                                              {**gone, "extra": "ignored"}]))
        self.post("/api/record/start")
        now = until(lambda: (self.status().get("input") or {}).get("state") == "gone" and self.status())
        self.assertEqual(now["input"], {**gone, "id": None, "switch": False, "error": None, "inputs": None, "louder": None})
        self.post("/api/record/stop")
        self.assertIsNone(self.state("idle")["input"])

    def test_a_recorder_that_does_not_tell_the_device_leaves_it_unknown(self):
        self.post("/api/record/start")
        self.assertIsNone(self.state("recording")["input"])
        self.post("/api/record/stop")
        self.state("idle")

    def test_start_then_stop_makes_a_meeting(self):
        status, first = self.post("/api/record/start", {"name": "주간"})
        self.assertEqual(status, 200, first)
        now = self.state("recording")
        self.assertTrue(now["file"].endswith(" 주간.mov"))
        self.assertEqual(self.post("/api/record/stop")[0], 200)
        last = self.state("idle")["last"]
        self.assertTrue(last["ok"])
        meetings = self.json("GET", "/api/meetings")[1]
        made = [m for m in meetings if m["id"] == last["meeting"]]
        self.assertEqual(len(made), 1)
        self.assertEqual(self.ran, [])   # 이어서 할 일을 고르지 않았으면 아무것도 돌리지 않는다

    def test_the_project_chosen_at_the_start_is_written_to_the_meeting(self):
        status, first = self.post("/api/record/start", {"project": " 고객사A / 주간 "})
        self.assertEqual(status, 200, first)
        self.state("recording")
        self.post("/api/record/stop")
        last = self.state("idle")["last"]
        made = [m for m in self.json("GET", "/api/meetings")[1] if m["id"] == last["meeting"]]
        self.assertEqual([m["project"] for m in made], ["고객사A/주간"])
        self.assertIn("고객사A/주간", self.json("GET", "/api/projects")[1]["projects"])

    def test_a_recording_cut_short_still_becomes_a_meeting_in_its_project(self):
        self.fake.put("cut", "디스플레이가 꺼졌습니다")
        self.post("/api/record/start", {"video": "none", "project": "고객A", "then": "minutes"})
        self.state("recording")
        self.post("/api/record/stop")
        last = self.state("idle")["last"]
        self.assertEqual((last["ok"], last["ended"]), (False, "cut"))
        found = self.json("GET", "/api/meetings")[1]
        self.assertEqual([m["project"] for m in found if m["id"] == last["meeting"]], ["고객A"])
        from app import said
        self.assertEqual(said._line("The display was turned off. 00:00:03 / 0.1MB / 트랙: system, mic", "en"),
                         "The display was turned off. 00:00:03 / 0.1 MB / tracks: system, mic")
        self.assertEqual(self.ran, [])   # 끝까지 담기지 않은 것을 저절로 받아쓰지는 않는다

    def test_a_meeting_is_not_transcribed_while_it_is_being_recorded(self):
        """녹화 파일은 10초마다 자라므로 목록에 보인다. 그때 받아쓰면 앞부분만 받아쓴 결과가 남는다"""
        self.post("/api/record/start", {"video": "none"})
        now = self.state("recording")
        made = next(iter(self.fake.dir.joinpath("calls").read_text(encoding="utf-8").splitlines())).split("--out ")[1]
        path = Path(made[:made.index(".mov") + 4])
        path.write_bytes(b"part")
        m = self.app.meeting_of(path)
        self.assertIsNotNone(m, now)
        code, got = self.post(f"/api/meetings/{m.id}/run", {"steps": "all"})
        self.assertEqual((code, got), (409, {"error": "녹화 중인 파일입니다. 녹화를 끝낸 뒤에 받아쓰세요."}))
        self.assertEqual(self.ran, [])

    def test_a_folder_that_cannot_be_written_is_said_so(self):
        """저장 위치의 디스크가 빠졌거나 쓸 수 없는 폴더다: 「앱이 켜져 있는지 확인하세요」가 아니라 그 폴더를 말한다"""
        blocked = self.root / "막힌 곳"
        blocked.write_text("폴더가 아니다", encoding="utf-8")
        self.app.recording = blocked / "rec"
        code, got = self.post("/api/record/start", {"video": "none"})
        self.assertEqual(code, 409)
        self.assertIn("폴더에 쓰지 못했습니다", got["error"])
        self.assertIn("막힌 곳", got["error"])

    def test_a_project_that_cannot_be_one_does_not_start_the_recording(self):
        status, answer = self.post("/api/record/start", {"project": "가" * 41})
        self.assertEqual(status, 409, answer)
        self.assertEqual(self.status()["state"], "idle")

    def test_the_follow_up_that_was_chosen_runs_after_the_recording(self):
        (self.root / "data" / "terms").mkdir(parents=True)
        (self.root / "data" / "terms" / "proj.txt").write_text("용어\n", encoding="utf-8")
        self.post("/api/record/start", {"then": "minutes", "terms": "proj"})
        self.state("recording")
        self.post("/api/record/stop")
        last = self.state("idle")["last"]
        self.assertEqual(self.ran, [(last["file"][:-4], "all", "proj")])
        self.assertEqual(last["then"], "minutes")

    @unittest.skipUnless(sys.platform == "darwin", "이름의 꼴이 달라도 같은 파일로 보는 파일 시스템이어야 한다")
    def test_a_file_the_recorder_stored_in_another_unicode_form_is_still_the_meeting(self):
        """실제 녹화 도구(AVAssetWriter)는 한글 이름을 자모 분리형으로 저장한다. 그래도 그 회의를 찾아 고른 뒷일을 잇는다."""
        self.fake.put("nfd")
        self.post("/api/record/start", {"name": "주간", "then": "transcribe"})
        self.state("recording")
        self.post("/api/record/stop")
        last = self.state("idle")["last"]
        self.assertTrue(last["ok"], last)
        self.assertIsNotNone(last["meeting"])
        self.assertEqual([(r[0], r[1]) for r in self.ran], [(last["file"][:-4], "transcribe")])

    def test_transcribing_only_is_the_other_follow_up(self):
        self.post("/api/record/start", {"then": "transcribe"})
        self.state("recording")
        self.post("/api/record/stop")
        self.state("idle")
        self.assertEqual([r[1] for r in self.ran], ["transcribe"])

    def test_without_the_permission_it_points_to_the_setup_screen_instead_of_starting(self):
        self.fake.put("state", "screen=missing mic=unasked")
        status, said = self.post("/api/record/start")
        self.assertEqual((status, said["need"]), (409, "setup"))
        self.assertEqual(self.fake.calls(), [])
        self.assertEqual(self.status()["state"], "idle")

    def test_a_choice_that_makes_no_sense_is_refused(self):
        for bad in ({"video": "window"}, {"then": "everything"}, {"terms": "없는마스터"}, {"video": "app", "app": "--out"}):
            with self.subTest(bad=bad):
                status, said = self.post("/api/record/start", bad)
                self.assertEqual(status, 409, said)
        self.assertEqual(self.fake.calls(), [])

    def test_unknown_fields_are_a_bad_request(self):
        self.assertEqual(self.request("POST", "/api/record/start", headers=self.origin(), body=b'{"out": "/tmp/x"}')[0], 400)

    def test_a_window_choice_reaches_the_recorder_and_trusting_its_app_is_remembered(self):
        status, _ = self.post("/api/record/start", {"video": "window", "window": 14, "trust": "com.microsoft.teams2"})
        self.assertEqual(status, 200)
        self.state("recording")
        self.assertIn("--video --window 14", self.fake.calls()[0])
        with open(home.machine_config_path(), "rb") as f:
            self.assertEqual(tomllib.load(f)["recording"]["trusted_apps"], ["com.microsoft.teams2"])
        self.post("/api/record/stop")
        self.state("idle")
        self.post("/api/record/start", {"video": "window", "window": 14, "trust": "com.microsoft.teams2", "name": "둘째"})   # 두 번 믿어도 한 번만 적는다
        self.state("recording")
        with open(home.machine_config_path(), "rb") as f:
            self.assertEqual(tomllib.load(f)["recording"]["trusted_apps"], ["com.microsoft.teams2"])

    def test_targets_are_listed_with_the_meeting_window_first(self):
        self.fake.put("targets.json", json.dumps(LISTING))
        status, got = self.json("GET", "/api/record/targets")
        self.assertEqual(status, 200)
        self.assertEqual(got["windows"][0]["id"], 14)
        self.assertIsNone(got["auto"])
        home.write_table("recording", {"trusted_apps": ["com.microsoft.teams2"]})
        self.assertEqual(self.json("GET", "/api/record/targets")[1]["auto"], 14)

    def test_targets_that_cannot_be_listed_say_why(self):
        status, got = self.json("GET", "/api/record/targets")
        self.assertEqual(status, 409)
        self.assertIn("권한", got["error"])

    def test_the_screen_is_told_whether_recording_is_possible_here(self):
        got = self.json("GET", "/api/options")[1]["recording"]
        self.assertEqual((got["available"], got["then"], got["terms"]), (True, "none", ""))

    def test_the_screen_turns_the_microphone_off_and_on(self):
        self.fake.put("can-mute")
        self.assertEqual(self.post("/api/record/start", {"video": "none"})[0], 200)
        self.state("recording")
        code, got = self.post("/api/record/mute", {"track": "mic", "off": True})
        self.assertEqual((code, got["muted"]), (200, {"system": False, "mic": True}))
        self.assertEqual(self.status()["muted"], {"system": False, "mic": True})
        code, got = self.post("/api/record/mute", {"track": "mic", "off": False})
        self.assertEqual((code, got["muted"]), (200, {"system": False, "mic": False}))

    def test_muting_something_that_is_not_a_track_is_refused(self):
        self.fake.put("can-mute")
        self.post("/api/record/start", {"video": "none"})
        self.state("recording")
        for body in ({"track": "video", "off": True}, {"track": "mic"}, {"off": True}):
            with self.subTest(body=body):
                code, got = self.post("/api/record/mute", body)
                self.assertEqual(code, 409, got)
                self.assertTrue(got["error"])
        self.assertEqual(self.request("POST", "/api/record/mute", headers=self.origin(), body=b'{"track": "mic", "off": "yes"}')[0], 400)

    def test_the_screen_switches_the_microphone(self):
        self.fake.put("can-switch")
        self.fake.put("inputs.json", json.dumps(INPUTS))
        self.post("/api/record/start", {"video": "none"})
        until(lambda: (self.status().get("input") or {}).get("inputs"))
        code, got = self.post("/api/record/mic", {"device": "usb-2"})
        self.assertEqual((code, got["input"]["id"], got["input"]["name"]), (200, "usb-2", "다른 마이크"))
        self.fake.put("switch-fails", "기기를 열지 못했습니다.")
        code, got = self.post("/api/record/mic", {"device": "usb-1"})
        self.assertEqual((code, got["error"]), (409, "기기를 열지 못했습니다."))

    def test_a_switch_to_something_that_is_not_a_device_is_refused(self):
        self.fake.put("can-switch")
        self.post("/api/record/start", {"video": "none"})
        self.state("recording")
        for body in (b'{"device": 5}', b'{"device": "usb-1\\nmute mic"}', b'{}'):
            with self.subTest(body=body):
                self.assertEqual(self.request("POST", "/api/record/mic", headers=self.origin(), body=body)[0], 400)
        self.assertFalse([c for c in self.fake.calls() if c.startswith("say ")])

    def test_switching_when_nothing_is_recording_is_refused(self):
        code, got = self.post("/api/record/mic", {"device": "usb-2"})
        self.assertEqual(code, 409, got)

    def test_muting_when_nothing_is_recording_is_refused(self):
        code, got = self.post("/api/record/mute", {"track": "mic", "off": True})
        self.assertEqual(code, 409, got)

    def test_choosing_a_target_flashes_it_on_the_screen(self):
        code, got = self.post("/api/record/flash", {"video": "window", "window": 13})
        self.assertEqual((code, got), (200, {"shown": True}))
        until(lambda: "flash window 13" in self.fake.calls())
        self.post("/api/record/flash", {"video": "display"})
        until(lambda: "flash display" in self.fake.calls())

    def test_nothing_is_flashed_while_recording(self):
        # 테두리가 녹화에 찍히지 않게
        self.post("/api/record/start", {"video": "none"})
        self.state("recording")
        code, got = self.post("/api/record/flash", {"video": "window", "window": 13})
        self.assertEqual(code, 409, got)
        time.sleep(0.3)
        self.assertFalse([c for c in self.fake.calls() if c.startswith("flash")])

    def test_a_flash_that_makes_no_sense_is_refused(self):
        for body in ({"video": "none"}, {"video": "window"}, {"video": "app", "app": "--out"}):
            with self.subTest(body=body):
                self.assertEqual(self.post("/api/record/flash", body)[0], 409)
        self.assertEqual(self.request("POST", "/api/record/flash", headers=self.origin(), body=b'{"video": "window", "window": "13"}')[0], 400)

    def test_the_listing_says_whether_targets_can_be_flashed(self):
        self.fake.put("targets.json", json.dumps({**LISTING, "flash": True}))
        self.assertIs(self.json("GET", "/api/record/targets")[1]["flash"], True)
        self.fake.put("targets.json", json.dumps(LISTING))
        self.assertIs(self.json("GET", "/api/record/targets")[1]["flash"], False)

    def test_shutting_the_app_down_finishes_the_recording(self):
        self.post("/api/record/start")
        now = self.state("recording")
        self.app.close()
        self.assertEqual([p.name for p in self.rec.rglob("*.mov")], [now["file"]])   # 회의마다 폴더: <이름>/<이름>.mov


class ScreenGoneServerTest(RecordingServerCase):
    def test_keep_going_is_a_route_with_the_same_door(self):
        with mock.patch.object(recording, "SCREEN_GRACE", 30.0):
            self.assertEqual(self.post("/api/record/start", {"video": "window", "window": 14})[0], 200)
            self.state("recording")
            self.fake.put("screen-gone")
            until(lambda: self.status()["screen"])
            self.cookie, kept = None, self.cookie
            self.assertEqual(self.request("POST", "/api/record/keep", headers=self.origin(), body=b"{}")[0], 403)
            self.cookie = kept
            status, now = self.post("/api/record/keep")
            self.assertEqual((status, now["screen"]["keep"]), (200, True))
            self.post("/api/record/stop")
            self.state("idle")

    def test_keep_going_without_a_closed_window_is_refused(self):
        status, answer = self.post("/api/record/keep")
        self.assertEqual(status, 409, answer)


if __name__ == "__main__":
    unittest.main()
