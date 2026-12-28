# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의 목록과 회의 하나의 내용을 폴더의 파일에서 읽는다. 파일이 곧 상태다(데이터베이스 없음).

  회의 하나 = 이름(base)이 같은 파일 묶음:
    <base>.txt · <base>.srt            받아쓰기
    <base>_speakers.txt                화자 구분
    <base>_minutes.md                  회의록
    <base>_term-suggestions.txt        용어 제안
    <base>.mov 등                       녹화 (다른 폴더에 있어도 이름이 같으면 같은 회의)
    app-data/<base>_….json             앱만 읽는 것: 정보(제목 등), 묶음별 목소리, 회의록의 구조 (appdata.py)
  예전의 한국어 이름(<base>_화자.txt 등)도 읽는다 (filenames.py)
"""
import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import appdata
import filenames
import minutes
import proposals as term_proposals
import speakers as speaker_names
import terms as term_master
import translate

MEDIA = (".mov", ".mp4", ".m4a", ".mp3", ".wav", ".mkv", ".webm", ".aiff", ".flac", ".ogg", ".opus", ".aac")
PARTS = {filenames.SPEAKERS: "speakers", filenames.VOICES: "voices", filenames.MINUTES: "minutes", filenames.NOTES: "notes",
         filenames.TERMS: "proposals", filenames.INFO: "info"}
_TAILS = {tail: kind for suffix, kind in PARTS.items() for tail in (suffix, filenames.old(suffix))}
_KEPT = tuple(n for tail in (filenames.PREVIOUS, *map(filenames.saved, translate.LANGS)) for n in (tail, filenames.old(tail)))   # 화면에는 나오지 않는 것
DEPTH = 2  # 보관함 아래로 이만큼 내려가며 찾는다

_NAME = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2})(\d{2})(\d{2})(?: (.*))?$")
_SRT_END = re.compile(r"-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
_TIME = re.compile(r"\[(\d{2}:\d{2}:\d{2})\]")


@dataclass
class Meeting:
    base: str
    folder: Path                 # 결과가 있는 폴더 (결과가 없으면 녹화가 있는 폴더)
    files: dict = field(default_factory=dict)   # 종류 → 경로
    media: Path | None = None
    id: str = ""


def nfc(text):
    """이름을 조합형(NFC)으로. macOS에서는 같은 파일을 두 꼴로 부를 수 있고, 녹화 도구(AVAssetWriter)가 만든 파일은
    한글·가나가 분리형(NFD)으로 저장된다. 이름을 견줄 때는 언제나 이 꼴로 맞춘 뒤에 견준다."""
    return unicodedata.normalize("NFC", str(text))


def same_path(a, b):
    """두 경로가 같은 파일을 가리키는가 (이름의 꼴이 달라도)"""
    return nfc(Path(a).resolve()) == nfc(Path(b).resolve())


def inside(path, folders):
    """그 경로가 폴더들 가운데 하나이거나 그 안에 있는가 (이름의 꼴, Windows의 대소문자가 달라도)"""
    flat = lambda p: os.path.normcase(nfc(Path(p).resolve()))   # noqa: E731
    here = flat(path)
    return any(here == root or here.startswith(root.rstrip("\\/") + os.sep) for root in map(flat, folders))


def _key(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _split(name):
    """파일 이름 → (base, 종류). 회의의 파일이 아니면 None. base는 조합형이다"""
    name = nfc(name)
    if filenames.is_aside(name):
        return None
    for suffix, kind in _TAILS.items():
        if name.endswith(suffix):
            return name[: -len(suffix)], kind
    stem, dot, ext = name.rpartition(".")
    ext = dot + ext.lower()
    if not stem:
        return None
    if ext in (".srt", ".txt"):
        return stem, ext[1:]
    if ext in MEDIA:
        return stem, "media"
    return None


def _walk(root, depth):
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return
    files = [e for e in entries if e.is_file() and not e.name.startswith(".")]
    data = root / appdata.FOLDER   # 앱만 읽는 것은 바깥 폴더의 것이다. 두 곳에 있으면 여기 것(나중에 읽는 것)을 쓴다
    if data in entries:
        try:
            files += sorted(e for e in data.iterdir() if appdata.is_ours(e.name) and e.is_file() and not e.name.startswith("."))
        except OSError:
            pass
    yield root, files
    if depth:
        for e in entries:
            if e != data and e.is_dir() and not e.name.startswith("."):
                yield from _walk(e, depth - 1)


def piles(root, depth=DEPTH):
    """scan과 같은 곳을 훑어 이름이 같은 파일을 모두 모은다 → {(폴더, base): {종류: [경로들]}}. 저장 위치를 옮길 때 쓴다(relocate.py).
    목록에 나오지 않는 것도 넣는다: 직전 회의록과 저장한 번역(종류 "kept"), 같은 종류의 옛 이름, 받아쓰기도 녹화도 없이 남은 결과"""
    found = {}
    for folder, files in _walk(Path(root), depth):
        for path in files:
            name = nfc(path.name)
            tail = next((t for t in _KEPT if name.endswith(t)), None)
            base, kind = (name[: -len(tail)], "kept") if tail else _split(name) or ("", "")
            if base:
                found.setdefault((folder, base), {}).setdefault(kind, []).append(path)
    return found


def scan(roots, files=()):
    """폴더들을 훑어 회의 목록을 만든다. 새 회의가 먼저. files: 폴더 밖에 따로 기억해 둔 녹화 파일들"""
    found, seen, extra = {}, set(), [Path(p) for p in files]   # (폴더, base) → 종류별 경로
    for root in roots:
        for folder, files in _walk(Path(root), DEPTH):
            if nfc(folder.resolve()) in seen:
                continue
            seen.add(nfc(folder.resolve()))
            for path in sorted(files, key=lambda p: (p.parent != folder, not filenames.is_old(p.name))):   # 뒤의 것이 이긴다: app-data의 것, 새 이름의 것
                part = _split(path.name)
                if part:
                    found.setdefault((folder, part[0]), {})[part[1]] = path
    for path in extra:
        part = _split(path.name)
        if part and part[1] == "media" and nfc(path.parent.resolve()) not in seen and path.is_file():
            found.setdefault((path.parent, part[0]), {})["media"] = path
    homes, loose, notes = {}, {}, {}     # base → 결과가 있는 묶음들 / 녹화만 있는 것들 / 녹화도 결과도 없이 놓인 정보 파일
    for (folder, base), files in found.items():
        if "srt" in files:
            homes.setdefault(base, []).append((folder, files))
        elif "media" in files:
            loose.setdefault(base, []).append((folder, files))
        elif "info" in files:
            notes.setdefault(base, files["info"])   # 보관함의 <이름>/에 먼저 적힌 것 (아직 받아쓰지 않은 회의의 제목 등)
        # .txt만 있는 것은 회의로 보지 않는다 (메모 파일일 수 있다)
    out = []
    for base, places in homes.items():
        for folder, files in places:
            media = files.pop("media", None)
            if media is None and len(places) == 1 and base in loose:
                media = _mine(loose[base], files.get("info"))
                loose[base] = [(f, kinds) for f, kinds in loose[base] if kinds["media"] != media]   # 이름만 같은 다른 녹화는 목록에 남는다
            ident = _key(base) if len(places) == 1 else _key(f"{base}\0{nfc(folder.resolve())}")
            out.append(Meeting(base, folder, files, media, ident))
    for base, places in loose.items():
        for folder, files in places:
            ident = _key(base) if len(places) == 1 and base not in homes else _key(f"{base}\0{nfc(folder.resolve())}")
            note = files.get("info") or (notes.get(base) if len(places) == 1 else None)   # 녹화만 있어도 정보 파일(제목)은 읽는다
            out.append(Meeting(base, folder, {"info": note} if note else {}, files["media"], ident))
    out.sort(key=lambda m: (started(m), m.base), reverse=True)
    return out


def _mine(places, info):
    """이름이 같은 녹화들 가운데 이 결과의 것: 정보 파일에 적힌 크기와 같은 것, 모르면 처음 것"""
    media = [kinds["media"] for _, kinds in places]
    size = recorded_bytes(info) if len(media) > 1 else None
    return next((p for p in media if size is not None and p.stat().st_size == size), media[0])


def recorded_bytes(info):
    """정보 파일(<이름>_info.json)에 적힌 녹화의 크기. 없거나 읽지 못하면 None"""
    try:
        size = json.loads(_read(info))["recording"]["bytes"] if info else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return size if isinstance(size, int) else None


def same_name(a, b):
    """두 이름이 같은 회의의 이름인가. Windows와 Mac의 폴더처럼 대소문자를 가리지 않는다"""
    return nfc(a).casefold() == nfc(b).casefold()


def usable_name(stem):
    """그 이름의 받아쓰기(<이름>.txt)가 그 회의의 것으로 읽히는가 (「_speakers」로 끝나면 다른 회의의 화자 파일로, 「_set-aside」로 끝나면 사용자의 파일로 읽힌다)"""
    return _split(stem + ".txt") == (nfc(stem), "txt")


def find(roots, ident, files=()):
    return next((m for m in scan(roots, files) if m.id == ident), None)


def dated(name):
    """이름 앞에 붙은 때. 없으면 None"""
    hit = _NAME.match(name)
    try:
        return datetime(*map(int, hit.groups()[:6])) if hit else None
    except ValueError:
        return None


def started(m):
    """그 회의의 때: 이름에 붙은 시각, 없으면 가장 오래된 파일의 때"""
    named = dated(m.base)
    if named:
        return named
    stamps = [p.stat().st_mtime for p in [*m.files.values(), *([m.media] if m.media else [])] if p.exists()]
    return datetime.fromtimestamp(min(stamps)).replace(microsecond=0) if stamps else datetime.min


def _note(m):
    """<이름>_info.json 전체. 없거나 읽지 못하면 빈 것"""
    try:
        data = json.loads(_read(m.files["info"])) if "info" in m.files else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _title(m):
    """사람이 붙인 제목(_info.json의 title)이 먼저, 없으면 파일 이름에 붙은 제목"""
    given = _note(m).get("title")
    if isinstance(given, str) and given.strip():
        return given.strip()
    hit = _NAME.match(m.base)
    return (hit.group(7) or "") if hit else m.base


def _read(path):
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")   # 찾는 폴더에는 다른 도구가 쓴 자막도 있다
    except OSError:
        return ""


def _duration(m):
    if "srt" in m.files:
        ends = _SRT_END.findall(_read(m.files["srt"])[-400:])
        if ends:
            h, mi, s, _ = map(int, ends[-1])
            return h * 3600 + mi * 60 + s
    return None


def _stage(m):
    for kind, stage in (("minutes", "minutes"), ("speakers", "diarized"), ("srt", "transcribed")):
        if kind in m.files:
            return stage
    return "recorded"


def _speakers(m):
    if "speakers" not in m.files:
        return []
    text = _read(m.files["speakers"])
    confirmed, guessed = speaker_names.read_names(text)
    out, heard = [], _samples(_transcript(m))
    for label, spoke in minutes.speaker_times(text):
        guess = guessed.get(label)
        out.append({"label": label, "name": confirmed.get(label),
                    "guess": {"name": guess[0], "score": guess[1]} if guess and label not in confirmed else None,
                    "seconds": minutes.to_sec(spoke) or 0, "samples": heard.get(label, [])})
    return out


SAMPLE_SEC, SAMPLE_MIN, SAMPLES = 8, 2, 3   # 표본 하나의 길이(초), 이보다 짧으면 쓰지 않는다, 화자마다 몇 개


def _samples(lines):
    """화자마다 들려줄 표본: 그 사람만 말하는 구간. 다음 발언이나 화자가 바뀌었을지 모르는 곳(※) 앞에서 끊는다."""
    found = {}
    for i, line in enumerate(lines):
        if not line["speaker"]:
            continue
        end = line["t"] + SAMPLE_SEC
        if i + 1 < len(lines):
            end = min(end, lines[i + 1]["t"])
        if line["flag"] and line["flag"]["t"]:
            end = min(end, line["flag"]["t"])
        if end - line["t"] >= SAMPLE_MIN:
            text = line["text"] if len(line["text"]) <= 80 else line["text"][:79] + "…"
            found.setdefault(line["speaker"], []).append({"t": line["t"], "end": end, "text": text})
    return {k: sorted(sorted(v, key=lambda s: (s["t"] - s["end"], -len(s["text"])))[:SAMPLES], key=lambda s: s["t"])
            for k, v in found.items()}


def is_proposal(raw):
    """제안 파일의 줄이 제안인가 (빈 줄과 # 머리줄이 아닌 것)"""
    return bool(raw.strip()) and not raw.strip().startswith("#")


def proposal_id(raw):
    """제안 한 줄의 표: 줄의 글이 바뀌면 달라진다 (그사이 바뀐 제안을 모르고 정하지 않게)"""
    return _key(raw.strip())[:12]


def proposal_term(raw):
    """제안 한 줄 → (용어, 손으로 거절 표시(-)를 해 두었는가). 읽지 못하면 (None, …)"""
    line = raw.strip()
    rejected = line.startswith("-")
    parsed = term_master.parse(line[1:] if rejected else line)
    return (parsed[0] if parsed else None), rejected


_FOR_MASTER = re.compile(r"^# .*--terms (\S+) <", re.M)


def _proposals(m):
    if "proposals" not in m.files:
        return None
    text, items = _read(m.files["proposals"]), []
    for raw in text.splitlines():
        term, rejected = proposal_term(raw) if is_proposal(raw) else (None, False)
        if term:
            seen = term_proposals.seen(term.note)   # 앱이 붙인 설명은 화면이 제 언어로 적는다
            items.append({"seen": {"count": seen[0], "t": minutes.to_sec(seen[1]), "example": seen[2]} if seen else None,
                          "id": proposal_id(raw), "canonical": term.canonical, "alias": ", ".join(term.aliases) or None,
                          "note": _parts(term.note), "rejected": rejected})
    named = _FOR_MASTER.search(text)
    return {"terms": named.group(1) if named and not named.group(1).startswith("<") else None, "items": items}


def _pending_proposals(m):
    found = _proposals(m)
    return sum(1 for i in found["items"] if not i["rejected"]) if found else 0


def summary(m):
    from . import projects   # projects가 actions를 부르므로 여기서 부른다(불러오는 차례가 돌지 않게)
    project, pinned = projects.of_note(_note(m))
    return {"project": project, "pinned": pinned,
        "id": m.id, "base": m.base, "title": _title(m), "started": started(m).isoformat(), "dated_by": "name" if _NAME.match(m.base) else "file",
        "duration": _duration(m), "stage": _stage(m), "has_media": m.media is not None,
        "todo": {"speakers": sum(1 for s in _speakers(m) if not s["name"] and s["label"] != "?"),
                 "proposals": _pending_proposals(m)},
    }


def _transcript(m):
    source = m.files.get("speakers") or m.files.get("txt")
    out = []
    for raw in _read(source).splitlines() if source else ():
        hit = minutes._LINE.match(raw.strip())
        if not hit:
            continue
        body, other = filenames.split_maybe(hit.group(4))
        flag = {"t": minutes.to_sec(other[0]), "speaker": other[1]} if other else None
        speaker = None
        who = minutes._SPEAKER.match(body)
        if who:
            speaker, body = who.group(1), who.group(2)
        if body.strip():
            out.append({"t": int(hit.group(1)) * 3600 + int(hit.group(2)) * 60 + int(hit.group(3)),
                        "speaker": speaker, "text": body.strip(), "flag": flag})
    return out


def _parts(text):
    """글 한 줄 → 조각들. [hh:mm:ss]는 누를 수 있는 시각이 된다."""
    out, at = [], 0
    for hit in _TIME.finditer(text):
        if hit.start() > at:
            out.append({"text": text[at:hit.start()]})
        out.append({"text": hit.group(1), "t": minutes.to_sec(hit.group(1))})
        at = hit.end()
    if at < len(text):
        out.append({"text": text[at:]})
    return out


def _block_lines(markdown):
    """회의록(.md) → (종류, 글)들. 이 도구가 쓰는 범위의 마크다운만 읽는다."""
    out = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if not line:
            continue
        for mark, kind in (("### ", "h3"), ("## ", "h2"), ("# ", "h1"), ("- ", "li")):
            if line.startswith(mark):
                out.append((kind, line[len(mark):].strip()))
                break
        else:
            out.append(("p", line))
    return out


def blocks(markdown):
    """회의록(.md) → 화면이 그대로 그릴 수 있는 블록들."""
    return [{"kind": kind, "parts": _parts(text)} for kind, text in _block_lines(markdown)]


def translatable(m, what):
    """번역해 볼 글: (원문 파일, 줄들, 줄마다의 화자 또는 None).
    what: "minutes"(회의록의 블록마다 한 줄, 화면의 블록과 번호가 같다) | "transcript"(발언마다 한 줄). 없으면 (None, [], None)"""
    if what == "minutes":
        source = m.files.get("minutes")
        return (source, [text for _, text in _block_lines(_read(source))], None) if source else (None, [], None)
    source = m.files.get("speakers") or m.files.get("txt")
    if not source:
        return None, [], None
    lines = _transcript(m)
    return source, [line["text"] for line in lines], [line["speaker"] for line in lines]


def as_parts(text):
    """번역한 회의록 한 줄 → 화면이 그릴 조각들 ([hh:mm:ss]는 누를 수 있는 시각)"""
    return _parts(text)


def translated_markdown(markdown, texts, note):
    """회의록(.md)의 글만 번역(texts: {_block_lines의 번호: 번역})으로 바꾼 것. 제목·목록 표시, 들여쓰기, 빈 줄은 그대로다.
    번역이 없는 줄은 원문으로 둔다. 맨 끝에 note(누가 번역했는지) 한 줄"""
    out, i = [], 0
    for raw in markdown.splitlines():
        line = raw.strip()
        if line:
            if i in texts:
                mark = next((k for k in ("### ", "## ", "# ", "- ") if line.startswith(k)), "")
                raw = raw[: len(raw) - len(raw.lstrip())] + mark + " ".join(texts[i].split())
            i += 1
        out.append(raw)
    return "\n".join(out).rstrip("\n") + f"\n\n---\n\n{note}\n"


def extras(m):
    """화면에는 나오지 않지만 이 회의의 것인 파일들: 직전 회의록, 저장한 번역, 손으로 고친 회의록을 남긴 것, 다른 것에 가려진 것(옛 이름의 것, app-data 바깥에 남은 것). 지울 때와 옮길 때 같이 다룬다"""
    tails = [filenames.PREVIOUS, *map(filenames.saved, translate.LANGS)]
    found = [m.folder / (m.base + n) for tail in tails for n in (tail, filenames.old(tail))]
    if "srt" in m.files:   # 결과가 없는 회의의 폴더는 사람의 폴더일 수 있다: 훑지 않는다
        found += filenames.edited(m.folder, m.base)
    for kind, used in m.files.items():
        home = appdata.home(used)
        for tail in (t for t, k in _TAILS.items() if k == kind):
            places = (home, home / appdata.FOLDER) if appdata.is_ours(tail) else (home,)
            found += [f / (m.base + tail) for f in places if (f, m.base + tail) != (used.parent, nfc(used.name))]
    return [p for p in found if p.is_file()]


def _info(m):
    """<이름>_info.json에서 화면이 쓰는 것만: 지난번에 고른 언어와 용어 마스터"""
    data = _note(m)
    return {k: data[k] for k in ("lang", "terms") if isinstance(data.get(k), str)}


def _last_run(m):
    """마지막으로 돌린 일: {kind, state, started, ended, seconds}. 정보 파일에 없거나 꼴이 다르면 None"""
    run = _note(m).get("last_run")
    ok = isinstance(run, dict) and all(isinstance(run.get(k), str) for k in ("kind", "state", "started", "ended")) and isinstance(run.get("seconds"), int)
    return {k: run[k] for k in ("kind", "state", "started", "ended", "seconds")} if ok else None


def _made(m):
    """회의록을 쓴 모델과 날짜 {"model", "date"}: 구조 파일(<이름>_minutes.json)에 적힌 것, 없으면 회의록의 머리 줄. 회의록이 없으면 None"""
    if "minutes" not in m.files:
        return None
    try:
        with open(m.files["notes"], encoding="utf-8") as f:
            meta = json.load(f)["meta"]
        if isinstance(meta.get("brain"), str) and meta["brain"] and isinstance(meta.get("date"), str):
            return {"model": meta["brain"], "date": meta["date"]}
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        pass
    return minutes.made_by(_read(m.files["minutes"]))


def detail(m):
    return {**summary(m), "speakers": _speakers(m), "transcript": _transcript(m),
            "minutes": blocks(_read(m.files["minutes"])) if "minutes" in m.files else None, "made": _made(m),
            "info": _info(m), "previous": filenames.find(m.folder, m.base, filenames.PREVIOUS).is_file(), "media_name": m.media.name if m.media else None,
            "proposals": _proposals(m), "redraw": "notes" in m.files, "last_run": _last_run(m)}   # redraw: 이름이 바뀌면 회의록이 따라갈 수 있는가
