# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""파일을 휴지통으로 보낸다. 영구 삭제하지 않는다: 보낼 수 없으면 아무것도 건드리지 않고 Unavailable을 낸다.
Windows는 휴지통(SHFileOperationW, 되돌리기 허용), Mac은 ~/.Trash로 옮긴다."""
import os
import sys
from pathlib import Path


class Unavailable(Exception):
    """휴지통으로 보낼 수 없다 (까닭은 화면에 그대로 보낸다)"""


def send(paths):
    paths = [Path(p) for p in paths]
    if not paths:
        return
    if os.name == "nt":
        return to_recycle_bin(paths)
    if sys.platform == "darwin":
        return to_mac_trash(paths)
    raise Unavailable("이 PC에서는 휴지통으로 보낼 수 없어 지우지 않았습니다.")


# --- Mac ---

def to_mac_trash(paths, home=None):
    """~/.Trash로 옮긴다. 같은 디스크에 있을 때만(다른 디스크면 복사가 되어 버린다). 이름이 겹치면 뒤에 번호를 붙인다."""
    bin_ = Path(home or Path.home()) / ".Trash"
    if not bin_.is_dir():
        raise Unavailable("휴지통 폴더를 찾지 못해 지우지 않았습니다.")
    device = bin_.stat().st_dev
    if any(p.stat().st_dev != device for p in paths):
        raise Unavailable("다른 디스크에 있는 파일은 휴지통으로 옮길 수 없어 지우지 않았습니다.")
    for p in paths:
        dest, n = bin_ / p.name, 1
        while dest.exists():
            n += 1
            dest = bin_ / f"{p.stem} {n}{p.suffix}"
        try:
            os.rename(p, dest)
        except OSError as e:
            raise Unavailable(f"휴지통으로 옮기지 못했습니다: {e.strerror or e}") from None


# --- Windows ---

DRIVE_FIXED = 3          # 휴지통이 있는 드라이브. 이동식·네트워크 드라이브에는 휴지통이 없어 바로 지워진다
FO_DELETE = 3
FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 0x4, 0x10, 0x40, 0x400, 0x4000


def _drive_type(path):
    import ctypes
    root = os.path.splitdrive(str(Path(path).resolve()))[0] + "\\"
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def to_recycle_bin(paths):
    """휴지통으로 보낸다. 휴지통이 없는 드라이브면 하나도 건드리지 않는다.
    그래도 휴지통에 넣을 수 없는 파일(너무 큰 파일 등)이 있으면 Windows가 영구 삭제 전에 묻게 한다(FOF_WANTNUKEWARNING)."""
    import ctypes
    from ctypes import wintypes

    if any(_drive_type(p) != DRIVE_FIXED for p in paths):
        raise Unavailable("이 드라이브에는 휴지통이 없어 지우지 않았습니다.")

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]

    names = "".join(str(Path(p).resolve()) + "\0" for p in paths) + "\0"   # 두 번의 NUL로 끝나는 목록
    op = SHFILEOPSTRUCTW(None, FO_DELETE, names, None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code != 0 or op.fAnyOperationsAborted:
        raise Unavailable(f"휴지통으로 보내지 못했습니다 (코드 {code}).")
