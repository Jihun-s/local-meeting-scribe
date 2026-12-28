# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""앱만 읽는 json(제목과 프로젝트, 목소리, 회의록의 구조)의 자리: 결과 폴더 안의 app-data/.

사람이 폴더를 열었을 때 녹화와 글만 보이게 한다. 회의의 폴더 안에 두므로 폴더를 옮기거나 지우면 같이 간다.
전의 판이 결과 바로 옆에 둔 것은 거기서 계속 읽고 쓴다(정리 단추가 옮긴다: app/tidy.py).
"""
import unicodedata
from pathlib import Path

import filenames

FOLDER = "app-data"
_OURS = tuple(name for s in (filenames.INFO, filenames.VOICES, filenames.NOTES) for name in (s, filenames.old(s)))


def is_ours(name, base=None):
    """앱만 읽는 json의 이름인가. base를 주면 그 회의의 것인가"""
    name = unicodedata.normalize("NFC", name)
    return name.endswith(_OURS) if base is None else name in {unicodedata.normalize("NFC", base) + tail for tail in _OURS}


def path(folder, base, suffix):
    """결과 폴더(folder)의 회의(base)가 쓰는 json의 자리. 읽을 때와 쓸 때가 같다"""
    inside, beside = (filenames.find(f, base, suffix) for f in (Path(folder) / FOLDER, Path(folder)))
    return beside if beside.is_file() and not inside.is_file() else inside


def home(file):
    """그 파일이 든 결과 폴더 (app-data 안의 것이면 그 바깥)"""
    folder = Path(file).parent
    return folder.parent if folder.name == FOLDER else folder
