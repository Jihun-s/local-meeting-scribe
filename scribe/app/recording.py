# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""화면에서 하는 녹화: 녹화 실행 파일을 띄우고, 1초마다 내는 소리 크기를 읽고, 멈추라고 하면 파일을 마무리하게 한다.

실행 파일과는 표준 입력으로 이어져 있다. 입력을 닫으면(멈출 때, 또는 앱이 죽어서) 실행 파일이 파일을 마무리하고 끝낸다.
녹음 중에는 그 입력의 줄(`mute mic` 등)로 트랙을 끄고 켠다. 실행 파일이 `@mute` 줄로 답한 뒤에만 바뀐 것으로 본다.
한 번에 하나만 녹화한다. 상태는 메모리에만 둔다.
"""
import collections
import json
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import record
import words

SILENT_DB = -60.0   # 가장 큰 소리가 이보다 작은 1초는 소리가 없는 것으로 센다
SCREEN_GRACE = 30.0  # 찍던 창(앱)이 닫힌 뒤 이만큼 지나면 녹화를 끝내 저장한다(그 사이 「계속 녹음」을 고르면 소리만 계속)
STOP_WAIT = 25.0    # 멈추라고 한 뒤 이만큼 기다려도 안 끝나면 강제로 끝낸다
MUTE_WAIT = 2.0     # 끄고 켜라고 한 뒤 실행 파일의 답을 이만큼 기다린다
MIC_WAIT = 8.0      # 마이크를 바꾸라고 한 뒤 답을 이만큼 기다린다(새 기기를 띄우는 데 1~2초 걸린다)
LOUDER_DB = 12.0    # 다른 마이크가 고른 마이크보다 이만큼 넘게 크고
LOUDER_MIN = -40.0  # 이보다 크게, 3초 가운데 2초 넘게 들리면 알린다
TRACKS = ("system", "mic")
# 녹화 도구(recorder/mac/main.swift)가 마이크를 못 바꿨을 때 @mic의 error로 보내는 까닭. 화면 언어로 옮기려고 여기에도 적는다(said_*.py).
# 그 밖의 까닭(macOS가 준 글)은 그대로 보인다.
RECORDER_REASONS = (
    "마이크 없이 시작한 녹화에는 마이크를 더할 수 없습니다.",
    "다른 기기로 바꾸는 중입니다.",
    "그 기기를 찾지 못했습니다(빠졌을 수 있습니다).",
)
# 녹화 전 소리 확인(--listen)에서 녹화 도구가 @play의 error로 보내는 까닭. 화면 언어로 옮기려고 여기에도 적는다(said_*.py)
LISTEN_REASONS = (
    "이미 하는 중입니다.",
    "마이크가 없습니다.",
)
LISTEN_IDLE = 3.0   # 화면이 이만큼 상태를 묻지 않으면 듣기를 끝낸다(화면을 닫거나 다른 데로 갔다)
LISTEN_TESTS = ("tone", "keep")
TAIL = 12


class Refused(Exception):
    """할 수 없는 요청. 글은 화면에 그대로 보여 준다."""


class Recording:
    def __init__(self, on_done=lambda path, ok, options: None, now=datetime.now):
        self._lock = threading.Lock()
        self._answered = threading.Condition(self._lock)   # 실행 파일이 끄고 켜기에 답했다
        self._say = threading.Lock()   # 실행 파일의 입력에 한 번에 한 줄씩
        self._on_done = on_done
        self._now = now
        self._proc = None
        self._thread = None
        self._state = "idle"       # idle | starting | recording | stopping
        self._info = {}            # 지금 녹화의 file, video, mic
        self._path = None
        self._started = None
        self._levels = {}
        self._quiet = {"system": 0, "mic": 0}
        self._input = None         # 녹음하는 마이크 기기의 상태(@mic). 녹화 도구가 알려 오기 전에는 None
        self._inputs = None        # 녹음 중에 고를 수 있는 기기 목록(@inputs)
        self._mic_told = 0         # @mic 줄을 받은 횟수(바꾸라고 한 뒤의 답을 기다린다)
        self._louder = collections.deque(maxlen=3)   # 1초마다: 뚜렷이 크게 들린 다른 마이크의 ID(없으면 None)
        self._muted = None         # 끈 트랙 {"system": bool, "mic": bool}. 실행 파일이 할 수 있다고 알려 오기 전에는 None
        self._screen = None        # 찍던 창(앱)이 닫혔다(@screen gone): {"since": 그때, "keep": 계속 녹음을 골랐는가}
        self._hidden = False       # 찍던 창이 최소화돼 그림이 멈춰 있다(@screen hidden · on)
        self._ended = None         # 사람이 아니라 서버가 끝냈으면 그 까닭(screen)
        self.last = None           # 끝난 마지막 녹화: ok, file, message (+ 앱이 더하는 meeting, then)

    def status(self):
        with self._lock:
            active = self._state != "idle"
            return {"state": self._state, **(self._info if active else {"file": None, "video": False, "mic": False}),
                    "seconds": round(time.monotonic() - self._started, 1) if active and self._started else 0,
                    "levels": dict(self._levels) if active else {}, "quiet": dict(self._quiet) if active else {"system": 0, "mic": 0},
                    "muted": dict(self._muted) if active and self._muted is not None else None,
                    "input": self._input_status() if active and self._input else None,
                    "screen": self._screen_status() if active else None,
                    "last": dict(self.last) if self.last else None}

    def start(self, folder, args=(), mic=True, name=None, options=None, mic_device=None, output_device=None, own=False):
        """녹화를 시작한다 → 상태. args는 화면·소리 대상(targets.arguments). own: 폴더 안에 회의별 폴더를 만든다. 이미 녹화 중이거나 실행 파일이 없으면 Refused"""
        if not record.available():
            raise Refused(f"녹화 실행 파일이 없습니다. {words.reinstall()}")
        with self._lock:
            if self._state != "idle":
                raise Refused("이미 녹화 중입니다.")
            now = self._now()
            path, root = record.path(now, name=name, configured=folder, own=own), record.path(now, configured=folder).parent
            if path.exists():
                raise Refused(f"같은 이름의 녹화가 이미 있습니다: {path.name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            argv = record.command("--out", path, "--levels", "--stop-on-eof", *args) + (
                (["--mic-device", mic_device] if mic_device else []) if mic else ["--no-mic"]) + (
                ["--output-device", output_device] if output_device else [])
            try:
                proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding="utf-8", errors="replace")
            except OSError as e:
                record.drop_empty(path.parent, root)
                raise Refused(f"녹화 실행 파일을 시작하지 못했습니다: {e}") from None
            self._proc, self._path, self._state = proc, path, "starting"
            self._info = {"file": path.name, "video": "--video" in args, "mic": bool(mic)}
            self._started, self._levels, self._quiet, self._muted = time.monotonic(), {}, {"system": 0, "mic": 0}, None
            self._input, self._inputs = None, None
            self._screen, self._hidden, self._ended = None, False, None
            self._louder.clear()
            self._input = None
            self._thread = threading.Thread(target=self._watch, args=(proc, path, root, dict(options or {})), daemon=True)
            self._thread.start()
        return self.status()

    def stop(self):
        """멈추라고 한다 → 상태. 파일을 마무리하는 동안은 stopping이고, 끝나면 idle이 된다."""
        with self._lock:
            proc = self._proc
            if proc is None or self._state == "idle":
                return self._unlocked_status()
            self._state = "stopping"
        try:
            proc.stdin.close()   # 실행 파일은 입력이 닫히면 파일을 마무리하고 끝낸다
        except OSError:
            pass
        late = threading.Timer(STOP_WAIT, lambda: proc.poll() is None and proc.terminate())
        late.daemon = True   # 앱을 끝낼 때 이 타이머가 다 될 때까지 기다리지 않게
        late.start()
        return self.status()

    def keep_going(self):
        """찍던 창이 닫혔어도 끝내지 않고 소리를 계속 녹음한다 → 상태. 닫힌 창이 없으면 Refused"""
        with self._lock:
            if self._state != "recording" or self._screen is None:
                raise Refused("녹화하던 창이 닫히지 않았습니다.")
            self._screen["keep"] = True
        return self.status()

    def mute(self, track, off):
        """녹음 중에 PC 소리(system)나 마이크(mic)를 끄거나(off=True) 켠다 → 상태. 끈 동안 그 트랙에는 무음이 들어간다.
        실행 파일이 답한 뒤에야 바뀐 것으로 본다: 끈 줄 알았는데 녹음되는 일이 없게. 할 수 없으면 Refused"""
        if track not in TRACKS:
            raise Refused("끄거나 켤 소리를 읽지 못했습니다.")
        with self._lock:
            proc = self._proc
            if proc is None or self._state != "recording":
                raise Refused("녹음하는 동안에만 끄고 켤 수 있습니다.")
            if self._muted is None:
                raise Refused("이 녹화 도구는 녹음 중에 소리를 끄고 켜지 못합니다.")
            if track == "mic" and not self._info.get("mic"):
                raise Refused("마이크 없이 녹음하고 있습니다.")
            already = self._muted[track] == off
        if already:
            return self.status()
        try:
            with self._say:
                proc.stdin.write(f"{'mute' if off else 'unmute'} {track}\n")
                proc.stdin.flush()
        except (OSError, ValueError):
            raise Refused("녹화 도구에 전달하지 못했습니다. 녹음은 그대로 진행 중입니다.") from None
        with self._answered:
            self._answered.wait_for(lambda: self._muted is None or self._muted[track] == off or self._proc is not proc, timeout=MUTE_WAIT)
            done = self._proc is proc and self._muted is not None and self._muted[track] == off
        if not done:
            raise Refused("녹화 도구가 응답하지 않았습니다. 지금도 그대로 녹음하고 있을 수 있습니다.")
        return self.status()

    def switch_mic(self, device):
        """녹음 중에 마이크를 그 기기로 바꾼다 → 상태. 녹화 도구가 새 기기를 띄운 뒤에야 바뀐 것으로 본다.
        못 바꾸면 녹화 도구는 앞의 기기로 그대로 녹음하고, 여기서는 그 까닭으로 Refused"""
        if not record.device_ok(device):
            raise Refused("기기를 읽지 못했습니다.")
        with self._lock:
            proc = self._proc
            if proc is None or self._state != "recording":
                raise Refused("녹음하는 동안에만 마이크를 바꿀 수 있습니다.")
            if not self._info.get("mic"):
                raise Refused("마이크 없이 시작한 녹음에는 마이크를 추가할 수 없습니다.")
            if not (self._input and self._input.get("switch")):
                raise Refused("이 녹화 도구는 녹음 중에 마이크를 바꾸지 못합니다.")
            told = self._mic_told
        try:
            with self._say:
                proc.stdin.write(f"mic {device}\n")
                proc.stdin.flush()
        except (OSError, ValueError):
            raise Refused("녹화 도구에 전달하지 못했습니다. 녹음은 그대로 진행 중입니다.") from None
        answered = lambda: self._proc is not proc or (self._mic_told > told and (self._input.get("id") == device or self._input.get("error")))
        with self._answered:
            self._answered.wait_for(answered, timeout=MIC_WAIT)
            done = self._proc is proc and self._input is not None and self._input.get("id") == device and not self._input.get("error")
            why = self._input.get("error") if self._proc is proc and self._input and self._mic_told > told else None
        if not done:
            raise Refused(why or "녹화 도구가 응답하지 않았습니다. 이전 마이크로 계속 녹음하고 있을 수 있습니다.")
        return self.status()

    def _input_status(self):
        """상태의 input: 녹화 도구가 알려 온 기기 상태 + 고를 수 있는 기기 + 뚜렷이 크게 들리는 다른 마이크. 잠근 채로 부른다"""
        seen = collections.Counter(x for x in self._louder if x)
        louder = next((x for x, n in seen.most_common(1) if n >= 2), None)
        return {**self._input, "inputs": [dict(x) for x in self._inputs] if self._inputs is not None else None, "louder": louder}

    def close(self, wait=STOP_WAIT + 5):
        """앱을 끝낼 때: 녹화 중이면 마무리될 때까지 기다린다."""
        self.stop()
        thread = self._thread
        if thread is not None:
            thread.join(wait)

    # --- 안에서 ---

    def _unlocked_status(self):
        return {"state": self._state, "file": None, "video": False, "mic": False, "seconds": 0, "levels": {},
                "quiet": {"system": 0, "mic": 0}, "muted": None, "last": dict(self.last) if self.last else None}

    def _screen_status(self):
        """잠근 채로 부른다. hidden: 최소화돼 그림이 멈춰 있다 · gone: 닫혔다. left: 저절로 끝나기까지 남은 초(계속 녹음을 골랐으면 None)"""
        if self._screen is None:
            return {"state": "hidden"} if self._hidden else None
        left = None if self._screen["keep"] else round(max(0.0, SCREEN_GRACE - (time.monotonic() - self._screen["since"])), 1)
        return {"state": "gone", "keep": self._screen["keep"], "left": left}

    def _told_screen(self, proc, line):
        """찍던 창(앱)이 닫혔다(gone), 최소화됐다(hidden), 다시 보인다(on)는 녹화 도구의 @screen 줄. 화면 포함 녹화에서만 센다"""
        try:
            said = json.loads(line.split(" ", 1)[1])
        except (ValueError, IndexError):
            return
        state = said.get("state") if isinstance(said, dict) else None
        if state not in ("gone", "hidden", "on"):
            return
        with self._lock:
            if self._proc is not proc or not self._info.get("video") or self._screen is not None or self._state not in ("starting", "recording"):
                return
            if state != "gone":
                self._hidden = state == "hidden"
                return
            self._screen = {"since": time.monotonic(), "keep": False}
        timer = threading.Timer(SCREEN_GRACE, self._screen_ran_out, args=(proc,))
        timer.daemon = True
        timer.start()

    def _screen_ran_out(self, proc):
        with self._lock:
            if self._proc is not proc or self._screen is None or self._screen["keep"] or self._state != "recording":
                return
            self._ended = "screen"
        self.stop()

    def _heard(self, line):
        try:
            level = json.loads(line.split(" ", 1)[1])
        except (ValueError, IndexError):
            return
        if not isinstance(level, dict):
            return
        others = level.get("others")
        others = {k: v for k, v in others.items() if isinstance(k, str) and isinstance(v, (int, float))} if isinstance(others, dict) else None
        with self._lock:
            self._levels = {k: level.get(k) for k in ("t", "system", "mic")}
            if others is not None:
                self._levels["others"] = others
            self._louder.append(self._louder_one(level.get("mic"), others))
            for track in TRACKS:
                value = level.get(track)
                loud = isinstance(value, (int, float)) and value > SILENT_DB
                off = bool(self._muted and self._muted.get(track))   # 끈 트랙은 소리가 없는 것이 맞다: 경고하지 않는다
                self._quiet[track] = 0 if loud or off else self._quiet[track] + 1

    def _louder_one(self, mic, others):
        """이 1초에 고른 마이크보다 뚜렷이 크게 들린 다른 마이크. 마이크를 끈 동안에는 보지 않는다(일부러 끈 것이다). 잠근 채로 부른다"""
        if not others or (self._muted and self._muted.get("mic")):
            return None
        mine = mic if isinstance(mic, (int, float)) else -120.0
        device, db = max(others.items(), key=lambda kv: kv[1])
        return device if db > LOUDER_MIN and db > mine + LOUDER_DB else None

    def _told_inputs(self, line):
        """녹음 중에 고를 수 있는 기기 목록 (녹화 도구의 @inputs 줄)"""
        try:
            said = json.loads(line.split(" ", 1)[1])
        except (ValueError, IndexError):
            return
        rows = said.get("inputs") if isinstance(said, dict) else None
        if not isinstance(rows, list):
            return
        found = [{"id": r["id"], "name": r["name"], "virtual": r.get("virtual") is True} for r in rows
                 if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("name"), str)]
        with self._lock:
            self._inputs = found

    def _told_muted(self, line):
        try:
            said = json.loads(line.split(" ", 1)[1])
        except (ValueError, IndexError):
            return
        if not isinstance(said, dict):
            return
        with self._answered:
            self._muted = {track: said.get(track) is True for track in TRACKS}
            self._answered.notify_all()

    def _told_input(self, line):
        """녹음하는 마이크 기기의 상태 (녹화 도구의 @mic 줄): on · gone · none · changed · failed"""
        try:
            said = json.loads(line.split(" ", 1)[1])
        except (ValueError, IndexError):
            return
        if not isinstance(said, dict) or not isinstance(said.get("state"), str):
            return
        text = lambda key: said.get(key) if isinstance(said.get(key), str) else None
        with self._answered:
            if self._input and self._input.get("id") != text("id"):
                self._louder.clear()   # 다른 기기로 바꿨다: 앞의 기기에서 센 것은 맞지 않는다
            self._input = {"state": said["state"], "name": text("name"), "default": text("default"), "available": text("available"),
                           "id": text("id"), "switch": said.get("switch") is True, "error": text("error")}
            self._mic_told += 1
            self._answered.notify_all()

    def _watch(self, proc, path, root, options):
        tail = collections.deque(maxlen=TAIL)
        with proc.stdout:
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                if line.startswith("@level "):
                    self._heard(line)
                    continue
                if line.startswith("@mute "):
                    self._told_muted(line)
                    continue
                if line.startswith("@mic "):
                    self._told_input(line)
                    continue
                if line.startswith("@inputs "):
                    self._told_inputs(line)
                    continue
                if line.startswith("@screen "):
                    self._told_screen(proc, line)
                    continue
                if line.startswith("[녹화 중]"):
                    with self._lock:
                        if self._state == "starting":
                            self._state = "recording"
                            self._started = time.monotonic()
                if line.strip():
                    tail.append(line.strip())
        code = proc.wait()
        try:
            proc.stdin.close()
        except OSError:
            pass
        ok = code == 0 and path.exists()
        if not path.exists():
            record.drop_empty(path.parent, root)
        said = [ln for ln in tail if not ln.startswith("[녹화 중]") and "녹화 알림이 가지 않습니다" not in ln and ln != str(path)]
        ended = next((ln for ln in said if ln.startswith("[녹화 끝]")), None)
        cut = not ok and path.exists() and path.stat().st_size > 0   # 도중에 끝났지만 그때까지의 파일은 있다
        stopped = [ln.replace("[녹화 중단] ", "") for ln in said if ln.startswith("[녹화 중단] ")]   # 녹화 도구가 말한 까닭
        if ok:
            message = _ending(ended)
        elif code < 0:
            message = f"녹화 도구가 비정상 종료했습니다 (신호 {-code})."
        elif cut:
            why = stopped or [ln for ln in said if ln != ended][-1:]
            why = [w if w.endswith((".", "!", "?", "。")) else f"{w}." for w in why]   # 문장마다 화면의 언어로 옮긴다
            message = " ".join([*why, *filter(None, [_ending(ended)])]) or f"녹화하지 못했습니다 (종료 코드 {code})."
        else:
            # 까닭을 말했으면 그것만 보인다: 시작하며 한 말(「마이크: …」)이 앞에 있어, 처음 두 줄만 보이면 까닭이 밀려 빠진다
            message = _ending(ended) or " ".join(stopped or said[:2]) or f"녹화하지 못했습니다 (종료 코드 {code})."
        with self._answered:
            how = "cut" if cut else self._ended
            self.last = {"ok": ok, "file": path.name, "message": message, **({"ended": how} if how else {})}
            self._answered.notify_all()   # 끄고 켜기를 기다리던 것이 있으면 더 기다리지 않게
        try:
            self._on_done(path, ok, options)   # 아직 녹화 중으로 보이는 동안 뒷일을 정한다(회의 찾기, 이어서 할 일)
        finally:
            with self._answered:
                self._proc, self._state, self._info, self._levels, self._muted, self._input = None, "idle", {}, {}, None, None
                self._inputs, self._screen, self._hidden, self._ended = None, None, False, None
                self._louder.clear()
                self._answered.notify_all()


NOTHING = "소리가 한 번도 들어오지 않아 파일을 만들지 않았습니다."   # 녹화 도구(recorder/)가 하는 말과 글자까지 같다


def _ending(line):
    """녹화 도구의 「[녹화 끝] …」 줄 → 화면에 보일 말. 줄이 없으면 빈 글"""
    if NOTHING in (line or ""):
        return NOTHING
    hit = re.fullmatch(r"\[녹화 끝\] (\S+) / (\S+)MB / 트랙: (.*)", line or "")
    return f"{hit[1]} / {hit[2]}MB / 트랙: {hit[3]}" if hit else (line or "").replace("[녹화 끝] ", "")


class Listening:
    """녹화 전 소리 확인: 녹화 도구 --listen을 띄워 0.2초마다의 크기와 시험(tone · keep)의 차례를 읽는다. 파일은 만들지 않는다.
    한 번에 하나. 기기를 바꾸면 새로 띄운다. 화면이 LISTEN_IDLE초 동안 묻지 않으면 끝낸다(마이크를 붙잡고 있지 않게)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._say = threading.Lock()
        self._proc = None
        self._levels, self._devices, self._play = {}, None, None
        self._seen = 0.0
        self._closed = threading.Event()
        threading.Thread(target=self._watch_idle, daemon=True).start()

    def status(self):
        with self._lock:
            self._seen = time.monotonic()
            on = self._proc is not None and self._proc.poll() is None
            if not on:
                return {"state": "idle", "levels": {}, "devices": None, "play": None}
            return {"state": "on", "levels": dict(self._levels), "devices": dict(self._devices) if self._devices else None,
                    "play": dict(self._play) if self._play else None}

    def start(self, mic=True, mic_device=None, output_device=None):
        """(다시) 듣는다. 앞의 것은 끝낸다"""
        self.stop()
        argv = record.command("--listen", *((["--mic-device", mic_device] if mic_device else []) if mic else ["--no-mic"]),
                              *(["--output-device", output_device] if output_device else []))
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            raise Refused(f"녹화 실행 파일을 시작하지 못했습니다: {e}") from None
        with self._lock:
            self._proc, self._levels, self._devices, self._play, self._seen = proc, {}, None, None, time.monotonic()
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        return self.status()

    def do(self, what):
        """시험: tone(스피커로 시험 소리) · keep(마이크를 녹음해 들려준다)"""
        if what not in LISTEN_TESTS:
            raise Refused("모르는 시험입니다.")
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            raise Refused("소리 확인이 꺼져 있습니다.")
        try:
            with self._say:
                proc.stdin.write(what + "\n")
                proc.stdin.flush()
        except (OSError, ValueError):
            raise Refused("소리 확인이 꺼져 있습니다.") from None

    def stop(self):
        with self._lock:
            proc, self._proc = self._proc, None
            self._levels, self._devices, self._play = {}, None, None
        if proc is None:
            return
        try:
            with self._say:
                proc.stdin.close()   # 입력이 닫히면 녹화 도구가 끝난다
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def close(self):
        self._closed.set()
        self.stop()

    def _read(self, proc):
        for line in proc.stdout:
            kind, _, rest = line.strip().partition(" ")
            if kind not in ("@listen", "@level", "@play"):
                continue
            try:
                said = json.loads(rest)
            except ValueError:
                continue
            if not isinstance(said, dict):
                continue
            with self._lock:
                if self._proc is not proc:
                    return
                if kind == "@listen":
                    self._devices = {k: said.get(k) if isinstance(said.get(k), str) else None for k in ("mic", "system")}
                elif kind == "@level":
                    self._levels = {k: said.get(k) for k in ("t", "system", "mic")}
                else:
                    self._play = {k: said[k] for k in ("state", "error") if isinstance(said.get(k), str)}

    def _watch_idle(self):
        while not self._closed.wait(0.25):
            with self._lock:
                idle = self._proc is not None and time.monotonic() - self._seen > LISTEN_IDLE
            if idle:
                self.stop()


class Flash:
    """고르는 화면에서 고른 창·앱·모니터의 둘레를 잠깐 깜빡인다(녹화 도구 --flash). 앞의 표시가 아직 떠 있으면 거두고 새로 띄운다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None

    def show(self, args):
        """args: targets.flash_arguments의 것 → 띄웠는가. 기다리지 않는다"""
        if not record.available():
            return False
        with self._lock:
            old = self._proc
            if old is not None and old.poll() is None:
                old.terminate()
            try:
                self._proc = subprocess.Popen(record.command("--flash", *args), stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self._proc = None
                return False
            threading.Thread(target=self._proc.wait, daemon=True).start()   # 끝나면 거둔다
        return True
