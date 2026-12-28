#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 녹화 실행 파일을 만든다. macOS 기본 기능만 쓴다. (Xcode 명령줄 도구 필요: xcode-select --install)
# macOS 15부터 돌도록 만든다(마이크 캡처가 15부터다). 만든 PC의 경로를 넣지 않으므로 배포 묶음에 그대로 넣는다.
#
# 소스가 그대로면 다시 만들지 않는다(억지로는 --force). 배포 묶음에는 만든 실행 파일과 그 표시(scribe-record.stamp)가
# 같이 들어 있어서, 받는 쪽에 컴파일러가 없어도 된다.
set -e
cd "${0:A:h}"
STAMP="$(cat main.swift Info.plist build.sh | shasum -a 256 | cut -d' ' -f1)"
if [[ "$1" != "--force" && -x scribe-record && "$(cat scribe-record.stamp 2>/dev/null)" == "$STAMP" ]]; then
  echo "[녹화 도구] 이미 최신입니다: $PWD/scribe-record"
  exit 0
fi
if ! xcode-select -p >/dev/null 2>&1; then
  echo "녹화 도구를 만들려면 Xcode 명령줄 도구가 필요합니다: xcode-select --install" >&2
  exit 1
fi
rm -f scribe-record.new
swiftc -O -swift-version 5 -suppress-warnings -target arm64-apple-macos15.0 main.swift -o scribe-record.new \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker Info.plist
mv scribe-record.new scribe-record
print -r -- "$STAMP" > scribe-record.stamp
echo "[녹화 도구] 만들었습니다: $PWD/scribe-record"
