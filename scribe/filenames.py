# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의의 파일 이름 뒤에 붙는 것과, 화자 파일 안의 정해진 글. 화면 언어와 상관없이 영어다.

예전에는 한국어였다(<이름>_화자.txt, 「화자A: …」). 그것도 계속 읽는다. 옛 이름의 파일만 있으면 거기에 이어서 쓴다
(정리 단추가 새 이름으로 바꾼다: app/tidy.py). 같은 것이 두 이름으로 있으면 새 이름의 것을 쓴다.
"""
import itertools
import os
import re
import unicodedata
from pathlib import Path

SPEAKERS, VOICES = "_speakers.txt", "_speakers.json"      # 화자 구분, 묶음별 목소리
MINUTES, NOTES = "_minutes.md", "_minutes.json"           # 회의록, 회의록의 구조
PREVIOUS = "_minutes.previous.md"                         # 회의록을 다시 만들 때 직전 것 하나
EDITED = "_minutes.edited.md"                             # 손으로 고친 회의록을 새로 쓰기 전에 남긴 것. 덮어쓰지 않는다(둘째부터 _minutes.edited.2.md)
ASIDE = "_set-aside"                                      # 받아쓰기(.txt, .srt)와 이름이 같던 사용자의 파일을 비켜 둔 것: <이름>_set-aside.txt. 회의의 것이 아니다
TERMS, INFO = "_term-suggestions.txt", "_info.json"       # 용어 제안, 회의에 대해 적어 둘 것(제목 등)
_WAS = {SPEAKERS: "_화자.txt", VOICES: "_화자.json", MINUTES: "_회의록.md", NOTES: "_회의록.json", PREVIOUS: "_회의록.이전.md",
        TERMS: "_용어제안.txt", INFO: "_정보.json"}
_SAVED = re.compile(r"_회의록\.([a-z]{2})\.md")
_EDITED = re.compile(r"_minutes\.edited(?:\.\d+)?\.md")
_ASIDE = re.compile(rf"{ASIDE}(?:\.\d+)?\.(?:txt|srt)$", re.I)


def saved(lang):
    """번역한 회의록을 저장하는 이름"""
    return f"_minutes.{lang}.md"


def old(suffix):
    """예전의 이름"""
    return _WAS.get(suffix) or suffix.replace("_minutes.", "_회의록.")


def _now(tail):
    """옛 이름 뒤에 붙은 것 → 새것. 옛것이 아니면 None"""
    hit = _SAVED.fullmatch(tail)
    return saved(hit.group(1)) if hit else next((new for new, was in _WAS.items() if tail == was), None)


def current(base, name):
    """그 회의(base)의 옛 이름의 파일이면 새 이름, 아니면 그대로"""
    flat, base = (unicodedata.normalize("NFC", str(x)) for x in (name, base))
    new = _now(flat[len(base):]) if flat.startswith(base) else None
    return base + new if new else name


def is_old(name):
    name = unicodedata.normalize("NFC", str(name))
    return name.endswith(tuple(_WAS.values())) or bool(_SAVED.search(name))


def split(name, suffix):
    """그 종류의 파일(새 이름이든 옛 이름이든)의 이름 → 회의의 이름(적힌 글자 그대로). 아니면 None"""
    tails = (suffix, old(suffix), unicodedata.normalize("NFD", old(suffix)))   # Mac의 디스크에는 분리형 이름이 있을 수 있다
    return next((name.removesuffix(s) for s in tails if name.endswith(s)), None)


def find(folder, base, suffix):
    """그 폴더에서 읽고 쓸 파일. 옛 이름의 것만 있으면 그것"""
    new, was = Path(folder) / f"{base}{suffix}", Path(folder) / f"{base}{old(suffix)}"
    return was if was.is_file() and not new.is_file() else new


def numbered(folder, base, suffix):
    """덮어쓰지 않는 파일에 쓸 이름들을 차례로: <이름>_minutes.edited.md, <이름>_minutes.edited.2.md …"""
    head, _, ext = suffix.rpartition(".")
    base = unicodedata.normalize("NFC", str(base))
    for n in itertools.count(1):
        yield Path(folder) / f"{base}{head}{'' if n == 1 else f'.{n}'}.{ext}"


def edited(folder, base):
    """그 회의의, 손으로 고친 회의록을 남긴 것들"""
    base = unicodedata.normalize("NFC", str(base))
    try:   # 이름만 보고 먼저 추린다: 회의가 다 한 폴더에 있으면 회의마다 그 폴더 전체를 훑게 된다
        there = sorted(name for name in os.listdir(folder) if "_minutes.edited" in name)
    except OSError:
        return []
    flat = [(name, unicodedata.normalize("NFC", name)) for name in there]
    return [Path(folder) / name for name, nfc in flat if nfc.startswith(base) and _EDITED.fullmatch(nfc[len(base):])]


def is_aside(name):
    """비켜 둔 사용자의 파일인가. 자막(.srt)이라도 회의로 읽지 않는다"""
    return bool(_ASIDE.search(name))


def tail(path):
    """따로 남긴 파일을 화면에 말할 때의 이름: 「…_minutes.edited.md」. 회의의 이름은 사용자의 글이라 넣지 않는다"""
    name = Path(path).name
    return "…" + name[name.rindex("_"):]


# --- 화자 파일 안의 글 ---

WHO = r"(?:Speaker |화자)"   # 화자의 글자(A, B …) 앞에 붙는 말
TALK, NAMED, GUESSED = "# Speaking time: ", "# Names: ", "# Names (guessed): "
WAS_TALK, WAS_NAMED, WAS_GUESSED = "# 발언 시간: ", "# 이름: ", "# 이름(추정): "
_MAYBE = re.compile(r"\s*※(\d{2}:\d{2}:\d{2})(?: Speaker (\S+)\?|부근 화자(\S+)일 가능성)\s*$")


def speaker(label):
    return f"Speaker {label}"


def maybe(when, label):
    """발언 끝에 붙이는 표시: 그 시각에 다른 화자일 수 있다"""
    return f" ※{when} {speaker(label)}?"


def split_maybe(body):
    """발언 → (표시를 뗀 글, (시각, 화자) 또는 None)"""
    hit = _MAYBE.search(body)
    return (body[:hit.start()], (hit.group(1), hit.group(2) or hit.group(3))) if hit else (body, None)
