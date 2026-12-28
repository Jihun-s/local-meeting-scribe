# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""받아쓴 결과를 다루는 작은 조각들: 시각 적는 꼴, 결과 파일의 이름, 모델이 낸 구간 다듬기, 도는 동안 내보내는 줄.

앞단(transcribe.py)과 엔진(engine_*.py)이 같이 쓴다. 엔진 패키지를 불러오지 않는다.
(transcribe.py에 두면, 그 파일이 스크립트로 실행될 때 엔진이 `import transcribe`로 같은 파일을 한 번 더 읽게 된다.)
"""
import os
import re
import unicodedata
from pathlib import Path

import filenames
import progress
from diarize import ts


def srt_ts(sec):
    ms = max(0, round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def hms_ms(sec):
    ms = round(sec * 1000)
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d}.{ms % 1000:03d}"


def line_printer(show, total=None):
    """받아쓰는 동안 부를 on_line(시작 시각, 글자): 화면에는 [hh:mm:ss] 글자, 앱에는 진행 줄. show는 글자를 보여 주기 전에 거치는 치환"""

    def on_line(start, text):
        print(f"[{ts(start)}] {show(text)}", flush=True)
        progress.emit("transcribe", float(start), total)

    return on_line


_LINE = re.compile(r"^\[([\d:.]+) --> [\d:.]+\]\s?(.*)$", re.S)


def verbose_reader(tmap, on_line, stop=None):
    """mlx-whisper의 verbose 출력([mm:ss.mmm --> …] 텍스트)을 읽어 on_line(원래 시각, 글자)로 넘기는, print 대신 끼울 함수"""

    def _print(*args, **kw):
        m = _LINE.match(" ".join(map(str, args)))
        if m and m.group(2).strip():
            sec = sum(float(p) * 60 ** i for i, p in enumerate(reversed(m.group(1).split(":"))))
            if stop is not None and sec >= stop:   # 결과에 넣지 않을 줄이다 (real_segments와 같은 기준)
                return
            on_line(tmap(sec), m.group(2).strip())

    return _print


def progress_printer(tmap, fix, total=None, stop=None):
    """mlx-whisper의 verbose 출력([mm:ss.mmm --> …] 텍스트)을 원래 시각의 [hh:mm:ss] 텍스트로 바꿔 내보낸다."""
    return verbose_reader(tmap, line_printer(fix, total), stop)


def real_segments(segments, total, tail=0.0):
    """모델이 낸 구간 가운데 실제로 준 소리 위에 있는 것만, 끝을 소리 길이(total초)에 맞춰 돌려준다.
    마지막 30초 창에 소리가 조금만 남으면 나머지는 무음으로 채워지고, 모델은 거기에 없는 말(「ご視聴ありがとうございました」 등)을
    지어내 30초짜리 구간으로 낸다. 마지막 말소리 뒤에 붙인 여유(tail초) 안에서 시작하는 구간은 말이 아니므로 버린다."""
    out = []
    for s in segments:
        if tail and s["start"] >= total - tail:
            continue
        out.append({**s, "end": min(s["end"], total)})
    return out


_CUE = re.compile(r"\d+\n(\d+):(\d\d):(\d\d),(\d{3}) --> [\d:,]+\n(.*)\n\n")


def _as_written(txt, srt):
    """두 파일이 이 프로그램이 같이 쓴 그대로인가: .srt의 구간마다 .txt에 같은 시각([hh:mm:ss])과 같은 글의 줄이 있고, 그 밖의 것은 없다.
    시각이 있는 줄만 보고 정하지 않는다: 사람의 메모나 다른 도구의 받아쓰기도 그 꼴일 수 있다. 사람이 고친 결과도 그대로가 아니다.
    두 파일의 꼴은 처음부터 같았다. 줄 끝(CRLF)과 BOM은 읽으면서 맞춘다."""
    try:
        lines, cues = (Path(p).read_text(encoding="utf-8-sig") for p in (txt, srt))
    except (OSError, UnicodeDecodeError):
        return False
    found, said = list(_CUE.finditer(cues)), lines.split("\n")
    if "".join(c.group(0) for c in found) != cues or len(said) != len(found) + 1 or said.pop():
        return False
    for line, cue in zip(said, found):
        h, m, s, ms = map(int, cue.groups()[:4])
        start = (h * 60 + m) * 60 + s
        if line not in {f"[{ts(sec)}] {cue.group(5)}" for sec in (start, max(0, start - (ms == 0)))}:   # .txt는 초 아래를 버리고 .srt는 반올림한다
            return False
    return True


def make_room(txt, srt):
    """받아쓴 결과를 쓰기 전에: 그 이름의 파일이 이 프로그램이 쓴 그대로가 아니면 이름을 바꿔 비켜 둔다 → 바꾼 이름의 파일들.
    둘 가운데 하나라도 아니면 있는 것을 다 비켜 둔다(같은 번호로). 하나라도 바꾸지 못하면 다 제자리에 두고 OSError."""
    pair = [Path(txt), Path(srt)]
    there = [p for p in pair if p.is_file() and p.stat().st_size]
    if not there or _as_written(txt, srt):
        return []
    spots = next(spots for spots in zip(*(filenames.numbered(p.parent, p.stem, filenames.ASIDE + p.suffix) for p in pair))
                 if not any(spot.exists() for spot in spots))
    moved = []
    try:
        for p, spot in zip(pair, spots):
            if p in there:
                moved.append((p, p.rename(spot)))
    except OSError:   # 다른 프로그램이 열어 둔 파일 등
        for p, spot in moved:
            spot.rename(p)
        raise
    return [spot for _, spot in moved]


def result_name(src):
    """결과 파일(.txt, .srt, _speakers.txt …)의 이름. 녹화 파일의 이름에서 확장자를 떼고 조합형(NFC)으로 맞춘다.
    macOS의 녹화 도구가 만든 파일은 한글·가나가 분리형(NFD)으로 저장되는데, 결과까지 그 꼴이면 동기화된 Windows에서 자모가 풀려 보인다."""
    return unicodedata.normalize("NFC", os.path.splitext(os.path.basename(src))[0])
