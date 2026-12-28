# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""로컬 데이터 폴더(용어 마스터 등 사용자 데이터)의 위치를 찾는다.

찾는 순서:
  1. 환경 변수 MEETING_SCRIBE_HOME
  2. PC별 설정 파일(machine.toml)의 data_dir
       Mac·Linux: ~/.config/local-meeting-scribe/machine.toml (XDG_CONFIG_HOME이 있으면 그 아래)
       Windows:   %APPDATA%\\local-meeting-scribe\\machine.toml
  3. 기본값 ~/meeting-scribe-data

PC마다 다른 값은 machine.toml에만 두고, 데이터 폴더 안에는 넣지 않는다.
"""
import os
import re
import shutil
import sys
import time
import tomllib
from pathlib import Path

ENV = "MEETING_SCRIBE_HOME"
APP = "local-meeting-scribe"
DEFAULT_NAME = "meeting-scribe-data"


def machine_config_path():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP / "machine.toml"


def cache_dir():
    """다시 만들 수 있는 것(듣기용 소리 등)을 두는 곳. 데이터 폴더(동기화될 수 있다)에는 넣지 않는다."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / APP / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / APP
    return Path(os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")) / APP


def _sift(path):
    """설정 파일을 한 줄씩 읽는다 → (읽히는 줄들, 읽지 못한 줄의 번호들). 표의 이름([…])이 깨졌으면 그 아래 줄도 뺀다(앞 표의 것으로 읽히지 않게)"""
    good, bad, lost = [], [], False
    for n, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
        header = line.lstrip().startswith("[")
        if header or not lost:
            try:
                if "\ufffd" in line:   # UTF-8이 아닌 글자
                    raise ValueError
                tomllib.loads("\n".join([*good, line]))
                good.append(line)
                lost = False
                continue
            except ValueError:
                lost = header
        if line.strip():
            bad.append(n)
    return good, bad


def _patiently(do):
    """Windows에서는 설정 파일을 바꿔 끼우는 순간에 열 수 없고, 누가 읽는 순간에 바꿔 끼울 수 없다(PermissionError). 곧 풀리므로 0.2초까지 다시 해 본다"""
    for _ in range(20 if os.name == "nt" else 0):
        try:
            return do()
        except PermissionError:
            time.sleep(0.01)
    return do()


def _parse(path):
    """→ (설정 파일의 내용, 읽지 못한 줄의 번호들)"""
    try:
        with _patiently(lambda: open(path, "rb")) as f:
            return tomllib.load(f), []
    except FileNotFoundError:
        return {}, []
    except ValueError:
        good, bad = _sift(path)
        return tomllib.loads("\n".join(good)), bad


def read_toml(path):
    """설정 파일(TOML)의 내용. 없으면 빈 dict. 쓰다가 끊겼거나 손으로 고치다 틀린 줄이 있어도 앱은 열려야 하고, 나머지 설정(폴더의 자리 등)은
    지켜야 한다: 읽히는 줄만 읽고 파일은 그대로 둔다. 한 줄에 `키 = 값` 하나인 파일이다(write_table과 같다)"""
    return _parse(path)[0]


def broken_lines(path):
    """그 설정 파일에서 읽지 못한 줄의 번호들"""
    return _parse(path)[1]


def machine_config():
    """이 PC의 설정 파일 내용. 없으면 빈 dict."""
    return read_toml(machine_config_path())


def _resolve():
    """(데이터 폴더, 어디서 정했는지)"""
    value = os.environ.get(ENV)
    if value:
        return Path(value).expanduser(), f"환경 변수 {ENV}"
    value = machine_config().get("data_dir")
    if value:
        return Path(value).expanduser(), f"설정 파일 {machine_config_path()}"
    return Path.home() / DEFAULT_NAME, "기본값"


def data_dir():
    return _resolve()[0]


def data_dir_source():
    return _resolve()[1]


def unwritable(s):
    """설정 파일에 적으면 다시 읽지 못하게 되는 글자(줄바꿈, 제어 문자, 짝 없는 서로게이트)가 들었는가"""
    return re.search(r"[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029\ud800-\udfff]", s) is not None


def _toml_string(s):
    if unwritable(s):
        raise ValueError("설정 파일에 적을 수 없는 글자가 들어 있습니다.")
    if "'" not in s:
        return f"'{s}'"  # 리터럴 문자열: 역슬래시를 그대로 둔다 (Windows 경로)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _lines(cfg):
    """고쳐 쓸 설정 파일의 줄들. UTF-8이 아닌 글자가 든 줄도 적힌 그대로 남긴다(_write)"""
    return _patiently(lambda: cfg.read_text(encoding="utf-8-sig", errors="surrogateescape")).splitlines() if cfg.exists() else []


def _write(cfg, lines):
    """옆에 다 쓴 뒤 바꿔 끼운다: 쓰다가 꺼지거나 디스크가 차도 전의 설정이 남는다"""
    cfg.parent.mkdir(parents=True, exist_ok=True)
    real = Path(os.path.realpath(cfg)) if cfg.is_symlink() else cfg   # 링크면 그것이 가리키는 파일을 바꾼다
    part = real.with_name(real.name + ".part")
    try:
        part.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape")
        if real.exists() and os.name != "nt":   # Windows의 것은 읽기 전용 표시뿐이다: 옮겨 붙이면 바꿔 끼우지도, 아래에서 지우지도 못한다
            shutil.copymode(real, part)
        try:
            _patiently(lambda: os.replace(part, real))
        except PermissionError:   # Windows: 다른 프로그램이 열어 둔 파일은 바꿔 끼울 수 없다. 쓸 수는 있다
            new = part.read_bytes()
            with open(real, "r+b" if real.exists() else "wb", buffering=0) as f:   # 아직 없으면(첫 저장) 만든다. 비우고 쓰면 그사이 읽는 쪽에는 설정이 없는 것으로 보인다: 한 번에 덮어쓰고, 남는 끝(빈 줄)을 자른다
                f.write(new.ljust(os.fstat(f.fileno()).st_size, b"\n"))
                f.truncate(len(new))
    finally:
        part.unlink(missing_ok=True)
    return cfg


def write_data_dir(path):
    """machine.toml의 data_dir 줄을 쓴다. 다른 줄은 그대로 둔다. 쓴 파일 경로를 돌려준다."""
    cfg = machine_config_path()
    line = f"data_dir = {_toml_string(str(path))}"
    lines = _lines(cfg)
    # 표([이름]) 앞까지가 최상위 키다. 거기서 옛 data_dir 줄을 빼고 새 줄을 넣는다.
    top = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("[")), len(lines))
    head = [ln for ln in lines[:top] if ln.split("=", 1)[0].strip() != "data_dir"]
    while head and not head[-1].strip():
        head.pop()
    tail = lines[top:]
    return _write(cfg, head + [line] + ([""] + tail if tail else []))


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return _toml_string(str(v))


def write_table(table, values):
    """machine.toml의 [table]에 값을 쓴다. 그 표의 다른 키와 다른 표는 그대로 둔다. 쓴 파일 경로를 돌려준다.

    한 줄에 `키 = 값` 하나인 파일만 다룬다(여러 줄에 걸친 배열은 다루지 않는다).
    """
    cfg = machine_config_path()
    lines = _lines(cfg)
    header = f"[{table}]"
    start = next((i for i, ln in enumerate(lines) if ln.split("#", 1)[0].strip() == header), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([""] if lines else []) + [header] + [f"{k} = {_toml_value(v)}" for k, v in values.items()]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        body, left = lines[start + 1:end], dict(values)
        for i, ln in enumerate(body):
            key = ln.split("=", 1)[0].strip()
            if "=" in ln and key in left:
                body[i] = f"{key} = {_toml_value(left.pop(key))}"
        blank = []
        while body and not body[-1].strip():
            blank.append(body.pop())
        lines[start + 1:end] = body + [f"{k} = {_toml_value(v)}" for k, v in left.items()] + blank
    return _write(cfg, lines)
