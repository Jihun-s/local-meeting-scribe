# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""화면 잡기 (Windows): 녹화할 수 있는 모니터·창의 목록과, 그 그림을 한 장씩 잡는 것. 고르는 동안 그 자리를 깜빡여 보이는 테두리(--flash).

Windows에 들어 있는 것(GDI)만 ctypes로 쓴다. 모니터는 보이는 그대로(BitBlt), 창은 다른 창에 가려도 그 창만(PrintWindow) 잡는다.
그림은 받은 쪽(scribe_record.py)이 파일에 쓴다. 아무것도 이 PC 밖으로 보내지 않는다.
"""
import ctypes
import ntpath
import struct
import threading
import time
from ctypes import wintypes as wt

import numpy as np

FPS = 5                              # 1초에 담는 그림 수 (Mac과 같다)
PATIENCE = 0.3                       # 그림 한 장을 이만큼 기다린다(초). 소리는 장치에 1초까지 쌓이므로 그보다 짧게
MIN_WIDTH, MIN_HEIGHT = 120, 80      # 이보다 작은 창은 목록에 올리지 않는다
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}   # 바탕 화면, 작업 표시줄

user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
kernel32, dwmapi, version = ctypes.WinDLL("kernel32"), ctypes.WinDLL("dwmapi"), ctypes.WinDLL("version")


class NotFound(Exception):
    """고른 모니터나 창이 없다. 글은 사람에게 그대로 보여 준다."""


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", wt.RECT)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE), ("ptScreenPos", wt.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD), ("hbmMask", wt.HANDLE), ("hbmColor", wt.HANDLE)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
P = ctypes.POINTER

for dll, name, result, arguments in (   # 64비트에서 핸들이 잘리지 않게 꼴을 적어 둔다
        (user32, "GetDC", wt.HDC, [wt.HWND]), (user32, "ReleaseDC", ctypes.c_int, [wt.HWND, wt.HDC]),
        (user32, "EnumDisplayMonitors", wt.BOOL, [wt.HDC, ctypes.c_void_p, MONITORENUMPROC, wt.LPARAM]),
        (user32, "GetMonitorInfoW", wt.BOOL, [wt.HANDLE, P(MONITORINFO)]),
        (user32, "MonitorFromWindow", wt.HANDLE, [wt.HWND, wt.DWORD]),
        (user32, "EnumWindows", wt.BOOL, [WNDENUMPROC, wt.LPARAM]),
        (user32, "IsWindow", wt.BOOL, [wt.HWND]), (user32, "IsWindowVisible", wt.BOOL, [wt.HWND]), (user32, "IsIconic", wt.BOOL, [wt.HWND]),
        (user32, "GetWindowTextW", ctypes.c_int, [wt.HWND, wt.LPWSTR, ctypes.c_int]),
        (user32, "GetClassNameW", ctypes.c_int, [wt.HWND, wt.LPWSTR, ctypes.c_int]),
        (user32, "GetWindowLongPtrW", ctypes.c_ssize_t, [wt.HWND, ctypes.c_int]),
        (user32, "GetWindow", wt.HWND, [wt.HWND, wt.UINT]),
        (user32, "GetWindowRect", wt.BOOL, [wt.HWND, P(wt.RECT)]),
        (user32, "GetWindowPlacement", wt.BOOL, [wt.HWND, P(WINDOWPLACEMENT)]),
        (user32, "GetWindowThreadProcessId", wt.DWORD, [wt.HWND, P(wt.DWORD)]),
        (user32, "PrintWindow", wt.BOOL, [wt.HWND, wt.HDC, wt.UINT]),
        (user32, "DefWindowProcW", ctypes.c_ssize_t, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]),
        (user32, "RegisterClassW", wt.ATOM, [ctypes.c_void_p]),
        (user32, "CreateWindowExW", wt.HWND, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                             wt.HWND, wt.HANDLE, wt.HANDLE, ctypes.c_void_p]),
        (user32, "DestroyWindow", wt.BOOL, [wt.HWND]), (user32, "ShowWindow", wt.BOOL, [wt.HWND, ctypes.c_int]),
        (user32, "SetLayeredWindowAttributes", wt.BOOL, [wt.HWND, wt.DWORD, ctypes.c_ubyte, wt.DWORD]),
        (user32, "SetWindowRgn", ctypes.c_int, [wt.HWND, wt.HANDLE, wt.BOOL]),
        (user32, "SetWindowDisplayAffinity", wt.BOOL, [wt.HWND, wt.DWORD]),
        (user32, "PeekMessageW", wt.BOOL, [ctypes.c_void_p, wt.HWND, wt.UINT, wt.UINT, wt.UINT]),
        (user32, "TranslateMessage", wt.BOOL, [ctypes.c_void_p]), (user32, "DispatchMessageW", ctypes.c_ssize_t, [ctypes.c_void_p]),
        (gdi32, "CreateRectRgn", wt.HANDLE, [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
        (gdi32, "CombineRgn", ctypes.c_int, [wt.HANDLE, wt.HANDLE, wt.HANDLE, ctypes.c_int]),
        (gdi32, "CreateSolidBrush", wt.HANDLE, [wt.DWORD]),
        (kernel32, "GetModuleHandleW", wt.HANDLE, [wt.LPCWSTR]),
        (user32, "GetCursorInfo", wt.BOOL, [P(CURSORINFO)]), (user32, "GetIconInfo", wt.BOOL, [wt.HANDLE, P(ICONINFO)]),
        (user32, "DrawIconEx", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HANDLE, ctypes.c_int, ctypes.c_int, wt.UINT, wt.HANDLE, wt.UINT]),
        (gdi32, "CreateCompatibleDC", wt.HDC, [wt.HDC]),
        (gdi32, "CreateDIBSection", wt.HANDLE, [wt.HDC, P(BITMAPINFOHEADER), wt.UINT, P(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
        (gdi32, "SelectObject", wt.HANDLE, [wt.HDC, wt.HANDLE]), (gdi32, "DeleteObject", wt.BOOL, [wt.HANDLE]), (gdi32, "DeleteDC", wt.BOOL, [wt.HDC]),
        (gdi32, "BitBlt", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]),
        (dwmapi, "DwmGetWindowAttribute", ctypes.c_long, [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]),
        (kernel32, "OpenProcess", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]), (kernel32, "CloseHandle", wt.BOOL, [wt.HANDLE]),
        (kernel32, "QueryFullProcessImageNameW", wt.BOOL, [wt.HANDLE, wt.DWORD, wt.LPWSTR, P(wt.DWORD)]),
        (version, "GetFileVersionInfoSizeW", wt.DWORD, [wt.LPCWSTR, P(wt.DWORD)]),
        (version, "GetFileVersionInfoW", wt.BOOL, [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p]),
        (version, "VerQueryValueW", wt.BOOL, [ctypes.c_void_p, wt.LPCWSTR, P(ctypes.c_void_p), P(wt.UINT)])):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, arguments

try:   # 크기와 자리를 실제 픽셀로 받는다(모니터마다 배율이 달라도). 이미 정해진 프로세스에서는 아무 일도 하지 않는다
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
except (OSError, AttributeError):
    pass


# --- 목록 ---

def _monitors():
    """[(핸들, 왼쪽, 위, 가로, 세로, 주 모니터인가)]"""
    found = []

    def each(handle, _dc, _rect, _param):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            found.append((int(handle), r.left, r.top, r.right - r.left, r.bottom - r.top, bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(each), 0)
    return found


def displays():
    return [{"id": handle, "width": width, "height": height, "main": main} for handle, _, _, width, height, main in _monitors()]


def _bounds(hwnd):
    """창의 보이는 테두리(그림자와 보이지 않는 가장자리를 뺀 것)"""
    rect = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:   # DWMWA_EXTENDED_FRAME_BOUNDS
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect


def _size(hwnd):
    """창의 크기. 최소화된 창은 되돌렸을 때의 크기"""
    if user32.IsIconic(hwnd):
        place = WINDOWPLACEMENT()
        place.length = ctypes.sizeof(place)
        if user32.GetWindowPlacement(hwnd, ctypes.byref(place)):
            r = place.rcNormalPosition
            return r.right - r.left, r.bottom - r.top
    r = _bounds(hwnd)
    return r.right - r.left, r.bottom - r.top


def _room(hwnd):
    """최소화된 창을 되돌렸을 때 들어갈 수 있는 가장 큰 자리: 그 모니터에서 작업 표시줄을 뺀 크기.
    최대화했거나 가장자리에 붙인 창도 최소화된 동안에는 보통 크기만 알려 준다. 화면 트랙의 크기는 바꿀 수 없어, 작게 잡으면 끝까지 줄어 담긴다."""
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):   # MONITOR_DEFAULTTONEAREST
        return _size(hwnd)
    return info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top


def _text(function, hwnd, room=512):
    buffer = ctypes.create_unicode_buffer(room)
    return buffer.value if function(hwnd, buffer, room) else ""


def _exe(hwnd):
    """그 창을 띄운 프로그램의 실행 파일 경로. 읽지 못하면(관리자 권한으로 도는 프로그램) 빈 글"""
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        buffer, room = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
        return buffer.value if kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(room)) else ""
    finally:
        kernel32.CloseHandle(process)


def _description(path, known={}):
    """실행 파일이 스스로 적어 둔 이름(「Google Chrome」). 없으면 빈 글"""
    if path not in known:
        known[path] = _read_description(path)
    return known[path]


def _read_description(path):
    size = version.GetFileVersionInfoSizeW(path, None) if path else 0
    if not size:
        return ""
    data = ctypes.create_string_buffer(size)
    found, length = ctypes.c_void_p(), wt.UINT()
    if not version.GetFileVersionInfoW(path, 0, size, data):
        return ""
    if not version.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(found), ctypes.byref(length)) or length.value < 4:
        return ""
    language, page = struct.unpack("<HH", ctypes.string_at(found.value, 4))
    key = f"\\StringFileInfo\\{language:04x}{page:04x}\\FileDescription"
    if not version.VerQueryValueW(data, key, ctypes.byref(found), ctypes.byref(length)) or not length.value:
        return ""
    return ctypes.wstring_at(found.value, length.value).rstrip("\0").strip()


def _rows():
    """열려 있는 맨 위 창 전부, 가리지 않고"""
    handles = []
    user32.EnumWindows(WNDENUMPROC(lambda hwnd, _: handles.append(hwnd) or True), 0)
    rows = []
    for hwnd in handles:
        visible, title = bool(user32.IsWindowVisible(hwnd)), _text(user32.GetWindowTextW, hwnd)
        style, cloaked = user32.GetWindowLongPtrW(hwnd, -20), wt.DWORD()   # GWL_EXSTYLE
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))   # DWMWA_CLOAKED
        width, height = _size(hwnd)
        exe = _exe(hwnd) if visible and title.strip() else ""   # 올리지 않을 창의 프로그램까지 알아보지 않는다
        rows.append({"id": int(hwnd), "title": title, "klass": _text(user32.GetClassNameW, hwnd, 256), "visible": visible,
                     "cloaked": bool(cloaked.value), "tool": bool(style & 0x80),                        # WS_EX_TOOLWINDOW
                     "owned": bool(user32.GetWindow(hwnd, 4)) and not style & 0x40000,                 # GW_OWNER, WS_EX_APPWINDOW
                     "minimized": bool(user32.IsIconic(hwnd)), "width": width, "height": height,
                     "exe": exe, "description": _description(exe)})
    return rows


def listed(rows):
    """목록에 올릴 창만, 약속한 꼴로. bundle은 실행 파일 이름(소문자)이다: Mac의 앱 식별자 자리"""
    found = []
    for r in rows:
        title = (r["title"] or "").strip()
        if not (r["visible"] and title) or r["cloaked"] or r["tool"] or r["owned"] or r["klass"] in SKIP_CLASSES:
            continue
        if r["width"] < MIN_WIDTH or r["height"] < MIN_HEIGHT:
            continue
        name = ntpath.basename(r["exe"])
        found.append({"id": r["id"], "title": r["title"], "bundle": name.lower(), "app": r["description"] or ntpath.splitext(name)[0],
                      "width": r["width"], "height": r["height"], "on_screen": not r["minimized"]})
    return found


def windows():
    return listed(_rows())


def targets():
    """--targets의 답. 앱 하나의 화면·소리만 담는 길은 없다(per_app)"""
    return {"displays": displays(), "apps": [], "windows": windows(), "per_app": False,
            "flash": True}   # 고른 것을 화면에 깜빡여 보일 수 있다 (--flash)


# --- 고르는 동안 깜빡여 보이기 (--flash) ---

class Usage(ValueError):
    """--flash 뒤의 것을 알아듣지 못했다 (종료 코드 64)"""


def _on_screen(hwnd):
    """지금 화면에 보이는 창인가: 있고, 보이고, 최소화되지 않았고, 다른 데스크톱에 있지 않다"""
    if not (user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd)) or user32.IsIconic(hwnd):
        return False
    cloaked = wt.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))   # DWMWA_CLOAKED
    return not cloaked.value


def _frame(hwnd):
    r = _bounds(hwnd)
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def flash_frames(kind, ident=None):
    """테두리를 그릴 자리들 [(x, y, 너비, 높이)] (실제 픽셀, 주 모니터의 왼쪽 위가 0). 화면에 보이는 것이 없으면 [].
    window <창 번호> | app <실행 파일 이름(--targets의 bundle)> | display [<모니터 번호>]. 알아듣지 못하면 Usage"""
    def number(text):
        try:
            return int(text)
        except (TypeError, ValueError):
            raise Usage(text) from None

    if kind == "window":
        hwnd = number(ident)
        if not 0 < hwnd < 1 << 64 or not _on_screen(hwnd):
            return []
        frame = _frame(hwnd)
        return [frame] if frame[2] > 0 and frame[3] > 0 else []
    if kind == "app":
        if not ident:
            raise Usage(ident)
        return [f for f in (_frame(w["id"]) for w in windows() if w["bundle"] == ident.lower() and _on_screen(w["id"])) if f[2] > 0 and f[3] > 0]
    if kind == "display":
        wanted = None if ident is None else number(ident)
        return [(left, top, width, height) for handle, left, top, width, height, main in _monitors()
                if (main if wanted is None else handle == wanted)][:1]
    raise Usage(kind)


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM), ("lParam", wt.LPARAM), ("time", wt.DWORD),
                ("pt", wt.POINT), ("private", wt.DWORD)]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HANDLE), ("hIcon", wt.HANDLE), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HANDLE),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


BORDER = 6                    # 테두리 두께 (픽셀)
BORDER_COLOR = 0x00ED802F     # 파랑 (COLORREF는 0x00BBGGRR)
_border_class = {}


def _register():
    if not _border_class:
        proc = WNDPROC(lambda hwnd, msg, wparam, lparam: user32.DefWindowProcW(hwnd, msg, wparam, lparam))
        wc = WNDCLASSW(0, proc, 0, 0, kernel32.GetModuleHandleW(None), None, None, gdi32.CreateSolidBrush(BORDER_COLOR), None, "ScribeFlashBorder")
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise OSError("테두리 창의 클래스를 등록하지 못했습니다")
        _border_class.update(proc=proc, wc=wc)   # 지워지지 않게 붙들어 둔다
    return _border_class["wc"].lpszClassName


def _border(x, y, width, height):
    """그 자리 안쪽에 BORDER 두께의 틀만 보이는 창. 맨 위, 마우스를 받지 않고, 앞으로 나서지 않고, 작업 표시줄에 없다"""
    style = 0x8 | 0x20 | 0x80 | 0x80000 | 0x08000000   # TOPMOST | TRANSPARENT | TOOLWINDOW | LAYERED | NOACTIVATE
    hwnd = user32.CreateWindowExW(style, _register(), None, 0x80000000, x, y, width, height, None, None, kernel32.GetModuleHandleW(None), None)   # WS_POPUP
    if not hwnd:
        raise OSError("테두리 창을 만들지 못했습니다")
    user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)   # LWA_ALPHA: 불투명. 겹친 창이어야 마우스가 지나간다
    outer, inner = gdi32.CreateRectRgn(0, 0, width, height), gdi32.CreateRectRgn(BORDER, BORDER, width - BORDER, height - BORDER)
    gdi32.CombineRgn(outer, outer, inner, 4)   # RGN_DIFF: 틀만 남긴다
    gdi32.DeleteObject(inner)
    user32.SetWindowRgn(hwnd, outer, False)    # 영역은 창이 가진다
    user32.SetWindowDisplayAffinity(hwnd, 0x11)   # WDA_EXCLUDEFROMCAPTURE: 화면 녹화·공유에 찍히지 않는다 (Windows 10 2004부터. 안 되면 그대로)
    return hwnd


def _pump(seconds):
    msg, end = MSG(), time.monotonic() + seconds
    while time.monotonic() < end:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):   # PM_REMOVE
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def draw(frames, steps=6, every=0.3, on_show=None):
    """자리마다 테두리를 띄워 every초 간격으로 깜빡이고(보임·숨김을 steps번) 거둔다. 위치만 쓰고 화면 내용은 읽지 않는다.
    on_show(창들): 처음 보인 뒤에 부른다(시험용)"""
    hwnds = [_border(*frame) for frame in frames]
    try:
        for step in range(steps):
            for hwnd in hwnds:
                user32.ShowWindow(hwnd, 4 if step % 2 == 0 else 0)   # SW_SHOWNOACTIVATE | SW_HIDE
            _pump(every)
            if step == 0 and on_show:
                on_show([int(h) for h in hwnds])
    finally:
        for hwnd in hwnds:
            user32.DestroyWindow(hwnd)


# --- 그림 ---

class Canvas:
    """그림을 받는 메모리 비트맵. pixels는 (세로, 가로, 4) BGRA로 그 메모리를 그대로 본다."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.screen = user32.GetDC(None)
        self.dc = gdi32.CreateCompatibleDC(self.screen)
        head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)   # 세로가 음수: 위에서 아래로
        bits = ctypes.c_void_p()
        self.bitmap = gdi32.CreateDIBSection(self.dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
        if not self.bitmap:
            self.close()
            raise OSError(f"화면을 받을 메모리를 준비하지 못했습니다 ({width}×{height})")
        self.old = gdi32.SelectObject(self.dc, self.bitmap)
        self.pixels = np.ctypeslib.as_array(ctypes.cast(bits, P(ctypes.c_uint8)), (height, width, 4))

    def close(self):
        if self.dc:
            if self.bitmap:
                gdi32.SelectObject(self.dc, self.old)
                gdi32.DeleteObject(self.bitmap)
            gdi32.DeleteDC(self.dc)
            user32.ReleaseDC(None, self.screen)
            self.dc = self.pixels = None


class Grabber:
    """모니터 하나(display: 모니터 핸들, 없으면 주 모니터)나 창 하나(window: 창 핸들)의 그림을 잡는다."""

    def __init__(self, display=None, window=None):
        self.window, self.canvas, self.last = window, None, None
        self.gone = self.hidden = False   # 찍던 창이 닫혔는가 · 지금 최소화돼 있는가(그동안 그림이 멈춘다)
        if window is not None:
            if not user32.IsWindow(window):
                raise NotFound(f"그 창을 찾지 못했습니다(닫혔을 수 있습니다): {window}")
            width, height = _room(window) if user32.IsIconic(window) else _size(window)
            self.size = (max(2, width), max(2, height))
            return
        found = [m for m in _monitors() if (m[5] if display is None else m[0] == display)]
        if not found:
            raise NotFound("녹화할 화면을 찾지 못했습니다." if display is None else f"그 모니터를 찾지 못했습니다: {display}")
        _, self.left, self.top, width, height, _ = found[0]
        self.size = (width, height)

    def _canvas(self, width, height):
        if self.canvas is None or (self.canvas.width, self.canvas.height) != (width, height):
            self.close()
            self.canvas = Canvas(width, height)
        return self.canvas

    def grab(self):
        """지금의 그림 (세로, 가로, 4) BGRA. 창이 닫혔거나 최소화됐으면 마지막 그림(한 번도 못 잡았으면 None)"""
        return self._window() if self.window is not None else self._display()

    def _display(self):
        width, height = self.size
        canvas = self._canvas(width, height)
        if not gdi32.BitBlt(canvas.dc, 0, 0, width, height, canvas.screen, self.left, self.top, 0x00CC0020 | 0x40000000):   # SRCCOPY | CAPTUREBLT
            return self.last
        self._cursor(canvas, self.left, self.top)
        self.last = canvas.pixels.copy()
        return self.last

    def _window(self):
        hwnd = self.window
        if not user32.IsWindow(hwnd):
            self.gone = True
            return self.last
        self.hidden = bool(user32.IsIconic(hwnd))
        if self.hidden:
            return self.last
        whole, seen = wt.RECT(), _bounds(hwnd)
        user32.GetWindowRect(hwnd, ctypes.byref(whole))
        width, height = whole.right - whole.left, whole.bottom - whole.top
        if width < 2 or height < 2:
            return self.last
        canvas = self._canvas(width, height)
        if not user32.PrintWindow(hwnd, canvas.dc, 2):   # PW_RENDERFULLCONTENT: 가려져 있어도 그 창의 그림. 안 되면 보이는 그대로
            if not user32.IsWindow(hwnd):   # 그사이 닫혔다: 그 자리에는 이제 다른 것이 보인다
                self.gone = True
                return self.last
            gdi32.BitBlt(canvas.dc, 0, 0, width, height, canvas.screen, whole.left, whole.top, 0x00CC0020 | 0x40000000)
        self._cursor(canvas, whole.left, whole.top)
        x0, y0 = max(0, seen.left - whole.left), max(0, seen.top - whole.top)   # 보이지 않는 가장자리를 잘라 낸다
        x1, y1 = min(width, seen.right - whole.left), min(height, seen.bottom - whole.top)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return self.last
        self.last = canvas.pixels[y0:y1, x0:x1].copy()
        return self.last

    @staticmethod
    def _cursor(canvas, left, top):
        """마우스 포인터를 그려 넣는다"""
        info = CURSORINFO()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetCursorInfo(ctypes.byref(info)) or not info.flags & 1 or not info.hCursor:   # CURSOR_SHOWING
            return
        icon, hot = ICONINFO(), (0, 0)
        if user32.GetIconInfo(info.hCursor, ctypes.byref(icon)):
            hot = (icon.xHotspot, icon.yHotspot)
            for bitmap in (icon.hbmMask, icon.hbmColor):   # GetIconInfo가 만들어 준 것. 지우지 않으면 몇 시간 녹화하는 동안 쌓인다
                if bitmap:
                    gdi32.DeleteObject(bitmap)
        x, y = info.ptScreenPos.x - left - hot[0], info.ptScreenPos.y - top - hot[1]
        if -64 < x < canvas.width and -64 < y < canvas.height:
            user32.DrawIconEx(canvas.dc, x, y, info.hCursor, 0, 0, 0, None, 3)   # DI_NORMAL

    def close(self):
        if self.canvas is not None:
            self.canvas.close()
            self.canvas = None


class Screen:
    """그림을 1초에 FPS장씩 내준다. 녹화 고리가 소리와 같은 꼴(종류, 시각, 내용, None)로 읽는다.

    그림은 따로 도는 스레드가 잡는다. 응답하지 않는 앱의 창을 잡으면(PrintWindow) 그 앱이 답할 때까지 돌아오지 않는데, 그동안에도 소리를 읽고
    끝내라는 말을 들어야 한다. 새 그림이 오지 않으면 마지막 그림을 다시 쓴다. 한 장도 잡지 못했으면 검은 그림이다(최소화된 창으로 시작했다)."""

    kind = "video"

    def __init__(self, grabber, fps=FPS):
        self.grabber, self.every, self.next = grabber, 1.0 / fps, None
        self.picture = self.error = None
        self.waiting = self.closed = False   # waiting: 부탁한 그림이 아직 오지 않았다
        self.ask, self.answered = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._grab, daemon=True)
        self.thread.start()

    def _grab(self):
        while True:
            self.ask.wait()
            self.ask.clear()
            if self.closed:
                self.grabber.close()   # 화면의 DC는 만든 스레드가 돌려준다
                return
            try:
                self.picture = self.grabber.grab()
            except Exception as e:
                self.error = e
            self.answered.set()

    def read(self, now):
        if self.next is not None and now < self.next - 1e-6:
            return []
        late = self.next is None or now - self.next > self.every   # 밀렸으면 따라잡으려고 몰아서 잡지 않는다
        self.next = now + self.every if late else self.next + self.every
        if not self.waiting:
            self.answered.clear()
            self.ask.set()
        self.waiting = not self.answered.wait(0 if self.waiting else PATIENCE)   # 늦는 앱은 한 번만 기다려 준다
        if self.error is not None:
            raise self.error
        if self.picture is None:
            width, height = self.grabber.size
            return [("video", now, np.zeros((height, width, 4), np.uint8), None)]
        return [("video", now, self.picture, None)]

    def changed(self):
        return False

    def close(self):
        self.closed = True
        self.ask.set()
        self.thread.join(1.0)   # 앱이 답하지 않아 붙들려 있으면 두고 간다: 프로세스와 함께 끝난다
