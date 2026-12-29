# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""화면이 시킨 일을 지금의 명령으로 바꾼다. 앱은 로직을 다시 만들지 않고 명령줄과 같은 명령을 돌린다."""
import errno
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import appdata
import filenames
import minutes
import proposals
import record
import speakers as speaker_names
import terms as term_master
import words

from . import library

SCRIBE = Path(__file__).resolve().parents[1]
STEPS = ("transcribe", "all", "minutes")   # 받아쓰기 + 화자 구분 / 회의록까지 / 회의록만
REJECTED = proposals.REJECTED
SPARE = 1 << 30   # 가져온 뒤에도 디스크에 이만큼은 남아야 한다
BLOCK = 1 << 22   # 녹화를 옮기거나 견줄 때 한 번에 읽는 크기
_LANG = re.compile(r"^[a-z]{2,3}$")
_NAME = re.compile(r"^[^/\\.][^/\\]*$")
WINDOWS = os.name == "nt"   # 테스트가 바꿔 끼운다
_ODD = re.compile(r'[:*?"<>|]|^(con|prn|aux|nul|com\d|lpt\d)(\.|$)', re.I)   # Windows가 파일 이름으로 받지 않는 것. 「:」 뒤는 다른 스트림이나 드라이브로 읽힌다


class Refused(Exception):
    """할 수 없는 요청. 글은 화면에 그대로 보여 준다."""


@dataclass(frozen=True)
class Places:
    """이 PC에서 쓰는 폴더들"""
    library: Path | None      # 회의 보관함 (정하지 않았으면 None)
    recording: Path           # 녹화 폴더
    extra: tuple = ()         # 더 찾아볼 폴더

    def roots(self):
        return [p for p in (self.library, self.recording, *self.extra) if p]


def output_folder(m, library_dir, recording_dir=None, roots=()):
    """이 회의의 결과를 둘 폴더: 이미 결과가 있으면 거기, 없으면 보관함의 회의별 폴더(<연-월>/<이름>/), 보관함이 없으면 녹화 옆(새 녹화는 녹화 폴더의 회의별 폴더 안에 있다).
    녹화 옆에 쓰지 않는 둘은 보관함이 없으면 녹화 폴더(recording_dir)의 회의별 폴더에 둔다:
      - 복사하지 않고 쓰는 녹화(roots 밖의 파일): 그 폴더는 앱의 것이 아니고(같은 이름의 결과가 이미 있을 수 있다), 앱이 훑지 않아 거기 둔 결과를 보지 못한다.
      - 녹화 폴더의 맨 위에 있는 옛 녹화: 결과가 다른 회의의 것과 섞인다.
    정보 파일을 이미 적어 둔 폴더가 있으면 거기에 둔다(제목과 프로젝트를 잃지 않게)."""
    if "srt" in m.files:   # 녹화만 있는 회의도 정보 파일(제목)은 가질 수 있다: 결과가 있는지는 .srt로 본다
        return m.folder
    root = library_dir or (recording_dir if recording_dir and ((roots and not library.inside(m.folder, roots)) or library.same_path(m.folder, recording_dir)) else None)
    if root is None:
        return m.folder
    noted = appdata.home(m.files["info"]) if "info" in m.files else None
    return noted if noted and library.inside(noted, [root]) else record.own_folder(root, m.base, library.started(m))


def masters(data_dir):
    folder = Path(data_dir) / "terms"
    if not folder.is_dir():
        return []
    return sorted(library.nfc(p.stem) for p in folder.glob("*.txt") if not p.name.endswith(REJECTED))


def _options(terms, lang, speakers, model=None, steps=None):
    if model is not None:
        if steps != "minutes":
            raise Refused("이번 한 번만 모델을 바꾸는 것은 회의록만 만들 때 가능합니다.")
        if not model or model.startswith("-") or len(model) > 200 or any(ord(c) < 32 for c in model):
            raise Refused("모델 이름을 읽지 못했습니다.")
    if terms is not None and (not _NAME.match(str(terms)) or (WINDOWS and _ODD.search(str(terms)))):
        raise Refused("용어 마스터는 이름으로 지정합니다.")
    if lang is not None and not _LANG.match(str(lang)):
        raise Refused(f"언어 코드를 읽지 못했습니다: {lang}")
    if speakers is not None and not (isinstance(speakers, int) and 1 <= speakers <= 30):
        raise Refused("화자 수는 1에서 30 사이의 숫자로 입력하세요.")


def command(m, steps, folder, terms=None, lang=None, speakers=None, model=None):
    """→ (일의 종류, 돌릴 명령). 할 수 없으면 Refused"""
    _options(terms, lang, speakers, model, steps)
    if steps not in STEPS:
        raise Refused(f"알 수 없는 작업입니다: {steps}")
    if steps == "minutes":
        if "txt" not in m.files:
            raise Refused("아직 받아쓰지 않았습니다. 받아쓰기를 먼저 하세요.")
        return "minutes", ([sys.executable, str(SCRIBE / "cli.py"), "minutes", str(m.files["txt"])]
                           + (["--terms", terms] if terms else []) + (["--model", model] if model else []))
    if m.media is None:
        raise Refused("이 PC에 녹화 파일이 없어 받아쓸 수 없습니다.")
    return "transcribe", record.follow_up(m.media, "minutes" if steps == "all" else "transcribe", terms, lang, speakers, out_dir=folder)


def keep_previous(m):
    """회의록을 다시 만들기 전에 지금 것을 <이름>_minutes.previous.md로 남긴다(하나만). 회의록이 없으면 None.
    다음에 또 만들면 덮어쓰므로, 손으로 고친 회의록은 만드는 명령이 따로 한 벌 남긴다(minutes.run)."""
    if "minutes" not in m.files:
        return None
    kept = filenames.find(m.folder, m.base, filenames.PREVIOUS)
    shutil.copy2(m.files["minutes"], kept)
    return kept


def _noted(memo):
    """메모에 적힌 녹화 파일들. 지금 볼 수 없는 것도 든다: 뽑아 둔 디스크의 것은 다시 꽂으면 돌아온다"""
    try:
        data = json.loads(Path(memo).read_text(encoding="utf-8"))
        return [Path(p) for p in data["files"] if isinstance(p, str)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _note_files(memo, files):
    memo.parent.mkdir(parents=True, exist_ok=True)
    memo.write_text(json.dumps({"files": [str(p) for p in files]}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def remembered(memo):
    """따로 기억해 둔 녹화 파일들(복사하지 않고 있는 자리에서 쓰는 것). 지금 없는 파일은 뺀다(메모에는 남는다)."""
    return [p for p in _noted(memo) if p.is_file()]


def remember(memo, path):
    """이 PC의 메모에 녹화 파일의 자리를 적는다. 메모는 PC마다 따로 둔다(동기화되는 폴더에 두지 않는다)."""
    memo = Path(memo)
    files = _noted(memo)
    if not any(library.same_path(p, path) for p in files):
        _note_files(memo, [*files, Path(path)])


def _is_recording(name):
    return Path(name).suffix.lower() in library.MEDIA


def forget(memo, path):
    """이 PC의 메모에서 그 녹화를 뺀다 (지웠거나 옮긴 것. 파일이 이미 없어도 된다). 적혀 있지 않으면 아무것도 쓰지 않는다"""
    memo = Path(memo)
    files = _noted(memo)
    left = [p for p in files if not library.same_path(p, path)]
    if len(left) != len(files):
        _note_files(memo, left)


MAC_BLOCKED = "macOS가 차단해 파일에 접근할 수 없습니다. 파일은 원래 위치에 그대로 있습니다. 잠긴 파일이 아니라면 「시스템 설정 → 개인정보 보호 및 보안 → 파일 및 폴더」에서 Meeting Scribe를 확인해 주세요."
SAME_NAME = "같은 이름의 다른 회의가 이미 있습니다. 파일을 이 창에 끌어다 놓으면 이름에 번호를 붙여 따로 저장합니다. 파일 이름을 바꿔 다시 추가해도 됩니다."
LIKE_RESULT = "파일 이름이 결과 파일과 같은 형식으로 끝나 구분할 수 없습니다. 파일을 이 창에 끌어다 놓으면 이름에 번호를 붙여 저장합니다. 파일 이름을 바꿔 다시 추가해도 됩니다."


def _is_same(m, size):
    """그 크기의 파일이 이 회의의 녹화인가. 녹화가 없는 회의면 정보 파일에 적힌 크기로 보고, 적힌 것이 없으면 그 회의의 것으로 본다"""
    if m.media is not None:
        return m.media.stat().st_size == size
    return library.recorded_bytes(m.files.get("info")) in (None, size)


def same_content(a, b):
    """두 파일의 내용이 끝까지 같은가. 읽지 못하면 다른 것으로 본다(같다고 보면 새 녹화를 버리게 된다)"""
    try:
        with open(a, "rb") as x, open(b, "rb") as y:
            while True:
                one, two = x.read(BLOCK), y.read(BLOCK)
                if one != two:
                    return False
                if not one:
                    return True
    except OSError:
        return False


def _same_drive(a, b):
    return Path(a).stat().st_dev == Path(b).stat().st_dev


def import_target(folder, name, size, own=False, meetings=(), source=None):
    """올라오는 파일을 둘 자리 → (경로, 이름과 크기가 같은 녹화들). own: 녹화 폴더 안의 회의별 폴더에 둔다. 받을 수 없으면 Refused
    녹음기는 같은 이름을 되풀이해 쓰고 정해진 크기에서 파일을 나눈다: 이름과 크기가 같은 녹화들이 정말 같은 것인지는 부르는 쪽이 다 받은 뒤에 견준다(same_content).
    source: 올라오는 것이 아니라 이 파일을 옮겨 올 때. 여기서 견준다: 같은 녹화가 이미 있으면 (그 경로, [그 경로]), 없으면 (둘 자리, []).
    달은 가져온 날이 아니라 그 파일이 저장된 때로 정한다.
    한 이름은 한 회의다: 앱이 아는 회의(meetings)가 이미 쓰는 이름이면 뒤에 번호를 붙인다."""
    if folder is None:
        raise Refused("녹화 폴더가 지정되지 않았습니다.")
    if (not name or len(name) > 200 or name != Path(name).name or name.startswith(".") or "\\" in name
            or any(ord(c) < 32 for c in name) or (WINDOWS and _ODD.search(name))):   # Mac의 이름에는 「:」이 있을 수 있다(Finder의 「/」)
        raise Refused("파일 이름을 읽지 못했습니다.")
    if not _is_recording(name):
        raise Refused(f"녹화나 녹음 파일이 아닙니다 ({' '.join(library.MEDIA)}).")
    folder = Path(folder)
    stem, suffix = Path(name).stem, Path(name).suffix
    day = datetime.fromtimestamp(source.stat().st_mtime) if source else datetime.now()
    alike, n = [], 1
    while True:
        base = stem if n == 1 else f"{stem} ({n})"
        held = [m for m in meetings if library.same_name(m.base, base)]
        mine = [m for m in held if _is_same(m, size)]
        there = [m.media for m in mine if m.media is not None]
        home = next((m.folder for m in mine if library.inside(m.folder, [folder]) and not library.same_path(m.folder, folder)), None)   # 결과만 있는 회의의 녹화가 돌아왔다
        dest = ((home or record.own_folder(folder, base, library.dated(base) or day)) if own else folder) / (base + suffix)
        if not there and dest.exists() and dest.stat().st_size == size:
            there = [dest]
        if not there and len(mine) == len(held) and not dest.exists() and library.usable_name(base):
            break
        alike += there
        n += 1
    if source:
        there = next((p for p in alike if same_content(source, p)), None)
        if there:
            return there, [there]
        alike = []
    folder.mkdir(parents=True, exist_ok=True)
    if not (source and _same_drive(source, folder)) and shutil.disk_usage(folder).free < size + SPARE:
        raise Refused("디스크에 남은 공간이 부족해 옮길 수 없습니다. 「녹화 폴더로 옮기기」를 끄면 파일을 원래 위치에 둔 채로 사용할 수 있습니다." if source else "디스크에 남은 공간이 부족합니다. 복사하지 않으려면 「경로 직접 입력」으로 파일을 추가하세요.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    return dest, alike


def _blocked(e):
    """macOS가 막은 것인가: 폴더 접근 권한이 없거나 잠긴 파일. (Windows의 PermissionError는 대개 다른 프로그램이 연 것이다)"""
    return sys.platform == "darwin" and isinstance(e, PermissionError)


def recording_file(path):
    """화면에서 온 경로 → 이 PC에 있는 녹화 파일. 아니면 Refused"""
    p = Path(path).expanduser() if path else None
    if p is None or not p.is_absolute() or not p.is_file():
        try:
            if p is not None and p.is_absolute():
                p.stat()
        except OSError as e:
            if _blocked(e):
                raise Refused(MAC_BLOCKED) from None
        raise Refused("이 PC에서 그 파일을 찾지 못했습니다. 전체 경로를 입력해 주세요.")
    if not _is_recording(p.name):
        raise Refused(f"녹화나 녹음 파일이 아닙니다 ({' '.join(library.MEDIA)}).")
    return p


def import_path(memo, path, meetings=()):
    """복사하지 않고 있는 자리에서 쓸 녹화를 기억한다 → (경로, 이미 있는 녹화의 사본인가). 사본이면 이미 있는 녹화의 경로다. 받을 수 없으면 Refused.
    사람의 파일이라 이름을 바꿀 수 없다: 다른 회의가 그 이름을 쓰고 있으면 받지 않는다."""
    if memo is None:
        raise Refused("이 PC의 설정 폴더를 찾지 못했습니다.")
    p = recording_file(path)
    if not library.usable_name(p.stem):
        raise Refused(LIKE_RESULT)
    held, size = [m for m in meetings if library.same_name(m.base, p.stem)], p.stat().st_size
    if not any(m.media is not None and library.same_path(m.media, p) for m in held):
        there = next((m.media for m in held if m.media is not None and _is_same(m, size) and same_content(p, m.media)), None)
        if there:
            return there, True
        if any(m.media is not None or not _is_same(m, size) for m in held):
            raise Refused(SAME_NAME)
    remember(memo, p)
    return p, False


def _carry(src, dest, progress):
    """파일 하나를 옮긴다. 다른 드라이브면 복사하고, 다 왔는지 본 뒤에 원래 것을 지운다. 옮기지 못하면 OSError(원래 것은 그대로다)"""
    try:
        return os.rename(src, dest)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    stat, part, done = src.stat(), dest.with_name(dest.name + ".part"), 0
    try:
        with open(src, "rb") as a, open(part, "wb") as b:
            while data := a.read(BLOCK):
                b.write(data)
                done += len(data)
                progress(done, stat.st_size)
        if part.stat().st_size != stat.st_size:
            raise OSError("size")
        os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        os.replace(part, dest)
    except OSError:
        part.unlink(missing_ok=True)
        raise
    try:
        src.unlink(missing_ok=True)
    except OSError:   # 두 벌로 남기지 않는다
        dest.unlink(missing_ok=True)
        raise


def move_in(memo, p, folder, own, meetings=(), progress=lambda done, size: None):
    """녹화(p)를 녹화 폴더로 옮긴다 → (경로, 옮겼는가). 같은 녹화가 이미 있으면 옮기지 않고 그 경로를 준다. 옮길 수 없으면 Refused(그대로 둔다).
    복사하지 않고 쓰던 녹화면 그 회의의 결과가 있는 폴더로 간다."""
    if p.is_symlink():   # 링크만 옮기면 끊어진다
        raise Refused("링크는 옮길 수 없습니다. 원본 파일을 선택해 주세요.")
    mine = next((m for m in meetings if m.media is not None and library.same_path(m.media, p)), None)
    dest, same = import_target(folder, library.nfc(p.name), p.stat().st_size, own=own, source=p,
                               meetings=[replace(m, media=None) if m is mine else m for m in meetings])
    if same:
        return dest, False
    try:
        if mine is not None and mine.files and not library.same_name(dest.stem, p.stem):   # 이름이 바뀌면 제 결과와 떨어진다
            raise Refused(SAME_NAME)
        _carry(p, dest, progress)
    except OSError as e:
        record.drop_empty(dest.parent, folder)
        raise Refused(MAC_BLOCKED if _blocked(e) else "파일을 옮기지 못해 원래 위치에 그대로 두었습니다. 다른 프로그램에서 열려 있으면 닫고 다시 시도해 주세요.") from None
    except Refused:
        record.drop_empty(dest.parent, folder)
        raise
    if memo:
        forget(memo, p)
    return dest, True


def write_info(folder, m, **values):
    """<이름>_info.json: 회의에 대해 적어 둘 것. 녹화는 이름과 크기만 적는다(PC의 경로는 적지 않는다)."""
    path = appdata.path(folder, m.base, filenames.INFO)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    info.setdefault("version", 1)
    if m.media is not None:
        info["recording"] = {"name": m.media.name, "bytes": m.media.stat().st_size}
    info.update({k: v for k, v in values.items() if v is not None})
    for key in [k for k, v in info.items() if v == "" and k in values]:   # 빈 글자로 적으면 그 항목을 지운다
        del info[key]
    path.write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


TITLE_MAX = record.TITLE_MAX


def clean_title(title):
    """화면에 보일 수 있는 제목 → 앞뒤 빈칸을 뗀 것. 아니면 Refused"""
    title = title.strip()
    if len(title) > TITLE_MAX:
        raise Refused(f"제목은 {TITLE_MAX}자까지 입력할 수 있습니다.")
    if any(ord(c) < 32 or ord(c) == 127 for c in title):
        raise Refused("제목에 줄바꿈이나 제어 문자를 넣을 수 없습니다.")
    return title


# --- 사람이 정하는 것: 화자 이름, 용어 제안, 용어 마스터 ---

def people(data_dir):
    """목소리를 기억해 둔 사람들의 이름"""
    if not data_dir:
        return []
    return sorted(speaker_names.load(Path(data_dir) / "speakers" / "voices.json")["people"])


def _kept_note(drawn):
    """다시 그린 회의록(minutes.redraw의 답)이 손으로 고친 것이었으면, 고친 것을 어디에 남겼는지 하는 말. 아니면 None"""
    return minutes.kept_note(drawn["kept"]) if drawn and drawn["kept"] else None


def name_speakers(m, names):
    """묶음에 이름을 붙이거나(빈 이름이면) 지운다. 회의록도 따라가게 한다 → 한 일"""
    if "speakers" not in m.files:
        raise Refused("화자 구분 결과가 없어 이름을 붙일 수 없습니다. 받아쓰기를 먼저 하세요.")
    try:
        done = speaker_names.rename(m.files["speakers"], names)
    except ValueError as e:
        raise Refused(str(e)) from e
    state = drawn = None   # 회의록: 없음 / 다시 그림 / 예전 형식이라 그대로
    if "minutes" in m.files:
        drawn = minutes.redraw(m.files["minutes"])
        state = "redrawn" if drawn else "old"
    return {**done, "minutes": state, "message": _kept_note(drawn)}


def master_file(data_dir, name):
    """용어 마스터 이름 → 파일. 데이터 폴더의 terms/ 밖으로는 나갈 수 없다."""
    if not data_dir:
        raise Refused(f"데이터 폴더가 지정되지 않았습니다. 터미널에서 {words.run('scribe')} init 을 먼저 실행하세요.")
    name = name or ""
    if not _NAME.match(name) or len(name) > 100 or name.endswith(".rejected") or any(ord(c) < 32 for c in name):
        raise Refused("용어 마스터 이름으로 사용할 수 없습니다. 문자와 숫자로 짧게 입력하세요 (예: proj).")
    path = Path(data_dir) / "terms" / f"{name}.txt"
    if _ODD.search(name) and (WINDOWS or not path.is_file()):   # 새 이름은 어느 OS에서도 받지 않는다. 이미 있는 파일은 그대로 연다
        raise Refused("용어 마스터 이름으로 사용할 수 없습니다. 문자와 숫자로 짧게 입력하세요 (예: proj).")
    return path


def _canonical(text):
    text = (text or "").strip()
    if not text or re.search(r"[=#,、\n]", text):
        raise Refused(f"정식 표기로 사용할 수 없습니다: {text!r} (비어 있거나 = # , 가 들어 있음)")
    return text


def decide_proposals(m, data_dir, name, accept=(), reject=()):
    """용어 제안을 받아들이거나 거절한다. 받아들인 표기는 이 회의의 받아쓰기와 회의록에 바로 반영한다 → 한 일"""
    master = master_file(data_dir, name)
    if "proposals" not in m.files:
        raise Refused("이 회의에는 용어 제안이 없습니다.")
    path = m.files["proposals"]
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    where = {library.proposal_id(raw): i for i, raw in enumerate(lines) if library.is_proposal(raw)}

    def term(ident):
        found = library.proposal_term(lines[where[ident]])[0] if ident in where else None
        if found is None:
            raise Refused("제안이 그사이 바뀌었습니다. 화면을 새로 고친 뒤 다시 선택해 주세요.")
        found.note = ""
        return found

    accepted, rejected = [], [term(i) for i in reject]
    for item in accept:
        t = term(item["id"])
        if item.get("canonical") is not None:
            t.canonical = _canonical(item["canonical"])
        accepted.append(t)
    decided = {where[i] for i in [*reject, *(item["id"] for item in accept)]}
    n_terms, n_aliases, _, problems = proposals.accept(master, accepted, rejected)
    path.write_text("\n".join(raw for i, raw in enumerate(lines) if i not in decided) + "\n", encoding="utf-8")

    replaced, drawn, fix = 0, None, term_master.Replacer([t for t in accepted if t.aliases])
    if fix.active:   # 받아들인 표기만 바꾼다 (마스터의 다른 용어는 건드리지 않는다)
        for kind in ("txt", "srt", "speakers"):
            if kind in m.files:
                old = m.files[kind].read_text(encoding="utf-8")
                new = term_master.apply_to_lines(old, fix)
                if new != old:
                    m.files[kind].write_text(new, encoding="utf-8")
        replaced = sum(fix.counts.values())
        if "minutes" in m.files:
            drawn = minutes.redraw(m.files["minutes"], change=fix)
    return {"terms": n_terms, "aliases": n_aliases, "rejected": len(rejected), "replaced": replaced, "problems": problems,
            "message": _kept_note(drawn)}


def read_master(data_dir, name):
    path = master_file(data_dir, name)
    exists = path.is_file()
    return {"name": name, "exists": exists, "text": path.read_text(encoding="utf-8-sig") if exists else ""}


def save_master(data_dir, name, text, anyway=False):
    """용어 마스터를 저장한다. 치환에서 문제가 될 곳이 있으면 보여 주고, 그래도 저장하라고 해야 저장한다. 직전 글 하나는 남긴다."""
    path = master_file(data_dir, name)
    if len(text) > 500_000:
        raise Refused("내용이 너무 깁니다.")
    parsed = term_master.parse(text)
    problems = term_master.check(parsed)
    saved = anyway or not problems
    if saved:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            keep = path.parent / ".previous" / path.name   # 숨김 폴더: 마스터 목록에는 나오지 않는다
            keep.parent.mkdir(exist_ok=True)
            shutil.copyfile(path, keep)
        path.write_text(text if text.endswith("\n") or not text else text + "\n", encoding="utf-8")
    return {"saved": saved, "problems": problems, "terms": len(parsed), "aliases": sum(len(t.aliases) for t in parsed)}


def check_master(data_dir, name):
    """명령줄의 `terms check`를 그대로 돌려 그 말을 돌려준다 (힌트에 어디까지 들어가는지)"""
    path = master_file(data_dir, name)
    if not path.is_file():
        raise Refused("아직 저장하지 않은 용어 마스터입니다.")
    try:
        done = subprocess.run([sys.executable, str(SCRIBE / "cli.py"), "terms", "check", str(path)], capture_output=True, text=True,
                              encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused(f"점검하지 못했습니다: {e}") from e
    return {"report": (done.stdout or done.stderr).strip()}
