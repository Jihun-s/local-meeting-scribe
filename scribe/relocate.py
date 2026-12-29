# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""저장 위치(데이터 폴더, 회의 보관함, 녹화 폴더)를 보여 주고 바꾼다.

  - 옮기기(move): 이 프로그램의 것만 새 위치로 옮긴 뒤 이 PC의 설정을 바꾼다. 나머지는 그 자리에 두고 몇 개인지 알린다.
    같은 디스크 안이면 이름만 바꾼다(큰 녹화도 바로 끝난다). 다른 디스크면 복사 → 확인 → 원래 것 정리 순서라 도중에 끊겨도
    잃지 않는다. 다시 실행하면 이어서 한다.
  - 새 위치만 쓰기(use): 파일은 그대로 두고 설정만 바꾼다. 녹화 폴더는 옛 폴더를 계속 찾아본다.
새 위치에 이미 있는 것은 덮어쓰지 않는다. 같은 이름인데 내용이 다르면 아무것도 옮기지 않고 알린다.
경로는 PC마다 다르므로 이 PC의 설정(machine.toml)에만 적는다.

옮기는 것(바탕 화면이나 문서 폴더를 저장 위치로 골랐던 사람의 다른 파일을 끌고 가지 않는다. 모르면 두고 알린다):
  - 녹화 폴더와 보관함: 이 프로그램의 회의가 분명한 것(_made, _own)의 파일 모두. 회의별 폴더는 사람이 그 안에 둔 것까지.
    이름만으로 알 수 없는 녹화 하나(아직 받아쓰지 않은 「통화.m4a」)는 남의 영상일 수 있어 둔다. 옛 폴더도 계속 찾아보므로 목록에 남는다.
  - 데이터 폴더: 프로그램의 폴더가 분명하면(_dedicated) 안의 것 모두(보관함이나 녹화 폴더가 안에 있으면 그것도), 아니면 아는 파일만.
  - 링크가 든 것은 옮기면 깨질 수 있어 통째로 둔다(용어 목록 같은 데이터 폴더의 아는 파일은 링크가 아닌 것만 간다).
  - 안에 든 다른 저장 위치(녹화 폴더 안의 보관함 등)는 따로 정한 자리이므로 녹화 폴더나 보관함을 옮길 때는 그대로 둔다.
"""
import errno
import hashlib
import os
import shutil
import stat
from pathlib import Path

import appdata
import home
import record
import settings
import targets
from app import library
from app.projects import FILE as PROJECTS

KINDS = {"data": "데이터 폴더", "library": "회의 보관함", "recording": "녹화 폴더"}
MODES = ("move", "use")
PART = ".part"   # 쓰는 중인 조각. 옮기지 않는다
VIEW = (".DS_Store", ".localized", "desktop.ini", "Thumbs.db")   # 파일 관리자가 폴더마다 만드는 것. 옮기지도 세지도 않는다
MASTERS = ("terms", "speakers")   # 데이터 폴더의 폴더들과, 그 밖에 아는 파일
DATA = ("config.toml", PROJECTS, targets.USER_RULES)
README = "README.md"   # 데이터 폴더를 만들 때 넣어 주는 안내


class Refused(Exception):
    """할 수 없는 요청. 글은 사용자에게 그대로 보여 준다."""


class Conflict(Refused):
    """양쪽에 같은 이름으로 있는데 내용이 다르다"""

    def __init__(self, names):
        self.names = list(names)
        shown, more = ", ".join(self.names[:5]), len(self.names) - 5
        super().__init__(f"새 위치에 같은 이름의 다른 파일이 있어 옮기지 않았습니다: {shown} 외 {more}개" if more > 0
                         else f"새 위치에 같은 이름의 다른 파일이 있어 옮기지 않았습니다: {shown}")


def _digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.digest()


def _same(a, b):
    return a.stat().st_size == b.stat().st_size and _digest(a) == _digest(b)


def _one(a, b):
    """같은 폴더인가. 다르게 적은 것(대소문자, 한글의 꼴, 링크)도 알아본다: 모르면 옮긴 뒤 원래 것을 지울 때 하나뿐인 파일을 지운다"""
    try:
        return library.same_path(a, b) or os.path.samefile(a, b)
    except OSError:
        return False


def _listed(folder, name):
    """그 폴더의 것을 디스크에 적힌 대소문자로. Mac은 다르게 적은 설정으로도 같은 폴더를 연다"""
    try:
        names = os.listdir(folder)
    except OSError:
        return name
    if library.nfc(name) in map(library.nfc, names):
        return name
    return next((n for n in names if library.same_name(n, name) and _one(folder / n, folder / name)), name)


def _tail(path, root):
    """root 안에서 path의 자리 (root 자신이면 빈 경로). 안에 있지 않으면 None"""
    path = Path(path).resolve()
    top = next((p for p in (path, *path.parents) if _one(p, root)), None)
    if top is None:
        return None
    at = top
    for name in path.relative_to(top).parts:
        at /= _listed(at, name)
    return at.relative_to(top)


# --- 무엇을 옮기는가 ---

def _skipped(name):
    return name in VIEW or name.startswith("._")   # ._이름: 다른 형식의 디스크에서 macOS가 파일 옆에 만드는 짝. 본체를 따라간다


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _plain(path, old):
    """old에서 거기까지 링크를 거치지 않는가"""
    return library.same_name(path.resolve(), old.resolve() / path.relative_to(old))


def _whole(folder):
    """폴더에 든 것 모두 → (파일들, 폴더들). 링크가 든 하위 폴더(앱 묶음 등)는 옮기면 깨질 수 있어 통째로 둔다"""
    files, folders = [], []
    for entry in sorted(folder.iterdir()):
        inside = [(Path(here), dirs, names) for here, dirs, names in os.walk(entry)] if entry.is_dir() and not _linked(entry) else []
        below = [entry, *(here / n for here, dirs, names in inside for n in [*dirs, *names])]
        if not any(map(_linked, below)):
            folders += [here for here, _, _ in inside]
            files += [p for p in below if not _skipped(p.name) and not p.name.endswith(PART) and p.is_file()]
    return files, folders


def _made(base, kinds):
    """이 프로그램의 회의가 분명한가: 녹화의 이름(<날짜> <시각>), 같이 쓰는 두 받아쓰기(.txt와 .srt), app-data의 것, 녹화나 받아쓰기 옆의 결과"""
    have = {k for k, paths in kinds.items() if paths}
    return bool(library.dated(base) or {"txt", "srt"} <= have or any(p.parent.name == appdata.FOLDER for paths in kinds.values() for p in paths)
                or have & {"media", "srt"} and have - {"media", "srt", "txt"})


def _own(at, base, roots):
    """그 회의의 폴더인가: <훑는 폴더>/<연-월>/<이름>/ 이거나 이름이 녹화의 이름인 폴더 (at과 roots는 옮길 폴더 안의 자리)"""
    return (at not in roots and library.nfc(at.name) == library.nfc(record.folder_name(base))
            and bool(library.dated(base) or record._MONTH.match(at.parent.name) and at.parent.parent in roots))


def _unplugged(folder, base):
    """그 회의의 녹화가 지금 열리지 않는 링크(꽂혀 있지 않은 디스크의 것)인가. 훑을 때는 나오지 않는다"""
    return any(library.nfc(p.name).startswith(base) and _linked(p) and not p.exists() for p in folder.iterdir())


def _meetings(old, new, go, stay):
    """old에 있는 이 프로그램의 회의에 딸린 것 → (파일들, 폴더들)"""
    roots = [Path(), *go.values()]
    here, there = ({(library.nfc(folder.relative_to(top)), base): (folder.relative_to(top), kinds) for root in roots
                    for (folder, base), kinds in library.piles(top / root).items()} for top in (old, new))   # 두 디스크가 이름을 다른 꼴로 보여 줄 수 있다
    # 결과가 다른 폴더(보관함)에 있는 녹화: 앱이 그 회의의 것으로 보는 것만
    joined = {library.nfc(m.media.resolve()) for m in library.scan([*(old / at for at in roots), new, *places()["roots"]])
              if m.media and _made(m.base, {k: [p] for k, p in m.files.items()})}
    every = _one(old, record.DEFAULT_DIR.expanduser())   # 프로그램이 만든 녹화 폴더에서는 녹화가 모두 회의다
    mine, held = {}, set()
    for key, (at, _) in {**there, **here}.items():   # there: 지난번에 옮기다 끊겼으면 같은 회의의 나머지가 새 위치에 있다. 합쳐서 본다
        base, kinds, moved = key[1], here.get(key, (at, {}))[1], there.get(key, (at, {}))[1]
        both, media = {k: [*kinds.get(k, []), *moved.get(k, [])] for k in {*kinds, *moved}}, kinds.get("media", [])
        own = set(both) != {"txt"} and _own(at, base, roots) and (old / at).is_dir()   # <이름>/<이름>.txt뿐이면 사람의 서류일 수 있다
        if (own or kinds and _made(base, both) or media and every
                or any(library.nfc(p.resolve()) in joined for p in media)) and not library.inside(old / at, stay):
            paths = [p for some in kinds.values() for p in some]
            mine[at, base] = paths, own
            if not all(_plain(p, old) for p in (old / at, *paths)) or _unplugged(old / at, base):   # 파일이나 폴더가 링크다
                held.add(base)   # 한 회의를 나누지 않는다: 하나라도 링크면 그 회의는 모두 그 자리에 둔다
    files, folders = [], []
    for (at, base), (paths, own) in mine.items():
        if base not in held:
            inside = _whole(old / at) if own else ([], [])
            files, folders = files + paths + inside[0], folders + inside[1] + [old / at] * own   # 폴더 자신도: 파일을 지우다 끊겼으면 빈 채로 남아 있다
    return files, folders


def _dedicated(old, inside):
    """프로그램의 데이터 폴더가 분명한가: 기본 이름이거나, 맨 위에 아는 것(과 설정에 적힌 폴더 inside)밖에 없다"""
    spots, above = {library.nfc(rel) for rel in inside}, {library.nfc(up) for rel in inside for up in rel.parents}

    def only(folder, known=()):
        at = {p: library.nfc(p.relative_to(old)) for p in (folder.iterdir() if folder.is_dir() else ())}
        return all(_skipped(p.name) or p.name in known or spot in spots or spot in above and only(p) for p, spot in at.items())
    return library.same_name(old.name, home.DEFAULT_NAME) or only(old, (*MASTERS, *DATA, README))


def _data(old):
    """남의 것과 섞인 폴더에서 데이터 폴더의 아는 파일만"""
    found = [*(old / "terms").glob("*.txt"), *(old / "terms" / ".previous").glob("*.txt"), *(old / "speakers").glob("voices*.json"), *(old / n for n in DATA)]
    return [p for p in found if not _skipped(p.name) and p.is_file() and _plain(p, old)]


def _nested(kind, old):
    """old이거나 그 안인, 설정에 적힌 다른 폴더들 → (같이 옮길 것, 그대로 둘 것) {폴더: old 안에서의 자리}"""
    at = lambda folders: {p: rel for p in folders if p and (rel := _tail(p, old)) is not None}   # noqa: E731
    search = [Path(p).expanduser() for p in settings.load()["recording"]["search"] if p]
    other = {"library": "recording", "recording": "library"}.get(kind)
    if other is None:
        found = at([folder("library"), folder("recording"), *search])
        return (found, {}) if _dedicated(old, found.values()) else ({}, found)
    stay = {old / rel: rel for rel in at([folder(other), folder("data")]).values() if rel != Path()}
    twin = {p: rel for p, rel in at([folder(other)]).items() if rel == Path()}   # 한 폴더를 녹화와 결과에 같이 쓴다: 회의를 나누지 않게 같이 간다
    return {**twin, **{p: rel for p, rel in at(search).items() if not library.inside(old / rel, stay)}}, stay


def plan(kind, old, new):
    """무엇을 옮길지: {"copy": 옮길 것, "same": 이미 같은 것이 있는 것, "conflicts": 내용이 다른 것, "folders": 옮긴 뒤 비면 지울 폴더, "bytes": 옮길 크기}"""
    old, new = Path(old), Path(new)
    got = {"copy": [], "same": [], "conflicts": [], "folders": [], "bytes": 0}
    if not old.is_dir():
        return got
    go, stay = _nested(kind, old)
    if kind != "data":
        files, folders = _meetings(old, new, go, stay)
    else:
        files, folders = _whole(old) if _dedicated(old, go.values()) else ([], [])
        files += _data(old)   # 용어 목록 하나가 링크라도 나머지 목록은 간다
    got["folders"] = sorted({p.relative_to(old) for p in folders})
    for rel in sorted({library.nfc(rel): rel for rel in (p.relative_to(old) for p in files)}.values()):
        there = new / rel
        if not os.path.lexists(there):
            got["copy"].append(rel)
            got["bytes"] += (old / rel).stat().st_size
        elif there.exists() and os.path.samefile(old / rel, there):   # 새 위치의 것은 옛 파일로 가는 링크다: 지우면 하나뿐인 파일이 없어진다
            continue
        elif there.is_file() and _same(old / rel, there):
            got["same"].append(rel)
        else:
            got["conflicts"].append(rel)
    return got


def _left(old, stay):
    """옛 폴더에 남은 파일의 수. 안에 든 다른 저장 위치의 것은 세지 않는다"""
    count, skip = 0, {library.nfc(rel) for rel in stay.values()}
    for here, dirs, names in os.walk(old):
        at = Path(here).relative_to(old)
        dirs[:] = [d for d in dirs if library.nfc(at / d) not in skip]
        count += sum(not _skipped(n) for n in names) + sum(_linked(Path(here, d)) for d in dirs)
    return count


# --- 옮기기 ---

def _free(dst, rel):
    if os.path.lexists(dst):   # 살펴본 뒤에 생겼다. Mac의 이름 바꾸기는 있는 파일을 말없이 덮어쓴다
        raise Conflict([rel.as_posix()])


def _rename(src, dst):
    """같은 디스크면 마지막 이름으로 바로 바꾼다. 다른 디스크면 False"""
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        return False
    return True


def _copy(src, dst, rel, transfer):
    """조각에 쓰고, 다 왔는지 본 뒤에 마지막 이름을 준다."""
    part = dst.with_name(dst.name + PART)
    try:
        part.unlink(missing_ok=True)   # 끊긴 복사가 남긴 조각은 믿지 않는다
        transfer(src, part)
        if part.stat().st_size != src.stat().st_size:
            raise _short(rel)
        _free(dst, rel)
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _short(rel):
    return Refused(f"옮긴 뒤 확인해 보니 내용이 일치하지 않았습니다: {rel.as_posix()}. 원래 파일은 그대로 있습니다. 다시 실행하면 이어서 옮깁니다.")


def _make(new):
    try:
        new.mkdir(parents=True, exist_ok=True)
    except OSError as e:   # 쓸 수 없는 글자(Windows의 ? : …)나 쓸 수 없는 자리
        raise Refused("폴더를 만들지 못했습니다. 경로를 확인해 주세요.") from e


def _remove(path, remove):
    """지운다. macOS의 exFAT은 한글 이름을 분리형으로 보여 주면서, 저장된 꼴과 다르면 그 이름의 것을 지우지 못한다(없다고 한다).
    이름 바꾸기는 되므로 로마자 이름으로 바꿔서 지운다."""
    try:
        remove(path)
    except FileNotFoundError:
        if os.path.lexists(path):
            plain = next(p for n in range(len(os.listdir(path.parent)) + 1) if not os.path.lexists(p := path.with_name(f"moved{n}{PART}")))
            os.rename(path, plain)
            remove(plain)
    except PermissionError:   # Windows는 읽기 전용 파일(.git에 든 것 등)을 지우지 않는다
        mode = path.stat().st_mode
        if mode & stat.S_IWRITE:
            raise
        os.chmod(path, mode | stat.S_IWRITE)
        try:
            remove(path)
        except OSError:
            os.chmod(path, mode)
            raise


def _drop(root, folders):
    """옮긴 것이 있던 폴더(root 안의 자리)와 그 위의 폴더 가운데 비게 된 것만 지운다. 원래 비어 있던 남의 폴더는 둔다"""
    for rel in sorted({p for f in folders for p in (f, *f.parents)}, key=lambda p: len(p.parts), reverse=True):
        try:
            names = os.listdir(root / rel)
            if all(name == ".DS_Store" or name.startswith("._") for name in names):   # Finder가 폴더의 보기를 적어 둔 것과, 본체가 없어진 짝
                for name in names:
                    _remove(root / rel / name, os.unlink)
            _remove(root / rel, os.rmdir)
        except OSError:
            pass


def move(kind, old, new, progress=None, transfer=None):
    """old에서 이 프로그램의 것을 new로 옮긴다 → {"moved", "already", "bytes"}. 충돌이 있으면 Conflict(아무것도 바꾸지 않는다).
    transfer: 이름을 바꾸지 않고 이것으로 복사한다"""
    old, new = Path(old), Path(new)
    if _tail(new, old) is not None or _tail(old, new) is not None:
        raise Refused("현재 폴더와 같거나, 한쪽이 다른 쪽 안에 들어 있는 폴더로는 옮길 수 없습니다.")
    todo = plan(kind, old, new)
    if todo["conflicts"]:
        raise Conflict(rel.as_posix() for rel in todo["conflicts"])   # 보여 주는 이름은 어느 OS에서나 / 로
    _make(new)
    files = todo["copy"] + todo["same"]
    was, done, renamed = {rel: (old / rel).stat() for rel in files}, 0, []
    try:
        for rel in todo["folders"]:   # 빈 폴더도 따라간다
            (new / rel).mkdir(parents=True, exist_ok=True)
        for rel in todo["copy"]:
            src, dst = old / rel, new / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            _free(dst, rel)
            if transfer is None and _rename(src, dst):
                renamed.append(rel)
            else:
                _copy(src, dst, rel, transfer or shutil.copy2)
            done += was[rel].st_size
            if progress:
                progress(done, todo["bytes"])
        away = set(renamed)
        copied = [rel for rel in files if rel not in away]
        for rel in files:   # 다 왔는지 확인한 뒤에야 원래 것을 지운다
            if not (new / rel).is_file() or (new / rel).stat().st_size != was[rel].st_size:
                raise _short(rel)
        for rel in copied:
            now = (old / rel).stat()
            if (now.st_size, now.st_mtime_ns) != (was[rel].st_size, was[rel].st_mtime_ns):   # 복사하는 사이에 누가 고쳤다: 고치기 전의 사본을 버리고 다시 하게 한다
                if rel not in {*todo["same"]}:
                    (new / rel).unlink()
                raise _short(rel)
    except BaseException:   # 이름을 바꾼 것은 되돌린다: 설정이 아직 옛 폴더를 가리킨다
        for rel in reversed(renamed):
            try:
                if not os.path.lexists(old / rel):   # 그사이 옛 자리에 새로 저장한 것은 덮어쓰지 않는다
                    os.rename(new / rel, old / rel)
            except OSError:
                pass
        raise
    for rel in copied:   # 이름을 바꾼 것의 옛 자리에 무엇이 있으면 그사이 새로 저장한 것이다
        _remove(old / rel, os.unlink)
    _drop(old, [*(rel.parent for rel in files), *todo["folders"]])
    return {"moved": len(todo["copy"]), "already": len(todo["same"]), "bytes": todo["bytes"]}


# --- 이 PC의 설정 ---

def folder(kind):
    """지금 쓰는 폴더. 회의 보관함은 정하지 않았으면 None"""
    conf = settings.load()
    if kind == "data":
        return home.data_dir()
    if kind == "library":
        return Path(conf["library"]["dir"]).expanduser() if conf["library"]["dir"] else None
    return Path(conf["recording"]["dir"] or record.DEFAULT_DIR).expanduser()


def current():
    conf = settings.load()
    library = folder("library")
    return {"data": {"dir": str(folder("data")), "fixed": bool(os.environ.get(home.ENV)), "source": home.data_dir_source()},
            "library": {"dir": str(library) if library else ""},
            "recording": {"dir": str(folder("recording")), "search": [str(Path(p).expanduser()) for p in conf["recording"]["search"]]}}


def places(extra=()):
    """앱이 읽고 쓰는 곳: 회의를 찾는 폴더들(보관함 → 녹화 폴더 → 더 찾아볼 폴더 → 따로 준 폴더), 보관함, 녹화 폴더, 데이터 폴더"""
    conf = settings.load()
    library, recording = folder("library"), folder("recording")
    roots = [library, recording, *(Path(p).expanduser() for p in conf["recording"]["search"] if p), *(Path(p).expanduser() for p in extra)]
    return {"roots": [r for r in roots if r], "library": library, "recording": recording, "data_dir": home.data_dir(),
            "defaults": {"terms": conf["recording"]["terms"]}}


def _switch(kind, old, new, keep=(), follow=None):
    """설정을 새 위치로 바꾼다. keep: 계속 찾아볼 옛 폴더들, follow: 같이 옮겨 간 폴더들 {옛 폴더: 새 폴더}.
    kind의 줄을 맨 나중에 쓴다: 도중에 끊겨도 다시 옮기기를 하면 나머지가 따라간다"""
    follow = follow or {}
    dirs = {name: new if name == kind else follow.get(folder(name)) for name in ("library", "recording")}
    tables = {name: {"dir": str(p)} if p else {} for name, p in dirs.items()}
    search = [Path(p).expanduser() for p in settings.load()["recording"]["search"]]
    kept = [p for p in (follow.get(p, p) for p in search) if kind != "recording" or p != new]
    kept += [p for p in keep if p not in kept]
    if kept != search:
        tables["recording"]["search"] = [str(p) for p in kept]
    for name in sorted(tables, key=lambda name: name == kind):
        if tables[name]:
            home.write_table(name, tables[name])
    if kind == "data":
        home.write_data_dir(new)
        (new / "terms").mkdir(parents=True, exist_ok=True)


def target(kind, new, mode):
    """요청을 확인한다 → (지금 폴더, 새 폴더). 할 수 없으면 Refused"""
    if kind not in KINDS:
        raise Refused("알 수 없는 저장 위치입니다.")
    if mode not in MODES:
        raise Refused("옮길지 새 위치만 사용할지를 읽지 못했습니다.")
    text = str(new).strip()
    if not text:
        raise Refused("새 폴더의 경로를 입력하세요.")
    if "\t" in text or home.unwritable(text):   # 줄바꿈이 든 경로는 설정 파일을 깨뜨린다
        raise Refused("폴더가 아닙니다.")
    new = Path(text).expanduser()
    if not new.is_absolute():
        raise Refused("전체 경로로 입력하세요.")
    if new.exists() and not new.is_dir():
        raise Refused("폴더가 아닙니다.")
    if kind == "data" and os.environ.get(home.ENV):
        raise Refused(f"데이터 폴더가 환경 변수 {home.ENV}로 지정돼 있어 여기서 바꿀 수 없습니다.")
    old = folder(kind)
    if old is not None and (_tail(new, old) is not None or _tail(old, new) is not None):
        raise Refused("현재 폴더와 같거나, 한쪽이 다른 쪽 안에 들어 있는 폴더로는 바꿀 수 없습니다.")
    if mode == "move" and old is not None and (_tail(Path.home(), old) is not None or os.path.ismount(old.resolve())):
        raise Refused("홈 폴더나 디스크의 최상위 폴더에서는 옮길 수 없습니다. 「그대로 두고 새 위치만 사용」으로 바꾼 뒤 회의 폴더를 직접 옮겨 주세요.")
    return old, new


def change(kind, new, mode, progress=None):
    """저장 위치를 바꾼다 → 옮긴 결과(옮기지 않았으면 None). 충돌이 있으면 설정도 바꾸지 않는다.
    결과에는 옛 폴더에 남은 다른 파일의 수(left)와, 회의가 남아 옛 폴더도 계속 찾아보는지(kept)도 있다"""
    old, new = target(kind, new, mode)
    if mode == "use" or old is None:
        _make(new)
        _switch(kind, old, new, keep=[old] if old and kind == "recording" else [])
        return None
    (go, stay), here = _nested(kind, old), old.is_dir()
    done = move(kind, old, new, progress) if here else None
    _make(new)
    follow = {p: new / rel for p, rel in go.items() if (new / rel).is_dir()}
    keep = [p for p in dict.fromkeys([*([old] if kind != "data" else []), *follow])   # 따라가지 않은 것은 설정이 그대로 가리킨다
            if not here and p == old or any(not library.inside(m.folder, stay) for m in library.scan([p]))]   # 꽂혀 있지 않은 디스크일 수 있다
    _switch(kind, old, new, keep, follow)
    return done and {**done, "left": _left(old, stay), "kept": bool(keep)}
