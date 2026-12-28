# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""OS의 파일 고르기 창을 띄워 녹화 파일의 자리를 받는다.

웹 화면(브라우저의 파일 고르기)은 고른 파일의 내용만 주고 자리는 알려 주지 않는다. 그래서 복사하지 않고
있는 자리에서 쓰려면 프로그램이 창을 띄워야 한다. 창은 자식 프로세스에서 띄운다(서버의 스레드를 붙잡지 않고, 죽어도 서버는 산다).

  Windows  이 파일을 스크립트로 돌린다: comdlg32의 GetOpenFileNameW (새 패키지 없음)
  Mac      osascript로 Finder의 파일 고르기 창(choose file)을 띄운다. 다른 앱을 조종하지 않으므로 「자동화」 권한을 묻지 않는다.
  그 밖    없다. available()이 거짓이면 화면은 브라우저의 파일 고르기(복사)를 쓴다.

Windows의 자식은 이 파일을 `-I`(격리)로 돌린다: 여기서는 표준 라이브러리만 불러온다(scribe/의 다른 모듈을 불러오면 자식이 죽는다).
"""
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

TITLE = "녹화·녹음 파일 고르기"
KINDS = "녹화·녹음 파일"
ANY = "모든 파일"
BUFFER = 32768   # 여러 개를 고르면 폴더와 이름들이 한 버퍼에 온다


class Unavailable(Exception):
    """창을 띄울 수 없다 (사람이 읽을 말)"""


def system():
    """이 PC에서 창을 띄우는 길: "win" | "mac" | ""(없다)"""
    return {"win32": "win", "darwin": "mac"}.get(sys.platform, "")


def available():
    return bool(system())


def file_filter(kinds, extensions, anything):
    """창의 「파일 형식」 목록: 이름\\0패턴\\0 … \\0"""
    return f"{kinds}\0{';'.join('*' + e for e in extensions)}\0{anything}\0*.*\0\0"


def paths(buffer):
    """창이 채운 버퍼 → 경로들. 하나면 전체 경로, 여럿이면 폴더 다음에 이름들이 온다."""
    parts = buffer.split("\0\0", 1)[0].split("\0")
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return parts
    return [str(PureWindowsPath(parts[0]) / name) for name in parts[1:]]   # Windows의 창이 준 것이다: 어느 OS에서 읽어도 Windows의 꼴로 잇는다


def files(extensions):
    """창을 띄우고 사용자가 고른 파일들의 경로를 돌려준다. 고르지 않고 닫으면 []. 띄울 수 없으면 Unavailable"""
    kind = system() if available() else ""
    if kind == "mac":
        return _ask_mac(extensions)
    if kind != "win":
        raise Unavailable("이 PC에서는 파일 고르기 창을 띄울 수 없습니다. 파일의 전체 경로를 적어 주세요.")
    owner = foreground()
    try:
        done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), str(owner), *extensions], capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode != 0:
            raise Unavailable("파일 고르기 창을 띄우지 못했습니다. 파일의 전체 경로를 적어 주세요.")
        return [str(p) for p in json.loads(done.stdout.decode("utf-8"))]
    except (OSError, ValueError) as e:
        raise Unavailable(f"파일 고르기 창을 띄우지 못했습니다. ({type(e).__name__})") from e
    finally:
        wake(owner)


# Mac: osascript(JavaScript for Automation)가 스스로 앞으로 나와 창을 띄운다. 인자: 창의 글, 확장자들(점 없이). 답: 고른 경로들의 JSON
MAC_SCRIPT = """function run(argv) {
  const app = Application.currentApplication();
  app.includeStandardAdditions = true;
  app.activate();
  let got;
  try {
    got = app.chooseFile({ withPrompt: argv[0], ofType: argv.slice(1), multipleSelectionsAllowed: true });
  } catch (e) {
    if (e.errorNumber === -128) return "[]";
    throw e;
  }
  return JSON.stringify([].concat(got).map(String));
}"""
_CANCELLED = b"(-128)"   # 사용자가 창을 닫았다 (userCanceledErr)


def _ask_mac(extensions):
    """Mac의 창을 띄우고 고른 경로들을 돌려준다. 닫으면 []. 띄우지 못하면 Unavailable"""
    try:
        done = subprocess.run(["osascript", "-l", "JavaScript", "-e", MAC_SCRIPT, TITLE, *(e.lstrip(".") for e in extensions)],
                              capture_output=True, stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            if _CANCELLED in (done.stderr or b""):
                return []
            raise Unavailable("파일 고르기 창을 띄우지 못했습니다. 파일의 전체 경로를 적어 주세요.")
        chosen = json.loads(done.stdout.decode("utf-8"))
        if not isinstance(chosen, list):
            raise ValueError("목록이 아니다")
        return [str(p) for p in chosen]
    except (OSError, ValueError) as e:
        raise Unavailable(f"파일 고르기 창을 띄우지 못했습니다. ({type(e).__name__})") from e


def foreground():
    """지금 앞에 있는 창(방금 단추를 누른 앱의 창). 고르기 창을 그 위에 띄운다. 잠겨 있는 창이면 주인으로 삼지 않는다 → 0"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowEnabled.argtypes = [wintypes.HWND]
    hwnd = user32.GetForegroundWindow()
    return hwnd if hwnd and user32.IsWindowEnabled(hwnd) else 0


def wake(owner):
    """고르기 창이 열려 있는 동안 Windows는 주인 창을 잠근다. 창이 열린 채로 자식이 죽으면 잠긴 채 남으므로(눌러도 반응이 없다) 끝난 뒤에 늘 풀어 준다."""
    if not owner:
        return
    import ctypes
    from ctypes import wintypes

    ctypes.windll.user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    ctypes.windll.user32.EnableWindow(owner, True)


def _ask_windows(owner, extensions):
    import ctypes
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                    ("lpstrFilter", ctypes.c_void_p), ("lpstrCustomFilter", ctypes.c_void_p), ("nMaxCustFilter", wintypes.DWORD),
                    ("nFilterIndex", wintypes.DWORD), ("lpstrFile", ctypes.c_void_p), ("nMaxFile", wintypes.DWORD),
                    ("lpstrFileTitle", ctypes.c_void_p), ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", ctypes.c_void_p),
                    ("lpstrTitle", ctypes.c_void_p), ("Flags", wintypes.DWORD), ("nFileOffset", wintypes.WORD),
                    ("nFileExtension", wintypes.WORD), ("lpstrDefExt", ctypes.c_void_p), ("lCustData", wintypes.LPARAM),
                    ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", ctypes.c_void_p), ("pvReserved", ctypes.c_void_p),
                    ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD)]

    dialogs = ctypes.windll.comdlg32
    kinds = ctypes.create_unicode_buffer(file_filter(KINDS, extensions, ANY))
    title = ctypes.create_unicode_buffer(TITLE)
    chosen = ctypes.create_unicode_buffer(BUFFER)
    ask = OPENFILENAMEW()
    ask.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ask.hwndOwner = owner or None   # 방금 단추를 누른 앱의 창 위에 뜬다 (서버가 알려 주고, 끝나면 서버가 그 창의 잠금을 푼다)
    ask.lpstrFilter = ctypes.addressof(kinds)
    ask.lpstrFile, ask.nMaxFile = ctypes.addressof(chosen), BUFFER
    ask.lpstrTitle = ctypes.addressof(title)
    # 탐색기 모양 | 여러 개 | 있는 파일만 | 있는 폴더만 | 읽기 전용 칸 숨김 | 이 프로세스의 현재 폴더를 바꾸지 않음
    ask.Flags = 0x00080000 | 0x00000200 | 0x00001000 | 0x00000800 | 0x00000004 | 0x00000008
    dialogs.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
    if not dialogs.GetOpenFileNameW(ctypes.byref(ask)):
        if dialogs.CommDlgExtendedError():   # 0이면 사용자가 닫은 것
            return None
        return []
    return paths(chosen[:])


if __name__ == "__main__":
    got = _ask_windows(int(sys.argv[1]), sys.argv[2:]) if sys.platform == "win32" else None
    if got is None:
        sys.exit(1)
    sys.stdout.buffer.write(json.dumps(got).encode("utf-8"))
