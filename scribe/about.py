# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""이 프로그램의 버전, 만든 사람, 공식 자리.

버전은 저장소 맨 위의 VERSION 파일 한 곳에서 정한다(릴리스 태그는 v<VERSION>).
주소는 여기 한 곳에만 적는다: 화면의 한 줄, 명령줄의 version, Windows 앱의 업데이트 확인이 이것을 쓴다(get.sh, get.ps1, shell/mac/main.swift는 파이썬을 불러올 수 없어 같은 주소를 스스로 적는다. tests/test_about.py가 견준다).
"""
from pathlib import Path

OWNER = "Jihun-s"
COPYRIGHT = f"© 2026 {OWNER}"             # 화면에 보이는 꼴
NOTICE = f"Copyright (c) 2026 {OWNER}"   # NOTICE 파일의 줄과 같다. 명령줄에는 이 꼴로 낸다(어느 코드 페이지의 콘솔에서도 찍힌다)
HOME = f"https://github.com/{OWNER}/local-meeting-scribe"   # 공식 페이지
RELEASES = HOME + "/releases"                               # 배포 파일이 올라오는 곳
LICENSE = HOME + "/blob/main/LICENSE"


def version():
    try:
        return (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "?"
