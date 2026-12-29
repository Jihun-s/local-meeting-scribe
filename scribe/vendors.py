# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""다른 회사의 모델(Claude, Codex): 이 PC에 깔린 그 회사의 앱이나 명령줄 도구를 찾아 부르는 명령줄을 만든다.

로그인은 그 도구가 스스로 한다(이 도구는 열쇠를 받지 않는다). 회의록을 쓰는 모델([brain] provider)과 번역 모델([translate])이 같이 쓴다.
화면에서는 연결을 확인한 것([vendors] connected)만 고를 수 있다. 여기서는 표준 라이브러리와 words(OS마다 다른 글)만 쓴다(화면 서버와 brain.py가 읽는다).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import words


class Unavailable(Exception):
    """쓸 수 없다 (도구를 찾지 못했다, 모르는 모델). 글은 화면에 그대로 보여 준다."""


_MODEL = re.compile(r"[A-Za-z0-9][\w.:-]{0,63}")       # 명령줄에 그대로 넣는 모델 이름 (옵션처럼 보이는 것은 받지 않는다)


def _claude(model, work, off):
    # 도구, 설정, 기본 지시문을 뺀다: 받은 글에 답만 하면 되고, 붙어 가는 글(토큰)도 준다. 모델 이름은 명령의 별칭이라 판이 바뀌어도 그대로 쓴다.
    return ["-p", "--model", model, "--tools", "", "--setting-sources", "", "--disable-slash-commands", "--strict-mcp-config",
            "--no-session-persistence", "--system-prompt", "Follow the instructions in the user message exactly."]


def _codex(model, work, off):
    # Codex는 명령을 실행하는 에이전트다: 손댈 수 있는 것(셸, 웹, 계정에 이은 앱)을 끄고, 읽기만 하게 하고, 빈 폴더에서, 기록과 사용자 설정·규칙 없이 돌린다.
    # 프롬프트는 표준 입력("-")
    return ["exec", "--sandbox", "read-only", *(word for name in off for word in ("--disable", name)), "-c", 'web_search="disabled"',
            "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--color", "never", "-C", work, *(["-m", model] if model else []), "-"]


# 받아쓴 글에는 남이 한 말이 들어 있다. 그 말이 지시처럼 읽혀도 할 수 있는 것이 없게 Codex의 기능을 끈다
# (읽기 전용 샌드박스는 파일을 읽는 것도, 계정에 이은 메일 같은 앱을 읽는 것도 막지 않는다). 새 판이 새 도구를 들이면 여기에 더한다.
CODEX_OFF = ("shell_tool", "unified_exec", "apps", "plugins", "hooks", "view_image", "image_generation", "multi_agent", "goals", "memories", "js_repl",
             "browser_use", "browser_use_external", "in_app_browser", "computer_use")
_known = {}   # (실행 파일, 고친 때) → 그 판이 아는 기능의 이름들


def known_features(exe, run=subprocess.run):
    """이 Codex가 아는 기능의 이름들. 모르는 이름을 끄라고 하면 Codex가 오류로 끝나므로 먼저 묻는다. 묻지 못하면 빈 집합(다음에 다시 묻는다)"""
    key = (exe, _mtime(exe))
    if key not in _known:
        try:
            done = run([exe, "features", "list"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return set()
        names = {line.split()[0] for line in done.stdout.splitlines() if line.strip()} if done.returncode == 0 else set()
        if not names:
            return names
        _known[key] = names
    return _known[key]


def _codex_off(exe):
    """끌 기능들. 셸을 끌 수 없는 판이면 쓰지 않는다"""
    known = known_features(exe)
    if "shell_tool" not in known:
        raise Unavailable("이 PC의 Codex에서는 명령을 실행하는 기능을 끌 수 없어 사용하지 않습니다. Codex를 최신 버전으로 업데이트하세요.")
    return [name for name in CODEX_OFF if name in known]


# models가 None이면 도구에게 묻는다(catalog). default가 ""이면 도구의 기본 모델. probe: 연결을 확인할 때 쓸 모델
# status · login: 사람이 터미널에서 로그인을 확인하고 로그인할 때 그 도구에 붙이는 말 (안내 글에만 쓴다. 이 도구가 부르지 않는다)
VENDORS = {
    "claude": {"name": "Claude", "command": "claude", "models": ("haiku", "sonnet", "opus"), "default": "sonnet", "probe": "haiku", "args": _claude,
               "status": "auth status", "login": "auth login"},
    "codex": {"name": "Codex", "command": "codex", "models": None, "default": "", "probe": "", "args": _codex, "off": _codex_off, "catalog": ("debug", "models"), "agent": True,
              "status": "login status", "login": "login"},
}


def spots(key):
    """PATH에 없을 때 찾아볼 자리 → [(종류, 경로)]. installed: 명령줄 도구가 놓이는 자리 / app: 데스크톱 앱 안에 든 것"""
    command, home, env, out = VENDORS[key]["command"], Path.home(), os.environ, []
    if sys.platform == "win32":
        if key == "claude":
            out.append(("installed", home / ".local" / "bin" / "claude.exe"))
            if env.get("APPDATA"):   # 데스크톱 앱이 받아 둔 것: 판마다 폴더가 다르다. 새것부터
                found = glob.glob(str(Path(env["APPDATA"]) / "Claude" / "claude-code" / "*" / "*" / "claude.exe"))
                out += [("app", p) for p in sorted(found, key=_mtime, reverse=True)]
        if key == "codex":
            if env.get("LOCALAPPDATA"):
                out.append(("installed", Path(env["LOCALAPPDATA"]) / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"))
            out += [("app", Path(root) / "app" / "resources" / "codex.exe") for root in _store_packages("OpenAI.Codex_")]
    else:   # macOS의 앱은 로그인 셸의 PATH를 물려받지 않는다: 흔한 설치 자리를 본다
        # Claude 데스크톱 앱 안에 든 것(~/Library/Application Support/Claude/claude-code/…)은 넣지 않는다:
        # 따로 부르면 앱에 로그인해 둔 계정을 쓰지 못한다(2026-12-18 확인: 앱은 로그인돼 있는데 그 도구는 "Not logged in").
        out += [("installed", folder / command) for folder in (home / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"))]
    return [(kind, str(path)) for kind, path in out]


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def _store_packages(prefix):
    """Microsoft Store로 깐 앱의 설치 폴더들 (그 폴더는 목록을 볼 수 없어 등록 정보에서 읽는다). 읽기만 한다."""
    try:
        import winreg

        base = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        out = []
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as packages:
            for n in range(winreg.QueryInfoKey(packages)[0]):
                name = winreg.EnumKey(packages, n)
                if name.startswith(prefix):
                    with winreg.OpenKey(packages, name) as one:
                        out.append(winreg.QueryValueEx(one, "PackageRootFolder")[0])
        return sorted(out, reverse=True)
    except (ImportError, OSError):
        return []


def find(key, which=shutil.which, spots=spots):
    """그 회사의 명령줄 도구 → (실행 파일, 종류) 또는 (None, None). 종류: path(PATH의 명령) / installed / app. 자리는 판마다 바뀌므로 부를 때마다 찾는다."""
    exe = which(VENDORS[key]["command"])
    if exe:
        return exe, "path"
    for kind, path in spots(key):
        if os.path.isfile(path):
            return path, kind
    return None, None


def empty_folder():
    """에이전트형 도구를 돌릴 빈 폴더 (읽을 것이 없게)"""
    path = Path(tempfile.gettempdir()) / "meeting-scribe-empty"
    path.mkdir(exist_ok=True)
    return str(path)


def catalog(key, exe, run=subprocess.run):
    """고를 수 있는 모델 이름들. 정해져 있지 않은 도구(Codex)는 도구에게 묻는다. 묻지 못하면 빈 목록(도구의 기본 모델만 쓴다)"""
    cloud = VENDORS[key]
    if cloud["models"] is not None:
        return list(cloud["models"])
    try:
        done = run([exe, *cloud["catalog"]], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            return []
        models = json.loads(done.stdout)["models"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return []
    return [m["slug"] for m in models if isinstance(m, dict) and m.get("visibility") == "list"
            and isinstance(m.get("slug"), str) and _MODEL.fullmatch(m["slug"])]


def conf(base, key, model, finder=None, workdir=None):
    """그 회사의 도구를 부르는 [brain] 꼴의 설정과 보일 이름. 연결했는지는 보지 않는다(연결을 확인할 때도 쓴다). 쓸 수 없으면 Unavailable"""
    cloud = VENDORS[key]
    model = model or cloud["default"]
    if model and (model not in cloud["models"] if cloud["models"] is not None else not _MODEL.fullmatch(model)):
        raise Unavailable(f"알 수 없는 {cloud['name']} 모델입니다: {model}")
    exe, _ = (finder or find)(key)
    if not exe:
        raise Unavailable(words.vendor_missing(cloud["name"], cloud["command"]))
    work = (workdir or empty_folder)() if cloud.get("agent") else ""
    off = cloud["off"](exe) if cloud.get("off") else []
    return {**base, "provider": "command", "command": [exe, *cloud["args"](model, work, off)]}, f"{cloud['name']} {model}".strip()
