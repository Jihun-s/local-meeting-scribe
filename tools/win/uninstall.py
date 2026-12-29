# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows 제거: 프로그램, 바로 가기, 설치 쪽지를 지운다. 사용자 것(데이터 폴더, 녹화, 모델)은 두고 어디 있는지 알려 준다.

uninstall.cmd [--all] [--yes] 가 부른다. --all이면 설정 폴더도 지운다. --yes가 아니면 먼저 묻는다.
레지스트리·PATH에는 설치가 적은 것이 없으므로 지울 것도 없다.
프로그램 폴더에서는 설치가 놓은 것만 지운다: 사용자가 그 안에 넣은 파일(녹화 폴더를 그 안으로 정한 경우 등)이 있으면 폴더와 함께 남긴다.

종료 코드: 0 끝 / 1 지우지 않음(거절, 취소) / 10 이 파일이 든 프로그램 폴더의 것을 지웠다. 돌고 있는 Python(.venv, .tools)과
uninstall.cmd는 스스로를 지우지 못하므로 남겼고, uninstall.cmd가 그 셋과 비게 된 폴더를 마저 지운다.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import install  # noqa: E402

USAGE = "사용법: uninstall.cmd [--all] [--yes]"
LEFT = 10


def say(text=""):
    print(text, flush=True)


def running():
    """앱(껍데기)이 켜져 있는가. Windows에서만 안다"""
    if os.name != "nt":
        return False
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.restype = ctypes.c_void_p
    k.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    handle = k.OpenMutexW(0x00100000, False, f"Local\\{os.environ.get('SCRIBE_SHELL_NAME') or install.APP}-shell")   # SYNCHRONIZE
    if handle:
        k.CloseHandle(ctypes.c_void_p(handle))
    return bool(handle)


def cache_dir(env=None):
    env = os.environ if env is None else env
    return Path(env["LOCALAPPDATA"]) / install.APP / "Cache"


def plan(everything=False, env=None, own=None):
    """무엇을 지우고 무엇을 두는가. 지우기 전에 사람에게 보여 준다"""
    note = install.read_note(env)
    folder = Path(note.get("dir") or own or HERE.parents[1])
    out = {"links": [Path(s) for s in note.get("shortcuts", []) if isinstance(s, str) and s.lower().endswith(".lnk") and Path(s).is_file()],
           "program": None, "why": "", "users": [], "note": install.note_path(env), "cache": cache_dir(env), "config": install.config_dir(env) if everything else None}
    if (folder / ".git").exists():
        out["why"] = f"git 저장소이므로 그대로 두었습니다: {folder}"
    elif not folder.is_dir():
        out["why"] = f"프로그램 폴더가 없습니다: {folder}"
    elif not install.is_program(folder):
        out["why"] = f"이 프로그램의 폴더가 아니라서 그대로 두었습니다: {folder}"
    elif not install.names(folder / "MANIFEST"):   # 설치가 놓은 폴더에는 늘 있다
        out["why"] = f"파일 목록(MANIFEST)이 없어 어떤 파일이 이 프로그램의 것인지 알 수 없습니다. 폴더는 그대로 두었습니다. 필요 없으면 직접 지우세요: {folder}"
    else:
        out["program"], out["users"] = folder, users_files(folder, out["cache"])
    return out


def places():
    """데이터 폴더, 회의 보관함, 녹화 폴더가 지금 어디인가 (설정에서 옮긴 자리까지) → 보여 줄 줄들. 물어보지 못하면 []"""
    try:
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE.parents[1] / "scribe" / "cli.py"), "locations"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    lines = [line.strip() for line in done.stdout.splitlines()]
    return [line for line in lines if line.startswith(("[", "더 찾아보는 곳"))] if done.returncode == 0 else []


def user_things(env=None):
    """지우지 않는 것들의 자리 → 보여 줄 줄들"""
    env = os.environ if env is None else env
    home = Path(env.get("USERPROFILE") or Path.home())
    now = places()
    if not now:
        spots = [("데이터 폴더(기본 위치)", home / "meeting-scribe-data"), ("녹화 폴더(기본 위치)", home / "Videos" / "meeting-scribe")]
        now = [f"{title}: {path}" for title, path in spots if path.exists()]
        now.append("데이터 폴더, 회의 보관함, 녹화 폴더를 다른 곳으로 옮겼다면 그곳에 그대로 있습니다.")
    models = Path(env.get("HF_HOME") or home / ".cache" / "huggingface") / "hub"
    return now + ([f"내려받은 모델: {models}"] if models.exists() else [])


def walk(folder, skip=()):
    """폴더 아래의 (파일들, 폴더들). 폴더는 안쪽 것부터. 링크는 따라가지 않고, 읽지 못하는 폴더도 들여다보지 않는다(둘 다 파일로 친다)"""
    files, folders = [], []
    for p in Path(folder).iterdir():
        if p in skip:
            continue
        try:
            inner = walk(p, skip) if p.is_dir() and not install.is_link(p) else None
        except OSError:
            inner = None
        if inner is None:
            files.append(p)
        else:
            files += inner[0]
            folders += [*inner[1], p]
    return files, folders


def placed(folder):
    """이 프로그램이 그 폴더에 놓은 파일들: 목록(MANIFEST)에 적힌 것, 목록, 실행하며 생긴 바이트코드"""
    names = [n for n in install.names(folder / "MANIFEST") if not install.through_link(folder, n)]
    out = {folder / n for n in names} | {folder / "MANIFEST"}
    for top in {folder / n.split("/")[0] for n in names if "/" in n}:
        if top.is_dir() and not install.is_link(top):
            out |= {p for p in walk(top)[0] if p.parent.name == "__pycache__" and ".pyc" in p.name}
    return out


def users_files(folder, cache):
    """이 프로그램이 놓지 않은 파일들(사용자가 넣은 것). 제거가 남긴다"""
    ours = placed(folder)
    skip = {cache, cache.resolve(), *(folder / n for n in install.KEEP)}   # resolve: 쪽지의 폴더는 링크를 푼 경로다
    return sorted(p for p in walk(folder, skip)[0] if p not in ours)


def few(folder, paths):
    """보여 줄 앞의 셋과 나머지의 수"""
    more = f" 외 {len(paths) - 3}개" if len(paths) > 3 else ""
    return f"{folder}  ({', '.join(str(p.relative_to(folder)) for p in paths[:3])}{more})"


def clear(folder, users=(), keep=()):
    """이 프로그램이 놓은 것을 지우고, 비게 된 폴더를 안쪽부터 지운다. 사용자가 넣은 것(users), 지우지 못한 것(쓰는 중인 파일), keep은 남는다.
    사용자가 만든 폴더는 파일이 하나라도 들었으면 안의 빈 폴더까지 그대로 둔다(git 저장소는 빈 refs 폴더가 없어지면 깨진다).
    돌려주는 것: 폴더까지 없어졌으면 True"""
    folder = Path(folder)
    made, files = [folder / n for n in install.KEEP], placed(folder)
    ours, whole = {folder, *(d for p in files for d in p.parents)}, set()
    for p in users:
        while p.parent not in ours:
            p = p.parent
        whole.add(p)
    for p in [*(files - {folder / n for n in keep}), *made]:
        if p.is_dir() and not install.is_link(p):
            if p in made:   # 목록의 줄이 폴더를 가리키면 그것은 사용자가 만든 폴더다
                shutil.rmtree(p, ignore_errors=True)
            continue
        try:
            p.unlink()
        except OSError:
            pass
    for p in [*walk(folder, whole)[1], folder]:
        try:
            p.rmdir()
        except OSError:
            pass
    return not folder.exists()


def remove(todo, own=None):
    """돌려주는 것: 종료 코드"""
    code = 0
    for link in todo["links"]:
        try:
            link.unlink()
            say(f"  지웠습니다: {link}")
        except OSError as e:
            say(f"  지우지 못했습니다: {link} ({e})")
    if todo["cache"].is_dir():   # 기본 자리에서는 프로그램 폴더 안에 있다. 그 폴더가 비도록 먼저 지운다
        shutil.rmtree(todo["cache"], ignore_errors=True)
        try:
            todo["cache"].parent.rmdir()   # 캐시만 있던 폴더
        except OSError:
            pass
    if todo["program"]:
        folder, users = todo["program"], todo["users"]
        mine = own is not None and install._same(folder, own)
        what = f"{folder} 안의 프로그램 파일" if users else str(folder)
        later = [folder / n for n in (".venv", ".tools", "uninstall.cmd")] if mine else []   # uninstall.cmd가 마저 지우는 것
        if clear(folder, users, keep=("uninstall.cmd",) if mine else ()):
            say(f"  지웠습니다: {folder}")
        else:
            code = LEFT if mine else 0
            if set(walk(folder, later)[0]) - set(users):
                say(f"  일부 파일을 지우지 못했습니다(사용 중인 파일이 있습니다): {folder}")
            else:
                say(f"  지웠습니다: {what}" + (" (남은 파일은 이 창이 닫힐 때 지웁니다)" if mine else ""))
        if users:
            say(f"  직접 넣은 파일이 있어 폴더를 남겼습니다: {few(folder, users)}")
            say("  같은 위치에 다시 설치하려면 먼저 이 파일들을 다른 곳으로 옮기세요.")
    elif todo["why"]:
        say("  " + todo["why"])
    if todo["config"]:
        shutil.rmtree(todo["config"], ignore_errors=True)
        say(f"  지웠습니다: {todo['config']} (설정)")
    else:
        try:
            todo["note"].unlink()
        except OSError:
            pass
    return code


def main(argv=None, own=None, ask=input):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = list(sys.argv[1:] if argv is None else argv)
    for a in args:
        if a not in ("--all", "--yes"):
            print(f"알 수 없는 옵션입니다: {a}\n{USAGE}", file=sys.stderr, flush=True)
            return 2
    own = Path(own) if own else HERE.parents[1]
    if running():
        say("앱이 켜져 있습니다. 알림 영역의 아이콘을 오른쪽 클릭해 「끝내기」를 누른 뒤 다시 실행하세요.")
        return 1
    todo = plan("--all" in args, own=own)
    say("[제거] 지울 항목")
    for link in todo["links"]:
        say(f"  바로 가기: {link}")
    say(f"  프로그램: {todo['program']}{' 안의 프로그램 파일' if todo['users'] else ''}" if todo["program"] else f"  프로그램: 지우지 않습니다. {todo['why']}")
    if todo["cache"].is_dir():
        say(f"  앱의 캐시: {todo['cache']}")
    if todo["config"]:
        say(f"  설정: {todo['config']}")
    say("[제거] 남겨 둘 항목 (필요 없으면 직접 지우세요)")
    if todo["users"]:
        say(f"  직접 넣은 파일이 있어 폴더는 남깁니다: {few(todo['program'], todo['users'])}")
    if not todo["config"]:
        say(f"  설정: {install.config_dir()}  (--all을 붙이면 지웁니다)")
    for line in user_things():
        say(f"  {line}")
    if "--yes" not in args:
        try:
            answer = ask("지울까요? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            say("지우지 않았습니다.")
            return 1
    code = remove(todo, own=own)
    say("제거가 끝났습니다.")
    return code


if __name__ == "__main__":
    sys.exit(main())
