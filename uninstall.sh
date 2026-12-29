#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 제거: 이 폴더의 프로그램, ~/Applications의 앱, 앱이 프로그램을 찾는 쪽지, 앱의 캐시를 지운다. --all이면 이 PC의 설정(machine.toml)까지.
# 데이터 폴더·녹화·회의 보관함·모델·API 키와 이 폴더에 직접 넣은 파일은 지우지 않고, 어디 있는지 알려 준다.
#   ./uninstall.sh [--all] [--yes]
set -e
HERE="${0:A:h}"
source "$HERE/tools/lib.sh"

main() {
  local all="" yes=0 a apps cache mine stays=""
  for a in "$@"; do
    case "$a" in
      --all) all="all" ;;
      --yes|-y) yes=1 ;;
      -h|--help) sed -n '4,6p' "$HERE/uninstall.sh" | sed 's/^# \{0,1\}//'; return 0 ;;
      *) print -u2 -- "알 수 없는 옵션: $a  (--all, --yes)"; return 2 ;;
    esac
  done
  apps="$(usual_app_dir)"
  if running "$HERE" "$apps"; then
    print -u2 -- "Meeting Scribe가 실행 중입니다. 종료한 뒤 다시 실행하세요."
    return 1
  fi
  print -- "지울 것:"
  if [[ -e "$HERE/.git" ]]; then
    stays="git으로 받은 폴더입니다: $HERE"
  elif [[ ! -f "$HERE/MANIFEST" ]]; then
    print -r -- "  $HERE 안의 설치가 만든 것(.venv, .tools, 실행 파일)"
    stays="묶음의 목록이 없는 소스 폴더입니다. 설치가 만든 것만 지웁니다: $HERE"
  else
    mine="$(users_files "$HERE")"
    print -r -- "  $HERE${mine:+ 안의 프로그램 파일}"
    if [[ -n "$mine" ]]; then stays="직접 넣은 파일이 있어 폴더는 남깁니다: $HERE  ($(few "$mine"))"; fi
  fi
  if [[ "$(app_id "$apps/$SCRIBE_APP")" == "$SCRIBE_APP_ID" ]]; then print -r -- "  $apps/$SCRIBE_APP"; fi
  if cache="$(cache_of "$HERE")"; then print -r -- "  $cache  (앱의 캐시: 듣기용 소리 사본, 번역)"; fi
  [[ -n "$all" ]] && print -r -- "  $(config_dir)  (이 PC의 설정)"
  [[ -n "$stays" ]] && print -r -- "남길 것: $stays"
  # 사용자의 것이 어디 있는지: 프로그램을 지우기 전에 물어 둔다
  local places=""
  places="$("$HERE/.venv/bin/python" "$HERE/scribe/cli.py" locations 2>/dev/null | grep -E '^\[|^  더 찾아보는 곳: ' || true)"
  if (( ! yes )); then
    if [[ -t 0 ]]; then
      read -q "?지울까요? [y/N] " || { print; print -- "그만둡니다."; return 1 }
      print
    else
      print -u2 -- "확인 없이 지우려면 --yes 를 붙이세요."
      return 1
    fi
  fi
  remove_install "$HERE" "$apps" $all
  print -- "그대로 둔 것(필요 없으면 직접 지우세요):"
  if [[ -n "$places" ]]; then
    print -r -- "$places" | sed 's/^/  /'
  else
    print -- "  데이터 폴더(기본 ~/meeting-scribe-data), 녹화 폴더(기본 ~/Movies/meeting-scribe), 회의 보관함"
  fi
  print -- "  모델: ~/.cache/huggingface/hub  (다른 도구와 함께 쓰는 위치. 받아쓰기 모델 약 3.1GB)"
  [[ -z "$all" ]] && print -- "  이 PC의 설정: $(config_dir)/machine.toml  (--all 을 붙이면 지웁니다)"
  print -- "  저장한 API 키(있으면): 키체인의 「$SCRIBE_NAME」 항목. 「키체인 접근」 앱에서 지울 수 있습니다."
  print -- "  로컬 LLM(Ollama)과 그 모델은 따로 설치한 것이라 건드리지 않았습니다."
  print -- "  macOS 권한 목록의 Meeting Scribe는 시스템 설정 → 개인정보 보호 및 보안에서 지울 수 있습니다."
}
main "$@"
