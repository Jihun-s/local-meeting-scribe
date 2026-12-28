# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""서버가 만든 글(거절 사유, 안내)을 화면 언어로 옮긴다: 응답을 보내는 문턱에서.

코드는 한국어로 말한다. 그 글은 기록에 남기도 하고(녹화의 마지막 말), 다른 글 속에 들어가기도 하고, 명령줄에도 그대로 나온다.
그래서 만드는 곳이 아니라 보내는 곳에서 옮긴다: 한국어 글을 한 줄씩 그 언어의 표(said_en.py …)와 맞춰 본다.

- 표의 열쇠는 코드에 적힌 한국어 한 줄이다(앞뒤 빈칸 없이). f-string의 값 자리는 {} 로 적고, 번역 쪽은 {0} {1} 로 적는다(순서를 바꿀 수 있다).
- 맞는 줄이 없으면 한국어 그대로 보낸다. 한국어 화면에서는 아무것도 하지 않는다.
- 옮기는 자리는 KEYS뿐이다. 회의 이름·받아쓴 글 같은 사용자의 글은 서버의 글과 글자까지 같아도 건드리지 않는다.

코드에 글을 더하면 tests/test_app_said.py 가 표에 없다고 알려 준다(모으는 법은 tests/said_lines.py).
"""
import importlib
import re

from . import lang

KEYS = ("error", "message", "problems")   # 서버가 만든 글을 싣는 자리: 화면이 그대로 보여 준다
HANGUL = re.compile(r"[가-힣]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_TIGHT = {"ja", "zh"}   # 문장 사이를 띄우지 않는 언어
_DEPTH = 4            # 글 속의 글을 따라 들어가는 깊이
_ready = {}


def table(code):
    """그 언어의 표 {한국어 한 줄: 번역}. 한국어이거나 표가 없으면 빈 표"""
    if code == lang.BASE or code not in lang.NAMES:
        return {}
    try:
        return importlib.import_module(f"{__package__}.said_{code}").TABLE
    except ImportError:
        return {}


def forget():
    """읽어 둔 표를 잊는다 (테스트용)"""
    _ready.clear()


def _table(code):
    if code not in _ready:
        raw = table(code)
        fixed = {k: v for k, v in raw.items() if "{}" not in k}
        shaped = sorted((k for k in raw if "{}" in k), key=lambda k: -len(k.replace("{}", "")))   # 정해진 글자가 많은 줄부터
        _ready[code] = (fixed, [(re.compile("(.*?)".join(map(re.escape, k.split("{}"))), re.S), raw[k]) for k in shaped])
    return _ready[code]


def _whole(text, code, depth):
    fixed, shaped = _table(code)
    if text in fixed:
        return fixed[text]
    for shape, there in shaped:
        m = shape.fullmatch(text)
        if m:
            return there.format(*[_line(value, code, depth + 1) for value in m.groups()])
    return None


def _line(text, code, depth=0):
    if depth > _DEPTH or not HANGUL.search(text):
        return text
    core = text.strip()
    start = text.index(core)
    told = _whole(core, code, depth)
    if told is None and text.rstrip() != text:   # 끝의 값 자리가 비어 있는 글 ("…: ")
        core = text[start:]
        told = _whole(core, code, depth)
    if told is None:   # 문장 둘을 이어 붙인 글: 문장마다
        core = text.strip()
        parts = _SENTENCE.split(core)
        each = [_whole(part, code, depth) if HANGUL.search(part) else part for part in parts]
        if len(parts) > 1 and any(one is not None and one != part for part, one in zip(parts, each)):
            glue = "" if code in _TIGHT and None not in each else " "   # 옮기지 못한 문장 옆은 띄운다
            told = glue.join(part if one is None else one for part, one in zip(parts, each))
    return text if told is None else text[:start] + told + text[start + len(core):]


def tell(text, code):
    """한국어로 적힌 서버의 글을 그 언어로. 옮길 수 없는 줄은 그대로"""
    if not isinstance(text, str) or code == lang.BASE or not HANGUL.search(text):
        return text
    fixed, shaped = _table(code)
    if not fixed and not shaped:
        return text
    return "\n".join(_line(line, code) for line in text.split("\n"))


def might(body):
    """보낼 JSON 글자에 서버가 만든 한국어 글이 있을 수 있는가 (없으면 들여다보지 않는다)"""
    return bool(HANGUL.search(body)) and any(f'"{key}":' in body for key in KEYS)


def through(data, code):
    """보낼 자료의 사본: KEYS 자리의 글(과 글의 목록)만 그 언어로 옮긴 것"""
    def say(value):
        if isinstance(value, str):
            return tell(value, code)
        if isinstance(value, list):
            return [say(one) for one in value]
        return walk(value)

    def walk(node):
        if isinstance(node, dict):
            return {key: say(value) if key in KEYS else walk(value) for key, value in node.items()}
        if isinstance(node, list):
            return [walk(one) for one in node]
        return node

    return walk(data)
