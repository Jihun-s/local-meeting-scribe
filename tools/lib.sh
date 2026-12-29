# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 설치·업데이트·제거가 같이 쓰는 함수 (zsh). install.sh, uninstall.sh, tools/setup.sh가 source 한다.
# 테스트: tests/test_install.py — 함수를 하나씩 부른다.
#
# 놓이는 자리 (환경 변수로 바꾼다)
#   프로그램  ~/.local/share/local-meeting-scribe   SCRIBE_DIR
#   앱        ~/Applications                         SCRIBE_APP_DIR (한 번 둔 자리는 쪽지 <설정>/app-dir에 적혀 다음에도 쓰인다)
#   설정      ~/.config/local-meeting-scribe         XDG_CONFIG_HOME (scribe/home.py와 같은 기준)

SCRIBE_NAME="local-meeting-scribe"
SCRIBE_APP="Meeting Scribe.app"
SCRIBE_APP_ID="io.github.local-meeting-scribe.app"
SCRIBE_PYTHONS=(3.14 3.13 3.12)   # 고정된 패키지(requirements-mac.txt)가 모두 있는 버전. 앞의 것부터 찾는다
SCRIBE_UV_PYTHON="3.14"           # Python이 없을 때 받아 오는 버전 (개발과 시험에 쓰는 버전)
SCRIBE_UV="0.14.0"                # 그때 쓰는 uv의 판. 어느 3.14.x를 받는지도 uv의 판이 정한다. 올리면 Python이 없는 PATH로 설치를 다시 시험한다
SCRIBE_STUB_DIR="/usr/bin"        # macOS가 개발 도구의 「대리」 실행 파일(python3, git, swiftc 등)을 두는 곳
# 설치와 빌드가 프로그램 폴더 안에 만드는 것. 묶음의 목록(MANIFEST)에 없어도 이 도구의 것이라, 제거가 통째로 지운다
SCRIBE_MADE=(.venv .tools recorder/mac/scribe-record{,.new,.stamp} shell/mac/.build "shell/mac/$SCRIBE_APP")

usual_program() { print -r -- "${SCRIBE_DIR:-$HOME/.local/share/$SCRIBE_NAME}" }
config_dir() { print -r -- "${XDG_CONFIG_HOME:-$HOME/.config}/$SCRIBE_NAME" }
# 앱을 둘 폴더: 말한 곳 → 전에 둔 곳(쪽지) → ~/Applications.
# 쪽지가 있어서, DMG로 /Applications에 둔 사람이 나중에 한 줄로 업데이트해도 앱이 하나 더 생기지 않는다.
usual_app_dir() {
  local noted=""
  if [[ -n "${SCRIBE_APP_DIR:-}" ]]; then
    print -r -- "$SCRIBE_APP_DIR"
    return 0
  fi
  noted="$(cat "$(config_dir)/app-dir" 2>/dev/null)" || noted=""
  if [[ -n "$noted" && -d "$noted" ]]; then
    print -r -- "$noted"
  else
    print -r -- "$HOME/Applications"
  fi
}

# check_mac "<uname -sm>" "<macOS 버전>" — 이 도구가 도는 Mac인가. 아니면 까닭을 말한다.
check_mac() {
  local kind="$1" version="$2"
  if [[ "$kind" != Darwin* ]]; then
    print -u2 -- "이 설치는 Mac용입니다. Windows에서는 README의 「Windows」에 있는 PowerShell 한 줄로 설치하세요."
    return 1
  fi
  if [[ "$kind" != "Darwin arm64" ]]; then
    print -u2 -- "Apple Silicon(M1 이후) Mac이 필요합니다. 받아쓰기 엔진이 Apple Silicon 전용입니다."
    return 1
  fi
  if (( ${version%%.*} < 15 )); then
    print -u2 -- "macOS 15 이상이 필요합니다 (지금: $version). 녹화 도구가 쓰는 기능이 15부터 있습니다."
    return 1
  fi
}

# python_ok <python> — 실제 버전이 쓸 수 있는 범위이고 Apple Silicon용인가 (이름이 아니라 물어서 확인한다).
# Intel용 Python도 Rosetta로 돌지만, 고정된 mlx에 그쪽 것이 없어 패키지를 깔 수 없다
python_ok() {
  local v
  [[ -x "$1" ]] || return 1
  # /usr/bin/python3은 개발 도구의 대리다. 개발 도구가 없는 Mac에서 실행하면 macOS가 「개발자 도구를 설치하겠습니까」 창을 띄운다: 실행해 보지 않는다
  if [[ "${1:h}" == "$SCRIBE_STUB_DIR" ]] && ! xcode-select -p >/dev/null 2>&1; then
    return 1
  fi
  # 묻기만 한다: 바이트코드 캐시를 남기지 않는다 (macOS의 /usr/bin/python3는 ~/Library/Caches에 쓴다)
  v="$(PYTHONDONTWRITEBYTECODE=1 "$1" -c 'import platform, sys; print("%d.%d" % sys.version_info[:2], platform.machine())' 2>/dev/null)" || return 1
  [[ "$v" == *" arm64" ]] && (( ${SCRIBE_PYTHONS[(Ie)${v% arm64}]} ))
}

# venv_ok <환경 폴더> — 있는 환경을 그대로 써도 되는가: Python이 맞고, 패키지를 까는 pip도 돈다
venv_ok() { python_ok "$1/bin/python" && "$1/bin/python" -m pip --version >/dev/null 2>&1 }

# find_python — 쓸 Python의 경로를 한 줄로. 없으면 1. $PYTHON을 줬는데 못 쓰는 것이면 2(다른 것으로 바꾸지 않는다).
find_python() {
  local c p
  if [[ -n "${PYTHON:-}" ]]; then
    p="$(command -v -- "$PYTHON" 2>/dev/null)" || p=""
    if [[ -n "$p" ]] && python_ok "$p"; then
      print -r -- "$p"
      return 0
    fi
    print -u2 -- "PYTHON=$PYTHON 은(는) 사용할 수 없습니다. Apple Silicon용(arm64) Python ${SCRIBE_PYTHONS[-1]}~${SCRIBE_PYTHONS[1]} 이 필요합니다."
    return 2
  fi
  for c in ${SCRIBE_PYTHONS/#/python} python3; do
    p="$(command -v -- "$c" 2>/dev/null)" || continue
    if python_ok "$p"; then
      print -r -- "$p"
      return 0
    fi
  done
  return 1
}

# make_venv <프로그램 폴더> — 패키지를 깔 Python 환경을 마련하고, 그 폴더를 한 줄로 알린다(다른 말은 표준 오류로).
# 돌아가는 .venv가 있으면 그것이다. 없으면 .tools/venv.new에 새로 만든다: 패키지까지 깔린 뒤에 settle_venv가 .venv로 옮긴다.
# 앱은 .venv/bin/python이 있으면 다 깔린 것으로 안다. 도중에 끊긴 설치가 그 자리에 반만 된 환경을 남기지 않게 한다.
# Python이 없으면 uv(파이썬 설치 도구)를 프로그램 폴더 안(.tools)에 받아 Python까지 그 안에 둔다. PATH와 셸 설정은 건드리지 않는다.
make_venv() {
  local dir="${1%/}" py found
  local new="${dir:?}/.tools/venv.new"
  rm -rf -- "$new"         # 끊긴 설치가 남긴 것
  if venv_ok "$dir/.venv"; then
    print -r -- "$dir/.venv"
    return 0
  fi
  rm -rf -- "$dir/.venv"   # 끊긴 환경(예: Homebrew가 옛 Python을 지움)은 새로 만든다
  py="$(find_python)" && found=0 || found=$?
  if (( found == 2 )); then
    return 1
  fi
  if (( found == 0 )); then
    print -u2 -- "[설치] Python: $py"
    "$py" -m venv "$new" >&2 || return 1
    print -r -- "$new"
    return 0
  fi
  if [[ -n "${SCRIBE_NO_UV:-}" ]]; then
    print -u2 -- "Apple Silicon용(arm64) Python ${SCRIBE_PYTHONS[-1]}~${SCRIBE_PYTHONS[1]} 이 필요합니다. 예: brew install python@${SCRIBE_UV_PYTHON}  또는 https://www.python.org/downloads/"
    return 1
  fi
  local uv="$dir/.tools/uv/uv"
  if [[ ! -x "$uv" ]]; then
    print -u2 -- "[설치] 사용할 수 있는 Python이 없어, uv(파이썬 설치 도구)와 Python ${SCRIBE_UV_PYTHON}을 프로그램 폴더 안에 내려받습니다: $dir/.tools"
    mkdir -p "$dir/.tools/uv"
    if ! curl -LsSf "${SCRIBE_UV_INSTALLER:-https://astral.sh/uv/$SCRIBE_UV/install.sh}" | env UV_UNMANAGED_INSTALL="$dir/.tools/uv" sh >&2 || [[ ! -x "$uv" ]]; then
      rm -rf -- "$dir/.tools/uv"
      print -u2 -- "uv를 내려받지 못했습니다. 네트워크를 확인하거나, Python을 직접 설치한 뒤 다시 실행하세요 (brew install python@${SCRIBE_UV_PYTHON})."
      return 1
    fi
  fi
  # UV_MANAGED_PYTHON: 받은 Python만 쓴다. 없으면 uv가 PATH의 Python을 하나씩 실행해 보고(위의 대리 실행 파일 포함) 맞는 것을 집어 쓴다
  UV_MANAGED_PYTHON=1 UV_PYTHON_INSTALL_DIR="$dir/.tools/python" UV_CACHE_DIR="$dir/.tools/cache" \
    "$uv" venv --seed --python "$SCRIBE_UV_PYTHON" "$new" >&2 && venv_ok "$new" || return 1
  print -r -- "$new"
}

# settle_venv <프로그램 폴더> <make_venv가 알린 폴더> — 패키지까지 깔린 새 환경을 제자리(.venv)로 옮긴다. 이미 제자리면 할 일이 없다.
# 옮겨도 python은 자기 자리를 스스로 찾는다. bin/의 다른 명령(pip 등)에는 만든 자리가 적혀 있어 돌지 않으므로, 늘 「python -m」으로 부른다.
settle_venv() {
  local dir="${1%/}"
  [[ "$2" != "$dir/.venv" ]] || return 0
  rm -rf -- "${dir:?}/.venv" && mv -- "$2" "$dir/.venv" || return 1
  rmdir -- "$dir/.tools" 2>/dev/null || true   # uv를 받지 않았으면 비어 있다
}

# app_stamp <앱> — 어떤 소스로 만든 앱인지 (shell/mac/build.sh가 적는다). 같으면 같은 앱으로 본다.
app_stamp() { cat "${1%/}/Contents/Resources/build-stamp" 2>/dev/null }

app_id() { /usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "${1%/}/Contents/Info.plist" 2>/dev/null }

_same_app() {   # 두 앱이 같은 소스로 만든 것인가
  local a b
  a="$(app_stamp "$1")"
  b="$(app_stamp "$2")"
  [[ -n "$a" && "$a" == "$b" ]]
}

_is_program() { [[ -f "$1/scribe/cli.py" && -f "$1/install.sh" ]] }

# _inside <폴더> <상대 경로> — 그 폴더 안을 가리키는가. 밖을 가리키거나 링크를 거쳐 가는 것은 따르지 않는다
_inside() {
  local d="${2:h}"
  [[ -n "$1" && -n "$2" && "$2" != /* && "$2" != *..* ]] || return 1
  while [[ "$d" != . ]]; do
    [[ ! -L "$1/$d" ]] || return 1
    d="${d:h}"
  done
}

# sync_program <새 판 폴더> <프로그램 폴더> — 프로그램 폴더를 새 판에 맞춘다.
# 묶음이 깐 파일(MANIFEST)만 다룬다: 새 판에 없어진 것만 지우고, 나머지(.venv, .tools, 사용자가 둔 것)는 그대로 둔다.
sync_program() {
  local src="${1%/}" dst="${2%/}" f d
  if ! _is_program "$src" || [[ ! -f "$src/MANIFEST" ]]; then
    print -u2 -- "설치 묶음이 아닙니다: $src"
    return 1
  fi
  if [[ -e "$dst/.git" ]]; then
    print -u2 -- "$dst 은(는) git으로 받은 폴더입니다. 그 폴더에서 git pull 뒤 ./install.sh 로 업데이트하세요."
    return 1
  fi
  if [[ -e "$dst" ]] && ! _is_program "$dst" && [[ -n "$(ls -A "$dst" 2>/dev/null)" ]]; then
    print -u2 -- "$dst 에 다른 파일이 들어 있습니다. 빈 폴더나 다른 위치를 지정하세요 (SCRIBE_DIR=<폴더>)."
    return 1
  fi
  mkdir -p "$dst" || return 1
  if [[ -f "$dst/MANIFEST" ]]; then
    comm -23 <(LC_ALL=C sort "$dst/MANIFEST") <(LC_ALL=C sort "$src/MANIFEST") | while IFS= read -r f; do
      _inside "$dst" "$f" || continue
      rm -f -- "$dst/$f"
      d="${f:h}"
      while [[ "$d" != . ]] && rmdir -- "$dst/$d" 2>/dev/null; do d="${d:h}"; done   # 비게 된 폴더도 지운다(rmdir은 빈 폴더만 지운다)
    done
  fi
  local -a skip
  skip=(--exclude ./.venv --exclude ./.tools)
  if _same_app "$src/shell/mac/$SCRIBE_APP" "$dst/shell/mac/$SCRIBE_APP"; then
    skip+=(--exclude "./shell/mac/$SCRIBE_APP")   # 같은 소스의 앱은 바꾸지 않는다(임시 서명이 달라지면 macOS 권한이 풀린다)
  else
    rm -rf -- "$dst/shell/mac/$SCRIBE_APP"
  fi
  # 크기와 시각이 같아도 덮어쓴다(rsync는 그런 파일을 건너뛴다). 파일에 붙은 표시(브라우저로 받았다는 macOS의 표시 등)는 그대로 옮긴다:
  # 설치가 그것을 지우지 않는다. install.sh가 알아채 알려 주고, 지울지는 사용자가 정한다.
  tar -cf - -C "$src" "${skip[@]}" . | tar -xf - -C "$dst"
}

# place_app <앱> <둘 폴더> — 앱을 사용자가 앱을 찾는 곳에 둔다. 한 일을 한 낱말로: new · same · changed
place_app() {
  local app="${1%/}" dir="${2%/}" dst
  dst="$dir/${app:t}"
  [[ -d "$app/Contents" ]] || { print -u2 -- "앱이 없습니다: $app"; return 1 }
  if [[ ! -e "$dst" ]]; then
    mkdir -p "$dir" && ditto "$app" "$dst" || return 1
    print new
    return 0
  fi
  if [[ "$(app_id "$dst")" != "$SCRIBE_APP_ID" ]]; then
    print -u2 -- "$dst 은(는) 다른 앱입니다. 그대로 둡니다. 다른 폴더를 지정하세요 (SCRIBE_APP_DIR=<폴더>)."
    return 1
  fi
  if _same_app "$app" "$dst"; then
    print same
    return 0
  fi
  rm -rf -- "$dst.new"
  ditto "$app" "$dst.new" && rm -rf -- "$dst" && mv "$dst.new" "$dst" || return 1
  print changed
}

# write_note <프로그램 폴더> [앱을 둔 폴더] — 앱이 프로그램을 찾는 쪽지(shell/mac/main.swift의 programFolder가 읽는다)와, 앱을 둔 자리의 쪽지
write_note() {
  mkdir -p "$(config_dir)" && print -r -- "${1%/}" > "$(config_dir)/program-path" || return 1
  if [[ -n "${2:-}" ]]; then
    print -r -- "${2%/}" > "$(config_dir)/app-dir"
  fi
}

# running <프로그램 폴더> <앱 폴더> — 이 설치의 앱이나 서버가 켜져 있는가.
# 앱이 스스로 부른 설치(SCRIBE_FROM_APP)에서는 서버만 본다: 앱은 켜져 있는 것이 맞고, 설치 화면에서는 서버가 아직 없다.
running() {
  local all
  all="$(ps -axo command= 2>/dev/null)"
  if [[ -z "${SCRIBE_FROM_APP:-}" ]] && print -r -- "$all" | grep -qF -- "${2%/}/$SCRIBE_APP/Contents/MacOS/"; then
    return 0
  fi
  print -r -- "$all" | grep -qF -- "${1%/}/scribe/cli.py app"
}

# quarantined <파일이나 앱> — 브라우저로 받은 표시가 붙어 있는가. 붙어 있으면 macOS가 서명 없는 실행 파일을 막는다.
quarantined() { xattr -p com.apple.quarantine "$1" >/dev/null 2>&1 }

# cache_of <프로그램 폴더> — 그 프로그램과 함께 지울 앱의 캐시(듣기용 소리, 번역. scribe/home.py의 cache_dir과 같은 자리).
# 없으면 1. 쪽지가 다른 설치를 가리키면 그 설치가 쓰는 것이므로 1. 이름이나 홈이 비면 1: 빈 이름은 모든 앱의 캐시를 가리킨다.
cache_of() {
  local cache note
  [[ -n "$HOME" && -n "$SCRIBE_NAME" ]] || return 1
  cache="$HOME/Library/Caches/$SCRIBE_NAME"
  note="$(config_dir)/program-path"
  [[ -d "$cache" ]] || return 1
  [[ ! -f "$note" || "$(cat "$note")" == "${1%/}" ]] || return 1
  print -r -- "$cache"
}

# _placed <프로그램 폴더> — 이 도구가 그 폴더에 놓은 파일의 상대 경로: 묶음의 목록에 적힌 것, 실행하며 생긴 바이트코드, 목록
_placed() {
  local dir="${1%/}" f
  local -aU tops
  while IFS= read -r f; do
    _inside "$dir" "$f" || continue
    print -r -- "$f"
    if [[ "$f" == */* ]]; then tops+=("${f%%/*}"); fi
  done < "$dir/MANIFEST"
  for f in $tops; do
    if [[ -d "$dir/$f" && ! -L "$dir/$f" ]]; then ( cd "$dir" && find "$f" -type f -path '*/__pycache__/*.pyc*' 2>/dev/null ) || true; fi   # 들여다보지 못하는 폴더가 있어도 이어 간다
  done
  print -- MANIFEST
}

# users_files <프로그램 폴더> — 이 도구가 놓지 않은 것(사용자가 넣은 것)의 상대 경로. 제거가 남긴다. Finder가 만드는 .DS_Store는 세지 않는다.
# 읽을 수 없게 해 둔 폴더는 들여다보지 않고 그 폴더를 적는다
users_files() {
  local dir="${1%/}" f
  local -a made
  for f in $SCRIBE_MADE; do made+=(-path "./$f" -o); done
  LC_ALL=C comm -13 <(_placed "$dir" | LC_ALL=C sort -u) \
    <(cd "$dir" && find . \( $made -false \) -prune -o -type d ! -perm -500 -prune -print -o ! -type d ! -name .DS_Store -print | sed 's|^\./||' | LC_ALL=C sort)
}

# few <한 줄에 하나씩 적힌 이름들> — 보여 줄 앞의 셋과 나머지의 수
few() {
  local -a names
  names=("${(@f)1}")
  print -r -- "${(j:, :)names[1,3]}${names[4]:+ 외 $(( $#names - 3 ))개}"
}

# _clear_made <프로그램 폴더> — 설치와 빌드가 만든 것을 지운다
_clear_made() {
  local f
  for f in $SCRIBE_MADE; do
    if _inside "$1" "$f"; then rm -rf -- "${1:?}/${f:?}" || true; fi
  done
}

# _clear <프로그램 폴더> <users_files가 알린 것> — 이 도구가 놓은 것을 지우고, 비게 된 폴더를 안쪽부터 지운다. 사용자가 넣은 것이 든 폴더는 남는다.
# 사용자가 만든 폴더는 파일이 하나라도 들었으면 안의 빈 폴더까지 그대로 둔다(git 저장소는 빈 refs 폴더가 없어지면 깨진다).
# 목록은 파일 가운데 맨 나중에 지운다: 도중에 끊겨도 무엇이 이 도구의 것이었는지 남는다.
_clear() {
  local dir="${1%/}" f d
  local -a files rest
  local -aU ours whole
  files=("${(@f)$(_placed "$dir")}")
  _clear_made "$dir"
  for f in $files; do
    if [[ ! -d "$dir/$f" || -L "$dir/$f" ]]; then rm -f -- "${dir:?}/${f:?}" || true; fi   # 하나를 지우지 못해도 나머지는 지운다
    d="${f:h}"
    while [[ "$d" != . ]]; do ours+=("$d"); d="${d:h}"; done
  done
  for f in ${(f)2}; do
    while [[ "${f:h}" != [./] ]] && (( ! ${ours[(Ie)${f:h}]} )); do f="${f:h}"; done   # 「/」: 줄바꿈이 든 이름의 뒷부분
    whole+=("$dir/$f")
  done
  for f in "${dir:?}"/**/*(DN/od) "$dir"; do
    for d in $whole; do
      if [[ "$f/" == "$d/"* ]]; then continue 2; fi
    done
    rest=("$f"/*(DN:t))
    rest=(${rest:#.DS_Store})
    if (( ! $#rest )); then rm -f -- "${f:?}/.DS_Store" && rmdir -- "$f" || true; fi
  done
}

# remove_install <프로그램 폴더> <앱 폴더> [all] — 이 도구가 깐 것만 지운다. all이면 이 PC의 설정까지.
# 사용자의 것(데이터 폴더, 녹화, 회의 보관함, 모델)은 지우지 않는다. 프로그램 폴더 안에 넣어 둔 것도 그렇다.
remove_install() {
  local dir="${1%/}" apps="${2%/}" all="${3:-}" app note cache mine
  if [[ -z "$dir" || "$dir" == "$HOME" ]] || ! _is_program "$dir"; then
    print -u2 -- "이 도구의 프로그램 폴더가 아닙니다: ${dir:-/}  — 아무것도 지우지 않았습니다."
    return 1
  fi
  cache="$(cache_of "$dir")" || cache=""   # 쪽지를 지우기 전에 묻는다
  app="$apps/$SCRIBE_APP"
  if [[ -e "$app" ]]; then
    if [[ "$(app_id "$app")" == "$SCRIBE_APP_ID" ]]; then
      rm -rf -- "$app"
      print -- "지움: $app"
    else
      print -- "그대로 둠(다른 앱): $app"
    fi
  fi
  note="$(config_dir)/program-path"
  if [[ -f "$note" && "$(cat "$note")" == "$dir" ]]; then   # 다른 설치를 가리키는 쪽지는 둔다
    rm -f -- "$note"
    print -- "지움: $note"
  fi
  if [[ -n "$cache" ]]; then
    rm -rf -- "$cache"
    print -- "지움: $cache"
  fi
  note="$(config_dir)/app-dir"
  if [[ -f "$note" && "$(cat "$note")" == "$apps" ]]; then
    rm -f -- "$note"
  fi
  if [[ -e "$dir/.git" ]]; then
    print -- "그대로 둠(git으로 받은 폴더. 필요 없으면 직접 지우세요): $dir"
  elif [[ ! -f "$dir/MANIFEST" ]]; then   # 목록이 없으면 무엇이 사용자의 것인지 알 수 없다
    _clear_made "$dir"
    print -r -- "지움: $dir 안의 설치가 만든 것(.venv, .tools, 실행 파일)"
    print -r -- "그대로 둠(묶음의 목록이 없는 소스 폴더. 필요 없으면 직접 지우세요): $dir"
  else
    mine="$(users_files "$dir")"
    _clear "$dir" "$mine"
    if [[ ! -e "$dir" ]]; then
      print -r -- "지움: $dir"
    elif [[ -n "$mine" ]]; then
      print -r -- "지움: $dir 안의 프로그램 파일"
      print -r -- "직접 넣은 파일이 있어 폴더를 남겼습니다: $dir  ($(few "$mine"))"
      print -- "  그 자리에 다시 설치하려면 먼저 그 파일들을 다른 곳으로 옮기세요."
    else
      print -u2 -r -- "모두 지우지는 못했습니다. 남은 것은 직접 지우세요: $dir"
    fi
  fi
  if [[ "$all" == "all" && -d "$(config_dir)" ]]; then
    rm -rf -- "$(config_dir)"
    print -- "지움: $(config_dir)"
  fi
}
