#!/bin/bash
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# Official page: https://github.com/Jihun-s/local-meeting-scribe
# local-meeting-scribe 한 줄 설치 (Mac, Apple Silicon, macOS 15 이상). 다시 실행하면 업데이트한다.
#
#   curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
#
# 옵션은 뒤에 붙인다:  … | bash -s -- --no-models     (--no-models: 모델은 처음 쓸 때 받는다, --no-open: 끝에 앱을 열지 않는다)
#   --latest: 설치하지 않고 릴리스의 최신 판 번호만 알린다(모르면 아무것도 쓰지 않고 1로 끝난다). 앱의 업데이트 화면이 먼저 묻는다.
# 환경 변수: SCRIBE_DIR(프로그램 폴더, 기본 ~/.local/share/local-meeting-scribe), SCRIBE_APP_DIR(앱 둘 곳, 기본 ~/Applications),
#            SCRIBE_PACKAGE(받을 묶음의 주소나 파일), SCRIBE_NO_UV=1(Python이 없어도 받아 오지 않는다), SCRIBE_RELEASES(릴리스 주소, 시험용)
#
# 하는 일: 릴리스의 묶음(프로그램 + 미리 만든 실행 파일)을 받아 풀고, 그 안의 tools/setup.sh에 넘긴다.
# 관리자 암호를 묻지 않고, 사용자 폴더 밖에는 아무것도 두지 않는다. 무엇을 어디에 두는지는 docs/install.md.
set -eu

NAME="local-meeting-scribe-mac-arm64.tar.gz"
RELEASES="${SCRIBE_RELEASES:-https://github.com/Jihun-s/local-meeting-scribe/releases}"
PACKAGE="${SCRIBE_PACKAGE:-$RELEASES/latest/download/$NAME}"
WORK=""
cleanup() { [ -n "$WORK" ] && rm -rf "$WORK"; return 0; }
trap cleanup EXIT

latest() {   # 최신 판 번호. releases/latest를 끝까지 따라간 주소(…/tag/v<판>)에서 읽는다: API가 아니라 로그인과 횟수 제한이 없고, 저장소의 이름이 바뀌어도 된다
  v=""
  if [ -f "$PACKAGE" ]; then
    v="$(tar -xzOf "$PACKAGE" ./VERSION 2>/dev/null || true)"
  elif [ -z "${SCRIBE_PACKAGE:-}" ]; then
    v="$(curl -fsSLI --max-time 10 -o /dev/null -w '%{url_effective}' "$RELEASES/latest" 2>/dev/null || true)"
    case "$v" in */tag/v*) v="${v##*/tag/v}" ;; *) v="" ;; esac
  fi
  v="$(printf '%s' "$v" | tr -d '[:space:]')"
  case "$v" in ""|*[!0-9.]*|.*|*.|*..*) return 1 ;; esac
  echo "$v"
}

main() {   # 끝까지 받은 뒤에만 실행되도록 함수에 넣는다 (받다가 끊긴 스크립트가 반만 도는 일을 막는다)
  if [ "$(uname -s)" != "Darwin" ]; then
    echo "이 설치는 Mac용입니다. Windows에서는 README의 「Windows」에 있는 PowerShell 한 줄로 설치하세요." >&2
    exit 1
  fi
  if [ "$(uname -m)" != "arm64" ]; then
    echo "Apple Silicon(M1 이후) Mac이 필요합니다. 받아쓰기 엔진이 Apple Silicon 전용입니다." >&2
    exit 1
  fi
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/meeting-scribe.XXXXXX")"
  echo "[설치] 묶음을 받습니다: $PACKAGE"
  if [ -f "$PACKAGE" ]; then
    cp "$PACKAGE" "$WORK/$NAME"
    if [ -f "$PACKAGE.sha256" ]; then cp "$PACKAGE.sha256" "$WORK/$NAME.sha256"; fi
  else
    if ! curl -fL --progress-bar "$PACKAGE" -o "$WORK/$NAME"; then
      echo "묶음을 받지 못했습니다: $PACKAGE" >&2
      echo "네트워크를 확인하고 다시 실행하세요. 계속 안 되면 저장소의 docs/install.ko.md에 있는 「직접 받아 설치」를 보세요." >&2
      exit 1
    fi
    if ! curl -fsSL "$PACKAGE.sha256" -o "$WORK/$NAME.sha256" || [ ! -s "$WORK/$NAME.sha256" ]; then   # 없으면 깨졌는지 알 길이 없다
      echo "확인 값을 받지 못해 설치하지 않았습니다: $PACKAGE.sha256" >&2
      echo "네트워크를 확인하고 다시 실행하세요." >&2
      exit 1
    fi
  fi
  if [ -s "$WORK/$NAME.sha256" ]; then   # 받다가 깨지지 않았는지 본다
    want="$(awk '{print $1; exit}' "$WORK/$NAME.sha256")"
    got="$(shasum -a 256 "$WORK/$NAME" | awk '{print $1}')"
    if [ "$want" != "$got" ]; then
      echo "받은 파일이 깨졌습니다(확인 값이 다릅니다). 다시 실행하세요." >&2
      exit 1
    fi
  fi
  mkdir "$WORK/pkg"
  if ! tar -xzf "$WORK/$NAME" -C "$WORK/pkg" 2>/dev/null || [ ! -f "$WORK/pkg/tools/setup.sh" ]; then
    echo "받은 파일이 설치 묶음이 아닙니다: $PACKAGE" >&2
    exit 1
  fi
  /bin/zsh "$WORK/pkg/tools/setup.sh" "$@"
}

if [ "${1:-}" = "--latest" ]; then latest; exit $?; fi
main "$@"
