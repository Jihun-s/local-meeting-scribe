# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows 설치의 본체: 받은 묶음을 프로그램 폴더에 놓고 가상 환경, 패키지, WebView2, 모델, 바로 가기까지.

get.ps1이 묶음을 받아 풀고, 가져온 Python으로 이 파일을 부른다:
    <python> -I <묶음>\\tools\\win\\install.py --from <묶음> --dir <프로그램 폴더> [--no-models] [--no-open] [--desktop]

표준 라이브러리만 쓴다(패키지가 깔리기 전에 돈다). 사용자 폴더 안에서만 일한다: 관리자 권한, PATH, 레지스트리, 실행 정책,
보안 설정을 건드리지 않는다. PC에 깔린 Python을 찾지 않는다(이 파일을 돌리는 Python이 가상 환경의 바탕이다).
사용자 것(데이터 폴더, 녹화, 모델, 설정)은 지우지 않는다.

밖의 것을 부르는 곳은 run()·launch() 둘뿐이다(테스트가 바꿔 끼운다).
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))   # -I로 돌면 이 폴더가 빠져 있다

APP = "local-meeting-scribe"
TITLE = "Meeting Scribe"
APP_ID = "io.github.local-meeting-scribe.app"   # 작업 표시줄이 보는 앱의 이름(AppUserModelID). 앱 창이 제 것으로 알리는 이름과 같다(shell/win/scribe_shell.pyw)
KEEP = (".venv", ".tools", ".incoming")   # 프로그램 폴더에서 설치가 만든 것. 묶음의 목록이 건드리지 못한다
OURS = (*KEEP, "Cache")   # 이것만 든 폴더는 빈 폴더로 본다 (Cache: 앱이 기본 프로그램 폴더 안에 두는 캐시)
CHECK = ("numpy", "av", "ctranslate2", "onnxruntime", "tokenizers", "faster_whisper")
USAGE = "사용법: install.py [--from <설치 파일 폴더>] [--dir <프로그램 폴더>] [--no-models] [--no-open] [--desktop]"

# WScript.Shell로 적지 않는다: 경로를 Windows의 코드 페이지로 바꿔 적어, 거기에 없는 글자(일본어 Windows의 한글 사용자 이름 등)가 들면 만들지 못한다.
# 탐색기의 개체(Shell.Application)는 글자를 그대로 적는다. 다만 이미 있는 파일만 열 수 있어 빈 파일을 먼저 놓는다.
SHORTCUT = r"""
$ErrorActionPreference = 'Stop'
$path = $env:SCRIBE_LNK
$menu = Split-Path -Parent $path
function Open-Link { (New-Object -ComObject Shell.Application).NameSpace($menu).ParseName((Split-Path -Leaf $path)).GetLink }
$there = (Test-Path -LiteralPath $path) -and (Get-Item -Force -LiteralPath $path).Length -gt 0
if ($there) {
    try { $old = Open-Link } catch { 'other'; exit 0 }
    if ($old.Path -eq $env:SCRIBE_LNK_TARGET -and $old.Arguments -eq $env:SCRIBE_LNK_ARGS) { 'same'; exit 0 }
    if ($old.Arguments -notlike '*scribe_shell.pyw*') { 'other'; exit 0 }
}
New-Item -ItemType Directory -Force -Path $menu | Out-Null
try {
    if (-not $there) { [IO.File]::WriteAllBytes($path, [byte[]]@()) }
    $new = Open-Link
    $new.Path = $env:SCRIBE_LNK_TARGET
    $new.Arguments = $env:SCRIBE_LNK_ARGS
    $new.WorkingDirectory = $env:SCRIBE_LNK_DIR
    $new.SetIconLocation($env:SCRIBE_LNK_ICON, 0)
    $new.Description = 'Meeting Scribe'
    $new.Save()
} catch {
    if (-not $there) { Remove-Item -Force -LiteralPath $path -ErrorAction SilentlyContinue }
    throw
}
'made'
"""
DESKTOP = "[Environment]::GetFolderPath('Desktop')"


PROBE = """# probe {name}
import sys
try:
    import {name}
except ImportError as e:
    import ctypes
    hit = hasattr(ctypes, "FormatError") and ctypes.FormatError(4551).strip() in str(e)   # 오류 글은 Windows의 언어를 따른다. 번호 4551의 글과 견준다
    print(str(e), file=sys.stderr)
    sys.exit(3 if hit else 1)
"""
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll")   # onnxruntime·ctranslate2가 부르는 Microsoft Visual C++ 런타임. 패키지에 들어 있지 않고, Windows에도 없을 수 있다
RUNTIME_URL = "https://aka.ms/vc14/vc_redist.x64.exe"   # Microsoft의 고정 주소(최신 버전). 관리자 권한이 필요해 설치가 대신 깔지 않는다
TRIES = 3   # Smart App Control은 처음 보는 DLL을 한 번 막았다가, 확인이 끝나면 통과시키기도 한다(2026-12-17, av 18.1.1에서 봤다)


class Stop(Exception):
    """사용자에게 까닭을 말하고 멈춘다"""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def say(text=""):
    print(text, flush=True)


def run(cmd, **more):
    return subprocess.run([str(c) for c in cmd], **more)


def runtime_missing():
    """이 PC에 없는 Visual C++ 런타임 파일들. 앱의 Python과 같은 순서(Python 폴더, System32)로 찾는다"""
    if sys.platform != "win32":
        return []
    import ctypes
    missing = []
    for name in RUNTIME:
        try:
            ctypes.WinDLL(name)
        except OSError:
            missing.append(name)
    return missing


def pause(seconds):
    time.sleep(seconds)


def launch(cmd):
    subprocess.Popen([str(c) for c in cmd], close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def blocked(error):
    """Windows의 보안 기능(Smart App Control 등)이 실행을 막았을 때의 오류인가"""
    return getattr(error, "winerror", None) == 4551 or "Application Control" in str(error)


BLOCKED = "Windows의 보안 기능이 이 파일의 실행을 막았습니다. 보안 설정은 바꾸지 말고, 이 화면의 내용을 개발자에게 알려 주세요."


# ---- 자리

def program_dir(env=None):
    env = os.environ if env is None else env
    return Path(env.get("SCRIBE_DIR") or Path(env["LOCALAPPDATA"]) / APP)


def config_dir(env=None):
    env = os.environ if env is None else env
    return Path(env["APPDATA"]) / APP


def note_path(env=None):
    return config_dir(env) / "install.json"


def start_menu(env=None):
    env = os.environ if env is None else env
    return Path(env["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def venv_python(folder, window=False):
    return Path(folder) / ".venv" / "Scripts" / ("pythonw.exe" if window else "python.exe")


def shell_script(folder):
    return Path(folder) / "shell" / "win" / "scribe_shell.pyw"


def read_note(env=None):
    try:
        note = json.loads(note_path(env).read_text(encoding="utf-8"))
        return note if isinstance(note, dict) else {}
    except (OSError, ValueError):
        return {}


# ---- 프로그램 파일

def is_program(folder):
    folder = Path(folder)
    return (folder / "VERSION").is_file() and (folder / "scribe" / "cli.py").is_file()


def check_bundle(src):
    src = Path(src)
    if not (is_program(src) and (src / "MANIFEST").is_file() and (src / "tools" / "win" / "install.py").is_file()):
        raise Stop(f"내려받은 파일이 이 프로그램의 Windows용 설치 파일이 아닙니다: {src}")


def check_target(folder):
    folder = Path(folder)
    if (folder / ".git").exists():
        raise Stop(f"이 폴더는 git 저장소입니다: {folder}\n  git 저장소에는 설치하지 않습니다. 업데이트하려면 git pull을 실행하세요.")
    if folder.is_file():
        raise Stop(f"폴더가 아니라 파일입니다: {folder}")
    if folder.is_dir() and not is_program(folder) and any(p.name not in OURS for p in folder.iterdir()):
        raise Stop(f"다른 파일이 들어 있는 폴더입니다: {folder}\n  빈 폴더나 이 프로그램이 이미 설치된 폴더를 지정하세요(SCRIBE_DIR).")


def names(manifest):
    """목록 파일의 줄 가운데 프로그램 폴더 안을 가리키는 것만 (밖을 가리키거나 설치가 만든 자리를 가리키는 줄은 버린다)"""
    out = []
    try:
        lines = Path(manifest).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return out
    for line in lines:
        name = line.strip().replace("\\", "/")
        parts = PurePosixPath(name).parts
        if not name or name.startswith("/") or ":" in name or ".." in parts or not parts or parts[0] in KEEP or name == "MANIFEST":
            continue
        out.append("/".join(parts))
    return out


def is_link(path):
    """심볼릭 링크나 접합(junction. 관리자 권한 없이 만드는 폴더 링크)인가"""
    return path.is_symlink() or path.is_junction()


def through_link(folder, name):
    """목록의 줄이 거쳐 가는, 사용자가 만든 링크(가장 바깥 것). 없으면 None. 그런 줄은 프로그램 폴더 밖의 파일을 가리킨다"""
    folder = Path(folder)
    return next((p for p in reversed((folder / name).parents) if folder in p.parents and is_link(p)), None)


def marked(path):
    """브라우저가 받은 파일에 Windows가 붙이는 「웹에서 받음」 표시가 있는가 (읽기만 한다. 지우지 않는다)"""
    try:
        with open(str(path) + ":Zone.Identifier", "rb"):
            return True
    except OSError:
        return False


def sync(src, dst):
    """묶음의 목록대로 복사하고, 지난 목록에만 있던 파일을 지운다. 돌려주는 것: (복사한 수, 지운 수)"""
    src, dst = Path(src), Path(dst)
    new, old = names(src / "MANIFEST"), names(dst / "MANIFEST")
    if not new:
        raise Stop("설치 파일의 목록(MANIFEST)이 비어 있습니다.")
    for name in new:
        if not (src / name).is_file():
            raise Stop(f"설치에 필요한 파일이 빠져 있습니다: {name}")
        if link := through_link(dst, name):   # 거기에 놓으면 폴더 밖에 있는 사용자의 파일을 덮어쓴다
            raise Stop(f"프로그램 폴더 안에 다른 위치로 연결된 링크가 있어 설치하지 않았습니다: {link}\n  이 링크를 지운 뒤 다시 설치하세요. 링크가 가리키는 폴더의 파일은 그대로 두었습니다.")
    dst.mkdir(parents=True, exist_ok=True)
    for name in new:
        target = dst / name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(src / name, target)
        except OSError as e:
            raise Stop(f"파일을 저장하지 못했습니다: {target}\n  {e}\n  앱이 켜져 있으면 종료한 뒤 다시 설치하세요.")
    gone = 0
    for name in sorted(set(old) - set(new)):
        if through_link(dst, name):
            continue
        target = dst / name
        if target.is_file():
            target.unlink()
            gone += 1
        for parent in target.parents:   # 비게 된 폴더를 지운다 (프로그램 폴더까지는 올라가지 않는다)
            if parent == dst or dst not in parent.parents:
                break
            try:
                parent.rmdir()
            except OSError:
                break
    shutil.copyfile(src / "MANIFEST", dst / "MANIFEST")
    return len(new), gone


# ---- 가상 환경과 패키지

def base_python():
    return Path(getattr(sys, "_base_executable", None) or sys.executable)


def _same(a, b):
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def venv_ok(folder, base, version):
    """있는 가상 환경을 그대로 써도 되는가: 같은 Python에서 만든 것이고, 패키지를 까는 pip이 실제로 돈다"""
    conf = {}
    try:
        for line in (Path(folder) / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            conf[key.strip()] = value.strip()
    except OSError:
        return False
    if conf.get("version") != version or not _same(conf.get("home", ""), Path(base).parent) or not venv_python(folder).is_file():
        return False
    try:
        return run([venv_python(folder), "-I", "-X", "utf8", "-m", "pip", "--version"], capture_output=True).returncode == 0   # utf8: 제 경로를 찍는데, 코드 페이지에 없는 글자가 들면 죽는다
    except OSError:
        return False


def make_venv(folder, base=None, version=None):
    """돌려주는 것: 새로 만들었으면 True"""
    base, version = Path(base or base_python()), version or platform.python_version()
    if venv_ok(folder, base, version):
        return False
    shutil.rmtree(Path(folder) / ".venv", ignore_errors=True)
    try:
        done = run([base, "-I", "-m", "venv", Path(folder) / ".venv"])
    except OSError as e:
        raise Stop(f"Python을 실행하지 못했습니다: {base}\n  " + (BLOCKED if blocked(e) else str(e)))
    if done.returncode or not venv_python(folder).is_file():
        raise Stop(f"Python 환경을 만들지 못했습니다: {Path(folder) / '.venv'}")
    return True


def packages(folder):
    """고정된 패키지를 깔고(목록이 지난번과 같으면 건너뛴다) 하나씩 불러와 본다. 돌려주는 것: 깔았으면 True"""
    folder = Path(folder)
    wanted, mark, py = folder / "requirements-win.txt", folder / ".venv" / "scribe-requirements.sha256", venv_python(folder)
    digest = hashlib.sha256(wanted.read_bytes()).hexdigest()
    try:
        fresh = mark.read_text(encoding="utf-8").strip() != digest
    except OSError:
        fresh = True
    if fresh:
        say("  필요한 패키지를 확인하고 없는 것을 내려받습니다 (처음 설치할 때는 약 1.4GB이며 몇 분 걸립니다)")
        cmd = [py, "-I", "-X", "utf8", "-m", "pip", "install", "--no-deps", "--disable-pip-version-check", "-r", wanted]
        cache = None if os.environ.get("PIP_CACHE_DIR") else folder / ".tools" / "pip-cache"
        try:
            done = run(cmd + (["--cache-dir", cache] if cache else []))
        except OSError as e:
            raise Stop(f"패키지를 설치하지 못했습니다: {py}\n  " + (BLOCKED if blocked(e) else str(e)))
        finally:
            if cache:
                shutil.rmtree(cache, ignore_errors=True)
        if done.returncode:
            raise Stop("패키지를 설치하지 못했습니다. 인터넷 연결을 확인하고 설치 명령을 다시 실행하세요(이미 받은 것에 이어서 진행합니다).")
    for name in CHECK:
        for attempt in range(TRIES):
            try:
                done = run([py, "-I", "-X", "utf8", "-c", PROBE.format(name=name)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "ORT_DISABLE_TELEMETRY": "1"})   # 불러와 보는 것만으로 onnxruntime이 사용 기록을 보내지 않게
                code, why = done.returncode, ((done.stderr or "").strip().splitlines()[-1:] or [""])[0]
            except OSError as e:
                code, why = (3 if blocked(e) else 1), str(e)
            if code == 0:
                break
            if attempt + 1 < TRIES:
                pause(3)
        else:
            again = "설치 명령을 다시 실행해 보세요."
            if "DLL load failed" in why:   # 런타임이 있어도 너무 오래된 것이면 이렇게 된다
                again += f" 그래도 해결되지 않으면 Microsoft Visual C++ 재배포 가능 패키지를 다시 설치하세요: {RUNTIME_URL}"
            raise Stop(f"패키지 {name}을(를) 이 PC에서 실행할 수 없습니다.\n  {why}\n  " + (BLOCKED if code == 3 else again))
    if fresh:
        mark.write_text(digest + "\n", encoding="utf-8")
    return fresh


def webview2(folder):
    """앱 창에 쓰는 WebView2 DLL. 받지 못해도 설치는 이어 간다(앱이 알림 영역 + 브라우저로 연다). 돌려주는 것: 있으면 True"""
    import fetch_webview2
    target = Path(folder) / ".tools" / "webview2"
    try:
        if not fetch_webview2.present(target):
            fetch_webview2.fetch(target)
        signed = fetch_webview2.signed(target)
        if signed is None:   # 나쁜 것이 아니라 묻지 못한 것이다. 받을 때 해시를 견줬으므로 지우지 않는다
            say("  WebView2 파일의 서명을 확인하지 못했습니다. 내려받을 때 체크섬을 확인한 파일이므로 그대로 사용합니다.")
        if signed is not False:
            return True
        shutil.rmtree(target, ignore_errors=True)
        say("  내려받은 WebView2 파일의 서명이 올바르지 않아 사용하지 않습니다.")
    except Exception as e:   # 받기·풀기·확인 어디서 실패해도 설치를 멈출 일은 아니다
        say(f"  WebView2 파일을 내려받지 못했습니다: {e}")
    say("  앱은 창 대신 브라우저로 열리고, 알림 영역에 아이콘이 생깁니다. 설치 명령을 다시 실행하면 이 파일을 다시 내려받습니다.")
    return False


def models(folder):
    cli = [venv_python(folder), Path(folder) / "scribe" / "cli.py", "models"]
    env = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_VERBOSITY": "error", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
    try:
        if run(cli + ["--check"], env=env).returncode == 0:
            return True
        say("  필요한 모델을 내려받습니다. 크기는 위에 표시되어 있으며, 시간이 걸릴 수 있습니다.")
        if run(cli, env=env).returncode == 0:
            return True
    except OSError as e:
        say(f"  {e}")
    say("  모델을 모두 내려받지 못했습니다. 처음 받아쓰기를 할 때 다시 내려받습니다.")
    return False


# ---- 바로 가기와 쪽지

def powershell(script, cwd, **env):
    exe = os.environ.get("SCRIBE_POWERSHELL") or str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    return run([exe, "-NoProfile", "-NonInteractive", "-Command", "iex ([Console]::In.ReadToEnd())"], input=script, capture_output=True,
               text=True, encoding="utf-8", errors="replace", cwd=str(cwd), env={**os.environ, **{k: str(v) for k, v in env.items()}})


def name_shortcut(link):
    """바로 가기에 앱의 이름(System.AppUserModel.ID)을 적는다. 그래야 작업 표시줄이 켜진 앱 창(powershell.exe가 띄운다)을 이 바로 가기의 앱으로 알아보고,
    고정하면 이 앱이 고정된다. 바로 가기의 개체로는 적을 수 없어 Windows에 직접 묻는다. 이미 같으면 쓰지 않는다. 못 적어도 앱은 열린다 → 됐는지만 돌려준다"""
    if sys.platform != "win32" or not Path(link).is_file():
        return False
    import ctypes
    from ctypes import POINTER, byref, c_uint32, c_ushort, c_void_p, c_wchar_p

    class Guid(ctypes.Structure):
        _fields_ = [("a", c_uint32), ("b", c_ushort), ("c", c_ushort), ("d", ctypes.c_ubyte * 8)]

    class Key(ctypes.Structure):
        _fields_ = [("set", Guid), ("id", c_uint32)]

    class Value(ctypes.Structure):   # PROPVARIANT
        _fields_ = [("kind", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("text", c_wchar_p), ("more", c_void_p)]

    ole, shell32 = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32")
    store_id, name_key = Guid(), Key(id=5)
    ole.CLSIDFromString("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}", byref(store_id))        # IPropertyStore
    ole.CLSIDFromString("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", byref(name_key.set))    # System.AppUserModel.ID
    shell32.SHGetPropertyStoreFromParsingName.argtypes = [c_wchar_p, c_void_p, ctypes.c_int, POINTER(Guid), POINTER(c_void_p)]
    started = ole.CoInitialize(None) >= 0
    store = c_void_p()
    try:
        if shell32.SHGetPropertyStoreFromParsingName(str(link), None, 2, byref(store_id), byref(store)) < 0 or not store:   # 2: 읽고 쓴다
            return False
        table = ctypes.cast(ctypes.cast(store, POINTER(c_void_p))[0], POINTER(c_void_p))
        def call(slot, *args):   # noqa: E306
            return ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *(c_void_p for _ in args))(table[slot])(store, *args)
        now = Value()
        same = call(5, byref(name_key), byref(now)) >= 0 and now.kind == 31 and now.text == APP_ID   # 5: GetValue, 31: VT_LPWSTR
        ole.PropVariantClear(byref(now))
        if same:
            return True
        return call(6, byref(name_key), byref(Value(kind=31, text=APP_ID))) >= 0 and call(7) >= 0   # SetValue, Commit
    except OSError:
        return False
    finally:
        if store:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(ctypes.cast(ctypes.cast(store, POINTER(c_void_p))[0], POINTER(c_void_p))[2])(store)   # Release
        if started:
            ole.CoUninitialize()


def shortcut(folder, link):
    """바로 가기 하나. 돌려주는 것: "made" | "same" | "other"(같은 이름이 다른 프로그램을 가리킨다. 그대로 둔다) | "failed" """
    folder = Path(folder)
    try:
        done = powershell(SHORTCUT, folder, SCRIBE_LNK=link, SCRIBE_LNK_TARGET=venv_python(folder, window=True),
                          SCRIBE_LNK_ARGS=f'"{shell_script(folder)}"', SCRIBE_LNK_DIR=folder, SCRIBE_LNK_ICON=folder / "shell" / "win" / "AppIcon.ico")
    except OSError:
        return "failed"
    said = (done.stdout or "").strip().splitlines()[-1:] or [""]
    got = said[0] if done.returncode == 0 and said[0] in ("made", "same", "other") else "failed"
    if got in ("made", "same"):   # same: 이름을 적기 전 버전이 만든 것일 수 있다
        name_shortcut(link)
    return got


def desktop_dir():
    try:
        done = powershell(DESKTOP, Path.cwd())
        found = (done.stdout or "").strip()
        return Path(found) if done.returncode == 0 and found else None
    except OSError:
        return None


def shortcuts(folder, desktop=False, env=None):
    """돌려주는 것: (이 프로그램의 바로 가기들, 사람에게 할 말들)"""
    wanted = [start_menu(env) / f"{TITLE}.lnk"]
    if desktop:
        there = desktop_dir()
        wanted += [there / f"{TITLE}.lnk"] if there else []
    ours, notes = [], []
    for link in wanted:
        got = shortcut(folder, link)
        if got in ("made", "same"):
            ours.append(str(link))
        elif got == "other":
            notes.append(f"같은 이름의 바로 가기가 다른 프로그램을 가리키고 있어 그대로 두었습니다: {link}")
        else:
            notes.append(f"바로 가기를 만들지 못했습니다: {link}")
    return ours, notes


def write_note(folder, links, env=None):
    path = note_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = [s for s in read_note(env).get("shortcuts", []) if isinstance(s, str) and Path(s).is_file()]
    try:
        version = (Path(folder) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    note = {"dir": str(folder), "version": version, "shortcuts": sorted(set(kept) | set(links))}
    path.write_text(json.dumps(note, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return note


# ---- 차례

def options(argv):
    out = {"from": str(HERE.parents[1]), "dir": None, "models": True, "open": True, "desktop": False}
    args = list(argv)
    while args:
        a = args.pop(0)
        if a in ("--from", "--dir") and args:
            out[a[2:]] = args.pop(0)
        elif a in ("--no-models", "--no-open"):
            out[a[5:]] = False
        elif a == "--desktop":
            out["desktop"] = True
        elif a == "--open":   # 0.4.6까지는 이것을 줘야 열었다. 그 판의 앱이 업데이트할 때 주므로 받아 준다
            pass
        else:
            raise Stop(f"알 수 없는 옵션입니다: {a}\n{USAGE}", code=2)
    return out


def install(opt, env=None):
    src, dst = Path(opt["from"]).resolve(), Path(opt["dir"] or program_dir(env)).resolve()
    check_bundle(src)
    if _same(src, dst):
        raise Stop(f"설치 파일이 있는 폴더와 프로그램을 설치할 폴더가 같습니다: {dst}")
    check_target(dst)
    if runtime_missing():   # 없으면 1.4GB를 받은 뒤에야 패키지가 돌지 않는다. 받기 전에 알린다
        raise Stop("이 PC에 Microsoft Visual C++ 재배포 가능 패키지(x64)가 없습니다.\n"
                   f"  아래 주소에서 내려받아 설치한 뒤 이 프로그램의 설치 명령을 다시 실행하세요. 재배포 가능 패키지를 설치할 때는 관리자 권한이 필요합니다.\n  {RUNTIME_URL}")

    say(f"[설치] 1/6 프로그램 → {dst}")
    copied, gone = sync(src, dst)
    say(f"  파일 {copied}개" + (f" (더 이상 쓰지 않는 파일 {gone}개는 지웠습니다)" if gone else ""))
    if any(marked(dst / name) for name in names(dst / "MANIFEST") if name.endswith((".cmd", ".ps1", ".pyw"))):
        say("  내려받은 파일에 Windows가 붙인 「웹에서 받음」 표시가 있습니다. 표시는 지우지 않았습니다. *.cmd 파일을 열 때 Windows가 열어도 되는지 물을 수 있습니다.")

    say("[설치] 2/6 Python 환경")
    say("  새로 만들었습니다" if make_venv(dst) else "  이미 있는 환경을 사용합니다")

    say("[설치] 3/6 패키지")
    say("  설치했습니다" if packages(dst) else "  이미 설치되어 있습니다")

    say("[설치] 4/6 앱 창에 필요한 파일 (WebView2)")
    webview2(dst)

    say("[설치] 5/6 모델")
    if opt["models"]:
        models(dst)
    else:
        say("  건너뜁니다 (--no-models). 처음 받아쓰기를 할 때 내려받습니다.")

    say("[설치] 6/6 바로 가기")
    links, notes = shortcuts(dst, desktop=opt["desktop"], env=env)
    for line in notes:
        say("  " + line)
    write_note(dst, links, env=env)

    say()
    say("설치가 끝났습니다.")
    if links:
        say(f"  앱 열기: 시작 메뉴에서 「{TITLE}」")
    say(f"  명령으로 열기: & \"{dst / 'scribe.cmd'}\" app")   # &: PowerShell에서 따옴표로 묶은 경로를 실행하려면 있어야 한다
    say(f"  제거: & \"{dst / 'uninstall.cmd'}\"")
    if opt["open"]:
        say("  앱을 엽니다.")
        try:
            launch([venv_python(dst, window=True), shell_script(dst)])
        except OSError as e:   # 설치는 끝났다
            say(f"  앱을 열지 못했습니다: {e}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")   # 콘솔의 코드 페이지에 없는 글자 때문에 설치가 죽지 않게
    try:
        return install(options(sys.argv[1:] if argv is None else argv))
    except Stop as e:
        print(f"[설치] 중단했습니다: {e}", file=sys.stderr, flush=True)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
