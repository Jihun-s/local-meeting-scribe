#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 받은 묶음(이 파일이 든 폴더)을 프로그램 폴더에 맞추고, 놓인 install.sh로 설치를 이어 간다. get.sh가 부른다.
# 업데이트도 같은 길이다: 새 묶음으로 다시 부른다.   tools/setup.sh [install.sh의 옵션]
set -e
PKG="${0:A:h:h}"
source "$PKG/tools/lib.sh"
DIR="$(usual_program)"
check_mac "$(uname -sm)" "$(sw_vers -productVersion)"
if running "$DIR" "$(usual_app_dir)"; then
  print -u2 -- "Meeting Scribe가 켜져 있습니다. 끝낸 뒤 다시 실행하세요. (메뉴 막대의 Meeting Scribe → 끝내기)"
  exit 1
fi
WAS="$(cat "$DIR/VERSION" 2>/dev/null || true)"
sync_program "$PKG" "$DIR"
NOW="$(cat "$DIR/VERSION" 2>/dev/null || true)"
print -- "[설치] 프로그램: $DIR  (${WAS:+$WAS → }$NOW)"
exec "$DIR/install.sh" --open "$@"
