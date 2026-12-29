# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""scribe-record — 회의 녹화 (Windows). PC에서 나는 소리와 마이크를 트랙 두 개로, 필요하면 화면도 함께 담는다. 약속은 Mac의 recorder/mac/main.swift와 같다.

  scribe_record.py --out <파일.mov> [--video] [--no-mic] [--seconds N]     Ctrl-C로 끝낸다 (--seconds: N초 뒤 스스로 끝낸다)
      --display <번호> | --window <번호>   화면에 담을 것 (--video와 함께. 생략 시 주 모니터 전체). 번호는 --targets가 준다
      --levels        1초마다 트랙별 소리 크기를 한 줄로 낸다: @level {"t": 3, "system": -18.2, "mic": null}  (dBFS, 없는 트랙은 null)
      --stop-on-eof   표준 입력이 닫히면 끝낸다. 녹화를 시킨 프로그램(앱)이 죽어도 파일을 마무리하게 한다
                      그 입력의 줄로 녹음 중에 트랙을 끄고 켠다: mute system | unmute system | mute mic | unmute mic
                      시작할 때와 줄을 받을 때마다 지금 상태를 낸다: @mute {"system": false, "mic": true} (끈 트랙에는 무음을 쓴다)
                      mic <기기 ID>: 녹음하는 마이크를 바꾼다. 답은 @mic 한 줄
                      마이크를 담으면 @mic {"state": "on|gone|none", "name", "id", "default", "available", "switch": true[, "error"]}과
                      @inputs {--inputs와 같은 모양}을 시작할 때와 바뀔 때 낸다
                      --window로 찍던 창이 닫히면(찍던 앱이 끝나도) @screen {"state": "gone"}을 한 번 낸다. 녹화는 이어 간다: 끝낼지는 시킨 쪽이 정한다
                      그 창을 최소화하면 @screen {"state": "hidden"}(그동안 그림이 멈춘다), 되돌리면 {"state": "on"}
      --mic-device <기기 ID>   그 녹음 기기로 녹음한다(--inputs의 id). 생략하면 시작할 때의 기본 입력. 녹음 중에 기본 입력이 바뀌어도 따라가지 않는다
      --output-device <기기 ID>   PC 소리를 그 출력 기기에서 잡는다(--outputs의 id). 생략하면 기본 출력(바뀌면 따라간다)
  scribe_record.py --check                                  소리를 잡을 장치가 있는지 보여 준다
  scribe_record.py --targets                                녹화할 수 있는 모니터·창을 JSON으로 (앱 하나만 담는 길은 없다: apps는 비어 있고 per_app은 false)
  scribe_record.py --inputs                                 녹음 기기 목록을 JSON으로: {"inputs": [{"id", "name", "virtual"}], "default": id|null}. 소리는 듣지 않는다
  scribe_record.py --outputs                                출력 기기 목록을 JSON으로: {"outputs": [{"id", "name"}], "default": id|null, "listen": true}
  scribe_record.py --listen [--no-mic | --mic-device ID] [--output-device ID]
                      녹화 전 소리 확인: 파일 없이 듣기만 한다. @listen {"mic": 이름, "system": 이름} 다음 0.2초마다 @level.
                      입력 줄 tone(고른 스피커로 시험 소리) · keep(마이크를 5초 녹음해 들려준다) → @play {"state": "tone|keep|playing|done"[, "error"]}.
                      입력이 닫히면 끝난다. --dry-run: 장치를 열지 않는다(시험용)
  scribe_record.py --flash window <번호> | app <실행 파일 이름> | display [<번호>] [--dry-run]
                      고른 것의 둘레에 테두리를 잠깐 깜빡인다(고르는 화면에서). 위치만 읽는다. --dry-run: 그리지 않고 @flash [[x, y, 너비, 높이]]만 낸다
  scribe_record.py --permissions                            상태를 기계가 읽는 한 줄로: screen=granted mic=granted|denied|nodevice
  scribe_record.py --ask screen|mic                         같은 줄을 낸다 (Windows에는 묻는 창이 없다)
  scribe_record.py --selftest <파일.mov> [--video] [--seconds N]   캡처 없이 만든 소리·화면으로 파일 쓰기만 시험한다
  scribe_record.py --selftest <파일.mov> --until-signal     같은 시험을 실제 녹화처럼 신호가 올 때까지 돌린다
      --inputs-file <파일.json>   (시험용) 기기 목록을 이 파일에서 읽는다. 녹음 중에 파일을 바꾸면 기기를 뽑고 꽂은 것처럼 움직인다

새 실행 파일을 만들지 않는다: 파이썬 스크립트이고, 소리는 Windows 기본 기능(WASAPI, wasapi.py)으로, 화면은 GDI(screen.py)로 잡고 파일은 PyAV로 쓴다.
아무것도 이 PC 밖으로 보내지 않는다. 파일은 QuickTime(.mov)이고 10초마다 조각을 써서, 도중에 죽어도 그때까지의 내용이 남는다.
앱 하나의 화면이나 소리만 담는 것(--app, --audio-app)은 없다.
"""
import errno
import json
import math
import os
import queue
import signal
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

KINDS = ("video", "system", "mic")   # 파일 안의 트랙 순서
AUDIO = ("system", "mic")
FPS = 5              # 화면은 1초에 다섯 장 (Mac과 같다)
VIDEO_WIDTH = 1920   # 화면 트랙의 가로는 이만큼까지
VIDEO_RATE = 800_000 # 화면 트랙의 평균 비트레이트
WAIT = 3.0           # 이만큼 기다려도 안 오는 트랙은 빼고 시작
FRAME = 1024         # AAC 한 프레임의 샘플 수
PAD_AFTER = 0.05     # 조각의 시각이 쓴 양보다 이만큼 넘게 앞서면 무음을 넣는다 (초)
DROP_AFTER = 0.10    # 쓴 양이 조각의 시각보다 이만큼 넘게 앞서면 넘친 만큼 버린다 (초)
SETTINGS = "설정 → 개인 정보 및 보안 → 마이크"

stop = threading.Event()       # 끝내라
finished = threading.Event()   # 파일을 마무리했다
_said = threading.Lock()       # 줄을 내는 곳이 둘(입력을 읽는 스레드, 녹화 고리)이다: 한 줄씩


def say(text):
    with _said:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def fail(text, code=1):
    print(text, file=sys.stderr, flush=True)
    sys.exit(code)


class Track:
    """소리 트랙 하나. 처음 정한 꼴(표본율, 채널 수)로 끝까지 쓴다."""

    def __init__(self, container, kind, rate, channels):
        self.kind, self.container = kind, container
        self.rate = 48000 if kind == "system" else min(int(rate), 48000)   # 그보다 높은 주파수(오디오 인터페이스)는 AAC가 받지 않는다
        self.channels = 1 if kind == "system" else min(int(channels), 2)
        self.layout = "mono" if self.channels == 1 else "stereo"
        self.stream = container.add_stream("aac", rate=self.rate)
        self.stream.layout = self.layout
        # 블루투스 헤드셋은 통화 중에 마이크가 8~16kHz로 내려간다. 낮은 주파수에서는 비트레이트를 인코더에 맡긴다
        if self.rate >= 32000:
            self.stream.bit_rate = 64000 * self.channels
        self.written = 0      # 쓴 샘플 수 (무음으로 넣은 것 포함, 버린 것 제외). 트랙은 파일의 0초에서 시작한다
        self.encoded = 0
        self.fifo = np.zeros((self.channels, 0), np.float32)
        self.resamplers = {}

    def shape(self, data, rate):
        """(샘플 수, 채널 수) 배열 → 이 트랙의 꼴 (채널 수, 샘플 수)"""
        have = data.shape[1]
        if have != self.channels:
            if self.channels == 1:
                data = data.mean(axis=1, keepdims=True)
            elif have == 1:
                data = np.repeat(data, 2, axis=1)
            else:
                data = data[:, :2]
        planar = np.ascontiguousarray(data.T, np.float32)
        if int(rate) == self.rate or not planar.shape[1]:
            return planar
        if rate not in self.resamplers:
            self.resamplers[rate] = av.AudioResampler(format="fltp", layout=self.layout, rate=self.rate)
        frame = av.AudioFrame.from_ndarray(planar, format="fltp", layout=self.layout)
        frame.sample_rate = int(rate)
        out = [f.to_ndarray() for f in self.resamplers[rate].resample(frame)]
        return np.concatenate(out, axis=1) if out else planar[:, :0]

    def add(self, t, data, rate):
        """파일 기준 시각 t(초)에 시작하는 조각을 넣는다. 쓴 샘플 수가 시계와 맞게 무음을 넣거나 넘친 것을 버린다.
        모든 트랙이 파일의 0초에서 시작한다: 늦게 시작한 트랙은 앞을 무음으로 채운다(조각으로 쓰는 .mov는 트랙마다 다른 시작 시각을 담지 못한다)."""
        data = self.shape(data, rate)
        gap = round(t * self.rate) - self.written   # 이 조각이 있어야 할 자리 - 지금까지 쓴 양
        if gap > (0 if not self.written else PAD_AFTER * self.rate):
            self._push(np.zeros((self.channels, gap), np.float32))
        elif -gap > DROP_AFTER * self.rate:
            data = data[:, -gap:]
        self._push(data)

    def _push(self, data):
        self.written += data.shape[1]
        self.fifo = np.concatenate([self.fifo, data], axis=1)
        while self.fifo.shape[1] >= FRAME:
            self._encode(self.fifo[:, :FRAME])
            self.fifo = self.fifo[:, FRAME:]

    def _encode(self, chunk):
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk), format="fltp", layout=self.layout)
        frame.sample_rate = self.rate
        frame.time_base = Fraction(1, self.rate)
        frame.pts = self.encoded
        self.encoded += chunk.shape[1]
        for packet in self.stream.encode(frame):
            self.container.mux(packet)

    def finish(self):
        if self.fifo.shape[1]:
            self._encode(self.fifo)
            self.fifo = self.fifo[:, :0]
        for packet in self.stream.encode(None):
            self.container.mux(packet)

    @property
    def end(self):
        return self.written / self.rate


def video_size(width, height):
    """화면 트랙의 크기: 가로 최대 VIDEO_WIDTH, 짝수로 맞춘다"""
    scale = min(1.0, VIDEO_WIDTH / max(width, 2))
    return max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)


def fit(picture, width, height):
    """비율이 (가로 width, 세로 height)와 다른 그림은 비율을 지켜 가운데에 두고 남는 자리를 검게 채운다.
    비율이 같으면 그대로 돌려준다(크기는 인코더 앞에서 한 번에 맞춘다)."""
    h, w = picture.shape[:2]
    scale = min(width / w, height / h)
    inner_w, inner_h = max(1, min(width, round(w * scale))), max(1, min(height, round(h * scale)))
    if (inner_w, inner_h) == (width, height):
        return picture
    small = av.VideoFrame.from_ndarray(np.ascontiguousarray(picture), format="bgra").reformat(width=inner_w, height=inner_h, format="bgra").to_ndarray()
    whole = np.zeros((height, width, 4), np.uint8)
    x, y = (width - inner_w) // 2, (height - inner_h) // 2
    whole[y:y + inner_h, x:x + inner_w] = small
    return whole


class VideoTrack:
    """화면 트랙. 처음 그림의 크기로 정한 꼴로 끝까지 쓴다. 그림의 시각은 받은 그대로 적는다(간격이 고르지 않아도 된다)."""

    kind = "video"

    def __init__(self, container, width, height, fragment):
        self.container = container
        self.width, self.height = video_size(width, height)
        # zerolatency: 인코더가 그림을 쌓아 두지 않는다(죽었을 때 잃는 것이 조각 하나를 넘지 않게). 키프레임은 조각마다
        self.stream = container.add_stream("libx264", rate=FPS, options={
            "preset": "veryfast", "tune": "zerolatency", "g": str(max(1, round(FPS * fragment)))})
        self.stream.width, self.stream.height, self.stream.pix_fmt = self.width, self.height, "yuv420p"
        self.stream.bit_rate = VIDEO_RATE
        self.stream.codec_context.time_base = Fraction(1, 1000)
        self.last = -1   # 마지막 그림의 시각(ms)

    def add(self, t, picture, rate=None):
        """파일 기준 시각 t(초)의 그림 (세로, 가로, 4) BGRA"""
        frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(fit(picture, self.width, self.height)), format="bgra")
        frame = frame.reformat(width=self.width, height=self.height, format="yuv420p")
        frame.pts = self.last = max(self.last + 1, round(t * 1000))
        frame.time_base = Fraction(1, 1000)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)

    def finish(self):
        for packet in self.stream.encode(None):
            self.container.mux(packet)

    @property
    def end(self):
        return max(self.last, 0) / 1000


class Disk:
    """녹화 파일에 쓰는 자리(av가 부른다). 쓰지 못한 까닭을 기억한다: 마무리하다 난 오류는 av가 알리지 않아, 끝부분이 없는 파일이 다 된 것처럼 남는다."""

    def __init__(self, path):
        self.file, self.error = open(path, "xb", buffering=0), None   # 모아 두지 않는다: 조각이 끝날 때마다 디스크로 간다

    def write(self, data):
        left = memoryview(data)
        try:
            while left:
                left = left[self.file.write(left):]
        except OSError as e:
            self.error = self.error or e
            raise
        return len(data)

    def seek(self, at, whence=0):
        return self.file.seek(at, whence)

    def tell(self):
        return self.file.tell()

    def close(self):
        try:
            self.file.close()
        except OSError as e:
            self.error = self.error or e


def keep_whole(path):
    """쓰다 만 조각이 끝에 남으면 그 앞의 온전한 부분까지 열리지 않을 수 있다. 온전한 조각까지만 남긴다.
    조각을 하나도 다 못 쓴 파일에는 들을 것이 없으므로 지운다. 약속은 Mac의 keepWhole(main.swift)과 같다."""
    try:
        with open(path, "r+b") as f:
            size, at, whole, playable = f.seek(0, 2), 0, 0, False
            while at + 8 <= size:
                f.seek(at)
                head = f.read(16)
                length, kind = int.from_bytes(head[:4], "big"), head[4:8]
                if length == 1 and len(head) == 16:   # 4GB가 넘는 조각
                    length = int.from_bytes(head[8:], "big")
                if length < 8 or length > size - at:
                    break
                at += length
                if kind != b"moof":   # 머리(moof)는 몸통(mdat)까지 있어야 온전하다
                    whole, playable = at, playable or kind == b"mdat"
            if playable and whole < size:
                f.truncate(whole)
        if not playable:
            Path(path).unlink()
    except OSError:
        pass   # 디스크가 빠졌다: 손대지 못한다


class TrackWriter:
    """조각을 받아 .mov에 쓴다. 담기로 한 트랙의 첫 조각이 다 오면(또는 WAIT초를 기다린 뒤) 파일을 연다."""

    def __init__(self, path, wanted, fragment=10.0):
        self.path, self.fragment = Path(path), fragment
        self.wanted = [k for k in KINDS if k in wanted]
        self.formats = {}          # 종류 → (표본율, 채널 수): 첫 조각의 꼴. 화면은 (가로, 세로)
        self.held = None           # 파일이 열리기를 기다리는 마지막 그림. 열릴 때 0초에 둔다(화면 트랙도 0초에서 시작하게)
        self.first_seen = self.start = None
        self.missing, self.tracks, self.container, self.disk = [], {}, None, None
        self.refused = None        # 파일을 만들지 못한 까닭 (폴더가 없다, 쓸 수 없는 폴더다)

    def _start_if_ready(self, t):
        if self.first_seen is None:
            self.first_seen = t
        ready = [k for k in self.wanted if k in self.formats]
        if len(ready) < len(self.wanted) and t - self.first_seen < WAIT:
            return False
        self.missing = [k for k in self.wanted if k not in ready]
        try:
            self.disk = Disk(self.path)
            self.container = av.open(self.disk, "w", format="mov", options={
                "movflags": "frag_keyframe+empty_moov+default_base_moof",
                "frag_duration": str(int(self.fragment * 1_000_000)),
                "flush_packets": "1",   # 조각이 끝날 때마다 디스크로. 없으면 죽은 뒤 마지막 조각이 잘려 파일을 읽지 못한다
            })
        except Exception as e:
            self.refused = e
            if self.disk is not None:   # 만들기는 했는데 머리를 쓰지 못했다: 재생할 것이 없는 파일을 남기지 않는다
                self.disk.close()
                keep_whole(self.path)
            raise
        for kind in ready:   # 화면 → PC 소리 → 마이크 순서
            self.tracks[kind] = (VideoTrack(self.container, *self.formats[kind], self.fragment) if kind == "video"
                                 else Track(self.container, kind, *self.formats[kind]))
        self.start = t
        if "video" in self.tracks:
            self.tracks["video"].add(0.0, self.held)
            self.held = None
        return True

    def append(self, kind, t, data, rate):
        if kind not in self.wanted or data is None or not len(data):
            return
        if self.start is None:
            if kind == "video":
                self.formats.setdefault(kind, (data.shape[1], data.shape[0]))
                self.held = data
            else:
                self.formats.setdefault(kind, (rate, data.shape[1]))
            if not self._start_if_ready(t) or kind == "video":   # 그림은 파일을 열 때 0초에 넣었다
                return
        track = self.tracks.get(kind)
        if track is not None and t >= self.start:
            track.add(t - self.start, data, rate)

    def finish(self):
        """마무리한다. 쓰지 못했으면(error) 읽을 수 있는 데까지만 남긴다"""
        if self.start is None:
            return
        try:
            if self.error is None:
                for track in self.tracks.values():
                    track.finish()
            self.container.close()
        except Exception:
            if self.error is None:
                raise
        finally:
            self.disk.close()
        if self.error is not None:
            keep_whole(self.path)

    @property
    def error(self):
        """파일에 쓰지 못한 까닭 (디스크가 가득 찼다, 디스크가 빠졌다, 파일을 만들지 못했다)"""
        return self.disk and self.disk.error or self.refused

    @property
    def seconds(self):
        return max((t.end for t in self.tracks.values()), default=0.0)


REASONS = {errno.ENOSPC: 112, errno.ENOENT: 3, errno.EACCES: 5}   # ERROR_DISK_FULL, ERROR_PATH_NOT_FOUND, ERROR_ACCESS_DENIED


def reason(error):
    """쓰지 못한 까닭. 흔한 것은 Windows가 쓰는 언어로 (strerror는 늘 영어다)"""
    known = REASONS.get(getattr(error, "errno", None))
    if known and sys.platform == "win32":
        import ctypes
        return ctypes.FormatError(known).strip()
    return getattr(error, "strerror", None) or str(error) or type(error).__name__


def summary(w):
    """어떻게 끝났는지 알린다 → 종료 코드"""
    if w.error is not None:
        say(f"[녹화 중단] 파일을 쓰지 못했습니다: {reason(w.error)}")
        return 1
    if w.start is None:
        say("[녹화 끝] 소리가 한 번도 들어오지 않아 파일을 만들지 않았습니다.")
        return 1
    s = round(w.seconds)
    size = w.path.stat().st_size if w.path.exists() else 0
    say(f"[녹화 끝] {s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d} / {size / 1_048_576:.1f}MB / 트랙: {', '.join(w.tracks)}")
    if w.missing:
        say(f"  담지 못한 트랙: {', '.join(w.missing)}")
    say(f"  {w.path}")
    return 0


class Levels:
    """1초마다 트랙별 소리 크기를 한 줄로 낸다(--levels). 앱이 이 줄로 소리가 들어오는지 보여 준다."""

    def __init__(self, began, others=None):
        self.top, self.second, self.began = {}, 0, began
        self.others = others   # OtherMics: 고른 기기 말고 다른 마이크의 크기도 함께 낸다

    def heard(self, kind, data):
        if len(data):
            self.top[kind] = max(self.top.get(kind, 0.0), float(np.abs(data).max()))

    def tick(self, now):
        while now - self.began >= self.second + 1:
            self.second += 1
            db = {k: (None if k not in self.top else round(max(-120.0, 20 * math.log10(max(self.top[k], 1e-6))), 1)) for k in AUDIO}   # None: 이 1초 동안 이 트랙의 소리가 오지 않았다
            line = {"t": self.second, **db}
            heard = self.others.take() if self.others else None
            if heard:
                line["others"] = heard
            say("@level " + json.dumps(line))
            self.top = {}


class Selftest:
    """캡처 대신 만든 소리: PC 소리(48kHz, 440Hz)는 앞 3초만, 마이크(880Hz)는 0.5초 늦게 시작해 끝까지. 0.1초씩 낸다.
    화면(video)은 밝기가 바뀌는 640×360 그림을 0.2초마다."""

    BASE = 1000.0   # 캡처처럼 0이 아닌 시각에서 시작

    def __init__(self, mic=True, mic_rate=44100, silent_system=False, video=False):
        self.mic, self.mic_rate, self.silent, self.tick, self.video = mic, int(mic_rate), silent_system, 0, video
        self.mic_on = True   # 거짓: 마이크가 빠진 동안. 실제 녹화처럼 시계대로 무음을 낸다

    @staticmethod
    def tone(rate, frames, start, hz):
        if not hz:
            return np.zeros((frames, 1), np.float32)
        return (0.3 * np.sin(2 * np.pi * hz * (np.arange(frames) + start) / rate)).astype(np.float32)[:, None]

    def step(self):
        """다음 0.1초 분량"""
        tick, t = self.tick, self.tick / 10
        self.tick += 1
        blocks = [("system", self.BASE + t, self.tone(48000, 4800, tick * 4800, 0 if (self.silent or t >= 3) else 440), 48000)]
        if self.mic and tick >= 5:
            per = self.mic_rate // 10
            blocks.append(("mic", self.BASE + t, self.tone(self.mic_rate, per, tick * per, 880 if self.mic_on else 0), self.mic_rate))
        if self.video and tick % 2 == 0:
            blocks.insert(0, ("video", self.BASE + t, np.full((360, 640, 4), tick * 4 % 256, np.uint8), None))
        return blocks

    def read(self, elapsed):
        """실제 시간으로: 지금까지 지난 시간만큼"""
        blocks = []
        while self.tick / 10 <= elapsed:
            blocks += self.step()
        return blocks


class Mutes:
    """녹음 중에 끈 트랙. --stop-on-eof로 이어진 입력의 줄(`mute mic` 등)로 바뀐다. 입력을 읽는 스레드와 녹화 고리가 함께 쓴다."""

    def __init__(self):
        self.lock = threading.Lock()
        self.off, self.tracks = set(), set(AUDIO)   # 녹음하는 소리 트랙. 없는 트랙은 끄지 않는다

    def only(self, kinds):
        with self.lock:
            self.tracks = set(kinds)
            self.off &= self.tracks

    def set(self, kind, off):
        with self.lock:
            if kind in self.tracks:
                (self.off.add if off else self.off.discard)(kind)

    def has(self, kind):
        with self.lock:
            return kind in self.off

    def line(self):
        """앱이 읽는 한 줄: @mute {"system": false, "mic": true}"""
        with self.lock:
            return "@mute " + json.dumps({"system": "system" in self.off, "mic": "mic" in self.off})


mutes = Mutes()
listening = False          # --stop-on-eof: 입력의 줄을 받는다. 이때만 @mute · @mic · @inputs 줄을 낸다
mic_choices = queue.Queue()  # 입력의 `mic <기기 ID>`. 녹화 고리가 꺼내 처리한다(마이크를 여는 스레드와 같게)
play_requests = None       # 듣기(--listen)일 때만: 입력의 tone · keep을 넘길 곳
mic_choice = None          # 마이크를 지켜볼 때만: 받은 ID를 넘길 곳


def heard(line):
    """입력의 한 줄. 끄고 켜는 줄과 모르는 줄에는 @mute로 답하고, mic 줄은 녹화 고리에 넘긴다(답은 그쪽이 @mic로)"""
    words = line.split()
    if not words:
        return
    if play_requests is not None and len(words) == 1 and words[0] in ("tone", "keep"):
        play_requests.put(words[0])
        return
    if words[0] == "mic" and len(words) >= 2 and mic_choice is not None:   # 기기 ID에는 빈칸이 들어갈 수 있다
        mic_choice(line.strip()[3:].strip())
        return
    if len(words) == 2 and words[0] in ("mute", "unmute") and words[1] in AUDIO:
        mutes.set(words[1], off=words[0] == "mute")
    say(mutes.line())


# --- 마이크 입력 기기 ---

SELFTEST_INPUTS = {"inputs": [{"id": "selftest", "name": "자체 시험 마이크", "virtual": False}], "default": "selftest"}
NO_INPUTS = {"inputs": [], "default": None}


def read_inputs(path=None, selftest=False):
    """지금의 녹음 기기 {"inputs": [...], "default": id|None}. path: 시험용 목록 파일(읽지 못하면 None: 바뀐 것이 없는 것으로 본다).
    파일의 기기에는 시험용 값(rate: 표본화 주파수, fails: 이 기기로는 바꾸지 못한다, heard: 다른 마이크로 잴 때의 크기)이 붙을 수 있다"""
    if path:
        try:
            top = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        rows = top.get("inputs") if isinstance(top, dict) else None
        if not isinstance(rows, list):
            return None
        found = [{"id": r["id"], "name": r["name"], "virtual": r.get("virtual") is True, **{k: r[k] for k in ("rate", "fails", "heard") if k in r}}
                 for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("name"), str)]
        chosen = top.get("default")
        return {"inputs": found, "default": chosen if any(x["id"] == chosen for x in found) else None}
    if selftest:
        return SELFTEST_INPUTS
    import wasapi
    return wasapi.inputs()


def public(listing):
    """--inputs · @inputs의 꼴: 시험용 값을 뺀다"""
    return {"inputs": [{k: x[k] for k in ("id", "name", "virtual")} for x in listing["inputs"]], "default": listing["default"]}


def find(listing, device):
    return next((x for x in listing["inputs"] if x["id"] == device), None) if device else None


class OtherMics:
    """고른 기기 말고 다른 실제 마이크(가상 장치는 빼고)의 1초 동안 가장 큰 소리. 크기만 재고 아무것도 쓰지 않는다.
    open(기기 ID) → 그 기기를 잡는 것(실제 녹화) | None(열지 못함). open이 None이면 자체 시험: 목록 파일의 heard를 쓴다"""

    def __init__(self, open=None):
        self.open, self.watching, self.captures, self.top = open, [], {}, {}

    def follow(self, listing, chosen):
        wanted = [x for x in listing["inputs"] if not x["virtual"] and x["id"] != chosen]
        if [x["id"] for x in wanted] == [x["id"] for x in self.watching]:
            return
        self.watching = wanted
        if self.open is None:
            return
        ids = {x["id"] for x in wanted}
        for device in [d for d in self.captures if d not in ids]:
            self.captures.pop(device).close()
        for x in wanted:
            if x["id"] not in self.captures:
                source = self.open(x["id"])
                if source is not None:
                    self.captures[x["id"]] = source

    def read(self, now):
        for device, source in self.captures.items():
            for _, _, data, _ in source.read(now):
                if len(data):
                    self.top[device] = max(self.top.get(device, 0.0), float(np.abs(data).max()))

    def take(self):
        """기기마다 지난 1초의 가장 큰 소리(dB). 소리가 오지 않은 기기는 -120"""
        got = {}
        for x in self.watching:
            if self.open is None:
                value = x.get("heard", -120.0)
            else:
                value = 20 * math.log10(max(self.top[x["id"]], 1e-6)) if x["id"] in self.top else -120.0
            got[x["id"]] = round(max(-120.0, float(value)), 1)
        self.top = {}
        return got

    def close(self):
        for source in self.captures.values():
            source.close()
        self.captures, self.watching = {}, []


class MicWatch:
    """녹음하는 마이크 기기를 지킨다. 시작할 때 정한 기기로 고정하고(기본 입력이 바뀌어도 따라가지 않는다),
    1초마다 기기 목록을 보고 빠지고 돌아온 것과 기본 입력이 다른 것을 줄로 알린다. 사용자가 고르면 바꾼다. 녹화 고리에서만 부른다.
      on: 그 기기로 녹음하고 있다 · gone: 연결이 끊겼다(무음으로 채운다) · none: 시작할 때 기기가 없어 마이크 없이 녹음한다
    (Windows는 형식이 다른 소리도 트랙의 형식으로 바꿔 쓰므로 changed를, 마이크 잡기가 스스로 다시 열므로 failed를 내지 않는다)"""

    def __init__(self, listing, chosen, read):
        self.read = read                   # () → 지금의 기기 목록 | None
        self.pinned = find(listing, chosen) or find(listing, listing["default"]) or (listing["inputs"][0] if listing["inputs"] else None)
        self.fell_back = chosen is not None and self.pinned is not None and self.pinned["id"] != chosen
        self.state = "on" if self.pinned else "none"
        self.error = self.default_name = self.available = None
        self.told = self.told_inputs = ""
        self.others = None
        self.halt = lambda: None           # 빠졌다
        self.resume = lambda device: None  # 같은 기기가 돌아왔다
        self.swap = lambda device: None    # 고른 기기로 바꾼다 → None(바꿨다) | 못 바꾼 까닭
        self.update(listing)

    def update(self, listing):
        self.listing = listing
        if self.others is not None:
            self.others.follow(listing, None if self.state == "none" else self.pinned["id"])
        if self.pinned:
            other = find(listing, listing["default"])
            self.default_name = None if listing["default"] == self.pinned["id"] or other is None else other["name"]
        else:
            first = find(listing, listing["default"]) or (listing["inputs"][0] if listing["inputs"] else None)
            self.available = first["name"] if first else None

    def line(self):
        said = {"state": self.state, "name": self.pinned["name"] if self.pinned else None, "id": self.pinned["id"] if self.pinned else None,
                "default": self.default_name, "available": self.available, "switch": True}
        if self.error:
            said["error"] = self.error
        return "@mic " + json.dumps(said, sort_keys=True)

    def tell(self, again=False):
        """바뀌었으면 @mic 한 줄, 기기 목록이 바뀌었으면 @inputs 한 줄. again: 바뀌지 않았어도 @mic을 낸다(`mic` 줄에 대한 답)"""
        if not listening:
            return
        line = self.line()
        if again or line != self.told:
            self.told = line
            say(line)
        listed = "@inputs " + json.dumps(public(self.listing), sort_keys=True)
        if listed != self.told_inputs:
            self.told_inputs = listed
            say(listed)

    def announce(self, human):
        """녹화를 시작했다고 알린 뒤에 부른다. human: 사람이 읽는 줄도 낸다(실제 녹화)"""
        if human:
            if self.pinned:
                say(f"  마이크: {self.pinned['name']}{' (가상 장치)' if self.pinned['virtual'] else ''}"
                    f"{' — 고른 기기가 없어 기본 입력으로 녹음합니다' if self.fell_back else ''}")
            else:
                say("  마이크: 연결된 마이크가 없어 PC 소리만 녹음합니다.")
        self.tell()

    def refuse(self, why):
        self.error = why
        self.tell(again=True)

    def choose(self, device):
        """입력의 `mic <기기 ID>`: 그 기기로 바꾼다. 답은 언제나 @mic 한 줄이다"""
        if self.pinned is None:
            return self.refuse("마이크 없이 시작한 녹화에는 마이크를 더할 수 없습니다.")
        self.update(self.read() or self.listing)
        wanted = find(self.listing, device)
        if wanted is None:
            return self.refuse("그 기기를 찾지 못했습니다(빠졌을 수 있습니다).")
        if wanted["id"] == self.pinned["id"] and self.state == "on":
            self.error = None
            return self.tell(again=True)
        why = self.swap(wanted)
        if why:
            self.error = why
            say(f"[마이크] {wanted['name']}(으)로 바꾸지 못해 {self.pinned['name']}(으)로 계속 녹음합니다: {why}")
        else:
            self.pinned, self.state, self.fell_back, self.error = wanted, "on", False, None
            self.update(self.read() or self.listing)
            say(f"[마이크] {wanted['name']}(으)로 바꿨습니다.")
        self.tell(again=True)

    def check(self, listing):
        """1초마다: 빠지고 돌아온 것을 다룬다"""
        if self.pinned:
            present = find(listing, self.pinned["id"])
            if self.state == "on" and present is None:
                self.state = "gone"
                self.halt()
                say(f"[마이크] {self.pinned['name']} 연결이 끊겼습니다. 다시 연결하면 이어서 녹음합니다. 그동안 마이크는 무음으로 채우고 PC 소리는 계속 녹음합니다.")
            elif self.state == "gone" and present is not None:
                self.state = "on"
                self.resume(present)
                say(f"[마이크] {self.pinned['name']} 다시 녹음합니다.")
        self.update(listing)
        self.tell()


def pick_output(listing, wanted):
    """PC 소리를 잡을 출력 기기 → (고정할 기기 ID 또는 None(기본 출력을 따라감), 알릴 줄 또는 None)"""
    if wanted is None:
        return None, None
    if find({"inputs": listing["outputs"]}, wanted):
        return wanted, None
    return None, "[PC 소리] 선택한 스피커가 없어 기본 스피커의 소리를 녹음합니다."


class ScreenWatch:
    """찍던 창의 상태를 바뀔 때만 알린다: 사람이 읽는 줄과 기계가 읽는 @screen 줄. 끝낼지는 녹화를 시킨 쪽이 정한다.
    찍던 앱이 끝나도 그 창이 없어지므로 gone이다."""

    SAID = {"hidden": "[화면] 창이 최소화되어 화면이 멈춰 있습니다. 소리는 계속 녹음합니다. 창을 다시 열면 화면도 이어서 녹화합니다.",
            "on": "[화면] 창이 다시 보여 화면을 이어서 녹화합니다.",
            "gone": "[화면] 창이 닫혔습니다. 화면은 마지막 모습으로 남고, 소리는 계속 녹음합니다."}

    def __init__(self):
        self.state = "on"

    def look(self, grabber):
        state = "gone" if grabber.gone else "hidden" if grabber.hidden else "on"
        if state == self.state or self.state == "gone":
            return
        self.state = state
        say(self.SAID[state])
        say("@screen " + json.dumps({"state": state}))


# --- 녹화 전 소리 확인 (--listen) ---

LISTEN_EVERY = 0.2   # 크기를 내는 간격 (초)
KEEP_SECONDS = 5.0   # 「녹음해 들어 보기」의 길이


def chime(rate):
    """시험 소리: 두 음(660Hz, 880Hz) 0.8초. 끝을 부드럽게 줄여 딸깍 소리가 나지 않게"""
    t = np.arange(int(rate * 0.8)) / rate
    local = np.where(t < 0.4, t, t - 0.4)
    fade = np.clip(np.minimum(local / 0.01, (0.4 - local) / 0.08), 0, 1)
    return (0.3 * np.sin(2 * np.pi * np.where(t < 0.4, 660, 880) * t) * fade).astype(np.float32)


class DryRoom:
    """--dry-run: 장치 없이 듣기를 흉내 낸다. 마이크는 880Hz, 스피커의 소리는 낸 소리만 들린다(loopback처럼)"""

    RATE = 48000

    def __init__(self, mic_rate):
        self.mic_rate, self.waiting, self.heard_to, self.mic_to = mic_rate, np.zeros((0,), np.float32), None, None

    # 플레이어 흉내
    rate = RATE

    def open(self):
        pass

    def play(self, data, rate):
        data = np.asarray(data, np.float32).reshape(-1)
        if rate != self.RATE and len(data):
            n = max(1, int(round(len(data) * self.RATE / rate)))
            data = np.interp(np.arange(n) * (rate / self.RATE), np.arange(len(data)), data).astype(np.float32)
        self.waiting = np.concatenate([self.waiting, data])

    def busy(self):
        return len(self.waiting) > 0

    def pump(self):
        pass

    def close(self):
        pass

    # 소리 흉내
    def read(self, now):
        blocks = []
        if self.heard_to is None:
            self.heard_to = self.mic_to = now
        n = int((now - self.heard_to) * self.RATE)
        if n > 0:
            out = np.zeros((n,), np.float32)
            take = min(n, len(self.waiting))
            out[:take], self.waiting = self.waiting[:take], self.waiting[take:]
            blocks.append(("system", self.heard_to, out[:, None], self.RATE))
            self.heard_to += n / self.RATE
        if self.mic_rate:
            m = int((now - self.mic_to) * self.mic_rate)
            if m > 0:
                start = int(round(self.mic_to * self.mic_rate))
                blocks.append(("mic", self.mic_to, Selftest.tone(self.mic_rate, m, start, 880), self.mic_rate))
                self.mic_to += m / self.mic_rate
        return blocks


def listen(mic, device, output, dry_run, inputs_file, keep_seconds):
    """파일 없이 듣기만 한다: 0.2초마다 크기, 입력의 tone · keep에 답한다. 입력이 닫히면 끝"""
    global play_requests
    play_requests = queue.Queue()
    listing = read_inputs(inputs_file, selftest=dry_run and not inputs_file) or NO_INPUTS
    chosen = (find(listing, device) or find(listing, listing["default"]) or (listing["inputs"][0] if listing["inputs"] else None)) if mic else None
    sources, closers = [], []
    if dry_run:
        room = DryRoom((chosen.get("rate") or 44100) if chosen else 0)
        sources.append(room)
        player = room
        names = {"mic": chosen["name"] if chosen else None, "system": "자체 시험 스피커" + (f" {output}" if output else "")}
        clock = time.perf_counter
    else:
        import wasapi
        clock = wasapi.now
        outs = wasapi.outputs()
        pinned, note = pick_output(outs, output)
        if note:
            say(note)
        named = find({"inputs": outs["outputs"]}, pinned or outs["default"])
        names = {"mic": None, "system": None}
        try:
            system = wasapi.Capture("system", device=pinned)
            system.open(clock())
            sources.append(system)
            closers.append(system)
            names["system"] = named["name"] if named else "기본 출력"
        except wasapi.Unavailable:
            pass
        if chosen:
            try:
                microphone = wasapi.Capture("mic", device=chosen["id"])
                microphone.open(clock())
                sources.append(microphone)
                closers.append(microphone)
                names["mic"] = chosen["name"]
            except wasapi.Unavailable:
                chosen = None
        player = wasapi.Player(pinned)
        closers.append(player)
    say("@listen " + json.dumps(names))
    watch_stop(True)
    began, next_at, tops = clock(), LISTEN_EVERY, {}
    state, kept, kept_rate, keep_end, opened = None, [], None, 0.0, dry_run

    def told(**said):
        say("@play " + json.dumps(said))

    try:
        while not stop.is_set():
            now = clock()
            for source in sources:
                for kind, _, data, rate in source.read(now):
                    if len(data):
                        tops[kind] = max(tops.get(kind, 0.0), float(np.abs(data).max()))
                        if state == "keep" and kind == "mic":
                            kept.append(data.mean(axis=1))
                            kept_rate = rate
            if now - began >= next_at:
                line = {"t": round(next_at, 1)}
                for kind in AUDIO:
                    heard_it = names["system" if kind == "system" else "mic"] is not None
                    line[kind] = round(max(-120.0, 20 * math.log10(max(tops.get(kind, 0.0), 1e-6))), 1) if heard_it else None
                say("@level " + json.dumps(line))
                tops, next_at = {}, next_at + LISTEN_EVERY
                if now - began >= next_at:   # 많이 밀렸다(PC가 바빴다): 따라잡지 않고 지금부터
                    next_at = (now - began) // LISTEN_EVERY * LISTEN_EVERY + LISTEN_EVERY
            while True:
                try:
                    what = play_requests.get_nowait()
                except queue.Empty:
                    break
                if state:
                    told(state=state, error="이미 하는 중입니다.")
                    continue
                if what == "keep" and names["mic"] is None:
                    told(state="done", error="마이크가 없습니다.")
                    continue
                if not opened:
                    try:
                        player.open()
                        opened = True
                    except Exception as e:   # wasapi.Unavailable 등: 스피커를 열지 못했다
                        told(state="done", error=str(e) or "스피커를 열지 못했습니다.")
                        continue
                if what == "tone":
                    player.play(chime(48000), 48000)
                    state = "tone"
                else:
                    state, kept, keep_end = "keep", [], now + keep_seconds
                told(state=state)
            if state == "keep" and now >= keep_end:
                if kept:
                    player.play(np.concatenate(kept), kept_rate)
                state = "playing"
                told(state=state)
            if state in ("tone", "playing"):
                try:
                    player.pump()
                    playing = player.busy()
                except Exception as e:
                    told(state="done", error=str(e) or "소리를 내지 못했습니다.")
                    state = None
                    continue
                if not playing:
                    state = None
                    told(state="done")
            time.sleep(0.01)
    finally:
        for source in closers:
            source.close()
    return 0


def watch_stop(stop_on_eof):
    """끝내라는 것들을 듣는다: Ctrl-C, Ctrl-Break, 창 닫기·로그오프, (요청하면) 표준 입력이 닫힘"""
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
        def on_console(event):
            stop.set()
            if event in (2, 5, 6):       # 창 닫기, 로그오프, 종료: 돌아가면 곧 죽는다. 파일을 마무리할 때까지 붙든다
                finished.wait(4.5)
            return True
        watch_stop.keep = on_console     # 지워지지 않게 붙들어 둔다
        ctypes.WinDLL("kernel32").SetConsoleCtrlHandler(on_console, True)
    if stop_on_eof:
        global listening
        listening = True

        def read_until_closed():
            waiting = b""
            try:
                while True:
                    got = os.read(0, 4096)   # 글자가 들어오는 것은 멈춤이 아니다. 닫힘만 멈춤이다
                    if not got:
                        break
                    waiting += got
                    while b"\n" in waiting:
                        line, waiting = waiting.split(b"\n", 1)
                        heard(line.decode("utf-8", "replace").rstrip("\r"))
            except OSError:
                pass
            stop.set()
        threading.Thread(target=read_until_closed, daemon=True).start()


def record(writer, read, clock, levels=False, limit=None, close=lambda: None, watch=None):
    """끝내라고 할 때까지 조각을 받아 쓴다 → 종료 코드. 끈 트랙의 조각은 같은 길이의 무음으로 쓴다.
    watch(MicWatch): 받은 `mic` 줄을 처리하고 1초마다 기기 목록을 본다"""
    began = clock()
    meter = Levels(began, watch.others if watch else None) if levels else None
    looked = began
    try:
        while not stop.is_set():
            now = clock()
            if watch is not None:
                while True:
                    try:
                        device = mic_choices.get_nowait()
                    except queue.Empty:
                        break
                    watch.choose(device)
                if now - looked >= 1.0:
                    looked = now
                    listing = watch.read()
                    if listing is not None:
                        watch.check(listing)
            for kind, t, data, rate in read(now):
                if kind in AUDIO and mutes.has(kind):
                    data = np.zeros_like(data)
                if meter and kind != "video":
                    meter.heard(kind, data)
                writer.append(kind, t, data, rate)
            if meter:
                meter.tick(now)
            if limit is not None and now - began >= limit:
                break
            stop.wait(0.01)
    except Exception:
        if writer.error is None:   # 파일에 쓰지 못한 것은 summary가 알린다
            raise
    finally:
        close()
        writer.finish()
        code = summary(writer)
        finished.set()
    return code


def capture(out, mic, levels, limit, fragment, video=None, device=None, inputs_file=None, output=None):
    """실제 녹화: PC에서 나는 소리(+ 마이크). video가 있으면 화면도: {"display": 모니터 번호 | None, "window": 창 번호 | None}
    마이크는 device(없으면 기본 입력)에 고정한다"""
    import wasapi

    shot = None
    if video is not None:
        import screen
        try:
            shot = screen.Screen(screen.Grabber(**video))
        except screen.NotFound as e:
            fail(str(e), code=3)
    sources, notes = [], []
    now = wasapi.now()
    pinned, note = pick_output(wasapi.outputs(), output)
    if note:
        notes.append(note)
    try:
        system = wasapi.Capture("system", device=pinned)
        system.open(now)
        sources.append(system)
    except wasapi.Unavailable as e:
        notes.append(f"[PC 소리] 출력 장치를 열지 못해 PC 소리 없이 녹화합니다. ({e})")
    watch = microphone = None
    if mic:
        watch = MicWatch(read_inputs(inputs_file) or NO_INPUTS, device, lambda: read_inputs(inputs_file))
        try:
            if watch.pinned is None:
                raise wasapi.Unavailable("nodevice", "장치가 없습니다")
            microphone = wasapi.Capture("mic", device=watch.pinned["id"])
            microphone.open(now)
            sources.append(microphone)
        except wasapi.Unavailable as e:
            if watch.pinned is not None:   # 기기는 있지만 열지 못했다: 마이크 없이 녹화하고 기기를 지켜보지 않는다
                watch = None
            if watch is not None:          # 기기가 하나도 없다: 지켜보는 쪽이 알린다(「마이크: 연결된 마이크가 없어 …」)
                pass
            elif e.reason == "nodevice":
                notes.append("[마이크] 녹음 장치가 없어 마이크 없이 녹화합니다. (이 상태로는 PC에서 나는 소리만 녹음됩니다)")
            elif e.reason == "denied":
                notes.append(f"[마이크] 권한이 없어 마이크 없이 녹화합니다. ({SETTINGS})")
            else:
                notes.append(f"[마이크] 마이크를 열지 못해 마이크 없이 녹화합니다. ({e})")
    if not sources and shot is None:
        fail("녹음할 수 있는 장치가 없습니다. 출력 장치(스피커, 이어폰)와 마이크를 모두 열지 못했습니다.", code=2)
    for note in notes:
        say(note)
    kinds = [s.kind for s in sources]
    mutes.only(k for k in kinds if k in AUDIO)
    what = ("소리만" if "system" in kinds else "마이크만") + (" + 마이크" if kinds == ["system", "mic"] else "")
    if shot is not None:
        what = " + ".join(["화면"] + [name for kind, name in (("system", "PC 소리"), ("mic", "마이크")) if kind in kinds])
        sources.insert(0, shot)
    say(f"[녹화 중] {what} — 끝내려면 Ctrl-C")
    say("  상대에게는 녹화 알림이 가지 않습니다. 녹음한다고 먼저 알리세요.")
    say(f"  {out}")
    if listening:
        say(mutes.line())
    others = None
    if watch is not None:
        global mic_choice

        def swap(wanted):
            """새 기기를 먼저 연다. 열리면 앞의 것을 닫고 바꾼다. 못 열면 앞의 것으로 그대로 → 까닭"""
            nonlocal microphone
            fresh = wasapi.Capture("mic", device=wanted["id"])
            try:
                fresh.open(wasapi.now())
            except wasapi.Unavailable as e:
                return str(e) or "그 기기를 열지 못했습니다."
            sources[sources.index(microphone)] = fresh
            microphone.close()
            microphone = fresh
            return None

        def open_other(device):
            source = wasapi.Capture("mic", device=device)
            try:
                source.open(wasapi.now())
            except wasapi.Unavailable:
                return None
            return source

        watch.swap = swap
        if levels and watch.pinned is not None:
            others = watch.others = OtherMics(open_other)
            watch.update(watch.listing)
        mic_choice = mic_choices.put
        watch.announce(human=True)

    seen = ScreenWatch()

    def read(now):
        blocks = []
        for source in sources:
            blocks += source.read(now)
            if source is shot:
                seen.look(shot.grabber)
            if source.changed() and getattr(source, "device", None) is None:   # 고정한 마이크가 돌아온 것은 MicWatch가 알린다
                say(f"[장치 변경] {'PC 소리' if source.kind == 'system' else '마이크'}를 현재 기본 장치로 바꿔 계속 녹음합니다.")
        if others is not None:
            others.read(now)
        return blocks

    def close():
        for source in sources:
            source.close()
        if others is not None:
            others.close()

    return record(TrackWriter(out, [s.kind for s in sources], fragment), read, wasapi.now, levels, limit, close=close, watch=watch)


def selftest(out, live, mic, mic_rate, silent_system, levels, limit, fragment, video=False, device=None, inputs_file=None):
    watch = None
    if live and mic:   # 실제 녹화처럼 기기를 정해 고정하고 지켜본다. 빠지면 마이크를 무음으로, 돌아오면 그 기기의 주파수로 잇는다
        read = (lambda: read_inputs(inputs_file)) if inputs_file else (lambda: SELFTEST_INPUTS)
        watch = MicWatch(read() or NO_INPUTS, device, read)
        mic = watch.pinned is not None
        if mic:
            mic_rate = watch.pinned.get("rate") or mic_rate
    source = Selftest(mic, mic_rate, silent_system, video)
    writer = TrackWriter(out, (["video"] if video else []) + (["system", "mic"] if mic else ["system"]), fragment)
    if live:   # 실제 녹화와 같은 길: 실제 시간으로 넣다가 끝내라고 하면 마무리한다
        mutes.only(["system", "mic"] if mic else ["system"])
        if watch is not None:
            global mic_choice
            base = int(mic_rate)

            def resume(wanted):
                source.mic_rate, source.mic_on = int(wanted.get("rate") or base), True

            def swap(wanted):
                if wanted.get("fails"):
                    return "자체 시험: 이 기기로는 바꾸지 못하게 해 두었습니다."
                resume(wanted)
                return None

            watch.halt = lambda: setattr(source, "mic_on", False)
            watch.resume, watch.swap = resume, swap
            if levels and mic:
                watch.others = OtherMics()
                watch.update(watch.listing)
            mic_choice = mic_choices.put
        say("[녹화 중] 자체 시험 — 끝내려면 Ctrl-C")
        if listening:
            say(mutes.line())
        if watch is not None:
            watch.announce(human=False)
        began = time.perf_counter()
        return record(writer, lambda now: source.read(now - began), time.perf_counter, levels, limit, watch=watch)
    try:
        for _ in range(int((limit or 6) * 10)):   # 기다리지 않고 한 번에 쓴다
            for kind, t, data, rate in source.step():
                writer.append(kind, t, data, rate)
    except Exception:
        if writer.error is None:   # 파일에 쓰지 못한 것은 summary가 알린다
            raise
    writer.finish()
    if writer.start is None and writer.error is None:
        fail("자체 시험 실패: 파일을 쓰지 못했습니다.")
    return summary(writer)


def permissions_line(inputs_file=None):
    import wasapi
    mic = wasapi.microphone()
    if inputs_file:   # 시험용 기기 목록: 그 목록에 기기가 없으면 nodevice (막혀 있으면 그것이 먼저)
        listed = (read_inputs(inputs_file) or NO_INPUTS)["inputs"]
        mic = ("denied" if mic == "denied" else "nodevice") if not listed else ("granted" if mic == "nodevice" else mic)
    return f"screen=granted mic={mic}"   # Windows는 PC 소리를 잡는 데 권한을 묻지 않는다


def check():
    import wasapi
    has_output = wasapi.output()
    mic = {"granted": "쓸 수 있음", "denied": f"막혀 있음 ({SETTINGS})", "nodevice": "녹음 장치 없음"}[wasapi.microphone()]
    say(f"[권한] PC 소리: {'쓸 수 있음 (Windows는 따로 묻지 않습니다)' if has_output else '출력 장치 없음'}")
    say(f"[권한] 마이크: {mic}")
    return 0 if has_output else 2


USAGE = ("사용법: scribe_record.py --out <파일.mov> [--video [--display N | --window N]] [--no-mic | --mic-device ID] [--output-device ID] [--seconds N] [--levels] [--stop-on-eof]"
         " | --check | --targets | --inputs | --outputs | --listen [--no-mic | --mic-device ID] [--output-device ID] | --permissions | --ask screen|mic | --flash window N | app 이름 | display [N] [--dry-run]"
         " | --selftest <파일.mov> [--video] [--until-signal]")
FLASH_USAGE = "사용법: scribe_record.py --flash window <번호> | app <실행 파일 이름> | display [<번호>] [--dry-run]"


def main(argv):
    for stream in (sys.stdout, sys.stderr):   # 한글 Windows의 기본 글자표(cp949)에 없는 글자 때문에 녹화가 죽지 않게 한다
        stream.reconfigure(errors="replace")
    args = list(argv)

    def flag(name):
        if name in args:
            args.remove(name)
            return True
        return False

    def value(name):
        if name in args and args.index(name) + 1 < len(args):
            i = args.index(name)
            found = args[i + 1]
            del args[i:i + 2]
            return found
        return None

    def number(name, kind=float):
        raw = value(name)
        if raw is None:
            return None
        try:
            return kind(raw)
        except ValueError:
            fail(f"{name} 뒤에는 숫자를 입력하세요: {raw}", code=64)

    inputs_file, device, output = value("--inputs-file"), value("--mic-device"), value("--output-device")
    if flag("--listen"):
        dry_run, mic = flag("--dry-run"), not flag("--no-mic")
        keep_seconds = number("--keep-seconds") or KEEP_SECONDS
        if args:
            fail(USAGE, code=64)
        return listen(mic, device, output, dry_run, inputs_file, keep_seconds)
    if flag("--outputs"):
        import wasapi
        say(json.dumps({**wasapi.outputs(), "listen": True}))   # 글자는 \u로 적힌다
        return 0
    if "--flash" in args:
        import screen
        dry_run = flag("--dry-run")
        kind = value("--flash")
        if kind is None or len(args) > 1:
            fail(FLASH_USAGE, code=64)
        try:
            frames = screen.flash_frames(kind, args[0] if args else None)
        except screen.Usage:
            fail(FLASH_USAGE, code=64)
        if not frames:
            fail("화면에 보이는 것이 없어 표시하지 않았습니다.", code=3)
        if dry_run:
            say("@flash " + json.dumps([list(frame) for frame in frames]))
        else:
            screen.draw(frames)
        return 0
    if flag("--check"):
        return check()
    if flag("--inputs"):
        say(json.dumps(public(read_inputs(inputs_file) or NO_INPUTS)))   # 글자는 \u로 적힌다
        return 0
    if flag("--permissions"):
        say(permissions_line(inputs_file))
        return 0
    if flag("--targets"):
        import screen
        say(json.dumps(screen.targets()))   # 글자는 \u로 적힌다: 출력의 글자표와 상관없이 읽힌다
        return 0
    if "--ask" in args:
        if value("--ask") not in ("screen", "mic"):
            fail("사용법: scribe_record.py --ask screen|mic", code=64)
        say(permissions_line())   # Windows에는 묻는 창이 없다. 지금 상태를 답한다
        return 0
    if any(value(name) is not None for name in ("--app", "--audio-app")):
        fail("Windows에서는 앱 하나의 화면이나 소리만 따로 녹화할 수 없습니다. 화면은 창(--window)이나 모니터(--display)를 지정하세요. 소리는 PC에서 나는 소리를 모두 녹음합니다.", code=64)
    video, display, window = flag("--video"), number("--display", int), number("--window", int)
    if display is not None and window is not None:
        fail("--display와 --window 중 하나만 지정하세요.", code=64)
    if (display is not None or window is not None) and not video:
        fail("--display와 --window는 --video와 함께 지정하세요.", code=64)

    mic, levels, stop_on_eof, live = not flag("--no-mic"), flag("--levels"), flag("--stop-on-eof"), flag("--until-signal")
    silent_system = flag("--silent-system")                # 자체 시험에서 PC 소리를 무음으로
    limit = number("--seconds")
    mic_rate = number("--mic-rate", int) or 44100          # 자체 시험의 마이크 표본화 주파수
    fragment = number("--fragment") or 10.0                # 조각의 길이(초). 시험용
    test, out = value("--selftest"), value("--out")
    if args or (test is None) == (out is None):
        fail(USAGE, code=64)
    path = Path(test or out)
    if path.exists():
        fail(f"이미 있는 파일입니다: {path}")
    watch_stop(stop_on_eof)
    if test:
        return selftest(path, live, mic, mic_rate, silent_system, levels, limit, fragment, video, device, inputs_file)
    return capture(path, mic, levels, limit, fragment, {"display": display, "window": window} if video else None, device, inputs_file, output)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
