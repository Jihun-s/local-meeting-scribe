# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows의 아이콘(shell/win/AppIcon.ico)을 Mac의 아이콘(shell/mac/AppIcon.icns)에서 만든다.

  python tools/win/make_icon.py        아이콘이 바뀌었을 때만 돌리고, 결과를 커밋한다

.icns 안에는 크기별 PNG가 들어 있고, .ico는 PNG를 그대로 담을 수 있다. 그래서 그림을 다시 그리지 않고 옮겨 싸기만 한다(그림 라이브러리가 필요 없다).
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE, TARGET = ROOT / "shell" / "mac" / "AppIcon.icns", ROOT / "shell" / "win" / "AppIcon.ico"
KINDS = ("ic08", "ic07", "ic12", "ic11")   # 256, 128, 64, 32 픽셀의 PNG
PNG = b"\x89PNG\r\n\x1a\n"


def pictures(icns):
    """{종류: PNG} — .icns의 조각 가운데 PNG인 것"""
    if icns[:4] != b"icns":
        raise ValueError(".icns 파일이 아닙니다")
    found, at = {}, 8
    while at + 8 <= len(icns):
        kind, size = icns[at:at + 4].decode("latin-1"), struct.unpack(">I", icns[at + 4:at + 8])[0]
        if size < 8:
            break
        if icns[at + 8:at + 16] == PNG:
            found[kind] = icns[at + 8:at + size]
        at += size
    return found


def ico(icns):
    got = pictures(icns)
    chosen = [got[k] for k in KINDS if k in got]
    if not chosen:
        raise ValueError("쓸 수 있는 PNG가 없습니다")
    head, body, at = struct.pack("<HHH", 0, 1, len(chosen)), b"", 6 + 16 * len(chosen)
    for png in chosen:
        width, height = struct.unpack(">II", png[16:24])   # IHDR
        head += struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), at)   # 256은 0으로 적는다
        body += png
        at += len(png)
    return head + body


if __name__ == "__main__":
    TARGET.write_bytes(ico(SOURCE.read_bytes()))
    print(f"{TARGET.relative_to(ROOT)}: {TARGET.stat().st_size}바이트")
    sys.exit(0)
