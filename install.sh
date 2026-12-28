#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# Mac(Apple Silicon, macOS 15 이상) 설치. 받은 폴더에서 실행한다. 다시 실행해도 된다(업데이트 뒤, 또는 무언가 끊겼을 때).
#   ./install.sh [--no-models] [--open | --no-open]
# 하는 일: Python 환경 → 고정된 패키지 → 녹화 도구와 앱(묶음에 들어 있으면 그것을, 없으면 만든다) → 모델 → 앱을 ~/Applications에.
# 놓이는 자리와 환경 변수는 tools/lib.sh, 설명은 docs/install.md.
set -e
DIR="${0:A:h}"
source "$DIR/tools/lib.sh"

MODELS=1 OPEN=0 NOOPEN=0
for a in "$@"; do
  case "$a" in
    --no-models) MODELS=0 ;;
    --open) OPEN=1 ;;
    --no-open) NOOPEN=1 ;;
    -h|--help) sed -n '4,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) print -u2 -- "모르는 옵션: $a  (--no-models, --open, --no-open)"; exit 2 ;;
  esac
done
check_mac "$(uname -sm)" "$(sw_vers -productVersion)"

print -- "[설치] 1/5 Python 환경"
VENV="$(make_venv "$DIR")"

print -- "[설치] 2/5 패키지 (고정된 판. 처음에는 몇 분 걸립니다)"
# --no-deps: mlx-whisper가 요구하지만 실행에는 쓰지 않는 torch를 받지 않는다
"$VENV/bin/python" -m pip install -q --disable-pip-version-check --no-deps -r "$DIR/requirements-mac.txt"
settle_venv "$DIR" "$VENV"

print -- "[설치] 3/5 녹화 도구와 앱"
if ! "$DIR/recorder/mac/build.sh"; then
  print -- "  녹화 도구가 없습니다. 받아쓰기와 회의록은 그대로 쓸 수 있습니다."
fi
APP="$DIR/shell/mac/$SCRIBE_APP"
if ! "$DIR/shell/mac/build.sh"; then
  print -- "  앱이 없습니다. 명령줄과 브라우저 화면($DIR/scribe.sh app)은 그대로 쓸 수 있습니다."
fi

print -- "[설치] 4/5 모델"
if (( MODELS )); then
  "$DIR/scribe.sh" models || print -- "  모델을 다 받지 못했습니다. 처음 받아쓸 때 다시 받습니다."
else
  print -- "  건너뜀. 처음 받아쓸 때 받습니다 (약 3.1GB)."
fi

print -- "[설치] 5/5 앱 놓기"
PLACED="" HOW=""
if [[ -d "$APP" ]]; then
  APPS="$(usual_app_dir)"
  if HOW="$(place_app "$APP" "$APPS")"; then
    PLACED="$APPS/$SCRIBE_APP"
  else
    print -- "  앱을 $APPS 에 두지 못했습니다. 여기서 직접 여세요: $APP"
    PLACED="$APP"
    APPS=""
  fi
  write_note "$DIR" "$APPS"
fi

print -- "[설치 완료] Meeting Scribe $(cat "$DIR/VERSION" 2>/dev/null)"
if [[ -n "$PLACED" ]]; then
  print -- "  앱: $PLACED${APPS:+   (Spotlight나 이 응용 프로그램 폴더에서 「Meeting Scribe」)}"
  case "$HOW" in
    new) print -- "  녹화에 필요한 macOS 권한은 앱의 「녹화 준비」 화면이 차례로 안내합니다(처음이면 그 화면부터 열립니다)." ;;
    changed) print -- "  앱이 새 버전으로 바뀌었습니다. macOS에서 녹화 권한을 다시 켜야 할 수 있습니다."
             print -- "  녹화가 안 되면: 시스템 설정 → 개인정보 보호 및 보안 → 「화면 및 시스템 오디오 녹음」에서 Meeting Scribe를 지우고(−), 앱의 「녹화 준비」 화면에서 다시 허용하세요." ;;
  esac
fi
# 브라우저로 받은 묶음이면 macOS가 표시를 붙여 두고 서명 없는 실행 파일을 막는다. 표시는 지우지 않고(받은 사람이 정한다),
# 막힐 앱을 대신 열지도 않는다.
# 앱이 스스로 부른 설치(SCRIBE_FROM_APP)에서는 앱의 표시를 따지지 않는다: 사용자가 macOS의 경고를 풀고 이미 연 앱이다.
FROM_APP="${SCRIBE_FROM_APP:-}"
MARKED=0
if quarantined "$DIR/recorder/mac/scribe-record" || { [[ -z "$FROM_APP" && -n "$PLACED" ]] && quarantined "$PLACED" }; then
  MARKED=1
  print -- "  macOS가 이 실행 파일들을 막을 수 있습니다(브라우저로 받은 파일이라는 표시가 붙어 있습니다)."
  if [[ -n "$FROM_APP" ]]; then
    print -- "  받은 것을 믿는다면 표시를 지우세요:  xattr -dr com.apple.quarantine \"$DIR\""
  else
    print -- "  받은 것을 믿는다면 표시를 지운 뒤 앱을 여세요:  xattr -dr com.apple.quarantine \"$DIR\"${PLACED:+ \"$PLACED\"}"
  fi
fi
print -- "  회의록까지 만들려면 로컬 LLM을 붙입니다: 앱의 설정 화면, 또는 $DIR/scribe.sh brain setup"
print -- "  명령줄: $DIR/scribe.sh --help   업데이트: 설치할 때 쓴 명령을 다시 실행   제거: $DIR/uninstall.sh"
if (( OPEN && ! NOOPEN && ! MARKED )) && [[ -z "$FROM_APP" && -n "$PLACED" ]]; then
  open "$PLACED" || true
fi
