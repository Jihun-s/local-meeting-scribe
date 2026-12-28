# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""녹화 앞단: 파일 이름과 폴더를 정하고 녹화 도구(Mac: recorder/mac/scribe-record, Windows: recorder/win/scribe_record.py)를 부른다.

녹화는 PC 안의 작업 폴더에 둔다(기본 ~/Movies/meeting-scribe, Windows는 ~/Videos/meeting-scribe). 동기화되는 데이터 폴더에는 두지 않는다.
"""
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import appdata

DEFAULT_DIR = Path("~/Videos/meeting-scribe" if sys.platform == "win32" else "~/Movies/meeting-scribe")   # Windows의 동영상 폴더는 Videos다
_RECORDER = Path(__file__).resolve().parent.parent / "recorder"
BINARY = _RECORDER / "win" / "scribe_record.py" if sys.platform == "win32" else _RECORDER / "mac" / "scribe-record"   # Windows의 것은 파이썬 스크립트다 (command())
TRANSCRIBE = Path(__file__).resolve().parent / "transcribe.py"
THEN = ("none", "transcribe", "minutes")  # 녹화가 끝난 뒤 이어서 할 일


def binary():
    return Path(os.environ.get("SCRIBE_RECORD_BIN") or BINARY)


MAX_PATH = 259 if sys.platform == "win32" else None   # Windows에서 여는 프로그램이 많은 한도
TAIL = 24                                             # 녹화의 이름 뒤에 붙는 가장 긴 것(_term-suggestions.txt, app-data/와 _speakers.json)의 여유
# Mac의 녹화 도구(macOS)는 한글을 자모로 푼 이름으로 파일을 만들고, 한도도 그 길이로 센다: 「각」은 셋, UTF-8로 9바이트다
NAME_MAX = 255 if sys.platform == "darwin" else None  # 파일 이름 하나 (UTF-16)
MAC_PATH = 1023 if sys.platform == "darwin" else None  # 경로 전체 (UTF-8 바이트)
MAC_TAIL = 60                                         # _회의록.이전.md.part를 자모로 푼 바이트와 여유


_MONTH = re.compile(r"\d{4}-\d{2}$")
TITLE_MAX = 80                                        # 이름에 붙이는 제목의 길이
_LIKE_RESULT = re.compile(r"_(speakers|term-suggestions|set-aside|화자|용어제안)$")   # 이렇게 끝나는 이름의 받아쓰기(<이름>.txt)는 다른 회의의 결과나 사용자의 파일로 읽힌다


def _spelled(text):
    """한글을 자모로, 「が」를 か와 점으로 푼 꼴"""
    return unicodedata.normalize("NFD", text)


def folder_name(stem):
    """회의별 폴더의 이름: 회의의 이름 그대로. Windows가 폴더 이름의 끝에서 떼는 빈칸과 점은 미리 뗀다"""
    return stem.rstrip(" .") or stem


def own_folder(folder, stem, when):
    """회의 하나의 폴더 <폴더>/<연-월>/<이름>/ (when: 그 회의의 때). 경로가 너무 길어지면(이름이 두 번 들어간다) <폴더> 그대로"""
    own = Path(folder) / f"{when:%Y-%m}" / folder_name(stem)
    full = str(own / stem)
    too_long = MAX_PATH and len(full) + TAIL > MAX_PATH or MAC_PATH and len(_spelled(full).encode()) + MAC_TAIL > MAC_PATH
    return Path(folder) if too_long else own


def drop_empty(folder, *roots):
    """비어 있는 회의별 폴더를 지운다(안의 app-data가 비었으면 같이). 그래서 달 폴더(<연-월>/)까지 비면 그것도. 뿌리(roots) 자체와, 무엇이든 든 폴더는 둔다"""
    folder, roots = Path(folder), [Path(r) for r in roots]
    try:
        (folder / appdata.FOLDER).rmdir()
    except OSError:
        pass
    try:
        if folder not in roots:
            folder.rmdir()
            if _MONTH.match(folder.parent.name) and folder.parent not in roots:
                folder.parent.rmdir()
    except OSError:
        pass


def _fits(stem):
    """이 이름과 뒤에 붙는 것이 Mac의 파일 이름 한도에 드는가"""
    return not NAME_MAX or len(_spelled(stem).encode("utf-16-le")) // 2 + TAIL <= NAME_MAX


def path(now, name=None, out=None, configured=None, own=False):
    """<폴더>/<YYYY-MM-DD HHmmss>[ <제목>].mov — 폴더는 --out → 설정 → 기본값.
    own: 그 안의 회의별 폴더(own_folder)에 둔다. 폴더를 직접 준 것(out)은 그대로 쓴다."""
    folder = Path(out or configured or DEFAULT_DIR).expanduser()
    stem = now.strftime("%Y-%m-%d %H%M%S")
    title = unicodedata.normalize("NFC", re.sub(r'[/\\:*?"<>|\x00-\x1f]+', " ", name or "")).strip(" .")[:TITLE_MAX]
    while not _fits(f"{stem} {title}"):   # 받침 있는 글자만 72자가 넘는 제목 등
        title = title[:-1]
    title = _LIKE_RESULT.sub(r" \1", title.rstrip(" .")).strip()
    stem = f"{stem} {title}" if title else stem
    return (own_folder(folder, stem, now) if own and not out else folder) / f"{stem}.mov"


def command(*args):
    """녹화 도구를 부르는 명령줄. 실행 파일이면 그대로 부르고, 파이썬 스크립트(.py: Windows의 녹화 도구)면 지금의 파이썬으로 돌린다."""
    exe = binary()
    return ([sys.executable, str(exe)] if exe.suffix == ".py" else [str(exe)]) + [str(a) for a in args]


_NO_INPUTS = set()   # 입력 기기 목록을 모른다고(사용법 오류 64) 답한 녹화 도구: (경로, 고친 시각)


def _identity():
    exe = binary()
    try:
        return (str(exe), exe.stat().st_mtime_ns)
    except OSError:
        return None


def inputs():
    """녹음 입력 기기 → {"inputs": [{"id", "name", "virtual"}], "default": id 또는 None}. 이것을 모르는 녹화 도구(Windows, 옛 판)면 None.
    녹화 도구는 소리를 듣지 않고 기기 정보만 읽는다(마이크 권한이 없어도 묻는 창이 뜨지 않는다).
    모른다고 답한 녹화 도구에는 다시 묻지 않는다(준비 화면이 2초마다 상태를 읽는다). 업데이트로 바뀌면 다시 묻는다."""
    import json
    me = _identity()
    if me in _NO_INPUTS:
        return None
    try:
        done = subprocess.run(command("--inputs"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        if done.returncode == 64 and me:
            _NO_INPUTS.add(me)
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("inputs"), list):
        return None
    found = [{"id": x["id"], "name": x["name"], "virtual": x.get("virtual") is True} for x in data["inputs"]
             if isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("name"), str)]
    chosen = data.get("default")
    return {"inputs": found, "default": chosen if any(x["id"] == chosen for x in found) else None}


_NO_OUTPUTS = set()   # 출력 기기 목록과 듣기를 모른다고(64) 답한 녹화 도구 (Mac, 옛 판)


def outputs():
    """출력 기기와 녹화 전 소리 확인 → {"outputs": [{"id", "name"}], "default": id 또는 None, "listen": bool}. 모르는 녹화 도구면 None.
    outputs가 빈 목록이면 고를 수 없다(Mac은 기기와 상관없이 PC 소리를 다 담는다). 모른다고 답한 녹화 도구에는 다시 묻지 않는다."""
    import json
    me = _identity()
    if me in _NO_OUTPUTS:
        return None
    try:
        done = subprocess.run(command("--outputs"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        if done.returncode == 64 and me:
            _NO_OUTPUTS.add(me)
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("outputs"), list):
        return None
    found = [{"id": x["id"], "name": x["name"]} for x in data["outputs"]
             if isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("name"), str)]
    chosen = data.get("default")
    return {"outputs": found, "default": chosen if any(x["id"] == chosen for x in found) else None, "listen": data.get("listen") is True}


def device_ok(value):
    """녹화 도구에 넘길 입력 기기 ID인가: 비어 있지 않고, 옵션처럼 보이지 않고, 제어 문자가 없다"""
    return isinstance(value, str) and 0 < len(value) <= 300 and not value.startswith("-") and value.isprintable()


def run(args):
    """녹화 실행 파일을 부르고 끝날 때까지 기다린다. Ctrl-C는 실행 파일이 받아 파일을 마무리한다."""
    proc = subprocess.Popen(command(*args))
    while True:
        try:
            return proc.wait()
        except KeyboardInterrupt:
            continue


def follow_up(out, then, terms=None, lang=None, speakers=None, out_dir=None):
    """녹화 뒤에 이어서 돌릴 명령. 받아쓰기 + 화자 구분, minutes면 회의록까지. none이면 None."""
    if then == "none":
        return None
    argv = [sys.executable, str(TRANSCRIBE), str(out), "--diarize"]
    if then == "minutes":
        argv.append("--minutes")
    if terms:
        argv += ["--terms", str(terms)]
    if lang:
        argv += ["--lang", str(lang)]
    if speakers:
        argv += ["--speakers", str(speakers)]
    if out_dir:
        argv += ["--out", str(out_dir)]
    return argv


def launch(argv):
    return subprocess.call(argv)


def available():
    exe = binary()
    return exe.is_file() and (exe.suffix == ".py" or os.access(exe, os.X_OK))   # 스크립트는 파이썬이 돌리므로 실행 비트를 보지 않는다


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
