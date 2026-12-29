# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Meeting Scribe — Windows 껍데기 앱. 시작 메뉴의 바로 가기가 pythonw.exe로 연다(콘솔 창이 뜨지 않는다).

  pythonw scribe_shell.pyw              서버(scribe app)를 띄우고 그 화면을 창에 보여 준다. 창을 닫아도 알림 영역에 남아 녹화가 이어진다
  python  scribe_shell.pyw --selftest   창을 화면 밖에 띄워 한 바퀴 돌고, 한 일을 `@shell …` 줄로 알리고 끝낸다 (tests/test_shell_win.py)
      SCRIBE_SELFTEST_JS가 있으면 그 조각을 화면에서 돌려 답을 `@shell probe <JSON>`으로 알린다
      SCRIBE_SELFTEST_PROGRAM(깔린 프로그램인 척할 폴더)과 SCRIBE_SELFTEST_UPDATE(go | cancel: 누를 단추)로 업데이트 창을 본다

새 실행 파일을 만들지 않는다. 창은 Windows에 든 PowerShell이 그리고(shell.ps1 + Microsoft의 WebView2 DLL), 이 파일이 서버와 창의 수명을 맡는다.
shell.ps1은 파일로 실행하지 않고 글자로 넘긴다: 실행 정책 설정을 바꾸지 않고 정책을 끄는 인자도 주지 않는다. 관리자가 정책으로 스크립트를 막은 PC에서는 PowerShell을 쓰지 않는다.
창을 띄울 수 없으면 물러난다: 알림 영역 아이콘 + 브라우저 탭(tray) → 콘솔 창의 scribe.cmd app(console).
서버의 주소(열쇠가 들어 있다)는 기록하지도, 명령줄이나 환경 변수로 넘기지도 않는다.
"""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
import about  # noqa: E402
import home  # noqa: E402

NAME = os.environ.get("SCRIBE_SHELL_NAME", "local-meeting-scribe")   # 뮤텍스와 이벤트의 이름. 시험은 다른 이름을 쓴다(쓰고 있는 앱과 부딪히지 않게)
ADDRESS = re.compile(r"^\[앱\] (http://127\.0\.0\.1:\d+/\?key=[A-Za-z0-9_-]+)\s*$")
APP_ID = "io.github.local-meeting-scribe.app"   # 작업 표시줄이 보는 앱의 이름(AppUserModelID). 바로 가기의 것과 같다(tools/win/install.py). Mac 앱의 식별자와도 같다
RELEASES = about.RELEASES   # get.ps1이 보는 곳과 같다
RUNTIME_KEY = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"   # WebView2 런타임
POLICY_KEY = r"Software\Policies\Microsoft\Windows\PowerShell"
DLLS = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll")
NO_WINDOW, NEW_CONSOLE = 0x08000000, 0x00000010
WAIT_SERVER, WAIT_STOP = 30, 20


def texts():
    """창과 알림 영역 메뉴의 글. shell.ps1은 ASCII로만 쓰고 글은 여기서 준다."""
    return {"title": "Meeting Scribe", "open": "창 열기", "browser": "브라우저로 열기", "start": "녹화 시작 (소리만)", "stop": "녹화 끝내기", "quit": "끝내기",
            "recording": "녹화 중", "hidden": "창을 닫아도 앱은 알림 영역에 남아 있고 녹화도 계속됩니다. 종료하려면 아이콘을 오른쪽 클릭하고 「끝내기」를 누르세요.",
            "updateTitle": "Meeting Scribe 업데이트", "updateChecking": "업데이트를 확인하는 중입니다…",
            "updateNewer": "새 버전({0})이 있습니다. 현재 버전은 {1}입니다.", "updateNewerOnly": "새 버전({0})이 있습니다.",
            "updateCurrent": "최신 버전을 사용하고 있습니다({0}).",
            "updateAgain": "앱이 정상적으로 작동하지 않으면 「다시 설치」를 눌러 같은 버전을 다시 설치할 수 있습니다. 회의 자료와 설정은 유지됩니다.",
            "updateUnknown": "업데이트를 확인할 수 없습니다. 인터넷 연결을 확인하거나, GitHub에서 최신 버전을 확인하세요.",
            "updateHave": "현재 버전은 {0}입니다.", "updatePage": "GitHub에서 확인",
            "updateIntro": "업데이트를 시작하면 앱이 종료되고 설치 창이 열립니다. 설치가 끝나면 앱이 다시 열립니다. 회의 자료와 설정은 유지됩니다.",
            "updateNote": "받아쓰기나 회의록 작성이 진행 중이면 중단됩니다. 완료된 후에 업데이트하세요.",
            "updateBusy": "녹화 중에는 업데이트할 수 없습니다. 녹화를 끝낸 후 다시 시도하세요.",
            "updateStart": "업데이트 시작", "reinstall": "다시 설치", "close": "닫기", "cancel": "취소"}


# --- 순수한 부분 (어느 OS에서나 시험한다) ---

def address(line):
    """서버가 찍는 줄에서 주소. 약속한 꼴이 아니면 None"""
    found = ADDRESS.match(line.strip("\r\n"))
    return found.group(1) if found else None


def policy_blocks(values):
    """그룹 정책이 PowerShell 스크립트를 막았는가. values: 정책 키(HKLM, HKCU)에서 읽은 {이름: 값}들"""
    for v in values:
        if v.get("EnableScripts") == 0 or str(v.get("ExecutionPolicy", "")).lower() in ("restricted", "allsigned"):
            return True
    return False


def runtime_version(values):
    return next((v for v in values if v and v != "0.0.0.0"), None)


def mode(found):
    if not found["powershell"] or found["policy"]:
        return "console"
    if not found["runtime"] or not found["dlls"] or found["marked"]:
        return "tray"
    return "window"


def why(found):
    """창을 띄우지 못하는 까닭 (tray일 때 사람에게 보여 준다)"""
    if not found["runtime"]:
        return "이 PC에 WebView2 런타임이 없어 앱 창 대신 브라우저로 엽니다."
    if not found["dlls"]:
        return "앱 창에 필요한 파일(WebView2)이 없어 브라우저로 엽니다. 설치 명령을 다시 실행하면 내려받습니다."
    if found["marked"]:
        return "앱 창에 필요한 파일에 Windows의 「웹에서 받음」 표시가 있어 브라우저로 엽니다."
    return ""


def script_text(url, source):
    """PowerShell에 표준 입력으로 넘길 글자: 주소 한 줄 + shell.ps1"""
    if not ADDRESS.match("[앱] " + url):
        raise ValueError("서버 주소의 형식이 올바르지 않습니다")
    try:
        source.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError("shell.ps1에는 ASCII 문자만 쓸 수 있습니다") from None
    return f"$ScribeUrl = '{url}'\n{source}"


def powershell_command(exe):
    return [str(exe), "-NoProfile", "-NonInteractive", "-Command", "iex ([Console]::In.ReadToEnd())"]


UPDATE_DONE = "Enter를 누르면 이 창이 닫힙니다"
REINSTALL = "인터넷에서 최신 버전을 다시 설치할까요? 회의 자료와 설정은 유지됩니다."
UPDATE_HERE = "git 저장소에서 실행 중이라 여기서는 업데이트할 수 없습니다. git pull을 실행하세요."


def can_update(folder):
    """설치된 프로그램인가(받는 스크립트가 있고 git 저장소가 아니다)"""
    folder = Path(folder)
    return (folder / "get.ps1").is_file() and not (folder / ".git").exists()


def update_facts(folder):
    """창에 주는 것: 최신 판을 물을 get.ps1의 자리, 깔린 판, 확인하지 못했을 때 열 페이지. 업데이트하지 못하는 곳(저장소)이면 비운다: 창이 묻지 않고 부모에게 넘긴다"""
    if not can_update(folder):
        return {"SCRIBE_SHELL_UPDATE": "", "SCRIBE_SHELL_VERSION": "", "SCRIBE_SHELL_PAGE": ""}
    try:
        version = (Path(folder) / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        version = ""
    page = (os.environ.get("SCRIBE_RELEASES") or RELEASES).rstrip("/") + "/latest"
    return {"SCRIBE_SHELL_UPDATE": str(Path(folder) / "get.ps1"), "SCRIBE_SHELL_VERSION": version, "SCRIBE_SHELL_PAGE": page}


def update_command(exe, folder):
    """「업데이트 시작」: 설치된 get.ps1의 글자를 보이는 콘솔의 PowerShell에 넘긴다(스크립트 파일을 실행하지 않는다)"""
    script = str(Path(folder) / "get.ps1").replace("'", "''")
    return [str(exe), "-NoProfile", "-Command", f"iex (Get-Content -Raw -LiteralPath '{script}'); Write-Host ''; $null = Read-Host '{UPDATE_DONE}'"]


def update_env(folder, env):
    """get.ps1에게: 앱이 시킨 것이다(앱이 꺼질 때까지 기다린다), 이 폴더에, 끝나면 앱을 다시 연다. 모델은 앱이 필요할 때 받는다.
    PSModulePath는 넘기지 않는다: PowerShell 7에서 설치했으면 7의 모듈 폴더가 남아 있어, 5.1이 Get-FileHash를 찾지 못한다(없으면 5.1이 제 것을 쓴다)"""
    return {**{k: v for k, v in env.items() if k.upper() != "PSMODULEPATH"}, "SCRIBE_FROM_APP": "1", "SCRIBE_DIR": str(folder), "SCRIBE_ARGS": "--open --no-models"}


def event(line):
    """창이 알리는 줄 `@shell <말> <나머지>` → (말, 나머지)"""
    if not line.startswith("@shell "):
        return None
    word, _, rest = line[7:].strip().partition(" ")
    return word, rest


# --- 이 PC를 읽는다 (바꾸지 않는다) ---

def powershell_path():
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _registry(root, key, names):
    import winreg
    try:
        with winreg.OpenKey(getattr(winreg, root), key) as k:
            out = {}
            for name in names:
                try:
                    out[name] = winreg.QueryValueEx(k, name)[0]
                except OSError:
                    pass
            return out
    except OSError:
        return {}


def marked(path):
    """Windows가 붙인 「웹에서 받음」 표시가 있는가 (.NET은 표시가 붙은 DLL을 읽지 않는다. 표시를 지우지 않는다)"""
    try:
        with open(str(path) + ":Zone.Identifier", "rb"):
            return True
    except OSError:
        return False


def dll_dir():
    return Path(os.environ.get("SCRIBE_WEBVIEW2_DIR") or ROOT / ".tools" / "webview2")


def facts(folder):
    runtime = [_registry(root, key, ["pv"]).get("pv") for root, key in (("HKEY_LOCAL_MACHINE", "SOFTWARE\\WOW6432Node\\" + RUNTIME_KEY),
                                                                         ("HKEY_LOCAL_MACHINE", "SOFTWARE\\" + RUNTIME_KEY), ("HKEY_CURRENT_USER", "Software\\" + RUNTIME_KEY))]
    policy = [_registry(root, POLICY_KEY, ["EnableScripts", "ExecutionPolicy"]) for root in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER")]
    files = [Path(folder) / name for name in DLLS]
    return {"powershell": powershell_path().is_file(), "policy": policy_blocks(policy), "runtime": runtime_version(runtime),
            "dlls": all(f.is_file() for f in files), "marked": any(marked(f) for f in files)}


# --- 돌리는 부분 (Windows) ---

def log(text):
    """캐시 폴더의 shell.log에 단계와 오류만. 주소와 열쇠는 적지 않는다"""
    try:
        path = home.cache_dir() / "shell.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 200_000:
            path.write_bytes(path.read_bytes()[-100_000:])
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + re.sub(r"key=[A-Za-z0-9_-]+", "key=…", str(text)) + "\n")
    except OSError:
        pass


def say(text):
    """한 일을 알린다 (--selftest를 python.exe로 돌릴 때 읽힌다. pythonw에는 표준 출력이 없다)"""
    if sys.stdout is not None:
        try:
            print("@shell " + text, flush=True)
        except (OSError, ValueError):
            pass


def tell(text, selftest, ask=False):
    """사람에게 알린다: 창이 없을 때의 오류. ask면 「예」「아니요」로 묻는다 → 「예」를 눌렀는가"""
    log(text)
    if selftest or sys.platform != "win32":
        if sys.stderr is not None:
            print(text, file=sys.stderr)
        return False
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, texts()["title"], 0x14 if ask else 0x10) == 6   # 0x10: 오류, 0x04: 예 · 아니요, 6: 예


def broken(text, selftest):
    """앱을 열지 못했다. 앱 안의 「업데이트 확인」에 닿을 수 없으므로 여기서 다시 설치할 길을 준다 → "update" | "failed" """
    ask = not selftest and can_update(ROOT) and powershell_path().is_file()
    return "update" if tell(f"{text}\n\n{REINSTALL}" if ask else text, selftest, ask=ask) else "failed"


class Signals:
    """하나만 돌게 하는 뮤텍스와, 창에 말을 거는 이벤트 둘 (이름으로 다른 프로세스가 연다)"""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, result, arguments in (("CreateMutexW", wt.HANDLE, [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]),
                                        ("CreateEventW", wt.HANDLE, [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]),
                                        ("OpenEventW", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.LPCWSTR]), ("SetEvent", wt.BOOL, [wt.HANDLE]),
                                        ("CloseHandle", wt.BOOL, [wt.HANDLE])):
            function = getattr(self.k, name)
            function.restype, function.argtypes = result, arguments
        self.get_last_error = ctypes.get_last_error
        self.show_name, self.quit_name = f"Local\\{NAME}-show", f"Local\\{NAME}-quit-{os.getpid()}"
        self.mutex = self.show = self.quit = None

    def first(self):
        """이 프로세스가 첫 번째인가. 아니면 먼저 돌던 창을 앞으로 내 달라고 한다"""
        self.mutex = self.k.CreateMutexW(None, False, f"Local\\{NAME}-shell")
        if self.get_last_error() == 183:   # ERROR_ALREADY_EXISTS
            other = self.k.OpenEventW(0x0002, False, self.show_name)   # EVENT_MODIFY_STATE
            if other:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)   # 방금 사람이 연 이 프로세스가, 먼저 돌던 창이 앞으로 나와도 된다고 해 준다
                self.k.SetEvent(other)
                self.k.CloseHandle(other)
            return False
        self.show = self.k.CreateEventW(None, False, False, self.show_name)
        self.quit = self.k.CreateEventW(None, False, False, self.quit_name)
        return True

    def ask_quit(self):
        self.k.SetEvent(self.quit)


def lines_of(stream, into, label):
    """자식의 표준 출력을 줄 단위로 큐에 넣는다 (끝나면 None)"""
    def pump():
        try:
            for raw in iter(stream.readline, b""):
                into.put((label, raw.decode("utf-8", "replace").rstrip("\r\n")))
        except (OSError, ValueError):
            pass
        into.put((label, None))
    threading.Thread(target=pump, daemon=True).start()


def start_server():
    python = Path(sys.executable).with_name("python.exe")   # pythonw의 짝. 서버는 표준 출력으로 주소를 알린다
    python = python if python.is_file() else Path(sys.executable)
    return subprocess.Popen([str(python), str(ROOT / "scribe" / "cli.py"), "app", "--no-browser", "--stop-on-eof"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1"}, creationflags=NO_WINDOW)


def stop_server(server):
    try:
        server.stdin.close()   # 서버는 표준 입력이 닫히면 녹화를 마무리하고 끝난다
    except OSError:
        pass
    try:
        server.wait(WAIT_STOP)
    except subprocess.TimeoutExpired:
        log("server did not stop in time")
        server.kill()


def start_window(url, how, found, signals, selftest):
    env = {**os.environ, "SCRIBE_SHELL_MODE": how, "SCRIBE_SHELL_DLL": str(dll_dir()), "SCRIBE_SHELL_DATA": str(home.cache_dir() / "webview"),
           "SCRIBE_SHELL_ICON": str(HERE / "AppIcon.ico"), "SCRIBE_SHELL_TEXT": json.dumps(texts(), ensure_ascii=False), "SCRIBE_SHELL_WHY": why(found),
           "SCRIBE_SHELL_SHOW": signals.show_name, "SCRIBE_SHELL_QUIT": signals.quit_name, "SCRIBE_SHELL_PARENT": str(os.getpid()),
           "SCRIBE_SHELL_SELFTEST": "1" if selftest else "", "SCRIBE_SHELL_APPID": APP_ID,
           **update_facts(os.environ.get("SCRIBE_SELFTEST_PROGRAM") if selftest and os.environ.get("SCRIBE_SELFTEST_PROGRAM") else ROOT)}
    if not selftest:
        env.pop("SCRIBE_SELFTEST_JS", None)
        env.pop("SCRIBE_SELFTEST_UPDATE", None)
    work = home.cache_dir()   # PowerShell이 제 캐시 자리를 못 찾으면 지금 폴더에 쓴다. 그것이 이 앱의 캐시 폴더에 떨어지게 한다
    work.mkdir(parents=True, exist_ok=True)
    window = subprocess.Popen(powershell_command(powershell_path()), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env, cwd=str(work), creationflags=NO_WINDOW)
    window.stdin.write(script_text(url, (HERE / "shell.ps1").read_text(encoding="ascii")).encode("ascii"))
    window.stdin.close()
    return window


def run_once(signals, selftest):
    """서버와 창을 띄워 끝날 때까지. 돌려주는 것: "quit" | "relaunch" | "update" | "failed" """
    said = queue.Queue()
    try:
        server = start_server()
    except OSError as e:
        return broken(f"프로그램을 시작하지 못했습니다: {e}", selftest)
    lines_of(server.stdout, said, "server")
    url, end, tail = None, time.monotonic() + WAIT_SERVER, []
    while url is None and time.monotonic() < end:
        try:
            label, line = said.get(timeout=0.2)
        except queue.Empty:
            continue
        if line is None:
            break
        url = address(line)
        if url is None:
            tail.append(line)
    if url is None:
        stop_server(server)
        return broken("화면을 시작하지 못했습니다.\n\n" + "\n".join(tail[-6:]), selftest)
    say("server started")
    found = facts(dll_dir())
    how = mode(found)
    say("mode " + how)
    log(f"mode {how} {({k: v for k, v in found.items() if k != 'runtime'})}")
    if how == "console":   # PowerShell을 쓸 수 없다: 지금까지처럼 콘솔 창과 브라우저로
        stop_server(server)
        if not selftest:
            subprocess.Popen(["cmd.exe", "/c", str(ROOT / "scribe.cmd"), "app"], creationflags=NEW_CONSOLE, cwd=str(ROOT))
        return "quit"
    try:
        window = start_window(url, how, found, signals, selftest)
    except (OSError, ValueError) as e:
        stop_server(server)
        return broken(f"앱 창을 열지 못했습니다: {e}", selftest)
    lines_of(window.stdout, said, "window")
    say(f"pids {server.pid} {window.pid}")
    outcome = "quit"
    while True:
        try:
            label, line = said.get(timeout=0.3)
        except queue.Empty:
            label, line = None, None
        if label == "window" and line is not None:
            got = event(line)
            if got:
                say(line[7:].strip())
                if got[0] == "error":
                    log("window: " + got[1])
                if got[0] == "relaunch" and not selftest:
                    outcome = "relaunch"
                    signals.ask_quit()
                if got[0] == "update" and not selftest:
                    if can_update(HERE.parents[1]):
                        outcome = "update"   # 앱을 끝낸 뒤에 받는다(쓰는 중인 파일을 바꿀 수 없다)
                        signals.ask_quit()
                    else:
                        tell(UPDATE_HERE, selftest)
        if window.poll() is not None:   # 창이 끝났다: 서버를 마무리한다
            problem = window.stderr.read().decode("utf-8", "replace").strip()
            if problem:
                log("window stderr: " + problem[-2000:])
            stop_server(server)
            break
        if server.poll() is not None:   # 서버가 끝났다(화면에서 끝내기): 창을 닫는다
            signals.ask_quit()
            try:
                window.wait(8)
            except subprocess.TimeoutExpired:
                window.kill()
            break
    say("server stopped")
    return outcome


def main(argv):
    selftest = "--selftest" in argv
    if sys.platform != "win32":
        print("Windows에서만 실행할 수 있습니다.", file=sys.stderr)
        return 64
    signals = Signals()
    if not signals.first():
        say("already running")
        return 0
    log("start" + (" (selftest)" if selftest else ""))
    while True:
        outcome = run_once(signals, selftest)
        log("end: " + outcome)
        if outcome == "update":
            import tempfile
            subprocess.Popen(update_command(powershell_path(), HERE.parents[1]), env=update_env(HERE.parents[1], os.environ), cwd=tempfile.gettempdir(),
                             creationflags=subprocess.CREATE_NEW_CONSOLE)
            return 0   # 이 프로세스가 끝나야 get.ps1이 시작한다
        if outcome != "relaunch":
            return 0 if outcome == "quit" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
