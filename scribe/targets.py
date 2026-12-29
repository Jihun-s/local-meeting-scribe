# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""녹화 대상: 실행 파일이 내는 목록(모니터·창·앱)을 읽고, 회의로 보이는 창을 앞에 올린다.

스스로 고르지 않는다. 사용자가 machine.toml의 [recording] trusted_apps에 적은 앱에 후보 창이 하나뿐일 때만 그 창을 미리 짚는다.
규칙은 meeting_apps.toml(이 폴더)에 있고, 데이터 폴더의 같은 이름 파일이 거기에 더한다.
"""
import json
import re
import subprocess
import tomllib
from pathlib import Path

import record
import words

RULES = Path(__file__).resolve().parent / "meeting_apps.toml"
USER_RULES = "meeting_apps.toml"
_BUNDLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
VIDEO = ("none", "window", "app", "display")


class Unavailable(Exception):
    """대상 목록을 얻지 못했다 (권한이 없거나 실행 파일이 없다)"""


def _load(path, into):
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return
    except (tomllib.TOMLDecodeError, OSError) as e:
        into["problems"].append(f"{path}: 읽지 못했습니다 ({e})")
        return
    for row in data.get("app", []):
        if isinstance(row, dict) and isinstance(row.get("bundle"), str):
            into["apps"].add(row["bundle"])
    for row in data.get("browser", []):
        if isinstance(row, dict) and isinstance(row.get("bundle"), str):
            into["browsers"].add(row["bundle"])
    for row in data.get("title", []):
        if isinstance(row, dict) and isinstance(row.get("pattern"), str):
            try:
                into["titles"].append(re.compile(row["pattern"], re.IGNORECASE))
            except re.error as e:
                into["problems"].append(f"{path}: 제목 규칙 「{row['pattern']}」을 읽지 못했습니다 ({e})")


def rules(data_dir):
    """{"apps": 회의 앱 식별자, "browsers": 브라우저 식별자, "titles": 제목 규칙, "problems": 읽지 못한 것}"""
    got = {"apps": set(), "browsers": set(), "titles": [], "problems": []}
    _load(RULES, got)
    if data_dir:
        _load(Path(data_dir) / USER_RULES, got)
    return got


def _why(window, rule):
    if window.get("bundle") in rule["apps"]:
        return "app"
    if window.get("bundle") in rule["browsers"] and any(p.search(window.get("title") or "") for p in rule["titles"]):
        return "title"
    return None


def recommend(listing, rule, trusted=()):
    """목록에 회의 표시를 붙이고 회의로 보이는 것을 앞에 둔다. auto는 묻지 않고 써도 되는 창(없으면 None)"""
    order = {"app": 0, "title": 1, None: 2}
    windows = []
    for w in listing.get("windows") or []:
        why = _why(w, rule)
        windows.append({**w, "meeting": why is not None, "why": why})
    windows.sort(key=lambda w: (order[w["why"]], w["why"] is None and not w.get("on_screen"),
                                (w.get("app") or "").lower(), (w.get("title") or "").lower()))
    apps = [{**a, "meeting": a.get("bundle") in rule["apps"]} for a in listing.get("apps") or []]
    apps.sort(key=lambda a: (not a["meeting"], (a.get("name") or "").lower()))
    displays = sorted(listing.get("displays") or [], key=lambda d: (not d.get("main"), d.get("id", 0)))
    sure = [w for w in windows if w["meeting"] and w.get("bundle") in set(trusted)]
    return {"windows": windows, "apps": apps, "displays": displays, "auto": sure[0]["id"] if len(sure) == 1 else None,
            "per_app": listing.get("per_app") is not False,   # Windows의 녹화 도구는 앱 하나의 화면·소리만 담지 못한다
            "flash": listing.get("flash") is True,   # 고른 것을 화면에 깜빡여 보일 수 있는 녹화 도구만 부른다 (--flash)
            "problems": list(rule["problems"])}


def listing():
    """실행 파일에 지금 열려 있는 모니터·창·앱을 묻는다. 못 얻으면 Unavailable(까닭)"""
    try:
        done = subprocess.run(record.command("--targets"), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(f"녹화 실행 파일을 실행하지 못했습니다: {e}") from None
    if done.returncode != 0:
        raise Unavailable((done.stderr.strip() or done.stdout.strip() or f"종료 코드 {done.returncode}").splitlines()[0])
    try:
        data = json.loads(done.stdout)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("displays", "apps", "windows")):
        raise Unavailable(f"녹화 실행 파일의 응답을 읽지 못했습니다. {words.reinstall()}")
    return data


def _bundle(value):
    if not isinstance(value, str) or not _BUNDLE.match(value):
        raise ValueError("앱 식별자를 읽지 못했습니다.")
    return value


def _number(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("대상 번호를 읽지 못했습니다.")
    return str(value)


def arguments(choice):
    """화면에서 고른 것 → 실행 파일에 줄 인자. 말이 안 되면 ValueError"""
    video, args = choice.get("video", "none"), []
    if video not in VIDEO:
        raise ValueError("화면 종류를 읽지 못했습니다.")
    if video == "window":
        args = ["--video", "--window", _number(choice.get("window"))]
    elif video == "app":
        args = ["--video", "--app", _bundle(choice.get("app"))]
    elif video == "display":
        args = ["--video"] + (["--display", _number(choice["display"])] if choice.get("display") is not None else [])
    audio = choice.get("audio", "all")
    if audio == "app":
        args += ["--audio-app", _bundle(choice.get("audio_app"))]
    elif audio != "all":
        raise ValueError("소리 범위를 읽지 못했습니다.")
    return args


def flash_arguments(choice):
    """고른 것 → 녹화 도구의 --flash 뒤에 줄 인자 (고르는 화면에서 그 자리를 깜빡여 보인다). 말이 안 되면 ValueError"""
    video = choice.get("video")
    if video == "window":
        return ["window", _number(choice.get("window"))]
    if video == "app":
        return ["app", _bundle(choice.get("app"))]
    if video == "display":
        return ["display"] + ([_number(choice["display"])] if choice.get("display") is not None else [])
    raise ValueError("화면 종류를 읽지 못했습니다.")
