"""녹화 실행 파일(recorder/mac/scribe-record)을 캡처 없이 시험한다. macOS 권한이 필요 없다.

`--selftest <파일> --until-signal`은 만든 소리를 실제 시간으로 넣다가, 끝내라는 신호가 오면
실제 녹화와 같은 길로 파일을 마무리한다. 실제 캡처만 빼고 녹화의 시작·대기·마무리를 그대로 탄다.
"""
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

import av

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
import record  # noqa: E402

BIN = ROOT / "recorder" / "mac" / "scribe-record"
SRC = ROOT / "recorder" / "mac" / "main.swift"


def audio_tracks(path):
    with av.open(str(path)) as c:
        return len(c.streams.audio), float(c.duration or 0) / av.time_base


def loudness(path, track, step=0.5):
    """소리 트랙 하나의 step초마다 가장 큰 크기(0~1). 트랙은 0이 PC 소리, 1이 마이크"""
    tops = {}
    with av.open(str(path)) as c:
        for frame in c.decode(c.streams.audio[track]):
            data = frame.to_ndarray()
            if frame.time is None or not data.size:
                continue
            slot = int(frame.time / step)
            tops[slot] = max(tops.get(slot, 0.0), float(abs(data).max()))
    return [tops.get(i, 0.0) for i in range(max(tops) + 1)] if tops else []


class Lines:
    """녹화 도구가 내는 줄을 따로 읽어 둔다. 기다리며 읽어도 표준 출력이 막히지 않는다."""

    def __init__(self, proc):
        self.got, self.queue = [], queue.Queue()
        threading.Thread(target=self._read, args=(proc.stdout,), daemon=True).start()

    def _read(self, stream):
        for line in stream:
            self.queue.put(line.rstrip("\n"))

    def until(self, test, seconds=10.0):
        """test에 맞는 줄이 올 때까지 기다려 그 줄을 준다"""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                line = self.queue.get(timeout=0.1)
            except queue.Empty:
                continue
            self.got.append(line)
            if test(line):
                return line
        raise AssertionError("오지 않았다. 받은 줄: " + "\n".join(self.got))

    def levels(self, after):
        """got[after] 뒤에 온 크기 줄"""
        return [json.loads(line.split(" ", 1)[1]) for line in self.got[after + 1:] if line.startswith("@level ")]


def muted(line):
    return json.loads(line.split(" ", 1)[1])


def is_mic(line):
    return line.startswith("@mic ")


def mic_said(line):
    """@mic 줄의 처음 네 값 (상태, 기기 이름, 다른 기본 입력, 나중에 꽂힌 기기)"""
    said = mic_full(line)
    return {key: said.get(key) for key in ("state", "name", "default", "available")}


def mic_full(line):
    return json.loads(line.split(" ", 1)[1])


def is_inputs(line):
    return line.startswith("@inputs ")


def tell(proc, line):
    proc.stdin.write(line + "\n")
    proc.stdin.flush()


def track_seconds(path):
    """소리 트랙마다 풀어 낸 소리의 길이(초). 빈 시간이 있는 트랙은 그만큼 짧다"""
    seconds = []
    with av.open(str(path)) as c:
        count = len(c.streams.audio)
    for i in range(count):
        with av.open(str(path)) as c:
            stream = c.streams.audio[i]
            seconds.append(sum(f.samples for f in c.decode(stream)) / stream.rate)
    return seconds


def quiet_stretch(tops):
    """가장 긴 무음 구간의 칸 수와 그 시작 칸"""
    best, at, run = 0, None, 0
    for i, v in enumerate(tops):
        run = run + 1 if v < 0.01 else 0
        if run > best:
            best, at = run, i - run + 1
    return best, at


USB = {"id": "usb-1", "name": "USB 마이크", "virtual": False}
TEAMS = {"id": "teams-1", "name": "Teams Audio", "virtual": True}
OTHER = {"id": "usb-2", "name": "다른 마이크", "virtual": False, "rate": 22050}   # 마이크 트랙(44.1kHz)과 형식이 다르다
BROKEN = {"id": "bad-1", "name": "고장 난 마이크", "virtual": False, "fails": True}   # 자체 시험: 이 기기로는 바꾸지 못한다


@unittest.skipUnless(sys.platform == "darwin" and BIN.is_file(), "녹화 실행 파일이 없다 (./install.sh)")
class RecorderBinaryTest(unittest.TestCase):
    def setUp(self):
        self.assertGreaterEqual(BIN.stat().st_mtime, SRC.stat().st_mtime,
                                "실행 파일이 소스보다 오래됐다: recorder/mac/build.sh 를 실행한다")
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = self.tmp / "live.mov"

    def test_building_again_without_changes_keeps_the_same_binary(self):
        """소스가 그대로면 다시 만들지 않는다: 설치를 다시 돌려도 금방 끝나고, 묶음에 든 실행 파일을 컴파일러 없이 쓴다."""
        build = BIN.parent / "build.sh"
        first = subprocess.run([str(build)], capture_output=True, text=True, timeout=600)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = BIN.stat().st_mtime_ns
        nobuild = self.tmp / "bin" / "swiftc"   # 컴파일러를 부르면 실패한다
        nobuild.parent.mkdir()
        nobuild.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        nobuild.chmod(0o755)
        again = subprocess.run([str(build)], capture_output=True, text=True, timeout=600, env={**os.environ, "PATH": f"{nobuild.parent}:/usr/bin:/bin"})
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("이미 최신", again.stdout)
        self.assertEqual(BIN.stat().st_mtime_ns, before)

    def start(self, *extra):
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", *extra],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        first = proc.stdout.readline()
        self.assertIn("[녹화 중]", first, proc.stderr.read() if proc.poll() is not None else "")
        return proc, first

    def stop(self, proc, sig):
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=20)
        return out, err


    def test_a_closed_window_is_told_once_and_the_sound_keeps_recording(self):
        """찍던 창(앱)이 닫히면 [화면 중단]과 @screen {"state": "gone"}을 한 번만 낸다. 끝낼지는 시킨 쪽이 정한다."""
        proc, _ = self.start("--video", "--screen-gone-after", "0.5")
        lines = Lines(proc)
        gone = lines.until(lambda l: l.startswith("@screen "))
        self.assertEqual(json.loads(gone.split(" ", 1)[1]), {"state": "gone"})
        self.assertTrue(any(l.startswith("[화면 중단]") for l in lines.got), lines.got)
        time.sleep(1.5)
        self.assertIsNone(proc.poll(), "창이 닫혀도 스스로 끝내지 않는다")
        proc.send_signal(signal.SIGINT)
        self.assertEqual(proc.wait(timeout=20), 0)
        self.assertEqual(sum(1 for l in lines.got if l.startswith("@screen ")), 1)
        self.assertEqual(audio_tracks(self.out)[0], 2)

    def window(self, **now):
        """찍는 창이 창 목록에 지금 이렇게 보인다 (--window-file)"""
        self.look = self.out.with_name("window.json")
        part = self.look.with_suffix(".part")
        part.write_text(json.dumps({"known": True, "shown": True, "alpha": 1, "moving": False, **now}), encoding="utf-8")
        os.replace(part, self.look)

    def watched(self):
        """창 하나를 찍는 것처럼 돌린다 → (프로세스, 줄들)"""
        self.window()
        proc, _ = self.start("--video", "--window-file", str(self.look))
        lines = Lines(proc)
        time.sleep(0.8)
        self.assertEqual(self.screens(lines), [])   # 보이는 동안에는 아무 말도 하지 않는다
        return proc, lines

    def screens(self, lines):
        while not lines.queue.empty():
            lines.got.append(lines.queue.get())
        return [json.loads(l.split(" ", 1)[1])["state"] for l in lines.got if l.startswith("@screen ")]

    def said_screen(self, lines, state):
        lines.until(lambda l: l.startswith("@screen ") and json.loads(l.split(" ", 1)[1]) == {"state": state})

    def test_a_minimized_window_is_not_taken_for_a_closed_one(self):
        """최소화하거나 앱을 숨기면 창은 화면에서만 없어진다. 닫힌 것으로 알리면 서버가 30초 뒤 회의 녹화를 끝내 버린다."""
        proc, lines = self.watched()
        self.window(shown=False)
        self.said_screen(lines, "hidden")
        self.assertTrue(any(l.startswith("[화면 멈춤]") for l in lines.got), lines.got)
        time.sleep(1.2)
        self.assertEqual(self.screens(lines), ["hidden"])   # 바뀔 때만 말한다
        self.window()
        self.said_screen(lines, "on")
        self.window(shown=False)
        self.said_screen(lines, "hidden")
        self.assertIsNone(proc.poll())
        proc.send_signal(signal.SIGINT)
        self.assertEqual(proc.wait(timeout=20), 0)
        self.assertEqual(self.screens(lines), ["hidden", "on", "hidden"])
        self.assertEqual(audio_tracks(self.out)[0], 2)

    def test_a_window_that_left_the_list_is_closed(self):
        proc, lines = self.watched()
        self.window(shown=False)
        self.said_screen(lines, "hidden")
        self.window(known=False, shown=False)   # 최소화한 채로 닫았다
        self.said_screen(lines, "gone")
        self.window()
        time.sleep(1)
        self.assertEqual(self.screens(lines), ["hidden", "gone"])   # 닫힌 뒤로는 말하지 않는다

    def test_a_window_faded_out_by_closing_is_closed(self):
        """닫힌 창이 목록에 잠시 또는 계속 남을 때가 있다. 닫는 움직임이 투명도를 0으로 만들어 두므로 최소화와 구별된다."""
        _, lines = self.watched()
        self.window(shown=False, alpha=0)
        self.said_screen(lines, "gone")
        self.assertEqual(self.screens(lines), ["gone"])

    def test_a_window_out_of_sight_whose_picture_goes_on_is_left_alone(self):
        _, lines = self.watched()
        self.window(shown=False, moving=True)
        time.sleep(1.2)
        self.assertEqual(self.screens(lines), [])

    def test_a_window_list_that_cannot_be_read_says_nothing(self):
        """창 목록을 한 번 못 읽었다고 창이 닫힌 것으로 보면 회의를 잃는다"""
        _, lines = self.watched()
        self.look.write_text("", encoding="utf-8")
        time.sleep(1.2)
        self.assertEqual(self.screens(lines), [])

    def test_keeps_recording_until_told_to_stop(self):
        proc, _ = self.start()
        time.sleep(2.5)
        self.assertIsNone(proc.poll(), "녹화 도중에 스스로 끝났다 (신호 %s)" % proc.returncode)
        out, err = self.stop(proc, signal.SIGINT)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("[녹화 끝]", out)
        tracks, seconds = audio_tracks(self.out)
        self.assertEqual(tracks, 2)
        self.assertGreater(seconds, 1.5)

    def test_closing_the_terminal_window_still_finishes_the_file(self):
        proc, _ = self.start()
        time.sleep(1.5)
        out, err = self.stop(proc, signal.SIGHUP)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertEqual(audio_tracks(self.out)[0], 2)

    def test_stopping_before_any_sound_was_written_says_so_and_leaves_no_file(self):
        proc, _ = self.start()
        out, err = self.stop(proc, signal.SIGINT)  # 마이크 소리는 0.5초 뒤에 온다. 그 전에는 쓰기를 시작하지 않는다
        self.assertEqual(proc.returncode, 1, out + err)
        self.assertIn("파일을 만들지 않았습니다", out)
        self.assertFalse(self.out.exists())

    def test_says_how_loud_each_track_is_every_second(self):
        import json
        proc, _ = self.start("--levels")
        time.sleep(5.6)
        out, err = self.stop(proc, signal.SIGINT)
        levels = [json.loads(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("@level ")]
        self.assertGreaterEqual(len(levels), 4, out + err)
        self.assertEqual([l["t"] for l in levels[:4]], [1, 2, 3, 4])
        # 자체 시험의 소리: PC 소리는 크기 0.3(-10.5dB)으로 3초까지, 그 뒤는 무음. 마이크는 끝까지 0.3
        self.assertAlmostEqual(levels[0]["system"], -10.5, delta=0.6)
        self.assertAlmostEqual(levels[0]["mic"], -10.5, delta=0.6)
        self.assertLess(levels[-1]["system"], -80)
        self.assertAlmostEqual(levels[-1]["mic"], -10.5, delta=0.6)
        self.assertEqual(audio_tracks(self.out)[0], 2)   # 크기를 재도 파일은 그대로 써진다

    def test_a_track_that_is_not_recorded_has_no_level(self):
        import json
        proc, _ = self.start("--levels", "--no-mic")
        time.sleep(2.4)
        out, _ = self.stop(proc, signal.SIGINT)
        levels = [json.loads(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("@level ")]
        self.assertIsNone(levels[0]["mic"])
        self.assertIsNotNone(levels[0]["system"])

    def test_without_being_asked_it_says_nothing_about_levels(self):
        proc, _ = self.start()
        time.sleep(1.6)
        out, _ = self.stop(proc, signal.SIGINT)
        self.assertNotIn("@level", out)

    def test_when_whoever_started_it_goes_away_the_file_is_still_finished(self):
        # 앱이 죽으면 녹화 도구에 이어진 입력이 닫힌다. 그때까지의 녹화를 마무리하고 끝낸다
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", "--stop-on-eof"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        self.assertIn("[녹화 중]", proc.stdout.readline())
        time.sleep(2.2)
        self.assertIsNone(proc.poll())
        proc.stdin.close()
        proc.wait(timeout=20)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("[녹화 끝]", proc.stdout.read())
        self.assertGreater(audio_tracks(self.out)[1], 1.2)

    def test_input_that_closes_right_away_does_not_kill_it_before_it_can_finish_cleanly(self):
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", "--stop-on-eof"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        out, err = proc.communicate(timeout=20)
        self.assertGreaterEqual(proc.returncode, 0, "신호에 죽었다: " + out + err)   # 스스로 끝낸다 (죽지 않는다)
        self.assertIn("[녹화 끝]", out)

    def test_a_time_limit_ends_the_recording_by_itself(self):
        proc, _ = self.start("--seconds", "2")
        out, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("[녹화 끝]", out)
        self.assertGreater(audio_tracks(self.out)[1], 1.0)

    def test_without_commands_to_listen_for_it_offers_no_mute(self):
        proc, _ = self.start("--levels")
        time.sleep(1.2)
        out, _ = self.stop(proc, signal.SIGINT)
        self.assertNotIn("@mute", out)

    def test_each_track_can_be_turned_off_and_on_while_recording(self):
        # 끈 동안은 무음을 쓴다: 트랙이 끊기지 않아 두 트랙의 시각이 그대로 맞고, 그동안의 소리는 파일에 남지 않는다
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", "--stop-on-eof", "--levels"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("[녹화 중]"))
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": False})
        time.sleep(1.2)
        proc.stdin.write("mute mic\n")
        proc.stdin.flush()
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": True})
        off = len(lines.got) - 1
        time.sleep(3.2)
        proc.stdin.write("unmute mic\n")
        proc.stdin.flush()
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": False})
        on = len(lines.got) - 1
        time.sleep(2.4)
        proc.stdin.close()
        lines.until(lambda l: l.startswith("[녹화 끝]"), seconds=20)
        self.assertEqual(proc.wait(timeout=20), 0)
        while_off = [l["mic"] for l in lines.levels(off)[1:3]]   # 끈 다음 1초는 반쯤 섞여 있을 수 있다
        self.assertTrue(while_off and all(db < -100 for db in while_off), lines.got)
        self.assertAlmostEqual(lines.levels(on)[-1]["mic"], -10.5, delta=0.6)   # 켠 뒤에는 다시 들린다
        mic = loudness(self.out, 1)
        quiet = max((n for n in range(1, len(mic)) if any(all(v < 0.01 for v in mic[i:i + n]) for i in range(len(mic) - n + 1))), default=0)
        self.assertGreaterEqual(quiet, 4, mic)   # 2초가 넘게 무음인 곳이 있다
        loud = [i for i, v in enumerate(mic) if v > 0.1]
        quiet_from = next(i for i in range(len(mic)) if all(v < 0.01 for v in mic[i:i + quiet]))
        self.assertTrue(any(i < quiet_from for i in loud) and any(i >= quiet_from + quiet for i in loud), mic)   # 끄기 전과 켠 뒤는 들린다
        self.assertEqual(audio_tracks(self.out)[0], 2)

    def test_turning_off_a_track_that_is_not_recorded_changes_nothing(self):
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", "--stop-on-eof", "--no-mic"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("@mute "))
        for command in ("mute mic", "louder please", "mute system"):
            proc.stdin.write(command + "\n")
        proc.stdin.flush()
        answers = [muted(lines.until(lambda l: l.startswith("@mute "))) for _ in range(3)]
        self.assertEqual(answers, [{"system": False, "mic": False}, {"system": False, "mic": False}, {"system": True, "mic": False}])
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=20), 0)

    def flash(self, *what):
        return subprocess.run([str(BIN), "--flash", *what, "--dry-run"], capture_output=True, text=True, timeout=20)

    def displays(self):
        done = subprocess.run([str(BIN), "--targets"], capture_output=True, text=True, timeout=30)
        try:
            return json.loads(done.stdout).get("displays") or []
        except ValueError:
            return []

    def test_the_flash_for_the_main_display_covers_it(self):
        # --dry-run은 그리지 않고 테두리를 그릴 자리만 낸다 (Cocoa 좌표: 주 화면의 왼쪽 아래가 0)
        done = self.flash("display")
        if done.returncode == 3 and not self.displays():   # 화면이 잠겼거나 모니터가 꺼져 있으면 보이는 것이 없다고 답하는 것이 맞다
            self.skipTest("켜진 모니터가 없다 (화면 잠김 또는 꺼짐)")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        line = next(l for l in done.stdout.splitlines() if l.startswith("@flash "))
        frames = json.loads(line.split(" ", 1)[1])
        self.assertEqual(len(frames), 1)
        x, y, width, height = frames[0]
        self.assertEqual((x, y), (0, 0))
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)

    def test_nothing_is_flashed_for_what_is_not_on_the_screen(self):
        for what in (["window", "4294967000"], ["app", "com.example.not-running"], ["display", "4294967000"]):
            with self.subTest(what=what):
                done = self.flash(*what)
                self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
                self.assertNotIn("@flash", done.stdout)
                self.assertTrue(done.stderr.strip())

    def test_a_flash_needs_something_it_understands(self):
        for what in (["tv"], ["window"], ["window", "abc"], ["display", "x"], []):
            with self.subTest(what=what):
                self.assertEqual(self.flash(*what).returncode, 64)

    def test_microphones_of_any_quality_get_their_own_track(self):
        # 블루투스 헤드셋은 통화 중에 8~16kHz로 내려가고, 오디오 인터페이스는 96kHz까지 올라간다
        for rate in ("8000", "16000", "24000", "96000"):
            with self.subTest(rate=rate):
                out = self.tmp / f"mic{rate}.mov"
                done = subprocess.run([str(BIN), "--selftest", str(out), "--seconds", "2", "--mic-rate", rate],
                                      capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(audio_tracks(out)[0], 2, done.stdout)

    def test_what_was_recorded_until_a_crash_can_be_read(self):
        """10초마다 파일에 쓴다는 약속. 화면이 멈춰 있으면(발표 자료) 새 그림이 오지 않고, 마이크가 끝내 소리를 주지 않을 때도 있다. 그래도 지킨다"""
        cases = {"plain": ["--video"], "still": ["--video", "--still-after", "0.1"], "mute-mic": ["--mic-from", "1000"]}
        procs = {}
        for name, extra in cases.items():   # 실제 시간으로 돌므로 한꺼번에 띄운다
            procs[name] = subprocess.Popen([str(BIN), "--selftest", str(self.tmp / f"{name}.mov"), "--until-signal", *extra],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(lambda p=procs[name]: (p.kill(), p.wait()))
        time.sleep(17)   # 첫 쓰기는 늦어도 14초쯤 끝난다(소리를 주지 않는 마이크를 3초 기다린 뒤 10초). 다음 쓰기는 20초 뒤다
        for proc in procs.values():
            proc.kill()   # 꺼진 것과 같다: 마무리할 틈이 없다
            proc.wait()
        for name in cases:
            with self.subTest(name):
                try:
                    tracks, seconds = audio_tracks(self.tmp / f"{name}.mov")
                except av.FFmpegError as e:
                    self.fail(f"파일을 읽을 수 없다: {e}")
                self.assertEqual(tracks, 2)
                self.assertGreater(seconds, 9)

    def test_what_was_recorded_until_the_disk_filled_up_can_be_read(self):
        """디스크가 가득 차면 쓰다 만 조각이 파일 끝에 남고, 그 때문에 앞의 온전한 부분까지 열리지 않았다. 마무리하다 가득 차면 다 된 것처럼 끝났다"""
        import resource   # Windows에는 없다

        def limited(size):   # 파일이 이보다 커지면 쓰기가 실패한다: 가득 찬 디스크와 같다
            return lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))

        procs = {}
        for size in (30_000, 90_000, 154_000, 156_000, 158_000, 175_000):   # 첫 조각도 못 쓴 때, 소리를 쓰다 만 때, 조각의 머리를 쓰다 만 때, 끝낼 때
            out = self.tmp / f"{size}.mov"
            procs[size] = out, subprocess.Popen([str(BIN), "--selftest", str(out), "--until-signal", "--video"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                text=True, preexec_fn=limited(size), restore_signals=False)   # 한도를 넘을 때의 신호는 무시된 채로 둔다
            self.addCleanup(lambda p=procs[size][1]: (p.kill(), p.wait()))
        time.sleep(22)
        for size, (out, proc) in procs.items():
            with self.subTest(size):
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                said = proc.communicate(timeout=15)[0]
                self.assertEqual(proc.returncode, 1, said)
                self.assertIn("[녹화 중단] ", said)
                self.assertNotIn("[녹화 끝]", said)
                if size == 30_000:   # 읽을 것이 하나도 없다: 열리지 않는 파일을 남기지 않는다
                    self.assertFalse(out.exists(), said)
                    continue
                try:
                    tracks, seconds = audio_tracks(out)
                except av.FFmpegError as e:
                    self.fail(f"파일을 읽을 수 없다: {e}")
                self.assertEqual(tracks, 2)
                self.assertGreater(seconds, 9)

    def test_a_picture_that_never_changes_is_recorded(self):
        """화면은 바뀔 때만 그림이 온다. 첫 그림이 소리보다 먼저 와서 버려지면, 멈춘 화면은 끝까지 비어 있었다"""
        done = subprocess.run([str(BIN), "--selftest", str(self.out), "--seconds", "7", "--video", "--still-after", "0.1"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with av.open(str(self.out)) as c:
            times = [f.time for f in c.decode(video=0)]
        self.assertLess(times[0], 0.2)
        self.assertGreater(times[-1], 3)   # 같은 그림을 이따금 다시 쓴다
        self.assertLess(len(times), 6)     # 이따금만 (1초에 다섯 장이 아니라)

    def test_a_microphone_that_starts_late_is_recorded_from_then_on(self):
        """블루투스 헤드셋은 첫 소리가 몇 초 뒤에 오기도 한다. 3초를 넘기면 크기 막대는 움직이는데 녹음에는 끝까지 빠져 있었다"""
        proc, lines = self.live("--mic-from", "4.5", "--mic-rate", "16000")   # 늦게 온 소리는 미리 만든 트랙과 형식도 다르다
        lines.until(lambda l: l.startswith("@level") and (json.loads(l[7:]).get("mic") or -120) > -40, seconds=12)
        time.sleep(1.5)
        self.finish(proc, lines)
        self.assertEqual(audio_tracks(self.out)[0], 2, lines.got)
        mic = loudness(self.out, 1)
        self.assertLess(max(mic[:2]), 0.01, mic)      # 파일은 마이크를 3초 기다린 뒤에 시작한다: 소리는 파일의 1.4초쯤부터
        self.assertGreater(min(mic[4:-1]), 0.2, mic)
        self.assertFalse([l for l in lines.got if "담지 못한" in l], lines.got)

    def test_a_microphone_that_never_gives_a_sound_is_told(self):
        done = subprocess.run([str(BIN), "--selftest", str(self.out), "--seconds", "5", "--mic-from", "1000"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("담지 못한 트랙: mic", done.stdout)

    def test_the_longest_title_the_app_allows_can_be_written(self):
        """받침 있는 글자 80자는 자모로 풀면 이름의 한도를 넘어 녹화가 시작되지 않았다. 이름은 record.path가 그 전에 자른다"""
        for title in ("각" * record.TITLE_MAX, "a" * record.TITLE_MAX):
            with self.subTest(title=title[:1]):
                out = record.path(datetime(2026, 12, 10, 9, 30), name=title, configured=self.tmp, own=True)
                out.parent.mkdir(parents=True, exist_ok=True)
                done = subprocess.run([str(BIN), "--selftest", str(out), "--seconds", "1", "--no-mic"], capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue(out.is_file())

    # --- 마이크 입력 기기: 목록, 없을 때, 녹음 중에 빠지거나 바뀔 때 ---

    def inputs(self, found, default):
        """시험용 기기 목록 파일을 (다시) 쓴다. 녹화 도구가 반쯤 쓴 파일을 읽지 않게 통째로 바꿔 넣는다"""
        f, part = self.tmp / "inputs.json", self.tmp / "inputs.part"
        part.write_text(json.dumps({"inputs": found, "default": default}), encoding="utf-8")
        part.replace(f)
        return f

    def live(self, *extra):
        proc = subprocess.Popen([str(BIN), "--selftest", str(self.out), "--until-signal", "--stop-on-eof", "--levels", *extra],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("[녹화 중]"))
        return proc, lines

    def finish(self, proc, lines):
        proc.stdin.close()
        lines.until(lambda l: l.startswith("[녹화 끝]"), seconds=20)
        self.assertEqual(proc.wait(timeout=20), 0, lines.got)

    def permissions(self, *extra):
        done = subprocess.run([str(BIN), "--permissions", *extra], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(p.split("=", 1) for p in done.stdout.split())

    def test_the_input_list_names_each_device_and_the_default_without_listening(self):
        done = subprocess.run([str(BIN), "--inputs"], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(set(got), {"inputs", "default"})
        for x in got["inputs"]:
            self.assertEqual(set(x), {"id", "name", "virtual"}, x)
            self.assertTrue(x["id"] and isinstance(x["name"], str) and isinstance(x["virtual"], bool), x)
        self.assertTrue(got["default"] is None or got["default"] in [x["id"] for x in got["inputs"]], got)

    def test_the_input_list_can_be_read_from_a_file_for_tests(self):
        f = self.inputs([USB, {**TEAMS, "rate": 16000}], "teams-1")
        done = subprocess.run([str(BIN), "--inputs", "--inputs-file", str(f)], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"inputs": [USB, TEAMS], "default": "teams-1"})
        f = self.inputs([USB], "nowhere")   # 목록에 없는 기본 입력은 없는 것으로 본다
        done = subprocess.run([str(BIN), "--inputs", "--inputs-file", str(f)], capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(done.stdout), {"inputs": [USB], "default": None})

    def test_without_any_input_device_the_microphone_reads_as_no_device(self):
        one = self.permissions("--inputs-file", str(self.inputs([USB], "usb-1")))
        self.assertIn(one["mic"], ("granted", "denied", "unasked"))
        none = self.permissions("--inputs-file", str(self.inputs([], None)))
        self.assertEqual(none["mic"], "denied" if one["mic"] == "denied" else "nodevice")   # 막혀 있으면 그것부터 풀어야 한다
        self.assertEqual(none["screen"], one["screen"])

    def test_an_unplugged_microphone_is_filled_with_silence_and_picked_up_again(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB], "usb-1")))
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "on", "name": "USB 마이크", "default": None, "available": None})
        time.sleep(1.5)
        self.inputs([], None)
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "gone", "name": "USB 마이크", "default": None, "available": None})
        time.sleep(2.5)
        self.inputs([USB], "usb-1")
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "on", "name": "USB 마이크", "default": None, "available": None})
        back = len(lines.got) - 1
        time.sleep(2.0)
        self.finish(proc, lines)
        self.assertAlmostEqual(lines.levels(back)[-1]["mic"], -10.5, delta=0.6)   # 돌아온 뒤에는 다시 들린다
        system, mic = track_seconds(self.out)
        self.assertAlmostEqual(mic, system, delta=0.3)   # 끊긴 동안도 무음으로 채워 두 트랙의 시각이 맞는다
        tops = loudness(self.out, 1)
        quiet, at = quiet_stretch(tops)
        self.assertGreaterEqual(quiet, 4, tops)   # 2초가 넘게 무음
        self.assertTrue(any(v > 0.1 for v in tops[:at]) and any(v > 0.1 for v in tops[at + quiet:]), tops)

    def test_the_microphone_stays_on_the_chosen_device_when_the_default_input_changes(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, TEAMS], "teams-1")), "--mic-device", "usb-1")
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "on", "name": "USB 마이크", "default": "Teams Audio", "available": None})
        time.sleep(1.2)
        self.inputs([USB, TEAMS], "usb-1")
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "on", "name": "USB 마이크", "default": None, "available": None})
        time.sleep(1.2)
        self.inputs([USB, TEAMS], "teams-1")   # 기본 입력이 가상 장치로 넘어가도 따라가지 않는다
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "on", "name": "USB 마이크", "default": "Teams Audio", "available": None})
        mark = len(lines.got) - 1
        time.sleep(1.5)
        self.finish(proc, lines)
        self.assertAlmostEqual(lines.levels(mark)[-1]["mic"], -10.5, delta=0.6)
        self.assertEqual(quiet_stretch(loudness(self.out, 1)[2:])[0], 0)   # 녹음이 끊긴 곳이 없다

    def test_a_chosen_device_that_is_not_there_falls_back_to_the_default_input(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([TEAMS, USB], "usb-1")), "--mic-device", "unplugged-1")
        self.assertEqual(mic_said(lines.until(is_mic))["name"], "USB 마이크")
        time.sleep(1.0)   # 소리가 들어온 뒤에 끝낸다
        self.finish(proc, lines)

    def test_without_any_input_device_it_records_the_computer_audio_alone(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([], None)))
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "none", "name": None, "default": None, "available": None})
        time.sleep(1.2)
        self.inputs([USB], "usb-1")   # 녹화 중에 꽂아도 이 녹화에는 더할 수 없다: 알리기만 한다
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "none", "name": None, "default": None, "available": "USB 마이크"})
        time.sleep(0.8)
        self.finish(proc, lines)
        self.assertEqual(audio_tracks(self.out)[0], 1)

    def test_a_microphone_that_comes_back_in_another_format_is_converted(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB], "usb-1")))
        lines.until(is_mic)
        time.sleep(1.5)
        self.inputs([], None)
        lines.until(lambda l: is_mic(l) and mic_said(l)["state"] == "gone")
        time.sleep(1.0)
        self.inputs([{**USB, "rate": 16000}], "usb-1")   # 같은 기기가 다른 표본화 주파수로 돌아온다
        self.assertEqual(mic_said(lines.until(lambda l: is_mic(l) and mic_said(l)["state"] == "on")),
                         {"state": "on", "name": "USB 마이크", "default": None, "available": None})
        back = len(lines.got) - 1
        time.sleep(2.0)
        self.finish(proc, lines)   # 트랙의 형식으로 바꿔 쓰므로 파일이 온전하고, 돌아온 뒤의 소리도 담긴다
        self.assertFalse(any(is_mic(l) and mic_said(l)["state"] == "changed" for l in lines.got), lines.got)
        self.assertAlmostEqual(lines.levels(back)[-1]["mic"], -10.5, delta=0.6)
        system, mic = track_seconds(self.out)
        self.assertAlmostEqual(mic, system, delta=0.3)
        tops = loudness(self.out, 1)
        self.assertTrue(any(v > 0.1 for v in tops[:3]) and any(v > 0.1 for v in tops[-4:]), tops)

    def test_the_microphone_can_be_switched_while_recording(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, OTHER], "usb-1")))
        first = mic_full(lines.until(is_mic))
        self.assertEqual((first["id"], first["switch"], "error" in first), ("usb-1", True, False))
        listed = mic_full(lines.until(is_inputs))   # 고를 수 있는 기기 (--inputs와 같은 모양)
        self.assertEqual(([x["id"] for x in listed["inputs"]], listed["default"]), (["usb-1", "usb-2"], "usb-1"))
        time.sleep(1.5)
        tell(proc, "mic usb-2")
        now = mic_full(lines.until(is_mic))
        self.assertEqual((now["state"], now["name"], now["id"], "error" in now), ("on", "다른 마이크", "usb-2", False))
        after = len(lines.got) - 1
        time.sleep(2.0)
        self.finish(proc, lines)
        self.assertAlmostEqual(lines.levels(after)[-1]["mic"], -10.5, delta=0.6)   # 형식이 다른(22.05kHz) 기기의 소리도 바꿔 쓴다
        system, mic = track_seconds(self.out)
        self.assertAlmostEqual(mic, system, delta=0.3)   # 바꾸는 사이도 채워 두 트랙의 시각이 맞는다
        tops = loudness(self.out, 1)
        self.assertTrue(all(v > 0.1 for v in tops[2:-1]), tops)   # 바꾸는 동안 0.5초가 넘는 무음이 없다

    def test_a_switch_that_fails_keeps_the_microphone_it_had(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, BROKEN], "usb-1")))
        lines.until(is_mic)
        time.sleep(1.0)
        tell(proc, "mic bad-1")
        now = mic_full(lines.until(is_mic))
        self.assertEqual((now["state"], now["name"], now["id"]), ("on", "USB 마이크", "usb-1"))
        self.assertTrue(now["error"])
        after = len(lines.got) - 1
        time.sleep(1.5)
        self.finish(proc, lines)
        self.assertAlmostEqual(lines.levels(after)[-1]["mic"], -10.5, delta=0.6)   # 끊기지 않고 그대로 녹음한다

    def test_a_device_that_is_not_there_cannot_be_chosen(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB], "usb-1")))
        lines.until(is_mic)
        tell(proc, "mic nope")
        now = mic_full(lines.until(is_mic))
        self.assertEqual((now["state"], now["id"]), ("on", "usb-1"))
        self.assertTrue(now["error"])
        tell(proc, "mic usb-1")   # 지금 기기를 다시 고르면 그대로, 앞의 실패도 지운다
        self.assertNotIn("error", mic_full(lines.until(is_mic)))
        time.sleep(1.0)
        self.finish(proc, lines)

    def test_a_muted_microphone_stays_muted_on_the_new_device(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, OTHER], "usb-1")))
        lines.until(is_mic)
        tell(proc, "mute mic")
        lines.until(lambda l: l.startswith("@mute ") and muted(l)["mic"])
        off = len(lines.got) - 1
        time.sleep(1.0)
        tell(proc, "mic usb-2")
        self.assertEqual(mic_full(lines.until(is_mic))["id"], "usb-2")
        after = len(lines.got) - 1
        time.sleep(2.0)
        self.finish(proc, lines)
        heard = [l["mic"] for l in lines.levels(after)[1:]]
        self.assertTrue(heard and all(db < -100 for db in heard), lines.got)
        self.assertFalse(any(l.startswith("@mute ") and not muted(l)["mic"] for l in lines.got[off:]), lines.got)

    def test_the_other_microphones_are_measured_but_not_recorded(self):
        loud = {**OTHER, "heard": -20}
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, loud, {**TEAMS, "heard": -5}], "usb-1")))
        lines.until(is_mic)
        start = len(lines.got) - 1
        lines.until(lambda l: l.startswith("@level ") and muted(l)["t"] >= 2)
        others = [l.get("others") for l in lines.levels(start)]
        self.assertTrue(others and all(o == {"usb-2": -20.0} for o in others), lines.got)   # 고른 기기와 가상 장치는 재지 않는다
        tell(proc, "mic usb-2")
        lines.until(lambda l: is_mic(l) and mic_full(l)["id"] == "usb-2")
        after = len(lines.got) - 1
        time.sleep(2.2)
        self.finish(proc, lines)
        later = [l.get("others") for l in lines.levels(after)[1:]]
        self.assertTrue(later and all(o == {"usb-1": -120.0} for o in later), lines.got)   # 바꾼 뒤에는 앞의 기기를 잰다
        self.assertEqual(len(track_seconds(self.out)), 2)   # 잰 소리는 파일에 들어가지 않는다

    def test_without_the_microphone_no_other_microphone_is_measured(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB, {**OTHER, "heard": -20}], "usb-1")), "--no-mic")
        time.sleep(2.2)
        self.finish(proc, lines)
        self.assertTrue(lines.levels(0) and all("others" not in l for l in lines.levels(0)), lines.got)

    def test_the_device_list_is_told_again_when_it_changes(self):
        proc, lines = self.live("--inputs-file", str(self.inputs([USB], "usb-1")))
        lines.until(is_mic)
        self.assertEqual([x["id"] for x in mic_full(lines.until(is_inputs))["inputs"]], ["usb-1"])
        time.sleep(1.2)
        self.inputs([USB, TEAMS], "usb-1")
        listed = mic_full(lines.until(is_inputs))
        self.assertEqual([(x["id"], x["virtual"]) for x in listed["inputs"]], [("usb-1", False), ("teams-1", True)])
        self.finish(proc, lines)


def said(line):
    return json.loads(line.split(" ", 1)[1])


@unittest.skipUnless(sys.platform == "darwin" and BIN.is_file(), "녹화 실행 파일이 없다 (./install.sh)")
class ListenTest(unittest.TestCase):
    """녹화 전 소리 확인(--listen): 파일을 만들지 않고 0.2초마다 크기를 내며, 시험 소리와 녹음해 들어 보기를 한다. Windows와 같은 약속.
    Mac은 기기와 상관없이 PC 소리를 다 담으므로 출력 기기를 고르지 않는다(--outputs는 빈 목록).
    --dry-run은 실제 장치를 열지 않는다: 마이크는 880Hz, PC 소리는 낸 소리만 들린다."""

    def setUp(self):
        self.assertGreaterEqual(BIN.stat().st_mtime, SRC.stat().st_mtime, "실행 파일이 소스보다 오래됐다: recorder/mac/build.sh 를 실행한다")
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_tool(self, *args):
        return subprocess.run([str(BIN), *map(str, args)], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL, cwd=self.tmp)

    def listen(self, *extra):
        proc = subprocess.Popen([str(BIN), "--listen", "--dry-run", *map(str, extra)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, cwd=self.tmp)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        lines = Lines(proc)
        return proc, lines, said(lines.until(lambda l: l.startswith("@listen ")))

    def end(self, proc, lines):
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=10), 0, lines.got)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name != "inputs.json"], [], "듣기는 파일을 만들지 않는다")

    def test_there_is_no_speaker_to_choose_but_it_can_listen(self):
        done = self.run_tool("--outputs")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"outputs": [], "default": None, "listen": True})

    def test_it_tells_what_it_listens_to_and_reports_levels_five_times_a_second(self):
        proc, lines, devices = self.listen()
        self.assertEqual(devices, {"mic": "자체 시험 마이크", "system": "자체 시험 스피커"})
        start = len(lines.got) - 1
        for _ in range(6):
            lines.until(lambda l: l.startswith("@level "))
        levels = lines.levels(start)
        self.assertEqual([round(x["t"], 1) for x in levels[:6]], [0.2, 0.4, 0.6, 0.8, 1.0, 1.2])
        self.assertTrue(all(x["mic"] > -20 for x in levels[1:6]), levels)        # 말하는 마이크
        self.assertTrue(all(x["system"] == -120 for x in levels[:6]), levels)    # 아무 소리도 내지 않은 PC
        self.end(proc, lines)

    def test_without_a_microphone_only_the_computer_sound_is_measured(self):
        proc, lines, devices = self.listen("--no-mic")
        self.assertIsNone(devices["mic"])
        start = len(lines.got) - 1
        lines.until(lambda l: l.startswith("@level "))
        lines.until(lambda l: l.startswith("@level "))
        self.assertTrue(all(x["mic"] is None for x in lines.levels(start)))
        tell(proc, "keep")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "done", "error": "마이크가 없습니다."})
        self.end(proc, lines)

    def test_the_test_sound_is_played_and_heard_in_the_computer_sound(self):
        proc, lines, _ = self.listen()
        tell(proc, "tone")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "tone"})
        at = len(lines.got) - 1
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "done"})
        self.assertTrue(any(x["system"] > -30 for x in lines.levels(at)), lines.got)
        self.end(proc, lines)

    def test_the_microphone_is_recorded_and_played_back(self):
        proc, lines, _ = self.listen("--keep-seconds", "1")
        tell(proc, "keep")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "keep"})
        tell(proc, "tone")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "keep", "error": "이미 하는 중입니다."})
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "playing"})
        at = len(lines.got) - 1
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "done"})
        self.assertTrue(any(x["system"] > -30 for x in lines.levels(at)), lines.got)   # 녹음한 마이크 소리가 PC 소리로 나왔다
        self.end(proc, lines)

    def test_the_chosen_microphone_is_used(self):
        found = self.tmp / "inputs.json"
        found.write_text(json.dumps({"inputs": [USB, {**USB, "id": "usb-9", "name": "고른 마이크"}], "default": "usb-1"}), encoding="utf-8")
        proc, lines, devices = self.listen("--inputs-file", found, "--mic-device", "usb-9")
        self.assertEqual(devices, {"mic": "고른 마이크", "system": "자체 시험 스피커"})
        self.end(proc, lines)

    def test_listening_needs_nothing_else(self):
        for extra in (["--out", self.tmp / "x.mov"], ["--keep-seconds", "x"], ["--video"], ["--output-device", "speaker-2"]):
            done = self.run_tool("--listen", "--dry-run", *extra)
            self.assertEqual(done.returncode, 64, (extra, done.stdout, done.stderr))


if __name__ == "__main__":
    unittest.main()
