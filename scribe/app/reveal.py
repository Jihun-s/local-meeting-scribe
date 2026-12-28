# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의의 파일이 있는 폴더를 연다: Windows는 탐색기, Mac은 Finder. 그 파일을 골라 둔 채로 연다. 아무것도 바꾸지 않는다."""
import os
import subprocess

from .pick import system


class Unavailable(Exception):
    """열 수 없다 (까닭은 화면에 그대로 보낸다)"""


def show(path):
    kind = system()
    try:
        if kind == "win":   # 탐색기는 따옴표를 스스로 읽는다: 인자 목록으로 넘기면 빈칸과 쉼표가 든 이름에서 다른 폴더를 연다. 끝나는 코드는 늘 1이라 보지 않는다
            subprocess.Popen((os.environ.get("SystemRoot") or r"C:\Windows") + rf'\explorer.exe /select,"{path}"')
            return
        if kind == "mac":
            if subprocess.run(["open", "-R", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                return
            raise Unavailable("폴더를 열지 못했습니다.")
    except OSError:
        raise Unavailable("폴더를 열지 못했습니다.") from None
    raise Unavailable("이 PC에서는 폴더를 열 수 없습니다.")
