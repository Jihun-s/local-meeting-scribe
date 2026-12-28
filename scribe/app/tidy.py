# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의들을 <뿌리>/<연-월>/<이름>/으로 모으고, 앱만 읽는 json을 그 안의 app-data/로 옮기고, 예전의 한국어 이름을 새 이름으로 바꾼다.

뿌리(root)는 회의 보관함, 정하지 않았으면 녹화 폴더다. 옮기는 것은 셋:
  - 뿌리의 맨 위에 흩어진 회의의 파일 (앱이 아는 것만)
  - 뿌리 바로 아래의 회의별 폴더 <이름>/ (달 폴더가 없던 판이 만든 것. 사람이 그 안에 둔 것도 같이 간다)
  - 제자리에 있는 회의의, 결과 옆에 놓인 json과 옛 이름의 파일 (filenames.py)
같은 폴더 안이라 이름만 바꾼다(복사하지 않는다). 덮어쓰지 않고, 한 회의를 다 옮기지 못하면 그 회의는 되돌린다.
회의의 id는 이름에서 나오므로 그대로다.
"""
import os
from collections import Counter

import appdata
import filenames
import record

from . import library


def _spot(folder, file, base):
    """그 폴더로 옮길 때의 자리: 이 회의의 것 가운데 앱만 읽는 것은 app-data 안, 옛 이름은 새 이름으로"""
    if appdata.home(file) != file.parent or appdata.is_ours(file.name, base):
        folder = folder / appdata.FOLDER
    return folder / filenames.current(base, file.name)


def _all(folder):
    """회의별 폴더에 든 것 전부 (app-data는 그 안의 것을 하나씩)"""
    for p in folder.iterdir():
        if p.name == appdata.FOLDER and p.is_dir():
            yield from p.iterdir()
        else:
            yield p


def _moves(m, root, known):
    """이 회의의 것 가운데 옮길 것 → {옛 경로: 새 경로}"""
    target, out, own = record.own_folder(root, m.base, library.started(m)), {}, library.nfc(record.folder_name(m.base))
    if target == root:   # 경로가 너무 길어 폴더를 만들 수 없다
        return out

    def is_root(folder):
        if folder not in known:
            known[folder] = library.same_path(folder, root)
        return known[folder]

    for p in [*m.files.values(), *([m.media] if m.media else []), *library.extras(m)]:
        here = appdata.home(p)
        if is_root(here):
            out[p] = _spot(target, p, m.base)
        elif library.nfc(here.name) == own and is_root(here.parent):
            out.update({q: _spot(target, q, m.base) for q in _all(here)})
        elif (new := _spot(here, p, m.base)) != p and library.inside(p, [root]) and not (new.name == p.name and new.exists()):   # app-data에 같은 이름의 것이 있으면 둔다
            out[p] = new
    wanted = Counter(out.values())
    for p, new in out.items():
        if new.name != p.name and (wanted[new] > 1 or new.exists()):   # 새 이름의 것이 이미 있다: 이름은 그대로 둔다
            out[p] = new.with_name(p.name)
    return {p: new for p, new in out.items() if new != p}


def mixed(meetings, root):
    """정리할 회의들 → [(회의, {옛 경로: 새 경로})]"""
    known = {}
    found = [(m, _moves(m, root, known)) for m in meetings]
    return [(m, moves) for m, moves in found if moves]


def gather(m, moves, root):
    """그 회의의 것들을 옮긴다 → moves. 하나라도 옮길 수 없으면 되돌리고 None"""
    done, folders = [], {new.parent for new in moves.values()}
    if len(set(moves.values())) < len(moves) or any(new.exists() for new in moves.values()):   # Mac의 이름 바꾸기는 있는 파일을 덮어쓴다: 먼저 본다
        return None
    try:
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
        for old, new in moves.items():
            os.rename(old, new)
            done.append((old, new))
    except OSError:   # 다른 프로그램이 열어 둔 파일 등
        for old, new in reversed(done):
            try:
                os.rename(new, old)
            except OSError:
                pass
        _drop_empty(folders, root)
        return None
    _drop_empty({old.parent for old in moves}, root)
    return moves


def _drop_empty(folders, root):
    for folder in {f.parent if f.name == appdata.FOLDER else f for f in folders}:
        record.drop_empty(folder, root)
