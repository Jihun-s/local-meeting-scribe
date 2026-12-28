#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# Meeting Scribe.app을 만든다: 화면(로컬 웹 서버)을 창 하나에 보여 주고 메뉴 막대 항목을 두는 껍데기.
# macOS 기본 기능만 쓴다. (Xcode 명령줄 도구 필요: xcode-select --install)
#
# 소스가 그대로면 다시 만들지 않는다. 임시 서명은 만들 때마다 달라져서,
# 다시 만들면 macOS가 다른 앱으로 보고 녹화 권한을 다시 켜게 할 수 있다. 억지로 다시 만들려면 --force.
#
# 만든 PC의 경로를 넣지 않는다(프로그램 폴더는 앱이 실행할 때 찾는다). 그래서 배포 묶음에 그대로 넣을 수 있고,
# 어디에 복사해도 같은 앱이다. macOS 15부터 돌도록 만든다(녹화 도구가 쓰는 마이크 캡처가 15부터다).
set -e
HERE="${0:A:h}"      # cd 하기 전에 구한다. 상대 경로로 불렸을 때 cd 뒤에 구하면 엉뚱한 폴더가 된다
cd "$HERE"
APP="Meeting Scribe.app"
GET="$HERE/../../get.sh"   # 앱이 품는 설치 스크립트: 프로그램이 없을 때 앱이 스스로 돌린다 (한 줄 설치와 같은 파일)
# 소스만으로 정한다 (tools/lib.sh의 app_stamp가 읽는다). 묶음에 들어가는 것은 모두 소스다: 이 다섯 파일이 그대로면 같은 앱이다.
STAMP="$(cat main.swift Info.plist build.sh AppIcon.icns "$GET" | shasum -a 256 | cut -d' ' -f1)"
if [[ "$1" != "--force" && -x "$APP/Contents/MacOS/MeetingScribe" && "$(cat "$APP/Contents/Resources/build-stamp" 2>/dev/null)" == "$STAMP" ]]; then
  echo "[앱] 이미 최신입니다: $PWD/$APP"
  exit 0
fi
if ! xcode-select -p >/dev/null 2>&1; then
  echo "앱을 만들려면 Xcode 명령줄 도구가 필요합니다: xcode-select --install" >&2
  exit 1
fi
NEW=".build/$APP"
rm -rf .build
mkdir -p "$NEW/Contents/MacOS" "$NEW/Contents/Resources"
swiftc -O -swift-version 5 -suppress-warnings -target arm64-apple-macos15.0 main.swift -o "$NEW/Contents/MacOS/MeetingScribe" -framework AppKit -framework WebKit
cp Info.plist "$NEW/Contents/Info.plist"
cp AppIcon.icns "$GET" "$NEW/Contents/Resources/"
print -r -- "$STAMP" > "$NEW/Contents/Resources/build-stamp"
codesign --force --sign - "$NEW" >/dev/null 2>&1 || echo "  서명하지 못했습니다. 실행은 되지만 macOS가 권한을 기억하지 못할 수 있습니다." >&2
rm -rf "$APP"
mv "$NEW" "$APP"
rm -rf .build
echo "[앱] 만들었습니다: $PWD/$APP"
