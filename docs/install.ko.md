# 설치, 업데이트, 제거 (Mac)

[English](install.md) · **한국어**

Windows는 [install-windows.md](install-windows.ko.md).

Apple 개발자 서명 없이 배포한다.

## 한 줄 설치

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

필요한 것: Apple Silicon Mac, macOS 15 이상. 미리 깔아 둘 것은 없다(Python, Xcode, Homebrew 모두 없어도 된다).

하는 일(차례대로):

1. 릴리스의 묶음(`local-meeting-scribe-mac-arm64.tar.gz`, 약 1.1MB)을 받아 확인 값(sha256)을 견준다. 확인 값을 받지 못하거나 다르면 설치하지 않는다.
2. 프로그램 폴더에 푼다. 녹화 도구와 앱은 미리 만들어져 있어 컴파일러가 필요 없다.
3. Python 환경을 만든다. 이 Mac에 Apple Silicon용 Python 3.12~3.14가 있으면 그것을 쓴다. 없으면 정해 둔 판의 [uv](https://docs.astral.sh/uv/)와 Python을 프로그램 폴더 안에 받는다(`.tools`, 합쳐서 약 105MB. 제거하면 같이 지워진다). PATH와 셸 설정은 건드리지 않는다. 홈 폴더에 생기는 것은 [무엇이 어디에 놓이나](#무엇이-어디에-놓이나)에 적었다.
4. 고정된 판의 패키지를 설치한다(`requirements-mac.txt`, `--no-deps`).
5. 모델 셋을 받는다: 받아쓰기(약 3.1GB), 화자 구분(26.5MB), 말소리 찾기(2.2MB). 이미 있으면 건너뛴다.
6. 앱을 `~/Applications`에 두고 연다.

관리자 암호를 묻지 않고, 사용자 폴더 밖에는 아무것도 두지 않는다.

확인 값은 받다가 깨진 파일을 알아낸다. 누가 만들었는지를 증명하지는 않는다. 릴리스에는 서명이 없다.

### 사양

| | 최소 | 권장 |
|---|---|---|
| Mac | Apple Silicon, macOS 15 | 〃 |
| 메모리 | 8GB (다른 앱을 닫고) | 16GB |
| 디스크 | 빈 공간 약 5GB | 〃 + 녹화를 둘 자리 |

- 받아쓰기가 쓰는 메모리(24GB Mac에서 잼): 2분 30초짜리에서 최고 4.7GB, 세 시간짜리(PC 소리와 마이크, 두 트랙)에서 최고 7.8GB. 받아쓰는 동안 더 늘지는 않는다.
  **8GB Mac에서는 재지 않았다.** 긴 회의에서는 디스크를 메모리처럼 쓰게 되어 느려질 수 있다.
- 회의록을 로컬 LLM으로 쓰면 메모리가 더 든다([local-llm.md](local-llm.ko.md)). 녹화만 하는 데는 이만큼 필요 없다.

### 옵션

옵션은 `bash -s --` 뒤에 붙인다. 환경 변수는 `bash` 앞에 둔다.

```
curl -fsSL <주소> | bash -s -- --no-models          # 모델은 처음 받아쓸 때 받는다
curl -fsSL <주소> | SCRIBE_DIR=~/tools/scribe bash   # 프로그램을 다른 폴더에
```

| 옵션 / 환경 변수 | 뜻 |
|---|---|
| `--no-models` | 모델을 지금 받지 않는다 |
| `--no-open` | 끝에 앱을 열지 않는다 |
| `SCRIBE_DIR` | 프로그램 폴더 (기본 `~/.local/share/local-meeting-scribe`) |
| `SCRIBE_APP_DIR` | 앱을 둘 폴더 (기본 `~/Applications`) |
| `SCRIBE_PACKAGE` | 설치할 묶음의 주소나 경로 (기본: 최신 릴리스) |
| `SCRIBE_NO_UV=1` | Python이 없어도 받아 오지 않고 멈춘다 |
| `PYTHON` | 쓸 Python (3.12~3.14, Apple Silicon용) |

## 받아서 더블클릭 (DMG)

터미널을 쓰지 않는 길이다. `Meeting-Scribe-mac-arm64.dmg`에는 앱만 들어 있다(약 0.3MB). 프로그램과 모델은 앱이 처음 열릴 때 받는다.

1. DMG를 열고 창 안의 앱을 더블클릭한다. 창에 순서가 그림으로 나와 있다.
2. macOS가 한 번 막는다. 서명 없는 앱을 브라우저로 받았기 때문이다. 「완료」 → 디스크 이미지 창의 「Open Security Settings」를 더블클릭 → 「열기」(시스템 설정 → 개인정보 보호 및 보안이 열린다) → 맨 아래 「보안」의 「그래도 열기」 → 한 번 더 「그래도 열기」 → 로그인 암호. 단추는 macOS가 앱을 막은 뒤에만 나오고 한 시간쯤만 보인다.
3. 앱이 **설치 화면**을 띄운다. 「설치 시작」은 앱 안의 `get.sh`(한 줄 설치와 같은 파일)를 돌리고, 단계와 내려받기 진행률을 보여 준다. 실패하면 까닭과 「다시 시도」가 나온다. 도중에 끝내도 받은 것은 남아, 다음에 이어서 한다.
4. 끝나면 「녹화 준비」 화면이 권한을 차례로 안내한다.

앱은 DMG 안에서 일하지 않는다: macOS의 권한은 앱이 놓인 자리에 묶이므로, 설치가 `~/Applications`에 놓은 앱으로 넘어간다. 그 뒤에는 DMG를 꺼내고 지워도 된다. 앱을 `/Applications`로 직접 끌어다 놓고 거기서 열어도 된다. 그러면 앱은 놓은 자리에 그대로 있다.

## 무엇이 어디에 놓이나

| 무엇 | 어디 | 제거할 때 |
|---|---|---|
| 프로그램(소스, `.venv`, 실행 파일, `.tools`) | `~/.local/share/local-meeting-scribe` | 지운다. 그 안에 직접 넣은 파일은 남긴다 |
| 앱 | `~/Applications/Meeting Scribe.app`, 또는 DMG에서 끌어다 놓은 자리(보통 `/Applications`) | 지운다 |
| 앱에 프로그램의 자리를 알려 주는 쪽지 | `~/.config/local-meeting-scribe/program-path`, `app-dir` | 지운다 |
| 이 PC의 설정 | `~/.config/local-meeting-scribe/machine.toml` | `--all`일 때만 지운다 |
| 앱의 캐시(듣기용 소리 사본, 번역) | `~/Library/Caches/local-meeting-scribe` | 지운다 |
| 저장한 API 키 | 키체인의 `local-meeting-scribe` | 두고, 어디 있는지 알려 준다. 제거하기 전에 설정에서 그 서비스의 연결을 끊으면 지워진다 |
| 내 데이터(용어 마스터, 목소리) | 기본 `~/meeting-scribe-data`. 설정에서 바꾼다 | 두고, 어디 있는지 알려 준다 |
| 녹화와 결과 | 기본 `~/Movies/meeting-scribe`. 설정에서 바꾼다 | 두고, 어디 있는지 알려 준다 |
| 모델 | `~/.cache/huggingface/hub` (다른 도구와 같이 쓰는 자리) | 두고, 어디 있는지 알려 준다 |
| macOS와 pip이 쓰는 것: 앱의 창 위치, 작은 웹 화면 폴더, 받은 Python 패키지의 캐시 | `~/Library/Preferences/io.github.local-meeting-scribe.app.plist`, `~/Library/WebKit/io.github.local-meeting-scribe.app`, `~/Library/Caches/pip`(다른 도구와 같이 쓰는 자리) | 둔다. 회의 내용은 들어 있지 않다 |

지금 위치는 `<프로그램 폴더>/scribe.sh locations`로 본다.

## 업데이트

앱에서: 옆 칸 맨 아래의 「업데이트 확인」, 「녹화 준비」 화면 맨 아래의 「업데이트…」, 또는 앱 메뉴의 「업데이트…」. 앱이 다시 열리면서 업데이트 화면을 띄우고, 먼저 GitHub에 최신 판을 묻는다.

- 새 판이 있으면 판 번호와 「업데이트 시작」을 보인다. 누르기 전에는 아무것도 받지 않는다.
- 이미 최신이면 그렇다고 알리고 「다시 설치」를 보인다. 프로그램이 이상할 때 쓴다.
- 확인하지 못하면(인터넷이 안 되는 때 등) 설치하지 않는다. 「GitHub에서 확인」이 릴리스 페이지를 연다.
- 녹화 중에는 하지 않는다.

터미널에서: 설치할 때 쓴 한 줄을 다시 실행한다. 앱이 켜져 있으면 먼저 끝내라고 알려 준다. 새 판의 DMG를 열어도 업데이트 화면이 나온다.

- 설정, 데이터, 녹화, 모델, Python 환경은 그대로 둔다. 새 판에서 없어진 프로그램 파일만 지운다.
- **앱의 실행 파일은 그 소스가 바뀐 판에서만 바꾼다.** 앱에는 임시 서명만 있어서, 실행 파일이 바뀌면 macOS가 다른 앱으로 보고 녹화 권한을 잊을 수 있다. 바뀌었으면 설치가 알려 준다. 그 뒤 녹화가 안 되면 시스템 설정 → 개인정보 보호 및 보안 → 「화면 및 시스템 오디오 녹음」에서 Meeting Scribe를 지우고(−) 「녹화 준비」 화면에서 다시 허용한다.
- 소스에서 설치했으면(프로그램 폴더가 git 저장소) 그 폴더에서 `git pull` 뒤 `./install.sh`로 업데이트한다. 앱의 업데이트 화면은 그 `install.sh`만 다시 돌린다. 설치 한 줄은 쓰지 않는다: 한 벌을 더 깔거나 멈춘다.
- 지금 판은 옆 칸 맨 아래에 보이고, `<프로그램 폴더>/scribe.sh version`으로도 본다.

## 제거

```
~/.local/share/local-meeting-scribe/uninstall.sh          # 프로그램, 앱, 쪽지, 캐시
~/.local/share/local-meeting-scribe/uninstall.sh --all    # 이 PC의 설정까지
```

앱을 먼저 끝낸다(Cmd-Q 또는 메뉴 막대. 창만 닫으면 앱은 켜져 있다). 묻고 나서 지운다(`--yes`면 묻지 않는다). 프로그램 폴더에서는 설치가 놓은 것만 지운다: 그 안에 직접 넣은 파일(예: 거기에 둔 녹화 폴더)이 있으면 그 파일과 폴더를 남기고 어디인지 알려 준다. 내 데이터, 녹화, 모델, API 키는 두고 어디 있는지 알려 준다. 직접 지울 것: API 키(「키체인 접근」 앱에서 `local-meeting-scribe`를 찾는다), macOS 권한 목록의 항목, 따로 깐 Ollama.

## 직접 받아 설치

한 줄 설치가 안 되면 릴리스 페이지에서 `local-meeting-scribe-mac-arm64.tar.gz`를 받아 아래 세 줄을 실행한다.

```
mkdir -p ~/Downloads/meeting-scribe
tar -xzf ~/Downloads/local-meeting-scribe-mac-arm64.tar.gz -C ~/Downloads/meeting-scribe
zsh ~/Downloads/meeting-scribe/tools/setup.sh
```

끝나면 `~/Downloads/meeting-scribe`는 지워도 된다.

macOS는 브라우저로 받은 파일에 표시를 붙이고, 표시가 있는 서명 없는 실행 파일을 막는다. 설치는 그 표시를 지우거나 막힌 앱을 대신 열지 않는다. 끝날 때 알려 주고 지우는 명령을 보여 준다. 받은 것을 믿는다면 그 명령을 실행한 뒤 앱을 연다.

```
xattr -dr com.apple.quarantine ~/.local/share/local-meeting-scribe ~/Applications/"Meeting Scribe.app"
```

한 줄 설치는 같은 묶음을 `curl`로 받으므로 이 표시가 붙지 않는다.

## 소스에서 설치

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh [--no-models] [--open]
```

녹화 도구와 앱을 이 Mac에서 만들므로 Xcode 명령줄 도구가 필요하다(`xcode-select --install`). 프로그램 폴더는 받은 폴더 그대로다. 업데이트는 `git pull` 뒤 `./install.sh`. 폴더를 옮겼으면 옮긴 곳에서 `./install.sh`를 다시 실행한다.

## 문제 해결

| 증상 | 할 일 |
|---|---|
| 앱이 설치 화면을 다시 띄운다 | 프로그램 폴더를 옮겼거나 지웠거나, 설치가 도중에 끊긴 경우다. 「설치 시작」을 누른다. 받은 것은 이어서 쓴다 |
| macOS가 앱을 열 수 없다거나 확인할 수 없다고 한다 | 브라우저로 받은 서명 없는 앱이라서다. 「완료」 → 시스템 설정 → 개인정보 보호 및 보안(디스크 이미지의 「Open Security Settings」 바로가기가 이 화면을 연다) → 「보안」의 「그래도 열기」. 단추가 없으면 앱을 한 번 더 열어 본 뒤 다시 본다 |
| macOS가 앱이 손상되었다고 한다 | 받다가 깨졌거나 앱 안의 파일이 바뀐 것이다. DMG를 다시 받는다(`.sha256`으로 확인할 수 있다). tar.gz로 깔았으면 위의 `xattr` 명령을 쓴다 |
| 설치 화면이 「설치를 끝내지 못했습니다」 | 까닭과 「자세히」를 본다. 대개 네트워크다. 「다시 시도」는 받은 것을 이어서 쓴다 |
| 「Meeting Scribe의 서버가 멈췄습니다」라고 하고 앱이 끝난다 | 앱을 다시 연다. 열 때마다 그러면 그 알림의 「업데이트 · 다시 설치…」를 누른다. 회의와 설정은 남는다 |
| 한 달쯤마다 macOS가 화면과 오디오 접근을 다시 묻는다 | macOS 15부터 화면을 녹화하는 모든 앱에 묻는다. 계속 허용하는 쪽을 고른다. 앱이 막을 수 없다 |
| 권한 목록에 Meeting Scribe가 없다 | 「녹화 준비」 → 「Finder에서 앱 보기」. 목록 아래의 `+`로 더하거나 끌어다 놓는다 |
| 목록에는 켜져 있는데 「안 됨」 | 목록에서 지우고(−) 다시 켠 뒤 앱을 끝냈다가 다시 연다 |
| Python 3.12~3.14가 필요하다고 한다 | `SCRIBE_NO_UV=1`을 빼고 다시 실행하거나, Python 3.12~3.14를 깔고 `PYTHON=<경로>`를 준다 |
| 모델을 받다가 끊겼다 | `<프로그램 폴더>/scribe.sh models`가 없는 것만 받는다 |
| 녹화 도구가 없다고 나온다 | 묶음으로 설치했으면 다시 설치한다. 소스에서 설치했으면 `xcode-select --install` 뒤 `./install.sh` |
