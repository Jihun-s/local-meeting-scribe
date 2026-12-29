# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""용어 마스터: 읽기, whisper 힌트, 규칙 치환.

파일 형식 (UTF-8, 한 줄에 용어 하나. 위에 있을수록 우선):

    # 줄 맨 앞이나 공백 뒤의 #부터는 주석
    Kubernetes = クバネティス, クーベネティス   # = 뒤는 잘못 받아쓰이는 표기
    ステージング
    C#

같은 파일을 세 군데서 쓴다.
  - 힌트: 정식 표기를 위에서부터 223토큰까지 whisper 프롬프트에 넣는다 (hint)
  - 규칙 치환: 잘못 받아쓰인 표기를 정식 표기로 바꾼다 (Replacer)
  - 정돈(LLM 애드온): 목록 전체와 용어 줄의 주석(설명)을 참고 자료로 준다

이 모듈은 무거운 패키지를 import하지 않는다.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import filenames

HINT_LIMIT = 223  # faster-whisper의 hotwords와 같음: max_length(448) // 2 - 1


@dataclass
class Term:
    canonical: str
    aliases: list = field(default_factory=list)
    note: str = ""


@dataclass
class Loaded:
    terms: list
    file: Path | None = None    # 읽은 파일. 쉼표 목록이면 None
    looked: Path | None = None  # 이름처럼 생긴 값인데 파일이 없었을 때 찾아본 경로


_COMMENT = re.compile(r"(?:^|\s)#")


def _split_comment(line):
    m = _COMMENT.search(line)
    if not m:
        return line.strip(), ""
    return line[: m.start()].strip(), line[m.end():].strip()


def parse(text):
    out, index = [], {}
    for raw in text.lstrip("﻿").splitlines():
        body, note = _split_comment(raw)
        canonical, _, rest = body.partition("=")
        canonical = canonical.strip()
        if not canonical:
            continue
        term = index.get(canonical)
        if term is None:
            term = index[canonical] = Term(canonical, [], note)
            out.append(term)
        elif note and not term.note:
            term.note = note
        for alias in (a.strip() for a in re.split(r"[,、]", rest)):
            if alias and alias != canonical and alias not in term.aliases:
                term.aliases.append(alias)
    return out


def load(value, data_dir):
    """--terms 값을 읽는다. ① 이름(<데이터 폴더>/terms/<값>.txt) ② 파일 경로 ③ 쉼표 목록 순서."""
    named = Path(data_dir) / "terms" / f"{value}.txt"
    path = named if named.is_file() else Path(value).expanduser()
    if path.is_file():
        return Loaded(parse(path.read_text(encoding="utf-8-sig")), file=path)
    if re.search(r"[\\/]", value) or value.lower().endswith(".txt"):
        raise FileNotFoundError(f"용어 파일이 없습니다: {path}")
    items = parse("\n".join(value.split(",")))
    name_like = not re.search(r"[,、=]", value)  # 이름으로 준 것 같은데 파일이 없으면 알려 준다
    return Loaded(items, looked=named if name_like else None)


def hint(terms, encode, limit=HINT_LIMIT):
    """정식 표기를 위에서부터 「、」로 이어 limit 토큰을 넘지 않는 데까지 넣는다. (토큰, 들어간 용어 수)"""
    names = [t.canonical for t in terms]
    best, used = [], 0
    for n in range(1, len(names) + 1):
        tokens = list(encode(" " + "、".join(names[:n])))
        if len(tokens) > limit:
            break
        best, used = tokens, n
    return best, used


_ALNUM = "A-Za-z0-9"


def _pattern(s):
    """영문·숫자로 시작하거나 끝나는 표기는 다른 단어의 일부일 때 맞지 않게 한다."""
    p = re.escape(s)
    if re.match(f"[{_ALNUM}]", s[0]):
        p = f"(?<![{_ALNUM}])" + p
    if re.match(f"[{_ALNUM}]", s[-1]):
        p = p + f"(?![{_ALNUM}])"
    return p


class Replacer:
    """잘못 받아쓰인 표기 → 정식 표기. 긴 표기부터, 한 번에 훑는다(바꾼 글자를 다시 바꾸지 않는다)."""

    def __init__(self, terms):
        canon = {t.canonical for t in terms}
        self.target = {}
        for t in terms:
            for alias in t.aliases:
                if alias not in canon:  # 어떤 용어의 정식 표기는 바꾸지 않는다
                    self.target.setdefault(alias, t.canonical)
        self.active = bool(self.target)
        self.counts = {}
        # 정식 표기도 함께 넣어 먼저 맞게 한다: 정식 표기 안에 든 표기를 건드리지 않기 위해서다
        keys = sorted(set(self.target) | canon, key=len, reverse=True)
        self._re = re.compile("|".join(_pattern(k) for k in keys)) if self.active else None

    def _sub(self, m):
        found = m.group(0)
        to = self.target.get(found)
        if to is None:
            return found
        self.counts[found] = self.counts.get(found, 0) + 1
        return to

    def __call__(self, text):
        return self._re.sub(self._sub, text) if self.active else text

    def summary(self):
        return [f"{alias}→{self.target[alias]} {n}곳" for alias, n in self.counts.items()]


_STAMP = re.compile(rf"^\[\d{{2}}:\d{{2}}:\d{{2}}\] (?:{filenames.WHO}(?:[A-Z]+|\?): )?")


def apply_to_lines(text, replacer):
    """받아쓰기 결과(.txt, .srt, _speakers.txt)의 글에만 치환을 적용한다. 시각과 화자 표기·SRT 번호·# 머리줄은 그대로 둔다."""
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        eol = line[len(body):]
        if body.startswith("#") or body.isdigit() or "-->" in body:
            out.append(line)
            continue
        m = _STAMP.match(body)
        head = m.group(0) if m else ""
        out.append(head + replacer(body[len(head):]) + eol)
    return "".join(out)


def check(terms):
    """치환에서 문제가 될 수 있는 곳을 사람이 읽을 문장으로 돌려준다."""
    problems = []
    canon = {t.canonical for t in terms}
    owner = {}
    for t in terms:
        for alias in t.aliases:
            if alias in canon:
                problems.append(f"「{alias}」: 「{t.canonical}」의 잘못된 표기로 등록돼 있지만 다른 용어의 정식 표기입니다. 바꾸지 않습니다")
            elif owner.setdefault(alias, t.canonical) != t.canonical:
                problems.append(f"「{alias}」: 「{owner[alias]}」와 「{t.canonical}」 양쪽에 등록돼 있습니다. 먼저 나온 「{owner[alias]}」로 바꿉니다")
            if len(alias) == 1:
                problems.append(f"「{alias}」: 한 글자짜리 표기라서 의도하지 않은 곳이 바뀔 수 있습니다")
    return problems
