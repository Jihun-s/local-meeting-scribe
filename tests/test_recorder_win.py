"""Windows의 녹화 도구(recorder/win/scribe_record.py)를 캡처 없이 시험한다. 소리 장치도 권한도 필요 없다.

Mac의 tests/test_recorder_mac.py와 같은 것을 본다. `--selftest <파일> --until-signal`은 만든 소리를 실제 시간으로 넣다가,
끝내라는 신호가 오면 실제 녹화와 같은 길로 파일을 마무리한다. 신호는 Ctrl-Break로 보낸다(Windows에서 다른 프로세스에 보낼 수 있는 것).
"""
import importlib.util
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
from pathlib import Path
from unittest import mock

import av
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "recorder" / "win" / "scribe_record.py"
sys.path.insert(0, str(ROOT / "scribe"))
WINDOWS = sys.platform == "win32"


def audio_tracks(path):
    with av.open(str(path)) as c:
        return len(c.streams.audio), float(c.duration or 0) / av.time_base


def streams(path):
    with av.open(str(path)) as c:
        return [(s.codec_context.name, s.codec_context.sample_rate, s.codec_context.channels) for s in c.streams.audio]


def video_frames(path):
    """화면 트랙 → (코덱, 가로, 세로, 장마다의 시각(초), 장들)"""
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        frames = [f for p in c.demux(stream) for f in p.decode()]
        return stream.codec_context.name, stream.codec_context.width, stream.codec_context.height, [float(f.pts * stream.time_base) for f in frames], frames


def picture(width, height, shade):
    """한 가지 밝기의 그림 (세로, 가로, BGRA)"""
    data = np.full((height, width, 4), shade, np.uint8)
    data[:, :, 3] = 255
    return data


def module(name):
    """recorder/win 의 모듈을 이름으로 불러온다 (패키지가 아니다)"""
    folder = str(SCRIPT.parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return importlib.import_module(name)


def fill_disk(path, start):
    """path의 start바이트부터 끝까지를 잠근다: 다른 프로세스가 거기에 쓰지 못한다. 읽기와 지우기는 된다. 가득 찬 디스크와 같다 → 푸는 함수"""
    import ctypes
    from ctypes import wintypes as wt

    class Overlapped(ctypes.Structure):
        _fields_ = [("a", ctypes.c_void_p), ("b", ctypes.c_void_p), ("low", wt.DWORD), ("high", wt.DWORD), ("event", wt.HANDLE)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype, k.CreateFileW.argtypes = wt.HANDLE, [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
    k.LockFileEx.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.POINTER(Overlapped)]
    k.CloseHandle.argtypes = [wt.HANDLE]
    handle = k.CreateFileW(str(path), 0x80000000, 7, None, 3, 0, None)   # 읽기만, 다른 쪽의 읽기 · 쓰기 · 지우기를 막지 않는다
    if handle == wt.HANDLE(-1).value or not k.LockFileEx(handle, 1, 0, 0xFFFFFFFF, 0x7FFFFFFF, ctypes.byref(Overlapped(low=start))):   # 1: 기다리지 않는다
        raise ctypes.WinError(ctypes.get_last_error())
    return lambda: k.CloseHandle(handle)


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class RecorderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = self.tmp / "live.mov"
        self.env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}

    def popen(self, *args, stdin=None):
        proc = subprocess.Popen([sys.executable, str(SCRIPT), *map(str, args)], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", env=self.env, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        return proc

    def run_tool(self, *args, timeout=60):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=self.env,
                              timeout=timeout, stdin=subprocess.DEVNULL)

    def start(self, *extra, stdin=None):
        proc = self.popen("--selftest", self.out, "--until-signal", *extra, stdin=stdin)
        first = proc.stdout.readline()
        self.assertIn("[녹화 중]", first, proc.stderr.read() if proc.poll() is not None else "")
        return proc, first

    def stop(self, proc):
        proc.send_signal(signal.CTRL_BREAK_EVENT)
        return proc.communicate(timeout=20)


class LiveTest(RecorderCase):
    def test_keeps_recording_until_told_to_stop(self):
        proc, _ = self.start()
        time.sleep(2.5)
        self.assertIsNone(proc.poll(), "녹화 도중에 스스로 끝났다 (종료 코드 %s)" % proc.returncode)
        out, err = self.stop(proc)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("[녹화 끝]", out)
        self.assertIn("트랙: system, mic", out)
        self.assertEqual(out.strip().splitlines()[-1].strip(), str(self.out))
        tracks, seconds = audio_tracks(self.out)
        self.assertEqual(tracks, 2)
        self.assertGreater(seconds, 1.5)

    def test_the_file_is_what_the_reader_expects(self):
        """PC 소리(48kHz 모노) → 마이크(장치 그대로) 순서의 AAC 트랙 둘. 받아쓰기가 읽는 함수로 읽힌다."""
        from diarize import SR, load_audio
        proc, _ = self.start()
        time.sleep(2.2)
        self.stop(proc)
        self.assertEqual(streams(self.out), [("aac", 48000, 1), ("aac", 44100, 1)])
        audio = load_audio(self.out)
        self.assertGreater(len(audio) / SR, 1.2)
        self.assertGreater(float(np.abs(audio).max()), 0.2)

    def test_stopping_before_any_sound_was_written_says_so_and_leaves_no_file(self):
        proc, _ = self.start()
        out, err = self.stop(proc)   # 마이크 소리는 0.5초 뒤에 온다. 그 전에는 쓰기를 시작하지 않는다
        self.assertEqual(proc.returncode, 1, out + err)
        self.assertIn("파일을 만들지 않았습니다", out)
        self.assertFalse(self.out.exists())

    def test_says_how_loud_each_track_is_every_second(self):
        proc, _ = self.start("--levels")
        time.sleep(5.6)
        out, err = self.stop(proc)
        levels = [json.loads(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("@level ")]
        self.assertGreaterEqual(len(levels), 4, out + err)
        self.assertEqual([lv["t"] for lv in levels[:4]], [1, 2, 3, 4])
        # 자체 시험의 소리: PC 소리는 크기 0.3(-10.5dB)으로 3초까지, 그 뒤는 무음. 마이크는 끝까지 0.3
        self.assertAlmostEqual(levels[0]["system"], -10.5, delta=0.6)
        self.assertAlmostEqual(levels[1]["mic"], -10.5, delta=0.6)
        self.assertLess(levels[-1]["system"], -80)
        self.assertAlmostEqual(levels[-1]["mic"], -10.5, delta=0.6)
        self.assertEqual(audio_tracks(self.out)[0], 2)   # 크기를 재도 파일은 그대로 써진다

    def test_a_track_that_is_not_recorded_has_no_level(self):
        proc, _ = self.start("--levels", "--no-mic")
        time.sleep(2.4)
        out, _ = self.stop(proc)
        levels = [json.loads(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("@level ")]
        self.assertIsNone(levels[0]["mic"])
        self.assertIsNotNone(levels[0]["system"])
        self.assertEqual(streams(self.out), [("aac", 48000, 1)])

    def test_without_being_asked_it_says_nothing_about_levels(self):
        proc, _ = self.start()
        time.sleep(1.6)
        out, _ = self.stop(proc)
        self.assertNotIn("@level", out)

    def test_when_whoever_started_it_goes_away_the_file_is_still_finished(self):
        # 앱이 죽으면 녹화 도구에 이어진 입력이 닫힌다. 그때까지의 녹화를 마무리하고 끝낸다
        proc, _ = self.start("--stop-on-eof", stdin=subprocess.PIPE)
        time.sleep(2.2)
        self.assertIsNone(proc.poll())
        proc.stdin.close()
        proc.wait(timeout=20)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("[녹화 끝]", proc.stdout.read())
        self.assertGreater(audio_tracks(self.out)[1], 1.2)

    def test_text_arriving_on_the_input_is_not_a_reason_to_stop(self):
        proc, _ = self.start("--stop-on-eof", stdin=subprocess.PIPE)
        proc.stdin.write("아직 끝이 아니다\n")
        proc.stdin.flush()
        time.sleep(1.5)
        self.assertIsNone(proc.poll())
        proc.stdin.close()
        proc.wait(timeout=20)
        self.assertEqual(proc.returncode, 0)

    def test_input_that_closes_right_away_ends_it_cleanly(self):
        proc = self.popen("--selftest", self.out, "--until-signal", "--stop-on-eof", stdin=subprocess.DEVNULL)
        out, err = proc.communicate(timeout=20)
        self.assertIn(proc.returncode, (0, 1), out + err)   # 스스로 끝낸다 (죽지 않는다)
        self.assertIn("[녹화 끝]", out)

    def test_a_time_limit_ends_the_recording_by_itself(self):
        proc, _ = self.start("--seconds", "2")
        out, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("[녹화 끝]", out)
        self.assertGreater(audio_tracks(self.out)[1], 1.0)

    def test_what_was_recorded_can_be_read_even_if_the_recorder_is_killed(self):
        """조각이 끝날 때마다 디스크에 내보낸다. 프로세스가 통째로 죽어도 그때까지의 조각은 읽힌다(조각은 10초, 여기서는 시험하려고 1초)."""
        from diarize import SR, load_audio
        proc, _ = self.start("--fragment", "1")
        time.sleep(4.5)
        proc.kill()
        proc.wait()
        self.assertEqual(audio_tracks(self.out)[0], 2)
        self.assertGreater(len(load_audio(self.out)) / SR, 2.0)

    def test_a_killed_recording_keeps_its_picture_too(self):
        from diarize import SR, load_audio
        proc, _ = self.start("--video", "--fragment", "1")
        time.sleep(4.5)
        proc.kill()
        proc.wait()
        name, _, _, times, _ = video_frames(self.out)
        self.assertEqual(name, "h264")
        self.assertGreater(len(times), 8)   # 1초에 5장, 2초 넘게
        self.assertGreater(len(load_audio(self.out)) / SR, 2.0)

    def fills_up(self, at_least, room, *more):
        """녹화하다가 파일이 at_least바이트를 넘으면, 거기서 room바이트만 더 쓸 수 있게 한다"""
        proc, _ = self.start("--video", *more)
        end = time.monotonic() + 20
        while not (self.out.exists() and self.out.stat().st_size > at_least):
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        self.addCleanup(fill_disk(self.out, self.out.stat().st_size + room))
        return proc

    def ended_early(self, proc):
        said, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 1, said + err)
        self.assertRegex(said, r"(?m)^\[녹화 중단\] 파일을 쓰지 못했습니다: .")
        self.assertNotIn("[녹화 끝]", said)
        self.assertNotIn("Traceback", err)

    def whole(self, longer_than):
        from diarize import SR, load_audio
        self.assertEqual(audio_tracks(self.out)[0], 2)
        self.assertGreater(len(load_audio(self.out)) / SR, longer_than)
        self.assertGreater(len(video_frames(self.out)[4]), longer_than * 4)

    def test_what_was_recorded_until_the_disk_filled_up_can_be_read(self):
        self.ended_early(self.fills_up(30_000, 5_000, "--fragment", "1"))   # 스스로 끝난다
        self.whole(1.5)

    def test_a_disk_that_fills_up_while_the_file_is_being_finished_is_told(self):
        """다 된 것처럼 끝나고 끝부분만 없었다"""
        proc = self.fills_up(30_000, 0, "--fragment", "2")
        proc.send_signal(signal.CTRL_BREAK_EVENT)
        self.ended_early(proc)
        self.whole(1.5)

    def test_a_file_that_cannot_be_made_is_told(self):
        """「소리가 한 번도 들어오지 않았다」고 말해, 앱이 엉뚱한 까닭을 보였다"""
        self.out = self.out.parent / "없는 폴더" / "a.mov"
        self.ended_early(self.start("--video")[0])   # 스스로 끝난다

    def test_a_file_with_nothing_to_play_is_not_left_behind(self):
        """첫 조각(10초)도 쓰지 못했다"""
        proc = self.fills_up(100, 0)
        proc.send_signal(signal.CTRL_BREAK_EVENT)
        self.ended_early(proc)
        self.assertFalse(self.out.exists())

    def test_a_piece_that_was_cut_off_is_taken_away(self):
        """디스크가 가득 차면 조각의 한가운데에서 끊긴다"""
        tool = module("scribe_record")
        done = self.run_tool("--selftest", self.out, "--video", "--seconds", "6", "--fragment", "1")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        data = self.out.read_bytes()
        tool.keep_whole(self.out)
        self.assertEqual(self.out.read_bytes(), data)   # 온전한 파일은 그대로
        pieces = [i - 4 for i in range(len(data)) if data[i:i + 4] == b"moof"]
        self.assertGreater(len(pieces), 4)
        third, head = pieces[3], int.from_bytes(data[pieces[3]:pieces[3] + 4], "big")
        for cut in (third + 3, third + 20, third + head, third + head + 6, pieces[4] - 1):   # 길이를, 머리를, 머리까지만, 몸통의 길이를, 몸통을 쓰다 말았다
            with self.subTest(cut=cut - third):
                self.out.write_bytes(data[:cut])
                tool.keep_whole(self.out)
                self.assertEqual(self.out.stat().st_size, third)
                self.whole(1.5)
        self.out.write_bytes(data[:pieces[0] + 50])
        tool.keep_whole(self.out)
        self.assertFalse(self.out.exists())


class OneShotTest(RecorderCase):
    def test_the_self_test_writes_both_tracks_and_says_so(self):
        done = self.run_tool("--selftest", self.out, "--seconds", "3")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"\[녹화 끝\] 00:00:0[23] / \d+\.\dMB / 트랙: system, mic\n  ")
        self.assertNotIn("[녹화 중]", done.stdout)
        self.assertEqual(audio_tracks(self.out)[0], 2)

    def test_microphones_of_any_quality_get_their_own_track(self):
        # 블루투스 헤드셋은 통화 중에 8~16kHz로 내려가고, 오디오 인터페이스는 96kHz까지 올라간다
        for rate, kept in (("8000", 8000), ("16000", 16000), ("24000", 24000), ("96000", 48000)):
            with self.subTest(rate=rate):
                out = self.tmp / f"mic{rate}.mov"
                done = self.run_tool("--selftest", out, "--seconds", "2", "--mic-rate", rate)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(streams(out), [("aac", 48000, 1), ("aac", kept, 1)], done.stdout)

    def test_a_file_that_is_already_there_is_not_overwritten(self):
        self.out.write_bytes(b"keep")
        done = self.run_tool("--out", self.out, "--seconds", "1", "--no-mic")
        self.assertEqual(done.returncode, 1)
        self.assertIn("이미 있는 파일입니다", done.stderr)
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_the_self_test_with_a_picture_puts_the_picture_first(self):
        from diarize import SR, load_audio
        done = self.run_tool("--selftest", self.out, "--video", "--seconds", "3")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"트랙: video, system, mic\n")
        with av.open(str(self.out)) as c:
            self.assertEqual([s.type for s in c.streams], ["video", "audio", "audio"])   # 화면 → PC 소리 → 마이크
        name, width, height, times, _ = video_frames(self.out)
        self.assertEqual((name, width, height), ("h264", 640, 360))
        self.assertEqual(times[0], 0.0)
        self.assertAlmostEqual(len(times), 13, delta=1)   # 1초에 5장. 파일은 마이크가 오는 0.5초에 열린다
        self.assertAlmostEqual(times[6] - times[1], 1.0, delta=0.05)
        self.assertAlmostEqual(len(load_audio(self.out)) / SR, 2.5, delta=0.2)   # 받는 쪽은 소리만 읽는다

    def test_what_to_show_is_only_asked_together_with_the_picture(self):
        done = self.run_tool("--out", self.out, "--display", "1")
        self.assertEqual(done.returncode, 64)
        self.assertIn("--video", done.stderr)

    def test_one_app_alone_cannot_be_recorded_and_it_says_so(self):
        for options in (["--video", "--app", "meet.exe"], ["--audio-app", "meet.exe"]):
            done = self.run_tool("--out", self.out, *options)
            self.assertEqual(done.returncode, 64, options)
            self.assertIn("앱", done.stderr)
            self.assertFalse(self.out.exists())

    def test_a_screen_or_window_that_is_not_there_ends_with_3_and_no_file(self):
        for options in (["--display", "1"], ["--window", "1"]):   # 1은 모니터 핸들도 창 핸들도 아니다
            done = self.run_tool("--out", self.out, "--video", "--no-mic", *options)
            self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
            self.assertIn("찾지 못했습니다", done.stderr)
            self.assertFalse(self.out.exists())

    def test_options_it_does_not_know_are_refused_with_the_usage(self):
        done = self.run_tool("--out", self.out, "--nonsense")
        self.assertEqual(done.returncode, 64)
        self.assertIn("사용법", done.stderr)

    def test_the_permission_line_is_one_the_app_can_read(self):
        import permissions
        for args in (("--permissions",), ("--ask", "mic"), ("--ask", "screen")):
            done = self.run_tool(*args)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertRegex(done.stdout.strip(), r"^screen=granted mic=(granted|denied|nodevice)$")
            self.assertEqual(permissions.parse(done.stdout)["screen"], "granted")
        self.assertEqual(self.run_tool("--ask", "camera").returncode, 64)

    def test_the_list_of_things_to_record_is_in_the_agreed_shape(self):
        done = self.run_tool("--targets")
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual((got["apps"], got["per_app"]), ([], False))   # 앱 하나만 담는 길은 없다
        self.assertIs(got["flash"], True)   # 고른 것을 깜빡여 보일 수 있다 (--flash)
        self.assertEqual([d["main"] for d in got["displays"]].count(True), 1)
        for d in got["displays"]:
            self.assertEqual(sorted(d), ["height", "id", "main", "width"])
            self.assertTrue(d["id"] > 0 and d["width"] > 0 and d["height"] > 0)
        for w in got["windows"]:
            self.assertEqual(sorted(w), ["app", "bundle", "height", "id", "on_screen", "title", "width"])
            self.assertTrue(isinstance(w["id"], int) and w["title"] and isinstance(w["on_screen"], bool))
            self.assertEqual(w["bundle"], w["bundle"].lower())

    def test_the_front_end_finds_this_recorder(self):
        import record
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRIBE_RECORD_BIN", None)
            self.assertEqual(record.binary(), SCRIPT)
            self.assertTrue(record.available())
            self.assertEqual(record.command("--check")[:2], [sys.executable, str(SCRIPT)])


def tone(hz, rate, seconds, channels=1, start=0):
    t = (np.arange(int(rate * seconds)) + start) / rate
    return np.repeat((0.3 * np.sin(2 * np.pi * hz * t)).astype(np.float32)[:, None], channels, axis=1)


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class TrackWriterTest(unittest.TestCase):
    """쓰는 곳만 불러 본다: 트랙 안에서 쓴 샘플 수가 시계와 맞아야 받는 쪽이 두 트랙을 제자리에 놓는다."""

    def setUp(self):
        self.rec = module("scribe_record")
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = self.tmp / "t.mov"

    def first_sound(self, index):
        """그 트랙에서 소리가 처음 나는 시각(초)"""
        with av.open(str(self.out)) as c:
            stream = c.streams.audio[index]
            heard = np.concatenate([f.to_ndarray()[0] for p in c.demux(stream) for f in p.decode()])
            return int(np.argmax(np.abs(heard) > 0.05)) / stream.codec_context.sample_rate

    def length(self, index=0):
        with av.open(str(self.out)) as c:
            stream = c.streams.audio[index]
            return sum(f.samples for p in c.demux(stream) for f in p.decode()) / stream.codec_context.sample_rate

    def test_a_hole_in_the_sound_is_filled_with_silence(self):
        w = self.rec.TrackWriter(self.out, ["system"])
        for i in range(10):                                   # 1초
            w.append("system", 100 + i * 0.1, tone(440, 48000, 0.1), 48000)
        for i in range(10):                                   # 2초 비었다가 다시 1초
            w.append("system", 103 + i * 0.1, tone(440, 48000, 0.1), 48000)
        w.finish()
        self.assertAlmostEqual(self.length(), 4.0, delta=0.1)
        self.assertAlmostEqual(w.seconds, 4.0, delta=0.05)

    def test_a_device_that_runs_fast_does_not_push_the_track_ahead_of_the_clock(self):
        w = self.rec.TrackWriter(self.out, ["system"])
        for i in range(100):                                  # 시계로는 10초인데 샘플은 12초어치가 온다
            w.append("system", 50 + i * 0.1, tone(440, 48000, 0.12), 48000)
        w.finish()
        self.assertAlmostEqual(self.length(), 10.0, delta=0.25)

    def test_small_differences_are_left_alone(self):
        w = self.rec.TrackWriter(self.out, ["system"])
        for i in range(50):                                   # 조각마다 2ms씩 늦게 온다고 찍힌다: 맞추지 않는다
            w.append("system", 10 + i * 0.1 + (0.002 if i % 2 else 0), tone(440, 48000, 0.1), 48000)
        w.finish()
        self.assertAlmostEqual(self.length(), 5.0, delta=0.06)   # 인코더가 앞뒤에 붙이는 것(0.03초쯤)만 다르다

    def test_each_track_starts_where_its_first_sound_was(self):
        w = self.rec.TrackWriter(self.out, ["system", "mic"])
        w.append("system", 20.00, tone(440, 48000, 0.1), 48000)
        w.append("mic", 20.05, tone(880, 44100, 0.1), 44100)      # 여기서 파일이 열린다 (두 트랙이 다 왔다)
        for i in range(1, 20):
            w.append("system", 20.0 + i * 0.1 + 0.2, tone(440, 48000, 0.1), 48000)   # PC 소리는 0.25초 뒤부터
            w.append("mic", 20.05 + i * 0.1, tone(880, 44100, 0.1), 44100)
        w.finish()
        # 두 트랙 모두 파일의 0초에서 시작하고, 늦게 온 쪽은 앞이 무음이다 (받는 쪽은 트랙을 처음부터 겹쳐 놓는다)
        self.assertAlmostEqual(self.first_sound(0) - self.first_sound(1), 0.25, delta=0.02)
        self.assertEqual(w.missing, [])

    def test_a_track_that_never_comes_is_left_out_after_a_wait(self):
        w = self.rec.TrackWriter(self.out, ["system", "mic"])
        for i in range(40):
            w.append("system", 5 + i * 0.1, tone(440, 48000, 0.1), 48000)
        w.finish()
        self.assertEqual((w.missing, [t.kind for t in w.tracks.values()]), (["mic"], ["system"]))
        self.assertAlmostEqual(self.length(), 1.0, delta=0.15)   # 3초를 기다린 뒤의 것만 담긴다

    def test_nothing_is_written_when_no_sound_ever_came(self):
        w = self.rec.TrackWriter(self.out, ["system", "mic"])
        w.finish()
        self.assertIsNone(w.start)
        self.assertFalse(self.out.exists())

    def test_sound_in_another_shape_is_turned_into_the_tracks_shape(self):
        """장치가 바뀌면 표본율과 채널 수가 달라질 수 있다. 트랙은 처음 꼴 그대로 이어진다."""
        w = self.rec.TrackWriter(self.out, ["mic"])
        for i in range(10):
            w.append("mic", 7 + i * 0.1, tone(880, 44100, 0.1, channels=2), 44100)
        for i in range(10, 20):
            w.append("mic", 7 + i * 0.1, tone(880, 16000, 0.1, channels=1), 16000)
        for i in range(20, 30):
            w.append("mic", 7 + i * 0.1, tone(880, 96000, 0.1, channels=6), 96000)
        w.finish()
        self.assertEqual(streams(self.out), [("aac", 44100, 2)])
        self.assertAlmostEqual(self.length(), 3.0, delta=0.1)

    def test_the_picture_is_at_most_1920_wide_with_even_sides(self):
        for size, want in (((2560, 1440), (1920, 1080)), ((1920, 1080), (1920, 1080)), ((1001, 701), (1000, 700)),
                           ((3840, 1080), (1920, 540)), ((1, 1), (2, 2))):
            self.assertEqual(self.rec.video_size(*size), want)

    def test_pictures_keep_their_times_and_the_file_starts_with_one(self):
        w = self.rec.TrackWriter(self.out, ["video", "system"])
        w.append("video", 50.0, picture(640, 360, 60), None)   # 그림이 먼저 왔다. 소리가 와야 파일이 열린다
        for i in range(20):
            w.append("system", 50.15 + i / 10, tone(440, 48000, 0.1, start=i * 4800), 48000)
            if i % 2 == 0:
                w.append("video", 50.2 + i / 10, picture(640, 360, 80 + i), None)
        w.finish()
        self.assertEqual(list(w.tracks), ["video", "system"])
        name, width, height, times, _ = video_frames(self.out)
        self.assertEqual((name, width, height), ("h264", 640, 360))
        self.assertEqual(times[0], 0.0)                      # 기다리던 그림을 0초에 둔다
        self.assertAlmostEqual(times[1], 0.05, delta=0.03)   # 50.2 - 50.15. 소리 코덱(AAC)의 앞머리 21ms만큼 밀려 읽힌다
        self.assertAlmostEqual(times[2] - times[1], 0.2, delta=0.011)
        self.assertEqual(len(times), 11)
        self.assertEqual(times, sorted(set(times)))
        self.assertAlmostEqual(self.length(), 2.0, delta=0.06)

    def test_a_picture_of_another_size_is_fitted_into_the_frame(self):
        w = self.rec.TrackWriter(self.out, ["video"])
        w.append("video", 10.0, picture(640, 360, 200), None)
        w.append("video", 10.2, picture(360, 360, 120), None)   # 창이 좁아졌다: 비율을 지켜 가운데에 두고 옆은 검게
        w.append("video", 10.4, picture(1280, 720, 200), None)  # 커졌다: 줄여서 맞춘다
        w.finish()
        _, width, height, _, frames = video_frames(self.out)
        self.assertEqual((width, height, len(frames)), (640, 360, 3))
        narrow, wide = frames[1].to_ndarray(format="rgb24"), frames[2].to_ndarray(format="rgb24")
        self.assertAlmostEqual(int(narrow[180, 320, 1]), 120, delta=15)
        self.assertLess(int(narrow[180, 20, 1]), 30)
        self.assertAlmostEqual(int(wide[180, 20, 1]), 200, delta=15)

    def test_the_system_track_is_always_48k_mono(self):
        w = self.rec.TrackWriter(self.out, ["system"])
        for i in range(10):
            w.append("system", i * 0.1, tone(440, 44100, 0.1, channels=2), 44100)
        w.finish()
        self.assertEqual(streams(self.out), [("aac", 48000, 1)])


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class CaptureTest(unittest.TestCase):
    """소리를 잡는 곳의 규칙을 장치 없이 본다 (장치를 여는 곳만 가짜로 바꾼다)."""

    def setUp(self):
        self.wasapi = module("wasapi")

    def test_a_connected_microphone_counts_even_when_windows_has_no_default_input(self):
        """블루투스 이어폰의 마이크처럼 켜져 있는데 Windows가 기본 입력으로 정하지 않은 때가 있다.
        그때 「마이크 없음」으로 알리면 준비 화면이 막는다. 녹화 도구는 목록의 첫 기기로 녹음하므로 쓸 수 있는 것으로 본다."""
        wasapi = self.wasapi
        missing = mock.patch.object(wasapi, "_endpoint", side_effect=wasapi.Unavailable("nodevice", "장치가 없습니다"))
        one = {"inputs": [{"id": "earbuds", "name": "이어폰 마이크", "virtual": False}], "default": None}
        with missing, mock.patch.object(wasapi, "inputs", return_value=one):
            self.assertEqual(wasapi.microphone(), "granted")
        with missing, mock.patch.object(wasapi, "inputs", return_value={"inputs": [], "default": None}):
            self.assertEqual(wasapi.microphone(), "nodevice")
        blocked = mock.patch.object(wasapi, "_endpoint", side_effect=wasapi.Unavailable("denied", "막혀 있습니다"))
        with blocked, mock.patch.object(wasapi, "inputs", return_value=one):
            self.assertEqual(wasapi.microphone(), "denied")

    def fake(self, packets_by_call, ids=None, opens=None):
        wasapi = self.wasapi
        calls = iter(packets_by_call)
        ids = iter(ids or [])

        class Fake(wasapi.Capture):
            opened = 0

            def _open(self):
                Fake.opened += 1
                if opens and not opens.pop(0):
                    raise wasapi.Unavailable("nodevice", "없다")
                self.rate, self.channels, self.device_id, self.client = 48000, 2, "one", object()

            def _close(self):
                self.client = None

            def _drain(self, now):
                got = next(calls, [])
                if got == "lost":
                    raise wasapi.DeviceLost()
                return got

            def _default_id(self):
                return next(ids, self.device_id)

        return Fake

    def test_bytes_from_the_device_become_samples(self):
        to = self.wasapi.samples
        ints = np.array([[0, 16384], [-32768, 32767]], np.int16)
        np.testing.assert_allclose(to(ints.tobytes(), 2, 2, 16, False), [[0, 0.5], [-1, 32767 / 32768]], atol=1e-6)
        floats = np.array([[0.25, -0.5, 1.0]], np.float32)
        np.testing.assert_allclose(to(floats.tobytes(), 1, 3, 32, True), floats)
        with self.assertRaises(self.wasapi.Unavailable):
            to(b"\0" * 6, 1, 2, 24, False)

    def test_silence_is_made_while_nothing_plays(self):
        """loopback은 아무 소리도 나지 않으면 데이터를 주지 않는다. 그동안도 트랙은 시계대로 이어져야 한다."""
        cap = self.fake([[]] * 10)("system")
        cap.open(now=100.0)
        self.assertEqual(cap.read(100.05), [])                 # 아직은 기다린다
        kind, t, data, rate = cap.read(100.5)[0]
        self.assertEqual((kind, t, rate, data.shape[1]), ("system", 100.0, 48000, 2))
        self.assertAlmostEqual(len(data) / rate, 0.45, delta=0.01)   # 지금에서 50ms 앞까지만
        self.assertFalse(data.any())
        self.assertAlmostEqual(cap.read(101.0)[0][1], 100.45, delta=0.01)   # 이어서

    def test_a_microphone_that_starts_late_is_recorded_from_then_on(self):
        """블루투스 헤드셋은 첫 소리가 몇 초 뒤에 오기도 한다. 형식은 장치를 열 때 알므로 트랙은 처음부터 있고, 그동안은 무음이다"""
        rec, folder = module("scribe_record"), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        sound = np.full((4800, 2), 0.3, np.float32)
        cap = self.fake([[]] * 50 + [[(105.0 + i / 10, sound)] for i in range(20)])("mic", device="one")
        cap.open(now=100.0)
        writer = rec.TrackWriter(folder / "late.mov", ["system", "mic"])
        for i in range(70):
            now = 100.1 + i / 10
            writer.append("system", now - 0.1, np.zeros((4800, 1), np.float32), 48000)
            for block in cap.read(now):
                writer.append(*block)
        writer.finish()
        self.assertEqual(writer.missing, [])
        self.assertEqual(audio_tracks(folder / "late.mov")[0], 2)
        with av.open(str(folder / "late.mov")) as c:
            heard = np.concatenate([np.abs(f.to_ndarray()).max(axis=0) for f in c.decode(audio=1)])
        self.assertLess(heard[:int(4.7 * 48000)].max(), 0.01)
        self.assertGreater(heard[int(5.3 * 48000):int(6.7 * 48000)].mean(), 0.05)

    def test_real_sound_is_passed_on_with_its_own_time(self):
        block = np.ones((480, 2), np.float32)
        cap = self.fake([[(200.01, block)], []])("system")
        cap.open(now=200.0)
        self.assertEqual([(k, t, len(d)) for k, t, d, r in cap.read(200.02)], [("system", 200.01, 480)])
        self.assertEqual(cap.read(200.05), [])                 # 방금 소리가 왔으므로 무음을 만들지 않는다

    def test_when_the_default_device_changes_it_moves_to_the_new_one(self):
        Fake = self.fake([[]] * 10, ids=["two"])
        cap = Fake("system")
        cap.open(now=10.0)
        cap.read(10.5)
        cap.read(12.5)                                         # 2초마다 기본 장치를 다시 본다
        self.assertEqual(Fake.opened, 2)
        self.assertTrue(cap.changed())
        self.assertFalse(cap.changed())                        # 한 번만 알린다

    def test_a_device_that_went_away_is_reopened_and_the_gap_is_silence(self):
        Fake = self.fake(["lost", [], []], opens=[True, False, True])
        cap = Fake("mic")
        cap.open(now=30.0)
        cap.read(30.01)                                        # 장치가 사라졌다. 다시 열기는 실패한다
        self.assertIsNone(cap.client)
        blocks = cap.read(31.2)                                # 1초 뒤에 다시 해 본다
        self.assertIsNotNone(cap.client)
        self.assertTrue(blocks and not blocks[0][2].any())     # 그 사이는 무음으로 이어진다

    def test_a_microphone_opened_by_its_id_stays_on_it_when_the_default_input_changes(self):
        """고른(고정한) 마이크는 기본 입력이 바뀌어도 따라가지 않는다: 엉뚱한 가상 장치로 넘어가지 않게"""
        Fake = self.fake([[]] * 10, ids=["two", "two"])
        cap = Fake("mic", device="one")
        self.assertEqual(cap.device, "one")
        cap.open(now=10.0)
        cap.read(12.5)
        cap.read(15.0)
        self.assertEqual(Fake.opened, 1)
        self.assertFalse(cap.changed())

    def test_a_pinned_microphone_that_went_away_is_reopened_on_the_same_device(self):
        Fake = self.fake(["lost", [], []], opens=[True, False, True])
        cap = Fake("mic", device="one")
        cap.open(now=30.0)
        cap.read(30.01)
        self.assertIsNone(cap.client)
        blocks = cap.read(31.2)
        self.assertIsNotNone(cap.client)
        self.assertEqual(cap.device, "one")
        self.assertTrue(blocks and not blocks[0][2].any())

    def test_no_device_is_told_apart_from_a_blocked_one(self):
        Fake = self.fake([], opens=[False])
        with self.assertRaises(self.wasapi.Unavailable) as caught:
            Fake("mic").open(now=0.0)
        self.assertEqual(caught.exception.reason, "nodevice")


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class ScreenRulesTest(unittest.TestCase):
    """어느 창을 목록에 올리는가, 그림을 얼마나 자주 잡는가 (장치 없이)"""

    def setUp(self):
        self.screen = module("screen")

    def row(self, **change):
        return {"id": 100, "title": "주간 회의 | Example Meet", "klass": "Chrome_WidgetWin_1", "visible": True, "cloaked": False, "tool": False,
                "owned": False, "minimized": False, "width": 1280, "height": 720, "exe": r"C:\Program Files\Example\Meet.EXE",
                "description": "Example Meet", **change}

    def test_a_window_is_listed_in_the_agreed_shape(self):
        self.assertEqual(self.screen.listed([self.row()]), [{
            "id": 100, "title": "주간 회의 | Example Meet", "bundle": "meet.exe", "app": "Example Meet", "width": 1280, "height": 720, "on_screen": True}])

    def test_windows_nobody_would_pick_are_left_out(self):
        for change in ({"visible": False}, {"cloaked": True}, {"tool": True}, {"owned": True}, {"title": ""}, {"title": "  "},
                       {"klass": "Progman"}, {"klass": "Shell_TrayWnd"}, {"width": 100}, {"height": 60}):
            self.assertEqual(self.screen.listed([self.row(**change)]), [], change)

    def test_a_minimized_window_is_listed_as_not_on_screen(self):
        self.assertIs(self.screen.listed([self.row(minimized=True)])[0]["on_screen"], False)

    def test_the_file_name_stands_in_when_the_program_does_not_describe_itself(self):
        self.assertEqual(self.screen.listed([self.row(description="")])[0]["app"], "Meet")
        unreadable = self.screen.listed([self.row(exe="", description="")])[0]   # 관리자 권한으로 도는 프로그램은 이름을 읽지 못한다
        self.assertEqual((unreadable["bundle"], unreadable["app"]), ("", ""))

    def grabber(self, pictures):
        class Fake:
            size = (640, 360)

            def __init__(self):
                self.last = None

            def grab(self):
                self.last = (pictures.pop(0) if pictures else None) if self.last is None or pictures else self.last
                return self.last

            def close(self):
                pass
        return Fake()

    def test_five_pictures_a_second_with_the_time_they_were_taken(self):
        source = self.screen.Screen(self.grabber([picture(640, 360, i) for i in range(50)]))
        got = [b for i in range(200) for b in source.read(100 + i / 100)]   # 2초 동안 0.01초마다 묻는다
        self.assertAlmostEqual(len(got), 10, delta=1)
        kind, t, data, rate = got[1]
        self.assertEqual((kind, data.shape, rate), ("video", (360, 640, 4), None))
        self.assertAlmostEqual(t - got[0][1], 0.2, delta=0.011)

    def test_after_a_stall_it_does_not_catch_up_with_a_burst(self):
        source = self.screen.Screen(self.grabber([picture(640, 360, i) for i in range(50)]))
        self.assertEqual([len(source.read(t)) for t in (100.0, 103.0, 103.01, 103.1, 103.2)], [1, 1, 0, 0, 1])

    def test_until_the_first_picture_comes_it_is_black(self):
        """최소화된 창을 골라 시작하면 되돌릴 때까지 그림이 없다. 화면 트랙은 파일을 열 때 정하므로, 그때 없으면 창을 되돌려도 끝까지 담기지 않았다"""
        source = self.screen.Screen(self.grabber([None, None, picture(640, 360, 200)]))
        self.addCleanup(source.close)
        shown = [source.read(100 + i)[0][2] for i in range(4)]
        self.assertEqual([p.shape for p in shown], [(360, 640, 4)] * 4)
        self.assertEqual([int(p[0, 0, 0]) for p in shown], [0, 0, 200, 200])

    def test_an_app_that_does_not_answer_does_not_hold_up_the_sound(self):
        """응답하지 않는 창의 그림은 그 앱이 답할 때까지 돌아오지 않는다(PrintWindow). 그동안 소리까지 끊겼고, 끝내라는 말도 듣지 못했다"""
        answers, asked = threading.Event(), []

        class Hung:
            size = (640, 360)

            def grab(self):
                asked.append(1)
                if len(asked) == 2:
                    answers.wait(20)
                return picture(640, 360, len(asked))

            def close(self):
                pass

        self.addCleanup(answers.set)
        source = self.screen.Screen(Hung())
        self.assertEqual(int(source.read(100.0)[0][2][0, 0, 0]), 1)
        began = time.monotonic()
        held = [int(source.read(101.0 + i)[0][2][0, 0, 0]) for i in range(10)]
        self.assertEqual(held, [1] * 10)                        # 마지막 그림을 다시 쓴다
        self.assertLess(time.monotonic() - began, 1.0)          # 한 번만 잠깐 기다린다
        self.assertEqual(len(asked), 2)                         # 기다리는 동안 더 묻지 않는다
        answers.set()
        for i in range(100):   # 앱이 다시 답하면 새 그림으로 돌아온다
            if int(source.read(200.0 + i)[0][2][0, 0, 0]) > 1:
                break
            time.sleep(0.02)
        else:
            self.fail("그림이 돌아오지 않았다")
        source.close()

    def test_it_ends_even_while_the_app_does_not_answer(self):
        stuck = threading.Event()
        self.addCleanup(stuck.set)
        source = self.screen.Screen(mock.Mock(size=(640, 360), grab=lambda: stuck.wait(20)))
        began = time.monotonic()
        source.read(100.0)
        source.close()
        self.assertLess(time.monotonic() - began, 2.0)


class ScreenWatchTest(unittest.TestCase):
    """찍던 창의 상태를 바뀔 때만 알린다 (창 없이)."""

    def told(self, *seen):
        """차례로 본 (gone, hidden)에 녹화 도구가 낸 @screen의 상태들"""
        recorder, said = module("scribe_record"), []
        watch = recorder.ScreenWatch()
        with mock.patch.object(recorder, "say", said.append):
            for gone, hidden in seen:
                watch.look(mock.Mock(gone=gone, hidden=hidden))
        machine = [json.loads(line.split(" ", 1)[1])["state"] for line in said if line.startswith("@screen ")]
        self.assertEqual(len(said), 2 * len(machine))   # 사람이 읽는 줄과 하나씩
        return machine

    ON, HIDDEN, GONE = (False, False), (False, True), (True, False)

    def test_a_window_that_stays_in_sight_says_nothing(self):
        self.assertEqual(self.told(self.ON, self.ON), [])

    def test_minimizing_and_bringing_back_are_each_said_once(self):
        self.assertEqual(self.told(self.ON, self.HIDDEN, self.HIDDEN, self.ON, self.ON, self.HIDDEN), ["hidden", "on", "hidden"])

    def test_a_window_already_minimized_at_the_start_is_said(self):
        self.assertEqual(self.told(self.HIDDEN), ["hidden"])

    def test_after_closing_nothing_more_is_said(self):
        self.assertEqual(self.told(self.HIDDEN, self.GONE, self.GONE, self.ON), ["hidden", "gone"])


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class RealGrabTest(unittest.TestCase):
    """실제로 잡아 본다: 테스트가 띄운 작은 창(한 가지 색)과 주 모니터. 그림은 메모리에서만 보고 버린다."""

    def setUp(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("tkinter가 없다")
        self.screen = module("screen")
        try:
            self.root = tkinter.Tk()
        except tkinter.TclError as e:
            self.skipTest(f"창을 띄울 수 없다: {e}")
        self.addCleanup(self.root.destroy)
        self.root.title("scribe capture probe")
        self.root.geometry("400x300+200+150")
        self.root.configure(bg="#ff00ff")
        for _ in range(5):
            self.root.update()
            time.sleep(0.1)
        import ctypes
        self.hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

    def test_the_window_is_in_the_list_and_is_grabbed_by_itself(self):
        mine = [w for w in self.screen.windows() if w["id"] == self.hwnd]
        self.assertEqual([(w["title"], w["on_screen"]) for w in mine], [("scribe capture probe", True)])
        grabber = self.screen.Grabber(window=self.hwnd)
        self.addCleanup(grabber.close)
        width, height = grabber.size
        self.assertAlmostEqual(width, 400, delta=40)
        self.assertGreater(height, 300)   # 제목 줄까지
        got = grabber.grab()
        self.assertEqual(got.shape, (height, width, 4))
        self.assertEqual(got[height - 100, width // 2, :3].tolist(), [255, 0, 255])   # BGR

    def test_a_minimized_window_gets_all_the_room_it_may_need(self):
        """최대화한 창을 최소화하면 보통 크기만 알 수 있다. 그 크기로 시작하면, 되돌린 큰 창이 끝까지 작게 줄어 담겼다"""
        import ctypes
        from ctypes import wintypes
        self.root.state("zoomed")
        self.root.update()
        self.root.iconify()
        self.root.update()
        work = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)   # SPI_GETWORKAREA: 주 모니터
        grabber = self.screen.Grabber(window=self.hwnd)
        self.addCleanup(grabber.close)
        self.assertEqual(grabber.size, (work.right - work.left, work.bottom - work.top))

    def test_what_is_behind_a_window_that_just_closed_is_not_recorded(self):
        """그림을 잡는 사이에 창이 닫히면 그 자리의 화면(뒤에 있던 것)이 마지막 그림으로 굳었다"""
        grabber = self.screen.Grabber(window=self.hwnd)
        self.addCleanup(grabber.close)
        before = grabber.grab()
        with mock.patch.object(self.screen.user32, "IsWindow", side_effect=[1, 0]), \
                mock.patch.object(self.screen.user32, "PrintWindow", return_value=0):
            self.assertIs(grabber.grab(), before)
        self.assertTrue(grabber.gone)

    def test_the_main_screen_is_grabbed_whole(self):
        main = [d for d in self.screen.displays() if d["main"]][0]
        grabber = self.screen.Grabber()
        self.addCleanup(grabber.close)
        self.assertEqual(grabber.size, (main["width"], main["height"]))
        self.assertEqual(grabber.grab().shape, (main["height"], main["width"], 4))

    def test_what_is_not_there_is_not_found(self):
        for target in ({"display": 1}, {"window": 1}):
            with self.assertRaises(self.screen.NotFound):
                self.screen.Grabber(**target)


PROBE_WINDOW = """
import ctypes, sys, tkinter
root = tkinter.Tk()
root.title("scribe close probe")
root.geometry("320x200+240+180")
root.configure(bg="#00ff00")
root.update()
print(ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id(), flush=True)
def wait():
    line = sys.stdin.readline()   # 아무 줄이나 오면 창을 닫고 끝난다(찍던 앱이 끝난 것처럼)
    root.after(0, root.destroy)
import threading
threading.Thread(target=wait, daemon=True).start()
root.mainloop()
"""


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class WindowGoneTest(RecorderCase):
    """찍던 창이 닫히면 @screen {"state": "gone"}을 한 번만 내고, 녹화는 스스로 끝내지 않는다(끝낼지는 서버가 정한다).
    실제 창 하나(시험이 띄운 단색 창)와 실제 PC 소리로 녹화한다."""

    def test_a_closed_window_is_said_once_and_the_recording_goes_on(self):
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter가 없다")
        probe = subprocess.Popen([sys.executable, "-c", PROBE_WINDOW], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(lambda: (probe.kill(), probe.wait(), probe.stdin.close(), probe.stdout.close()))
        hwnd = probe.stdout.readline().strip()
        if not hwnd.isdigit():
            self.skipTest("창을 띄울 수 없다")
        proc = self.popen("--out", self.out, "--video", "--window", hwnd, "--no-mic", "--stop-on-eof", stdin=subprocess.PIPE)
        lines = Lines(proc)
        lines.until(lambda l: "[녹화 중]" in l)
        time.sleep(1.5)
        self.assertEqual([l for l in lines.got if l.startswith("@screen")], [])
        probe.stdin.write("close\n")
        probe.stdin.flush()
        probe.wait(10)
        self.assertEqual(lines.until(lambda l: l.startswith("@screen")), '@screen {"state": "gone"}')
        time.sleep(2.0)   # 한 번만 낸다: 그 뒤의 그림에서도 다시 내지 않는다
        while True:
            try:
                lines.got.append(lines.queue.get_nowait())
            except queue.Empty:
                break
        self.assertEqual(sum(1 for l in lines.got if l.startswith("@screen")), 1)
        self.assertIsNone(proc.poll(), "창이 닫혔다고 녹화 도구가 스스로 끝냈다")
        proc.stdin.close()   # 서버가 끝내는 것처럼
        self.assertEqual(proc.wait(20), 0, proc.stderr.read())
        name, _, _, times, _ = video_frames(self.out)
        self.assertEqual(name, "h264")
        self.assertGreater(times[-1], 3.0)   # 창이 닫힌 뒤에도 마지막 그림으로 이어 갔다


    def test_minimizing_is_said_and_closing_is_still_said_when_the_start_had_something_to_say(self):
        """고른 스피커가 없어 안내가 나온 녹화에서는 창이 닫혀도 알리지 않던 버그가 있었다"""
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter가 없다")
        probe = subprocess.Popen([sys.executable, "-c", PROBE_WINDOW], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(lambda: (probe.kill(), probe.wait(), probe.stdin.close(), probe.stdout.close()))
        hwnd = probe.stdout.readline().strip()
        if not hwnd.isdigit():
            self.skipTest("창을 띄울 수 없다")
        show = module("screen").user32.ShowWindowAsync
        proc = self.popen("--out", self.out, "--video", "--window", hwnd, "--no-mic", "--output-device", "없는 기기", "--stop-on-eof", stdin=subprocess.PIPE)
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("[PC 소리] 선택한 스피커가 없어"))
        lines.until(lambda l: "[녹화 중]" in l)
        time.sleep(0.6)
        for command, state in ((6, "hidden"), (9, "on")):   # SW_MINIMIZE, SW_RESTORE
            show(int(hwnd), command)
            self.assertEqual(json.loads(lines.until(lambda l: l.startswith("@screen")).split(" ", 1)[1]), {"state": state})
        probe.stdin.write("close\n")
        probe.stdin.flush()
        probe.wait(10)
        self.assertEqual(json.loads(lines.until(lambda l: l.startswith("@screen")).split(" ", 1)[1]), {"state": "gone"})
        self.assertIsNone(proc.poll())
        proc.stdin.close()
        self.assertEqual(proc.wait(20), 0, proc.stderr.read())


# --- 녹음 중 끄고 켜기, 마이크 기기, 대상 깜빡이기 (Mac의 test_recorder_mac.py와 같은 이름) ---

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


def mic_full(line):
    return json.loads(line.split(" ", 1)[1])


def mic_said(line):
    """@mic 줄의 처음 네 값 (상태, 기기 이름, 다른 기본 입력, 나중에 꽂힌 기기)"""
    said = mic_full(line)
    return {key: said.get(key) for key in ("state", "name", "default", "available")}


def is_inputs(line):
    return line.startswith("@inputs ")


def tell(proc, line):
    proc.stdin.write(line + "\n")
    proc.stdin.flush()


def track_seconds(path):
    """소리 트랙마다 풀어 낸 소리의 길이(초)"""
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


class ListeningCase(RecorderCase):
    def live(self, *extra):
        proc = self.popen("--selftest", self.out, "--until-signal", "--stop-on-eof", "--levels", *extra, stdin=subprocess.PIPE)
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("[녹화 중]"))
        return proc, lines

    def finish(self, proc, lines):
        proc.stdin.close()
        lines.until(lambda l: l.startswith("[녹화 끝]"), seconds=20)
        self.assertEqual(proc.wait(timeout=20), 0, lines.got)

    def inputs(self, found, default):
        """시험용 기기 목록 파일을 (다시) 쓴다. 녹화 도구가 반쯤 쓴 파일을 읽지 않게 통째로 바꿔 넣는다"""
        f, part = self.tmp / "inputs.json", self.tmp / "inputs.part"
        part.write_text(json.dumps({"inputs": found, "default": default}), encoding="utf-8")
        for _ in range(50):   # 녹화 도구가 마침 읽고 있으면 Windows는 바꿔 넣기를 잠깐 막는다
            try:
                part.replace(f)
                break
            except PermissionError:
                time.sleep(0.02)
        else:
            part.replace(f)
        return f

    def permissions(self, *extra):
        done = self.run_tool("--permissions", *extra)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(p.split("=", 1) for p in done.stdout.split())


class MuteTest(ListeningCase):
    def test_without_commands_to_listen_for_it_offers_no_mute(self):
        proc, _ = self.start("--levels")
        time.sleep(1.2)
        out, _ = self.stop(proc)
        self.assertNotIn("@mute", out)

    def test_each_track_can_be_turned_off_and_on_while_recording(self):
        # 끈 동안은 무음을 쓴다: 트랙이 끊기지 않아 두 트랙의 시각이 그대로 맞고, 그동안의 소리는 파일에 남지 않는다
        proc, lines = self.live()
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": False})
        time.sleep(1.2)
        tell(proc, "mute mic")
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": True})
        off = len(lines.got) - 1
        time.sleep(3.2)
        tell(proc, "unmute mic")
        self.assertEqual(muted(lines.until(lambda l: l.startswith("@mute "))), {"system": False, "mic": False})
        on = len(lines.got) - 1
        time.sleep(2.4)
        self.finish(proc, lines)
        while_off = [l["mic"] for l in lines.levels(off)[1:3]]   # 끈 다음 1초는 반쯤 섞여 있을 수 있다
        self.assertTrue(while_off and all(db < -100 for db in while_off), lines.got)
        self.assertAlmostEqual(lines.levels(on)[-1]["mic"], -10.5, delta=0.6)   # 켠 뒤에는 다시 들린다
        mic = loudness(self.out, 1)
        quiet, at = quiet_stretch(mic)
        self.assertGreaterEqual(quiet, 4, mic)   # 2초가 넘게 무음인 곳이 있다
        self.assertTrue(any(v > 0.1 for v in mic[:at]) and any(v > 0.1 for v in mic[at + quiet:]), mic)   # 끄기 전과 켠 뒤는 들린다
        system, mic_seconds = track_seconds(self.out)
        self.assertAlmostEqual(mic_seconds, system, delta=0.3)   # 끈 동안도 트랙은 이어진다

    def test_turning_off_a_track_that_is_not_recorded_changes_nothing(self):
        proc = self.popen("--selftest", self.out, "--until-signal", "--stop-on-eof", "--no-mic", stdin=subprocess.PIPE)
        lines = Lines(proc)
        lines.until(lambda l: l.startswith("@mute "))
        for command in ("mute mic", "louder please", "mute system"):
            proc.stdin.write(command + "\n")
        proc.stdin.flush()
        answers = [muted(lines.until(lambda l: l.startswith("@mute "))) for _ in range(3)]
        self.assertEqual(answers, [{"system": False, "mic": False}, {"system": False, "mic": False}, {"system": True, "mic": False}])
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=20), 0)


class MicInputTest(ListeningCase):
    def test_the_input_list_names_each_device_and_the_default_without_listening(self):
        done = self.run_tool("--inputs")
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(set(got), {"inputs", "default"})
        for x in got["inputs"]:
            self.assertEqual(set(x), {"id", "name", "virtual"}, x)
            self.assertTrue(x["id"] and isinstance(x["name"], str) and isinstance(x["virtual"], bool), x)
        self.assertTrue(got["default"] is None or got["default"] in [x["id"] for x in got["inputs"]], got)

    def test_the_input_list_can_be_read_from_a_file_for_tests(self):
        f = self.inputs([USB, {**TEAMS, "rate": 16000}], "teams-1")
        done = self.run_tool("--inputs", "--inputs-file", f)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"inputs": [USB, TEAMS], "default": "teams-1"})
        f = self.inputs([USB], "nowhere")   # 목록에 없는 기본 입력은 없는 것으로 본다
        self.assertEqual(json.loads(self.run_tool("--inputs", "--inputs-file", f).stdout), {"inputs": [USB], "default": None})

    def test_without_any_input_device_the_microphone_reads_as_no_device(self):
        one = self.permissions("--inputs-file", self.inputs([USB], "usb-1"))
        self.assertIn(one["mic"], ("granted", "denied"))
        none = self.permissions("--inputs-file", self.inputs([], None))
        self.assertEqual(none["mic"], "denied" if one["mic"] == "denied" else "nodevice")
        self.assertEqual(none["screen"], one["screen"])

    def test_an_unplugged_microphone_is_filled_with_silence_and_picked_up_again(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB], "usb-1"))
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
        proc, lines = self.live("--inputs-file", self.inputs([USB, TEAMS], "teams-1"), "--mic-device", "usb-1")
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
        proc, lines = self.live("--inputs-file", self.inputs([TEAMS, USB], "usb-1"), "--mic-device", "unplugged-1")
        self.assertEqual(mic_said(lines.until(is_mic))["name"], "USB 마이크")
        time.sleep(1.0)
        self.finish(proc, lines)

    def test_without_any_input_device_it_records_the_computer_audio_alone(self):
        proc, lines = self.live("--inputs-file", self.inputs([], None))
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "none", "name": None, "default": None, "available": None})
        time.sleep(1.2)
        self.inputs([USB], "usb-1")   # 녹화 중에 꽂아도 이 녹화에는 더할 수 없다: 알리기만 한다
        self.assertEqual(mic_said(lines.until(is_mic)), {"state": "none", "name": None, "default": None, "available": "USB 마이크"})
        time.sleep(0.8)
        self.finish(proc, lines)
        self.assertEqual(audio_tracks(self.out)[0], 1)

    def test_a_microphone_that_comes_back_in_another_format_is_converted(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB], "usb-1"))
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
        self.finish(proc, lines)
        self.assertFalse(any(is_mic(l) and mic_said(l)["state"] == "changed" for l in lines.got), lines.got)
        self.assertAlmostEqual(lines.levels(back)[-1]["mic"], -10.5, delta=0.6)
        system, mic = track_seconds(self.out)
        self.assertAlmostEqual(mic, system, delta=0.3)
        tops = loudness(self.out, 1)
        self.assertTrue(any(v > 0.1 for v in tops[:3]) and any(v > 0.1 for v in tops[-4:]), tops)

    def test_the_microphone_can_be_switched_while_recording(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB, OTHER], "usb-1"))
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
        self.assertAlmostEqual(mic, system, delta=0.3)
        tops = loudness(self.out, 1)
        self.assertTrue(all(v > 0.1 for v in tops[2:-1]), tops)   # 바꾸는 동안 0.5초가 넘는 무음이 없다

    def test_a_switch_that_fails_keeps_the_microphone_it_had(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB, BROKEN], "usb-1"))
        lines.until(is_mic)
        time.sleep(1.0)
        tell(proc, "mic bad-1")
        now = mic_full(lines.until(is_mic))
        self.assertEqual((now["state"], now["name"], now["id"]), ("on", "USB 마이크", "usb-1"))
        self.assertTrue(now["error"])
        after = len(lines.got) - 1
        time.sleep(1.5)
        self.finish(proc, lines)
        self.assertAlmostEqual(lines.levels(after)[-1]["mic"], -10.5, delta=0.6)

    def test_a_device_that_is_not_there_cannot_be_chosen(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB], "usb-1"))
        lines.until(is_mic)
        tell(proc, "mic nope")
        now = mic_full(lines.until(is_mic))
        self.assertEqual((now["state"], now["id"], now["error"]), ("on", "usb-1", "그 기기를 찾지 못했습니다(빠졌을 수 있습니다)."))
        tell(proc, "mic usb-1")   # 지금 기기를 다시 고르면 그대로, 앞의 실패도 지운다
        self.assertNotIn("error", mic_full(lines.until(is_mic)))
        time.sleep(1.0)
        self.finish(proc, lines)

    def test_an_id_with_spaces_is_read_whole(self):
        spaced = {"id": "Line In (USB Audio) 2", "name": "라인 입력", "virtual": False}
        proc, lines = self.live("--inputs-file", self.inputs([USB, spaced], "usb-1"))
        lines.until(is_mic)
        tell(proc, "mic Line In (USB Audio) 2")
        self.assertEqual(mic_full(lines.until(is_mic))["id"], "Line In (USB Audio) 2")
        time.sleep(0.8)
        self.finish(proc, lines)

    def test_a_recording_started_without_a_microphone_cannot_take_one(self):
        proc, lines = self.live("--inputs-file", self.inputs([], None))
        lines.until(is_mic)
        self.inputs([USB], "usb-1")
        tell(proc, "mic usb-1")
        now = mic_full(lines.until(lambda l: is_mic(l) and "error" in mic_full(l)))
        self.assertEqual((now["state"], now["error"]), ("none", "마이크 없이 시작한 녹화에는 마이크를 더할 수 없습니다."))
        time.sleep(0.8)
        self.finish(proc, lines)

    def test_a_muted_microphone_stays_muted_on_the_new_device(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB, OTHER], "usb-1"))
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
        proc, lines = self.live("--inputs-file", self.inputs([USB, loud, {**TEAMS, "heard": -5}], "usb-1"))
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
        proc, lines = self.live("--inputs-file", self.inputs([USB, {**OTHER, "heard": -20}], "usb-1"), "--no-mic")
        time.sleep(2.2)
        self.finish(proc, lines)
        self.assertTrue(lines.levels(0) and all("others" not in l for l in lines.levels(0)), lines.got)

    def test_the_device_list_is_told_again_when_it_changes(self):
        proc, lines = self.live("--inputs-file", self.inputs([USB], "usb-1"))
        lines.until(is_mic)
        self.assertEqual([x["id"] for x in mic_full(lines.until(is_inputs))["inputs"]], ["usb-1"])
        time.sleep(1.2)
        self.inputs([USB, TEAMS], "usb-1")
        listed = mic_full(lines.until(is_inputs))
        self.assertEqual([(x["id"], x["virtual"]) for x in listed["inputs"]], [("usb-1", False), ("teams-1", True)])
        self.finish(proc, lines)


def said(line):
    return json.loads(line.split(" ", 1)[1])


class ListenTest(ListeningCase):
    """녹화 전 소리 확인(--listen): 파일을 만들지 않고 0.2초마다 크기를 내며, 시험 소리와 녹음해 들어 보기를 한다.
    --dry-run은 실제 장치를 열지 않는다: 마이크는 880Hz, 스피커의 소리(loopback)는 낸 소리만 들린다."""

    def listen(self, *extra):
        proc = self.popen("--listen", "--dry-run", *extra, stdin=subprocess.PIPE)
        lines = Lines(proc)
        first = lines.until(lambda l: l.startswith("@listen "))
        return proc, lines, said(first)

    def end(self, proc, lines):
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=10), 0, lines.got)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name != "inputs.json"], [], "듣기는 파일을 만들지 않는다")

    def test_the_output_list_is_in_the_agreed_shape(self):
        done = self.run_tool("--outputs")
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(set(got), {"outputs", "default", "listen"})
        self.assertIs(got["listen"], True)
        for x in got["outputs"]:
            self.assertEqual(set(x), {"id", "name"})
        self.assertTrue(got["default"] is None or any(x["id"] == got["default"] for x in got["outputs"]))

    def test_it_tells_what_it_listens_to_and_reports_levels_five_times_a_second(self):
        proc, lines, devices = self.listen()
        self.assertEqual(devices, {"mic": "자체 시험 마이크", "system": "자체 시험 스피커"})
        start = len(lines.got) - 1
        for _ in range(6):
            lines.until(lambda l: l.startswith("@level "))
        levels = lines.levels(start)
        self.assertEqual([round(x["t"], 1) for x in levels[:6]], [0.2, 0.4, 0.6, 0.8, 1.0, 1.2])
        self.assertTrue(all(x["mic"] > -20 for x in levels[1:6]), levels)        # 말하는 마이크
        self.assertTrue(all(x["system"] == -120 for x in levels[:6]), levels)    # 아무 소리도 내지 않은 스피커
        self.end(proc, lines)

    def test_without_a_microphone_only_the_speaker_is_measured(self):
        proc, lines, devices = self.listen("--no-mic")
        self.assertIsNone(devices["mic"])
        start = len(lines.got) - 1
        lines.until(lambda l: l.startswith("@level "))
        lines.until(lambda l: l.startswith("@level "))
        self.assertTrue(all(x["mic"] is None for x in lines.levels(start)))
        tell(proc, "keep")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "done", "error": "마이크가 없습니다."})
        self.end(proc, lines)

    def test_the_test_sound_is_played_and_heard_on_the_speaker(self):
        proc, lines, _ = self.listen()
        tell(proc, "tone")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "tone"})
        at = len(lines.got) - 1
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "done"})
        self.assertTrue(any(x["system"] > -30 for x in lines.levels(at)), lines.got)
        self.end(proc, lines)

    def test_the_microphone_is_recorded_and_played_back_on_the_speaker(self):
        proc, lines, _ = self.listen("--keep-seconds", "1")
        tell(proc, "keep")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "keep"})
        tell(proc, "tone")
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "))), {"state": "keep", "error": "이미 하는 중입니다."})
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "playing"})
        at = len(lines.got) - 1
        self.assertEqual(said(lines.until(lambda l: l.startswith("@play "), seconds=5)), {"state": "done"})
        self.assertTrue(any(x["system"] > -30 for x in lines.levels(at)), lines.got)   # 녹음한 마이크 소리가 스피커로 나왔다
        self.end(proc, lines)

    def test_the_chosen_microphone_and_speaker_are_used(self):
        found = self.inputs([USB, {**USB, "id": "usb-9", "name": "고른 마이크"}], "usb-1")
        proc, lines, devices = self.listen("--inputs-file", found, "--mic-device", "usb-9", "--output-device", "speaker-2")
        self.assertEqual(devices, {"mic": "고른 마이크", "system": "자체 시험 스피커 speaker-2"})
        self.end(proc, lines)

    def test_listening_needs_nothing_else(self):
        for extra in (["--out", self.out], ["--keep-seconds", "x"], ["--video"]):
            done = self.run_tool("--listen", "--dry-run", *extra)
            self.assertEqual(done.returncode, 64, (extra, done.stdout, done.stderr))


class OutputChoiceTest(unittest.TestCase):
    """녹화할 때 PC 소리를 잡을 출력 기기 (--output-device)"""

    def setUp(self):
        self.rec = module("scribe_record")

    def test_the_chosen_speaker_is_used_and_a_missing_one_falls_back_to_the_default(self):
        listing = {"outputs": [{"id": "a", "name": "스피커"}, {"id": "b", "name": "헤드폰"}], "default": "a"}
        self.assertEqual(self.rec.pick_output(listing, "b"), ("b", None))
        self.assertEqual(self.rec.pick_output(listing, None), (None, None))
        device, note = self.rec.pick_output(listing, "gone")
        self.assertIsNone(device)
        self.assertEqual(note, "[PC 소리] 선택한 스피커가 없어 기본 스피커의 소리를 녹음합니다.")


class FlashTest(RecorderCase):
    def flash(self, *what):
        return self.run_tool("--flash", *what, "--dry-run")

    def test_the_flash_for_the_main_display_covers_it(self):
        # --dry-run은 그리지 않고 테두리를 그릴 자리만 낸다 (Windows의 화면 좌표: 주 모니터의 왼쪽 위가 0)
        done = self.flash("display")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        line = next(l for l in done.stdout.splitlines() if l.startswith("@flash "))
        main = [d for d in json.loads(self.run_tool("--targets").stdout)["displays"] if d["main"]][0]
        self.assertEqual(json.loads(line.split(" ", 1)[1]), [[0, 0, main["width"], main["height"]]])
        again = self.flash("display", str(main["id"]))
        self.assertEqual(again.stdout, done.stdout)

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


@unittest.skipUnless(WINDOWS, "Windows의 녹화 도구")
class RealFlashTest(unittest.TestCase):
    """테스트가 띄운 작은 창의 둘레를 깜빡여 본다 (아주 짧게)."""

    def setUp(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("tkinter가 없다")
        self.screen = module("screen")
        try:
            self.root = tkinter.Tk()
        except tkinter.TclError as e:
            self.skipTest(f"창을 띄울 수 없다: {e}")
        self.addCleanup(self.root.destroy)
        self.root.title("scribe flash probe")
        self.root.geometry("320x200+260+180")
        for _ in range(5):
            self.root.update()
            time.sleep(0.1)
        import ctypes
        self.hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

    def test_the_window_is_flashed_where_it_is_seen(self):
        frames = self.screen.flash_frames("window", str(self.hwnd))
        r = self.screen._bounds(self.hwnd)
        self.assertEqual(frames, [(r.left, r.top, r.right - r.left, r.bottom - r.top)])
        apps = self.screen.flash_frames("app", [w for w in self.screen.windows() if w["id"] == self.hwnd][0]["bundle"])
        self.assertIn(frames[0], apps)

    def test_the_border_does_not_take_the_focus_or_the_mouse_and_stays_out_of_captures(self):
        import ctypes
        user32 = ctypes.windll.user32
        seen = {}

        def look(hwnds):
            for h in hwnds:
                style = user32.GetWindowLongPtrW(ctypes.c_void_p(h), -20)
                affinity = ctypes.c_uint32()
                user32.GetWindowDisplayAffinity(ctypes.c_void_p(h), ctypes.byref(affinity))
                seen[h] = (bool(style & 0x08000000), bool(style & 0x20), bool(style & 0x80), bool(style & 0x8), affinity.value)
            seen["front"] = user32.GetForegroundWindow()

        before = user32.GetForegroundWindow()
        self.screen.draw(self.screen.flash_frames("window", str(self.hwnd)), steps=2, every=0.05, on_show=look)
        borders = [v for k, v in seen.items() if k != "front"]
        self.assertEqual(len(borders), 1)
        noactivate, transparent, tool, topmost, affinity = borders[0]
        self.assertTrue(noactivate and transparent and tool and topmost)
        self.assertIn(affinity, (0x11, 0))   # 0x11: 캡처에서 빠진다 (그 기능이 없는 Windows면 0)
        self.assertEqual(seen["front"], before)   # 앞에 있던 창이 그대로 앞에 있다

    def test_a_minimized_window_is_not_flashed(self):
        self.root.iconify()
        for _ in range(5):
            self.root.update()
            time.sleep(0.1)
        self.assertEqual(self.screen.flash_frames("window", str(self.hwnd)), [])


if __name__ == "__main__":
    unittest.main()
