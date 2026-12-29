# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""받아쓰기에서 회의록을 만든다.

  받아쓰기(.txt, 있으면 _speakers.txt) → 조각 → 조각마다 메모(LLM, JSON) → 검증 → 조립 → 요약(LLM) → <이름>_minutes.md

LLM에 맡기는 것은 「조각에서 메모 뽑기」와 「요약 쓰기」뿐이다. 시각 맞추기, 원문에 없는 제안 버리기,
목록 합치기, 회의록 틀은 여기서 한다. 원본 받아쓰기 파일은 고치지 않는다.
"""
import hashlib
import json
import re
import shutil
import time
from collections import namedtuple
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import appdata
import filenames
import translate
import vendors
import words
from brain import BrainError

Line = namedtuple("Line", "sec speaker text")

_LINE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\] (.*)$")
_SPEAKER = re.compile(rf"^{filenames.WHO}([A-Z]+|\?): (.*)$", re.S)
_TIMES = re.compile(rf"{filenames.WHO}(\S+) (\d{{2}}:\d{{2}}:\d{{2}})")


def stamp(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def to_sec(value):
    m = re.fullmatch(r"\s*\[?(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\]?\s*", str(value))
    if not m:
        return None
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def read_lines(text):
    """.txt(`[hh:mm:ss] 텍스트`)와 _speakers.txt(`[hh:mm:ss] Speaker A: 텍스트`)를 읽는다."""
    out = []
    for raw in text.splitlines():
        m = _LINE.match(raw.strip())
        if not m:
            continue
        sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        body, speaker = filenames.split_maybe(m.group(4))[0], None
        sm = _SPEAKER.match(body)
        if sm:
            speaker, body = sm.group(1), sm.group(2)
        if body.strip():
            out.append(Line(sec, speaker, body.strip()))
    return out


def with_speakers(lines, speaker_lines):
    """받아쓰기 줄마다, 그 시각까지 마지막으로 시작한 화자 단락의 화자를 붙인다."""
    out, k, current = [], 0, None
    for line in lines:
        while k < len(speaker_lines) and speaker_lines[k].sec <= line.sec:
            current = speaker_lines[k].speaker
            k += 1
        out.append(line._replace(speaker=current))
    return out


def speaker_times(text):
    for raw in text.splitlines():
        if raw.startswith((filenames.TALK, filenames.WAS_TALK)):
            return _TIMES.findall(raw)
    return []


def chunk(lines, limit):
    chunks, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line.text) > limit:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line.text)
    if cur:
        chunks.append(cur)
    return chunks


def chunk_text(lines):
    return "\n".join(
        f"[{stamp(l.sec)}] {l.speaker}: {l.text}" if l.speaker else f"[{stamp(l.sec)}] {l.text}" for l in lines
    )


# --- 메모 ---

@dataclass
class Notes:
    topics: list = field(default_factory=list)      # {t, title, points}
    decisions: list = field(default_factory=list)   # {t, text}
    actions: list = field(default_factory=list)     # {t, who, what, due}
    open: list = field(default_factory=list)        # {t, text}
    term_fixes: list = field(default_factory=list)  # {t, seen, should_be, why}
    new_terms: list = field(default_factory=list)   # [str]
    dropped: int = 0                                # 원문에 없어서 버린 용어 제안 수


def _obj(props):
    return {"type": "object", "properties": {k: {"type": "string"} for k in props}, "required": list(props)}


NOTES_SCHEMA = {
    "type": "object",
    "properties": {
        "topics": {"type": "array", "items": {
            "type": "object",
            "properties": {"t": {"type": "string"}, "title": {"type": "string"},
                           "points": {"type": "array", "items": {"type": "string"}}},
            "required": ["t", "title", "points"]}},
        "decisions": {"type": "array", "items": _obj(["t", "text"])},
        "actions": {"type": "array", "items": _obj(["t", "who", "what", "due"])},
        "open": {"type": "array", "items": _obj(["t", "text"])},
        "term_fixes": {"type": "array", "items": _obj(["t", "seen", "should_be", "why"])},
        "new_terms": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["topics", "decisions", "actions", "open", "term_fixes", "new_terms"],
}


def _json_object(reply):
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(reply[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _s(value):
    return value.strip() if isinstance(value, str) else ""


def _items(data, key):
    value = data.get(key)
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _is_term_fix(seen, should):
    """용어의 표기 바로잡기만 받는다. 글자를 덧붙이거나 뺀 것, 문장 고치기는 치환 규칙으로 쓰면 위험하다."""
    if seen in should or should in seen:
        return False
    return not re.search(r"[、。，．]", seen + should) and max(len(seen), len(should)) <= 24


def parse_notes(reply, lines):
    """LLM의 답을 검증해 Notes로. JSON이 아니면 None."""
    data = _json_object(reply)
    if data is None:
        return None
    secs = [l.sec for l in lines]
    body = "\n".join(l.text for l in lines)

    def snap(value):
        sec = to_sec(value)
        return stamp(secs[0] if sec is None else min(secs, key=lambda s: abs(s - sec)))

    notes = Notes()
    for it in _items(data, "topics"):
        if _s(it.get("title")):
            points = it.get("points") if isinstance(it.get("points"), list) else []
            notes.topics.append({"t": snap(it.get("t")), "title": _s(it["title"]), "points": [_s(p) for p in points if _s(p)]})
    for key in ("decisions", "open"):
        for it in _items(data, key):
            if _s(it.get("text")):
                getattr(notes, key).append({"t": snap(it.get("t")), "text": _s(it["text"])})
    for it in _items(data, "actions"):
        if _s(it.get("what")):
            notes.actions.append({"t": snap(it.get("t")), "who": _s(it.get("who")), "what": _s(it["what"]), "due": _s(it.get("due"))})
    for it in _items(data, "term_fixes"):
        seen, should = _s(it.get("seen")), _s(it.get("should_be"))
        if seen and should and seen in body and _is_term_fix(seen, should):
            notes.term_fixes.append({"t": snap(it.get("t")), "seen": seen, "should_be": should, "why": _s(it.get("why"))})
        else:
            notes.dropped += 1
    new_terms = data.get("new_terms") if isinstance(data.get("new_terms"), list) else []
    for term in new_terms:
        if not _s(term):
            continue
        if _s(term) in body and len(_s(term)) > 1 and not _s(term).isdigit():
            notes.new_terms.append(_s(term))
        else:
            notes.dropped += 1
    return notes


def assemble(all_notes):
    out = Notes()
    for n in all_notes:
        out.dropped += n.dropped
        for t in n.topics:
            if out.topics and out.topics[-1]["title"] == t["title"]:
                out.topics[-1]["points"] += [p for p in t["points"] if p not in out.topics[-1]["points"]]
            else:
                out.topics.append({**t, "points": list(t["points"])})
        for key, ident in (("decisions", "text"), ("open", "text"), ("actions", "what")):
            have = {x[ident] for x in getattr(out, key)}
            for x in getattr(n, key):
                if x[ident] not in have:
                    have.add(x[ident])
                    getattr(out, key).append(x)
        have = {(f["seen"], f["should_be"]) for f in out.term_fixes}
        for f in n.term_fixes:
            if (f["seen"], f["should_be"]) not in have:
                have.add((f["seen"], f["should_be"]))
                out.term_fixes.append(f)
        out.new_terms += [t for t in n.new_terms if t not in out.new_terms]
    for key in ("decisions", "open", "actions"):
        getattr(out, key).sort(key=lambda x: x["t"])
    return out


# --- 회의록 ---

LABELS = {
    "ja": {"minutes": "議事録", "source": "元ファイル", "made": "作成", "brain": "モデル", "default_model": "{}のデフォルトモデル", "speaker": "話者",
           "voice": "声による推定", "summary": "概要", "topics": "議題", "decisions": "決定事項", "actions": "TODO",
           "open": "未解決・確認事項", "terms": "用語メモ", "due": "期限", "none": "なし", "likely": "と思われる",
           "skipped": "処理できなかった区間", "check": "文字起こしと要約は自動生成です。数字・人名・決定事項は録音で確認してください。"},
    "ko": {"minutes": "회의록", "source": "원본", "made": "작성", "brain": "모델", "default_model": "{} 기본 모델", "speaker": "화자",
           "voice": "목소리로 추정", "summary": "개요", "topics": "안건", "decisions": "결정 사항", "actions": "할 일",
           "open": "미해결·확인 사항", "terms": "용어 메모", "due": "기한", "none": "없음", "likely": "로 보임",
           "skipped": "처리하지 못한 구간", "check": "받아쓰기와 요약은 자동 생성입니다. 숫자·사람 이름·결정 사항은 녹음으로 확인하세요."},
    "en": {"minutes": "Minutes", "source": "Source", "made": "Created", "brain": "Model", "default_model": "{} default model", "speaker": "Speaker ",
           "voice": "estimated from voice", "summary": "Summary", "topics": "Topics", "decisions": "Decisions", "actions": "Action items",
           "open": "Open questions", "terms": "Term notes", "due": "due", "none": "none", "likely": " (probably)",
           "skipped": "Ranges that could not be processed", "check": "Transcript and summary are generated automatically. Check numbers, names and decisions against the recording."},
}

_MODEL_NAMES = {L["brain"] for L in LABELS.values()} | {"애드온", "アドオン", "Add-on"}   # 예전 회의록은 「애드온」으로 적었다
_MADE_NAMES = {L["made"] for L in LABELS.values()}
_VENDOR_NAMES = {v["name"] for v in vendors.VENDORS.values()}


def model_name(label, lang):
    """회의록에 적을 모델 이름. 회사 도구를 기본 모델로 부르면 이름만 남으므로(「Codex」) 기본 모델이라고 적는다"""
    return LABELS[lang]["default_model"].format(label) if label in _VENDOR_NAMES else label


def made_by(markdown):
    """회의록 머리 줄에서 쓴 모델과 날짜: {"model", "date"}. 그 줄이 없으면 None (구조 파일이 없는 예전 회의록을 읽을 때)"""
    for line in markdown.splitlines()[:8]:
        if not line.startswith("- "):
            continue
        parts = [part.partition(": ") for part in line[2:].split("  /  ")]   # 원본 / 작성 / 모델
        if len(parts) == 3 and parts[1][0] in _MADE_NAMES and parts[2][0] in _MODEL_NAMES and parts[2][2].strip():
            return {"model": parts[2][2].strip(), "date": parts[1][2].strip()}
        return None   # 머리 줄은 첫 목록 줄이다
    return None


def detect_language(texts):
    """회의록을 쓸 언어: 가장 많은 줄의 언어. 회의록을 쓸 수 없는 언어(중국어 등)거나 알 수 없으면 영어"""
    found = translate.main_language(texts)
    return found if found in LANGUAGE else "en"


def render(notes, meta, lang):
    L = LABELS[lang]
    none = f"- ({L['none']})"
    names = meta.get("names") or {}  # {묶음: 이름} — 추정은 이름 뒤에 ?가 붙어 온다
    labels = {k for k, _ in meta.get("speakers") or []}

    # 애드온이 묶음 글자 대신 그때 알려 준 이름으로 적은 것은 묶음으로 되돌린다. 이름을 고치면 따라가게
    then = {n.rstrip("?"): k for k, n in (meta.get("names_then") or names).items()}

    def person(who):
        who = who if who in labels else then.get(who, who)
        if who in labels:
            return names.get(who) or f"{L['speaker']}{who}"
        return who

    out = [f"# {L['minutes']}: {meta.get('title') or meta['source']}", ""]
    out.append(f"- {L['source']}: {meta['source']}  /  {L['made']}: {meta['date']}  /  {L['brain']}: {model_name(meta['brain'], lang)}")
    if meta.get("speakers"):
        out.append(f"- {L['speaker'].strip()}: " + ", ".join(
            f"{names[k]}({L['speaker']}{k}) {v}" if k in names else f"{L['speaker']}{k} {v}" for k, v in meta["speakers"]
        ) + f" ({L['voice']})")
    out += [f"- {L['check']}", "", f"## {L['summary']}", "", meta.get("summary") or none, "", f"## {L['topics']}", ""]
    if not notes.topics:
        out += [none, ""]
    for t in notes.topics:
        out += [f"### [{t['t']}] {t['title']}", ""] + [f"- {p}" for p in t["points"]] + [""]
    out += [f"## {L['decisions']}", ""] + ([f"- [{d['t']}] {d['text']}" for d in notes.decisions] or [none]) + [""]
    actions = []
    for a in notes.actions:
        who = person(a["who"]) + " — " if a["who"] else ""
        due = f" ({L['due']}: {a['due']})" if a["due"] else ""
        actions.append(f"- [{a['t']}] {who}{a['what']}{due}")
    out += [f"## {L['actions']}", ""] + (actions or [none]) + [""]
    out += [f"## {L['open']}", ""] + ([f"- [{o['t']}] {o['text']}" for o in notes.open] or [none]) + [""]
    fixes = [f"- [{f['t']}] 「{f['seen']}」→「{f['should_be']}」{L['likely']}" + (f" ({f['why']})" if f["why"] else "")
             for f in notes.term_fixes]
    out += [f"## {L['terms']}", ""] + (fixes or [none]) + [""]
    if meta.get("skipped"):
        out += [f"## {L['skipped']}", ""] + [f"- {a}–{b}" for a, b in meta["skipped"]] + [""]
    return "\n".join(out)


# --- 끝까지 돌리기 ---

PROMPTS = Path(__file__).resolve().parent / "prompts"
LANGUAGE = {"ja": "Japanese", "ko": "Korean", "en": "English"}
SUMMARY_SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}, "summary": {"type": "string"}},
                  "required": ["title", "summary"]}


def prompt(name, **values):
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def find_transcript(source, out_dir=None):
    """원본·.txt·.srt·_speakers.txt 어느 것을 줘도 (이름, 받아쓰기 .txt, _speakers.txt 또는 None)을 찾는다."""
    p = Path(source)
    base = filenames.split(p.name, filenames.SPEAKERS)
    if base is not None:
        folder = p.parent
    elif p.suffix.lower() in (".txt", ".srt"):
        base, folder = p.stem, p.parent
    else:
        base, folder = p.stem, Path(out_dir) if out_dir else p.parent
    txt = folder / f"{base}.txt"
    if not txt.is_file():
        raise FileNotFoundError(f"받아쓰기 파일이 없습니다: {txt}\n  먼저 {words.tool('transcribe')} <파일> 로 받아쓰세요.")
    speakers = filenames.find(folder, base, filenames.SPEAKERS)
    return base, txt, speakers if speakers.is_file() else None


def digest(notes, points=True):
    out = ["Topics:"]
    for t in notes.topics:
        out.append(f"[{t['t']}] {t['title']}")
        if points:
            out += [f"  - {p}" for p in t["points"]]
    out += ["", "Decisions:"] + [f"- {d['text']}" for d in notes.decisions]
    out += ["", "Action items:"] + [f"- {a['who']}: {a['what']} {a['due']}".rstrip() for a in notes.actions]
    out += ["", "Open questions:"] + [f"- {o['text']}" for o in notes.open]
    return "\n".join(out)


def _people(speaker_text):
    """_speakers.txt → (묶음별 발언 시간, {묶음: 이름}). 회의록에는 추정한 이름을 ?로 표시한다."""
    import speakers as speaker_names

    confirmed, guessed = speaker_names.read_names(speaker_text)
    return speaker_times(speaker_text), {**{k: v[0] + "?" for k, v in guessed.items()}, **confirmed}, confirmed, guessed


_KEPT = ("topics", "decisions", "actions", "open", "term_fixes")


def _sign(text):
    """회의록 글의 지문. 줄 끝(CRLF)은 보지 않는다: Windows에서 쓴 것도, 편집기가 줄 끝만 바꾼 것도 같은 글이다"""
    return hashlib.sha256(text.replace("\r", "").encode("utf-8")).hexdigest()


def save_notes(path, notes, meta, lang, text=None):
    """구조 파일을 쓴다. text: 이것으로 쓴 회의록의 글. 지문만 적어 두고, 다음에 새로 쓸 때 손으로 고쳤는지 본다"""
    data = {"version": 1, "lang": lang, "notes": {k: getattr(notes, k) for k in _KEPT},
            "meta": {k: meta.get(k) for k in ("source", "date", "brain", "title", "summary", "skipped")},
            "names_then": meta.get("names") or {}, **({} if text is None else {"written": _sign(text)})}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def _read_notes(folder, base):
    """구조 파일 → (Notes, meta, 언어, 그것으로 쓴 회의록의 지문들). 없거나 읽지 못하면 None.
    지문을 적지 않던 판의 것이면 그때 썼을 글의 지문이다: 만들 때의 이름으로 쓴 것과, 지금의 이름으로 쓴 것."""
    speaker_file = filenames.find(folder, base, filenames.SPEAKERS)
    try:
        with open(appdata.path(folder, base, filenames.NOTES), encoding="utf-8") as f:
            data = json.load(f)
        notes = Notes(**{k: data["notes"][k] for k in _KEPT})
        meta, lang = {**data["meta"], "names_then": data.get("names_then") or {}}, data["lang"]
        if speaker_file.is_file():
            meta["speakers"], meta["names"], _, _ = _people(speaker_file.read_text(encoding="utf-8-sig"))
        drawn = [render(notes, {**meta, "names": names}, lang) for names in (meta["names_then"], meta.get("names"))]
        return notes, meta, lang, [data["written"]] if data.get("written") else [_sign(text) for text in drawn]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _keep_edited(md, base, signs):
    """새로 쓰기 전에: 회의록이 프로그램이 쓴 그대로(signs)가 아니면 옆에 남긴다 → 남긴 파일. 그대로이거나 없으면 None.
    알 수 없으면 고친 것으로 본다. 앞서 남긴 것은 덮어쓰지 않는다(같은 글이면 그것을 쓴다)."""
    try:
        data = md.read_bytes()
    except FileNotFoundError:
        return None
    try:
        if _sign(data.decode("utf-8-sig")) in signs:
            return None
    except UnicodeDecodeError:   # 편집기가 다른 인코딩으로 저장했다
        pass
    for kept in filenames.numbered(md.parent, base, filenames.EDITED):
        if not kept.exists():
            shutil.copy2(md, kept)
            return kept
        if kept.read_bytes() == data:
            return kept


def kept_note(kept):
    """고친 회의록을 남겼다고 화면에 하는 말"""
    return f"직접 수정한 회의록은 같은 폴더에 「{filenames.tail(kept)}」로 보관했습니다. 새로 작성한 회의록에는 수정한 내용이 포함돼 있지 않습니다."


def redraw(minutes_file, change=None):
    """회의록을 애드온 없이 다시 그린다(이름이 바뀌었을 때). change(글) → 글 을 주면 본문의 글도 바꾼다(용어 치환).
    → {"minutes": 회의록, "kept": 손으로 고친 것이라 옆에 남긴 파일 또는 None}
    구조 파일(<이름>_minutes.json)이 없는 예전 회의록이면 아무것도 하지 않고 None."""
    md = Path(minutes_file)
    base = filenames.split(md.name, filenames.MINUTES) or md.name
    found = _read_notes(md.parent, base)
    if found is None:
        return None
    notes, meta, lang, signs = found
    if change:
        for t in notes.topics:
            t["title"], t["points"] = change(t["title"]), [change(p) for p in t["points"]]
        for key, part in (("decisions", "text"), ("open", "text"), ("actions", "what")):
            for x in getattr(notes, key):
                x[part] = change(x[part])
        meta["title"], meta["summary"] = change(meta.get("title") or ""), change(meta.get("summary") or "")
    text = render(notes, meta, lang)
    if signs == [_sign(text)] and md.is_file():   # 지난번에 쓴 글과 같다: 새로 쓸 것이 없으니, 손으로 고친 것이 있어도 그 자리에 둔다
        return {"minutes": md, "kept": None}
    kept = _keep_edited(md, base, signs)
    side, meta["names"] = appdata.path(md.parent, base, filenames.NOTES), meta["names_then"]
    if change:   # 회의록을 쓰지 못해도(다른 프로그램이 잠가 둔 때) 바꾼 글은 구조에 남긴다
        save_notes(side, notes, meta, lang)
    md.write_text(text, encoding="utf-8")
    save_notes(side, notes, meta, lang, text)   # 지문은 정말로 쓴 뒤에 적는다
    return {"minutes": md, "kept": kept}


def summarize(brain, notes, lang):
    text = digest(notes)
    if len(text) > 6000:
        text = digest(notes, points=False)
    data = _json_object(brain.ask(prompt("summary", language=LANGUAGE[lang]), text[:8000], schema=SUMMARY_SCHEMA)) or {}
    return _s(data.get("title")), _s(data.get("summary"))


def run(source, brain, master=(), terms_name=None, rejected=frozenset(), lang="same", chunk_chars=3000,
        out_dir=None, say=print, on_part=lambda done, total: None):
    """회의록(<이름>_minutes.md)과 용어 제안(<이름>_term-suggestions.txt)을 만든다. 받아쓰기 파일은 고치지 않는다.
    앞의 회의록이 손으로 고친 것이면 옆에 남기고 새로 쓴다(kept)."""
    import proposals
    import terms as term_master

    t0 = time.time()
    base, txt, speaker_file = find_transcript(source, out_dir)
    lines, speakers, names, who_is = read_lines(txt.read_text(encoding="utf-8-sig")), [], {}, ""
    if not lines:
        raise ValueError(f"받아쓰기에 내용이 없습니다: {txt}")
    if speaker_file:
        speaker_text = speaker_file.read_text(encoding="utf-8-sig")
        lines = with_speakers(lines, read_lines(speaker_text))
        speakers, names, confirmed, guessed = _people(speaker_text)
        # LLM에는 글자(A, B)로 주고 누구인지는 한 줄로 알려 준다. 이름으로 주면 LLM이 이름을 바꿔 적는 일이 있다.
        who_is = ", ".join(
            f"{k} = {confirmed[k]}" if k in confirmed else f"{k} = {guessed[k][0]} (guessed from the voice)"
            for k in sorted({**guessed, **confirmed}, key=lambda k: (len(k), k)))
    master = list(master)
    if master:  # 받아쓴 파일에 아직 반영하지 않은 치환도 회의록에는 반영한다 (파일은 그대로)
        fix = term_master.Replacer(master)
        lines = [l._replace(text=fix(l.text)) for l in lines]
    if lang == "same":
        lang = detect_language([l.text for l in lines])

    system = prompt("notes", language=LANGUAGE[lang])
    glossary = ""
    if master:
        glossary = "Glossary (correct spellings):\n" + "\n".join(
            f"- {t.canonical} ({t.note})" if t.note else f"- {t.canonical}" for t in master) + "\n\n"
    if who_is:
        glossary += f"Speakers: {who_is}\n\n"
    chunks = chunk(lines, chunk_chars)
    all_notes, skipped, retries = [], [], 0
    say(f"[회의록] {brain.label} / 조각 {len(chunks)}개 / 언어 {lang}")
    on_part(0, len(chunks))
    for i, part in enumerate(chunks, 1):
        user = f"{glossary}Transcript part {i} of {len(chunks)}:\n{chunk_text(part)}"
        notes, why, error = None, "", None
        for attempt in (1, 2):  # 답이 깨지거나 오지 않으면 한 번 더 묻는다
            try:
                notes, why, error = parse_notes(brain.ask(system, user, schema=NOTES_SCHEMA), part), "답을 읽지 못함", None
            except BrainError as e:
                notes, why, error = None, str(e).splitlines()[0], e
            if notes is not None:
                break
            retries += attempt == 1
        span = f"{stamp(part[0].sec)}–{stamp(part[-1].sec)}"
        on_part(i, len(chunks))
        if notes is None:
            if error is not None and not all_notes:
                raise error  # 아직 한 조각도 못 받았는데 애드온이 답하지 못한다: 설정이나 서버 문제다
            skipped.append((stamp(part[0].sec), stamp(part[-1].sec)))
            say(f"[메모 {i}/{len(chunks)}] {span} 건너뜀: {why}")
            continue
        all_notes.append(notes)
        say(f"[메모 {i}/{len(chunks)}] {span} 주제 {len(notes.topics)} · 결정 {len(notes.decisions)} · 할 일 {len(notes.actions)}"
            f" · 용어 {len(notes.term_fixes) + len(notes.new_terms)}  ({time.time() - t0:.0f}초)")
    if not all_notes:
        raise BrainError("애드온의 답을 한 조각도 읽지 못했습니다. 다른 모델로 해 보세요: --model <모델>")
    merged = assemble(all_notes)
    try:
        title, summary = summarize(brain, merged, lang)
    except BrainError as e:
        title, summary = "", ""
        say(f"[요약] 만들지 못했습니다. 회의록의 나머지는 그대로 씁니다: {str(e).splitlines()[0]}")

    p = Path(source)
    label = base if p.suffix.lower() in (".txt", ".srt") else p.name
    folder = Path(out_dir) if out_dir else txt.parent
    folder.mkdir(parents=True, exist_ok=True)
    md_path, prop_path = (filenames.find(folder, base, s) for s in (filenames.MINUTES, filenames.TERMS))
    meta = {"source": label, "date": date.today().isoformat(), "brain": brain.label, "title": title,
            "summary": summary, "speakers": speakers, "names": names, "skipped": skipped}
    text, was = render(merged, meta, lang), _read_notes(folder, base)
    kept = _keep_edited(md_path, base, was[3] if was else ())
    md_path.write_text(text, encoding="utf-8")
    save_notes(appdata.path(folder, base, filenames.NOTES), merged, meta, lang, text)
    if speaker_file and _people(speaker_file.read_text(encoding="utf-8-sig"))[1] != names:   # 쓰는 몇 분 사이에 화자의 이름을 저장했다
        redraw(md_path)
    props = proposals.build(merged, lines, master, rejected)
    prop_path.write_text(proposals.render(props, label, terms_name), encoding="utf-8")
    return {"minutes": md_path, "kept": kept, "proposals": prop_path, "proposed": len(props), "chunks": len(chunks),
            "retries": retries, "skipped": len(skipped), "dropped": merged.dropped, "seconds": time.time() - t0,
            "topics": len(merged.topics), "decisions": len(merged.decisions), "actions": len(merged.actions),
            "open": len(merged.open)}
