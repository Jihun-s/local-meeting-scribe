# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""듣기용 소리: 녹화의 소리 트랙을 모두 합친 작은 파일(m4a)을 캐시에 만들고, 구간 요청(Range)을 읽는다.

재생기는 보통 첫 트랙만 들려주므로(PC 소리만 들리고 마이크는 안 들린다) 합친 파일을 따로 만든다.
받아쓰기가 듣는 소리와 같은 방식(`diarize.load_audio`)으로 합친다.
"""
import hashlib
import os
import re
from pathlib import Path

RATE = 16000        # load_audio가 주는 표본율. 말소리를 듣기에는 충분하다
BIT_RATE = 32000
FRAME = 1024

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


class BadRange(Exception):
    """파일 밖을 가리키는 구간 (416)"""


class Unreadable(Exception):
    """소리를 읽지 못한 파일"""


def parse_range(header, size):
    """Range 머리 → (첫 바이트, 마지막 바이트). 구간 요청이 아니거나 우리가 다루지 않는 꼴이면 None(전체)."""
    hit = _RANGE.match((header or "").strip())
    if not hit or not (hit.group(1) or hit.group(2)):
        return None
    first, last = hit.groups()
    if not first:  # 끝에서 n바이트
        if int(last) == 0:
            raise BadRange(header)
        return max(0, size - int(last)), size - 1
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise BadRange(header)
    return start, end


VIDEO_TYPES = {".webm": "video/webm", ".mkv": "video/x-matroska"}   # 나머지(.mov, .mp4 등)는 video/mp4로 내보낸다
_ATTACHED = 0x0400   # 음악 파일의 표지 그림도 영상 트랙으로 보인다 (AV_DISPOSITION_ATTACHED_PIC)


def has_video(media):
    """녹화에 화면(영상) 트랙이 있는가. 읽지 못하면 없다고 본다."""
    import av

    try:
        with av.open(str(media)) as c:
            return any(s.type == "video" and not (getattr(getattr(s, "disposition", 0), "value", 0) & _ATTACHED) for s in c.streams)
    except Exception:
        return False


def length(media):
    """녹화의 길이(초, 반올림). 읽지 못하면 None. 머리만 읽는다(풀어 보지 않는다)."""
    import av

    try:
        with av.open(str(media)) as c:
            if c.duration:
                return round(c.duration / av.time_base)
            spans = [float(s.duration * s.time_base) for s in c.streams if s.duration and s.time_base]
            return round(max(spans)) if spans else None
    except Exception:
        return None


def listen_path(media, cache_dir):
    """이 녹화의 듣기용 파일이 있을 자리. 녹화가 바뀌면(크기·시각) 자리도 바뀐다."""
    media = Path(media)
    stat = media.stat()
    key = hashlib.sha1(f"{media.resolve()}\0{stat.st_size}\0{stat.st_mtime_ns}".encode("utf-8")).hexdigest()[:20]
    return Path(cache_dir) / f"{key}.m4a"


def build(media, dest):
    """소리 트랙을 모두 합쳐 모노 m4a로 쓴다. 다 쓴 뒤에 이름을 바꿔, 쓰다 만 파일이 남지 않게 한다."""
    import av
    import numpy as np
    from diarize import load_audio

    try:
        data = load_audio(media)
    except Exception as e:
        raise Unreadable(f"{type(e).__name__}: {e}") from e
    if not len(data):
        raise Unreadable("소리가 없습니다")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    try:
        with av.open(str(part), "w", format="mp4", options={"movflags": "faststart"}) as out:
            stream = out.add_stream("aac", rate=RATE)
            stream.bit_rate = BIT_RATE
            stream.layout = "mono"
            data = np.clip(data, -1.0, 1.0).astype(np.float32)
            for start in range(0, len(data), FRAME):
                frame = av.AudioFrame.from_ndarray(data[None, start:start + FRAME], format="fltp", layout="mono")
                frame.sample_rate = RATE
                frame.pts = start
                for packet in stream.encode(frame):
                    out.mux(packet)
            for packet in stream.encode(None):
                out.mux(packet)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


def ensure(media, cache_dir):
    """듣기용 파일의 경로. 없으면 만든다."""
    dest = listen_path(media, cache_dir)
    if not dest.exists():
        build(media, dest)
    return dest
