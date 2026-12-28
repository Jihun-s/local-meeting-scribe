#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 배포 파일을 만든다 (각각 .sha256도):
#   <폴더>/local-meeting-scribe-mac-arm64.tar.gz   묶음. get.sh(한 줄 설치)와 앱의 설치 화면이 받는다
#   <폴더>/Meeting-Scribe-mac-arm64.dmg            디스크 이미지. 브라우저로 받아 더블클릭하는 사람용: 묶음과 같은 앱만 들어 있다
#   tools/make-release.sh [--out <폴더, 기본 dist>] [--dirty]
#   tools/make-release.sh --keeps      표준 입력의 파일 이름(한 줄에 하나) 가운데 묶음에 넣을 것만 내보낸다. 아무것도 만들지 않는다
# 묶음 = git이 아는 파일(아래 packed가 빼는 것은 뺀다) + 여기서 만든 실행 파일(녹화 도구, 앱) + 파일 목록(MANIFEST).
# 커밋하지 않은 변경이 있으면 멈춘다. --dirty는 작업 폴더 그대로 묶는다(시험용).
# 올리기: 같은 커밋에서 tools/win/make_release.py가 만든 Windows의 셋과 한 릴리스로 올린다. 한쪽만 올리면 다른 쪽의 설치가 깨진다(둘 다 latest를 본다)
set -e
ROOT="${0:A:h:h}"
cd "$ROOT"
NAME="local-meeting-scribe-mac-arm64.tar.gz"
DMG="Meeting-Scribe-mac-arm64.dmg"
OUT="$ROOT/dist" DIRTY=0

# Mac 묶음에 넣는 파일인가. 빼는 것:
#   저장소에서만 쓰는 것 (테스트, git 설정, 만든 결과, 설치가 쓰지 않는 도구)
#   Windows에서만 쓰는 것 (Windows 묶음은 tools/win/make_release.py가 따로 만든다)
#   받는 사람이 읽지 않는 글: docs/는 영어와 한국어가 짝인 것(<이름>.md와 <이름>.ko.md)만, 맨 위의 .md는 README와 THIRD-PARTY-NOTICES만 넣는다
packed() {
  case "$1" in
    ""|.*|tests/*|dist/*) return 1 ;;
    recorder/win/*|shell/win/*|*.cmd|*.ps1|requirements-win.txt) return 1 ;;
    tools/lib.sh|tools/setup.sh) return 0 ;;
    tools/*|docs/*/*) return 1 ;;
    docs/*.ko.md) [[ -f "${1%.ko.md}.md" ]] && return 0; return 1 ;;
    docs/*.md) [[ -f "${1%.md}.ko.md" ]] && return 0; return 1 ;;
    docs/*) return 1 ;;
    */*|README.md|README.*.md|THIRD-PARTY-NOTICES.md) return 0 ;;
    *.md) return 1 ;;
  esac
  return 0
}

while (( $# )); do
  case "$1" in
    --out) OUT="${2:A}"; shift 2 ;;
    --dirty) DIRTY=1; shift ;;
    --keeps)
      while IFS= read -r f; do
        if packed "$f"; then print -r -- "$f"; fi
      done
      exit 0 ;;
    *) print -u2 -- "모르는 옵션: $1  (--out <폴더>, --dirty, --keeps)"; exit 2 ;;
  esac
done
if (( ! DIRTY )) && [[ -n "$(git status --porcelain)" ]]; then
  print -u2 -- "커밋하지 않은 변경이 있습니다. 커밋한 뒤 다시 실행하세요. (시험용이면 --dirty)"
  exit 1
fi

recorder/mac/build.sh
shell/mac/build.sh

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/meeting-scribe-release.XXXXXX")"
DISK="$(mktemp -d "${TMPDIR:-/tmp}/meeting-scribe-dmg.XXXXXX")"
trap 'rm -rf "$STAGE" "$DISK"' EXIT
local -a files keep
if (( DIRTY )); then
  files=("${(@0)$(git ls-files -z -c -o --exclude-standard)}")
else
  files=("${(@0)$(git ls-files -z)}")
fi
for f in $files; do
  if packed "$f" && [[ -f "$f" ]]; then keep+=("$f"); fi
done
print -rN -- $keep | COPYFILE_DISABLE=1 tar -cf - --null -T - | tar -xf - -C "$STAGE"
cp -p recorder/mac/scribe-record recorder/mac/scribe-record.stamp "$STAGE/recorder/mac/"
ditto --norsrc --noextattr "shell/mac/Meeting Scribe.app" "$STAGE/shell/mac/Meeting Scribe.app"

# 만든 PC의 것이 들어가지 않았는지 본다
if leak="$(grep -rlF -- "$HOME" "$STAGE")"; then
  print -u2 -- "묶음에 이 PC의 경로가 들어 있습니다:\n$leak"
  exit 1
fi
codesign --verify --deep --strict "$STAGE/shell/mac/Meeting Scribe.app"

( cd "$STAGE" && : > MANIFEST && find . \( -type f -o -type l \) | sed 's|^\./||' | LC_ALL=C sort > MANIFEST )
mkdir -p "$OUT"
COPYFILE_DISABLE=1 tar --uid 0 --gid 0 --uname "" --gname "" -czf "$OUT/$NAME" -C "$STAGE" .
( cd "$OUT" && shasum -a 256 "$NAME" > "$NAME.sha256" )
print -- "[묶음] $OUT/$NAME  ($(du -h "$OUT/$NAME" | cut -f1 | tr -d ' '), 버전 $(cat VERSION), 파일 $(wc -l < "$STAGE/MANIFEST" | tr -d ' ')개)"

# 디스크 이미지: 묶음에 넣은 바로 그 앱(어느 길로 깔아도 같은 앱이라 macOS 권한이 갈리지 않는다), 설정 바로가기, 처음 여는 법.
# 처음 여는 법은 창에 그려 둔다: macOS가 앱을 막을 때는 앱의 코드가 돌기 전이라 앱이 안내할 수 없다.
# 프로그램과 모델은 넣지 않는다: 앱이 처음 켜질 때 묶음을 받는다(넣으면 릴리스마다 앱이 바뀌어 권한이 풀린다).
ditto --norsrc --noextattr "$STAGE/shell/mac/Meeting Scribe.app" "$DISK/Meeting Scribe.app"
# Applications 폴더 바로가기는 두지 않는다: 창 안에서 앱을 바로 열게 한다(설치가 앱을 ~/Applications 에 놓고 거기서 다시 연다).
# 끌어다 놓게 하면 열어 보기를 건너뛰고 설정부터 여는데, 「그래도 열기」는 앱이 한 번 막힌 뒤에만 나온다
cp VERSION "$DISK/.version"   # 앱이 「깔린 프로그램보다 새 판의 디스크 이미지」인지 아는 쪽지(앱은 판마다 바뀌지 않는다)
cp tools/dmg-first-open.txt "$DISK/READ ME FIRST.txt"
cp LICENSE "$DISK/LICENSE.txt"
cp NOTICE "$DISK/NOTICE.txt"   # 저작권 표시와 덧붙인 조건은 LICENSE가 아니라 여기에 있다
# 「그래도 열기」가 있는 설정 화면을 여는 바로가기. 주소 하나가 든 파일이라 받은 이미지 안에서도 막히지 않는다. 확장자는 숨긴다(FinderInfo의 0x0010)
cp "tools/dmg/Open Security Settings.inetloc" "$DISK/"
xattr -wx com.apple.FinderInfo 0000000000000000001000000000000000000000000000000000000000000000 "$DISK/Open Security Settings.inetloc"
# 창의 그림(세 걸음)과 배치. 한 번 만들어 커밋해 둔 것을 그대로 넣는다(tools/make-dmg-background.swift, tools/make-dmg-layout.py).
# 배치는 그림을 「이 볼륨 이름 안의 이 경로」로 찾으므로 아래의 -volname, 그림의 이름과 맞아야 한다
mkdir "$DISK/.background"
cp tools/dmg/background.tiff "$DISK/.background/background.tiff"
cp tools/dmg/DS_Store "$DISK/.DS_Store"
rm -f "$OUT/$DMG"
if ! made="$(hdiutil create -volname "Meeting Scribe" -srcfolder "$DISK" -fs HFS+ -format UDZO "$OUT/$DMG" 2>&1)"; then
  print -u2 -- "디스크 이미지를 만들지 못했습니다:\n$made"
  exit 1
fi
( cd "$OUT" && shasum -a 256 "$DMG" > "$DMG.sha256" )
print -- "[디스크 이미지] $OUT/$DMG  ($(du -h "$OUT/$DMG" | cut -f1 | tr -d ' '))"
