# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""화자 이름: 목소리 묶음(Speaker A…)에 이름을 붙이고, 확정한 사람의 목소리를 마스터에 기억한다.

  <이름>_speakers.json        묶음별 목소리 벡터. 화자 구분이 받아쓰기 결과 폴더의 app-data/에 쓴다(appdata.py).
  <데이터 폴더>/speakers/voices.json   사람별 목소리 벡터(목소리 마스터). 사용자가 확정한 것만 들어간다.
  <이름>_speakers.txt 의 머리줄  「# Names: Speaker A=○○」(확정), 「# Names (guessed): Speaker B=△△ 0.72」(대조 결과). 본문은 고치지 않는다.

목소리 벡터는 사람을 알아보는 데 쓰이는 정보다. 저장소에 올리지 않는다.
"""
import json
from datetime import date
import os
import re
import shutil
from pathlib import Path

import numpy as np

import appdata
import filenames
import home

THRESHOLD = 0.6   # 이 유사도 이상이어야 이름을 추정한다 (긴 녹화 하나에서 다른 사람끼리 최대 0.54, 같은 사람 0.73 이상)
MARGIN = 0.05     # 둘째로 가까운 사람과 이만큼은 차이 나야 한다
MODEL = "wespeaker-voxceleb-resnet34-LM"
CONFIRMED, GUESSED = (filenames.NAMED, filenames.WAS_NAMED), (filenames.GUESSED, filenames.WAS_GUESSED)   # 새 글, 예전의 글
_PAIR = re.compile(rf"{filenames.WHO}([A-Z]+)=([^,]+?)(?: (\d\.\d+))?\s*(?:,|$)")


def match(clusters, people, threshold=THRESHOLD, margin=MARGIN):
    """묶음별 벡터와 마스터를 대조 → {묶음: (이름, 유사도)}. 한 사람은 가장 가까운 묶음 하나에만 붙는다."""
    best = {}
    for label, vector in clusters.items():
        scores = sorted(((max(float(vector @ v) for v in voices), name) for name, voices in people.items() if voices),
                        reverse=True)
        if not scores or scores[0][0] < threshold:
            continue
        if len(scores) > 1 and scores[0][0] - scores[1][0] < margin:
            continue
        score, name = scores[0]
        if name not in best or score > best[name][1]:
            best[name] = (label, score)
    return {label: (name, score) for name, (label, score) in best.items()}


def check_name(name):
    name = (name or "").strip()
    if not name or re.search(r"[=,\n#]", name):
        raise ValueError(f"이름으로 사용할 수 없습니다: {name!r} (비어 있거나 = , # 이 들어 있음)")
    return name


def read_names(text):
    """_speakers.txt → (확정 {묶음: 이름}, 추정 {묶음: (이름, 유사도)})"""
    confirmed, guessed = {}, {}
    for raw in text.splitlines():
        if raw.startswith(CONFIRMED):
            confirmed = {m.group(1): m.group(2).strip() for m in _PAIR.finditer(raw)}
        elif raw.startswith(GUESSED):
            guessed = {m.group(1): (m.group(2).strip(), float(m.group(3) or 0)) for m in _PAIR.finditer(raw)}
        elif not raw.startswith("#"):
            break
    return confirmed, guessed


def _order(label):
    return (len(label), label)


def write_names(text, confirmed, guessed):
    """머리줄의 이름 줄을 새로 쓴다. 확정한 묶음의 추정은 뺀다. 본문은 그대로."""
    lines = text.split("\n")
    head = 0
    while head < len(lines) and lines[head].startswith("#"):
        head += 1
    kept = [l for l in lines[:head] if not l.startswith(CONFIRMED + GUESSED)]
    if confirmed:
        kept.append(filenames.NAMED + ", ".join(f"{filenames.speaker(k)}={confirmed[k]}" for k in sorted(confirmed, key=_order)))
    guessed = {k: v for k, v in guessed.items() if k not in confirmed}
    if guessed:
        kept.append(filenames.GUESSED + ", ".join(f"{filenames.speaker(k)}={guessed[k][0]} {guessed[k][1]:.2f}" for k in sorted(guessed, key=_order)))
    return "\n".join(kept + lines[head:])


# --- 목소리 마스터 ---

def _vec(values):
    return np.asarray(values, dtype=np.float32)


def _list(vector):
    return [round(float(x), 5) for x in vector]


def _empty():
    return {"version": 1, "model": MODEL, "people": {}}


class Newer(OSError):
    """더 새 버전의 프로그램이 쓴 파일이다 (데이터 폴더를 같이 쓰는 다른 PC가 먼저 업데이트했다). 읽지도 덮어쓰지도 않는다"""


def _read(path):
    """목소리 마스터. 없으면 빈 것, 깨졌으면(비었거나, 끊겼거나, 꼴이 다르면) ValueError, 열지 못하면 OSError"""
    try:
        with open(path, encoding="utf-8") as f:
            master = json.load(f)
        if isinstance(master, dict) and isinstance(master.get("version"), int) and master["version"] > 1:
            raise Newer(f"더 새 버전이 쓴 파일입니다: {path}")
        for person in master["people"].values():
            for voice in person["voices"]:
                _vec(voice["vector"]), voice["from"]   # 쓸 때 걸릴 것은 여기서 걸리게
        return master
    except FileNotFoundError:
        return _empty()
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError("목소리 마스터의 꼴이 아니다") from e


def load(path):
    """목소리 마스터를 본다. 읽지 못하면 빈 것: 이 파일 때문에 앱이 열리지 않거나 받아쓰기가 멈추지 않게. 고쳐서 저장할 것은 load_to_change로 읽는다"""
    try:
        return _read(path)
    except (OSError, ValueError):
        return _empty()


def unreadable(path):
    """파일은 있는데 읽지 못하는가 (깨졌거나 열 수 없다)"""
    try:
        _read(path)
        return False
    except (OSError, ValueError):
        return True


def _real(path):
    """링크면 그것이 가리키는 파일 (바꿔 끼우다가 링크를 없애지 않게)"""
    path = Path(path)
    return Path(os.path.realpath(path)) if path.is_symlink() else path


def load_to_change(path):
    """고쳐서 저장할 목소리 마스터. 깨진 파일은 덮어쓰지 않게 옆에 남겨 두고(voices.damaged.json) 빈 것부터 시작한다.
    잠깐 열지 못한 것이면 OSError: 빈 것으로 알고 저장하면 기억한 목소리가 사라진다"""
    try:
        return _read(path)
    except ValueError:
        path, n = _real(path), 1
        kept = path.with_name("voices.damaged.json")
        while kept.exists():
            n += 1
            kept = path.with_name(f"voices.damaged ({n}).json")
        os.replace(path, kept)
        _only_mine(kept, 0o600)
        return _empty()


def _only_mine(path, mode):
    """이 PC의 다른 계정이 읽지 못하게 한다(Windows의 사용자 폴더는 원래 그렇다). 권한을 바꿀 수 없는 폴더(네트워크, 동기화)면 그대로 둔다"""
    if os.name != "nt":
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def save(path, master):
    """통째로 바꿔 쓴다: 쓰다가 끊겨도 전의 것이 남는다"""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _only_mine(path.parent, 0o700)
    path = _real(path)
    part = path.with_name(path.name + ".part")
    with open(part, "w", encoding="utf-8") as f:
        json.dump(master, f, ensure_ascii=False, indent=1)
        f.write("\n")
    _only_mine(part, 0o600)
    try:
        os.replace(part, path)
    except PermissionError:   # Windows: 다른 프로그램이 열어 둔 파일은 바꿔 끼울 수 없다. 쓸 수는 있다
        shutil.copyfile(part, path)
        part.unlink()


def people(master):
    return {name: [_vec(v["vector"]) for v in p["voices"]] for name, p in master["people"].items()}


def learn(master, name, vector, source, seconds, day):
    """확정한 사람의 목소리를 더한다. 같은 출처에서 다시 배우면 바꿔 넣는다."""
    vector = _vec(vector)
    unlearn(master, vector, source, name)
    voices = master["people"].setdefault(name, {"voices": []})["voices"]
    voices.append({"vector": _list(vector), "from": source, "seconds": round(float(seconds), 1), "date": day})


def unlearn(master, vector, source, name=None):
    """같은 녹화의 같은 묶음에서 배운 목소리를 지운다 (이름을 고치거나 지울 때) → 지웠는가"""
    vector, gone = _vec(vector), False
    for other in list(master["people"]):
        limit = 0.9 if other == name else 0.999  # 같은 이름이면 다시 구분한 결과(조금 다른 벡터)도 바꿔 넣는다
        voices = master["people"][other]["voices"]
        kept = [v for v in voices if not (v["from"] == source and float(_vec(v["vector"]) @ vector) > limit)]
        gone = gone or len(kept) < len(voices)
        if kept:
            master["people"][other]["voices"] = kept
        else:
            del master["people"][other]
    return gone


def forget(master, name):
    return master["people"].pop(name, None) is not None


# --- 묶음별 목소리 (받아쓰기 결과 폴더의 app-data) ---

def clusters_path(speaker_file):
    p = Path(speaker_file)
    base = filenames.split(p.name, filenames.SPEAKERS)
    return appdata.path(p.parent, base, filenames.VOICES) if base is not None else p.parent / appdata.FOLDER / f"{p.stem}.json"


def save_clusters(path, vectors, seconds, source):
    data = {"version": 1, "model": MODEL, "source": source,
            "speakers": {k: {"vector": _list(v), "seconds": round(float(seconds.get(k, 0)), 1)} for k, v in vectors.items()}}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.write("\n")


def load_clusters(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    spk = data["speakers"]
    return {k: _vec(v["vector"]) for k, v in spk.items()}, {k: v["seconds"] for k, v in spk.items()}, data.get("source", "")


# --- 이름 붙이기 ---

_learn = learn   # rename()의 learn 인자가 함수 이름을 가린다

_SPOKE = re.compile(rf"^\[\d{{2}}:\d{{2}}:\d{{2}}\] {filenames.WHO}([A-Z]+):", re.M)


def rename(speaker_file, pairs, learn=True, day=None):
    """묶음에 이름을 붙인다(확정). 빈 이름이면 그 묶음의 이름과 추정을 지운다. 확정한 목소리는 마스터에 기억하고, 지운 것은 잊는다.
    → {"named": {묶음: 이름}, "cleared": [묶음], "learned": [이름], "voices": 목소리 정보(_speakers.json)가 있는가}"""
    path = Path(speaker_file)
    text = path.read_text(encoding="utf-8-sig")
    labels = sorted(set(_SPOKE.findall(text)), key=_order)
    named, cleared = {}, []
    for label, name in pairs.items():
        if label not in labels:
            raise ValueError(f"이 회의에 화자{label}는 없습니다. 있는 화자: {', '.join('화자' + k for k in labels)}")
        if (name or "").strip():
            named[label] = check_name(name)
        else:
            cleared.append(label)
    confirmed, guessed = read_names(text)
    confirmed.update(named)
    for label in cleared:
        confirmed.pop(label, None)
        guessed.pop(label, None)
    path.write_text(write_names(text, confirmed, guessed), encoding="utf-8")
    side, learned = clusters_path(path), []
    if learn and side.is_file() and (named or cleared):
        vectors, seconds, source = load_clusters(side)
        try:
            master, changed = load_to_change(master_path()), False
        except Newer:   # 이름은 회의에 적었다. 목소리는 이 PC를 업데이트할 때까지 기억하지 않는다
            return {"named": named, "cleared": cleared, "learned": [], "voices": True}
        for label in cleared:
            if label in vectors:
                changed = unlearn(master, vectors[label], source or path.name) or changed
        for label, name in named.items():
            if label in vectors:
                _learn(master, name, vectors[label], source=source or path.name, seconds=seconds.get(label, 0),
                                   day=day or date.today().isoformat())
                learned.append(name)
        if learned or changed:
            save(master_path(), master)
    return {"named": named, "cleared": cleared, "learned": learned, "voices": side.is_file()}


# --- 화자 구분 뒤에 ---

def master_path():
    return home.data_dir() / "speakers" / "voices.json"


def after_diarize(speaker_file, vectors, seconds, source):
    """묶음별 목소리를 옆에 적고, 마스터에 아는 목소리가 있으면 추정 이름을 머리줄에 적는다 → 붙인 이름 목록."""
    save_clusters(clusters_path(speaker_file), vectors, seconds, source)
    found = match(vectors, people(load(master_path())))
    if not found:
        return []
    text = Path(speaker_file).read_text(encoding="utf-8")
    confirmed, _ = read_names(text)
    Path(speaker_file).write_text(write_names(text, confirmed, found), encoding="utf-8")
    return [f"화자{k}={found[k][0]} {found[k][1]:.2f}" for k in sorted(found, key=_order)]
