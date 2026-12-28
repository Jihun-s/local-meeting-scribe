# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""LLM이 낸 용어 후보를 사용자가 받아들이거나 거절하게 한다.

  <이름>_term-suggestions.txt  용어 마스터와 같은 줄 형식. 거절할 줄은 맨 앞에 - 를 붙인다.
  terms accept                 그대로 둔 줄은 마스터에 합치고, - 줄은 <마스터 이름>.rejected.txt에 적어 다시 제안하지 않는다.

횟수·처음 나온 시각·예문은 LLM이 말한 값이 아니라 원문에서 센 것이다.
"""
import re
from collections import namedtuple

import terms as term_master
import words
from minutes import stamp

Proposal = namedtuple("Proposal", "canonical alias count first example")  # alias가 None이면 새 용어

MIN_NEW = 2  # 새 용어는 이만큼 나와야 제안한다
REJECTED = ".rejected.txt"   # <마스터 이름>.rejected.txt: 거절한 제안. 다시 제안하지 않는다


def rejected_pairs(text):
    pairs = set()
    for t in term_master.parse(text):
        pairs |= {(t.canonical, a) for a in t.aliases} or {(t.canonical, None)}
    return pairs


def _evidence(word, lines):
    count, first, example = 0, None, ""
    for line in lines:
        n = line.text.count(word)
        if n and first is None:
            first = stamp(line.sec)
            at = line.text.find(word)
            example = line.text[max(0, at - 8): at + len(word) + 12]
        count += n
    return count, first, example


def build(notes, lines, master, rejected):
    canonicals = {t.canonical for t in master}
    aliases = {a for t in master for a in t.aliases}
    out, seen_words = [], set()
    for f in notes.term_fixes:
        seen, should = f["seen"], f["should_be"]
        if seen in canonicals or seen in aliases or seen in seen_words or (should, seen) in rejected:
            continue
        count, first, example = _evidence(seen, lines)
        if count:
            seen_words.add(seen)
            out.append(Proposal(should, seen, count, first, example))
    new = []
    for term in notes.new_terms:
        if term in canonicals or term in aliases or term in seen_words or (term, None) in rejected:
            continue
        count, first, example = _evidence(term, lines)
        if count >= MIN_NEW:
            seen_words.add(term)
            new.append(Proposal(term, None, count, first, example))
    return out + sorted(new, key=lambda p: -p.count)


def render(props, source, terms_name):
    out = [
        f"# Term suggestions — source: {source}",
        "# Keep the lines you accept, and put - in front of the lines you reject. Lines you delete are skipped this time.",
        "# If the correct spelling is wrong, change the part before =. The part after = is what the transcript says.",
        f"# Then run: {words.tool('scribe')} terms accept --terms {terms_name or '<name>'} <this file>",
        "",
    ]
    if not props:
        out.append("# (no suggestions)")
    for p in props:
        body = f"{p.canonical} = {p.alias}" if p.alias else p.canonical
        kind = "" if p.alias else "new term, "
        out.append(f"{body}   # {kind}{p.count} time{'' if p.count == 1 else 's'}, first at [{p.first}] “{p.example}”")
    return "\n".join(out) + "\n"


_SEEN = re.compile(r"(?:new term, |새 용어, )?(\d+)(?: times?, first at |곳, 처음 )\[(\d{2}:\d{2}:\d{2})\] [「“](.*)[」”]")   # 뒤쪽은 예전의 글


def seen(note):
    """render가 붙인 설명 → (횟수, 처음 나온 시각, 예문). 사람이 적은 글이면 None"""
    hit = _SEEN.fullmatch(note.strip())
    return (int(hit.group(1)), hit.group(2), hit.group(3)) if hit else None


def parse(text):
    """제안 파일 → (받아들인 용어, 거절한 용어). 자동으로 붙은 설명은 버린다."""
    keep, drop = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("-"):
            drop.append(line[1:])
        else:
            keep.append(line)
    accepted, rejected = term_master.parse("\n".join(keep)), term_master.parse("\n".join(drop))
    for t in accepted + rejected:
        t.note = ""
    return accepted, rejected


def _line(term):
    body = f"{term.canonical} = {', '.join(term.aliases)}" if term.aliases else term.canonical
    return body + (f"   # {term.note}" if term.note else "")


def merge_into_master(master_text, accepted):
    """받아들인 용어를 마스터 글에 합친다 → (새 글, 새 용어 수, 새 표기 수). 다른 줄과 주석은 건드리지 않는다."""
    lines = master_text.splitlines()
    where = {}
    for i, raw in enumerate(lines):
        parsed = term_master.parse(raw)
        if parsed:
            where.setdefault(parsed[0].canonical, i)
    canonicals = set(where) | {t.canonical for t in accepted}
    new_terms = new_aliases = 0
    for term in accepted:
        fresh = [a for a in term.aliases if a not in canonicals]
        if term.canonical in where:
            current = term_master.parse(lines[where[term.canonical]])[0]
            add = [a for a in fresh if a not in current.aliases]
            if add:
                current.aliases += add
                lines[where[term.canonical]] = _line(current)
                new_aliases += len(add)
        else:
            where[term.canonical] = len(lines)
            lines.append(_line(term_master.Term(term.canonical, fresh)))
            new_terms += 1
            new_aliases += len(fresh)
    if not new_terms and not new_aliases:
        return master_text, 0, 0
    return "\n".join(lines) + "\n", new_terms, new_aliases


def rejected_path(master_path):
    return master_path.with_name(master_path.stem + REJECTED)


def accept(master_path, accepted, rejected):
    """받아들인 용어를 마스터 파일에 합치고, 거절한 것은 옆의 거절 목록에 적는다.
    → (새 용어 수, 새 표기 수, 거절 목록 파일 또는 None, 치환에서 확인할 점)"""
    before = master_path.read_text(encoding="utf-8-sig") if master_path.is_file() else ""
    after, n_terms, n_aliases = merge_into_master(before, accepted)
    if after != before:
        master_path.parent.mkdir(parents=True, exist_ok=True)
        master_path.write_text(after, encoding="utf-8")
    rpath = None
    if rejected:
        rpath = rejected_path(master_path)
        old = rpath.read_text(encoding="utf-8-sig") if rpath.is_file() else ""
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(append_rejected(old, rejected), encoding="utf-8")
    return n_terms, n_aliases, rpath, term_master.check(term_master.parse(after))


def append_rejected(text, rejected):
    have = rejected_pairs(text)
    lines = text.splitlines()
    for term in rejected:
        for pair in [(term.canonical, a) for a in term.aliases] or [(term.canonical, None)]:
            if pair not in have:
                have.add(pair)
                lines.append(f"{pair[0]} = {pair[1]}" if pair[1] else pair[0])
    return "\n".join(lines) + "\n" if lines else ""
