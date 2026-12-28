# 설치, 업데이트, 제거 (Windows)

[English](install-windows.md) · **한국어**

Mac은 [install.md](install.ko.md).

코드 서명 없이 배포한다.

## 한 줄 설치

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

하는 일(차례대로):

1. PC를 확인한다: 64비트인지, Windows의 판, 앱이 이미 켜져 있지 않은지.
2. 프로그램 묶음(`local-meeting-scribe-win-x64.zip`)과 `.sha256`을 받아 확인 값을 견준다.
3. Python을 받는다: python.org가 서명한 고정된 판(약 15MB). 확인 값과 서명을 보고 프로그램 폴더 안에 둔다.
   **PC에 깔린 Python은 찾지도 실행하지도 않는다.**
4. 여섯 단계로 설치한다: 프로그램 → Python 환경 → 패키지(1.4GB를 받아 2.2GB로 풀린다) → 앱 창에 쓰는 파일(WebView2) → 모델(약 3.1GB) → 바로 가기. 끝나면 앱을 연다.

관리자 권한을 쓰지 않는다. 레지스트리, PATH, PowerShell 실행 정책, 보안 설정(Smart App Control, Defender)을 건드리지 않는다. 사용자 폴더 밖에는 아무것도 두지 않는다.

- 확인 값은 받다가 깨진 파일을 알아낸다. 누가 만들었는지를 증명하지는 않는다. 릴리스에는 서명이 없다.
- 묶음은 릴리스 태그의 파일에서 테스트, Mac의 것, 개발용 도구를 빼고 파일 목록(`MANIFEST`)을 더한 것이다. `.exe`와 `.dll`은 들어 있지 않다. 저장소를 받아 그 태그에서 `python tools\win\make_release.py --out <폴더>`를 돌리면 같은 zip이 나오므로 `.sha256`과 견줄 수 있다.

### 사양

| | 최소 | 권장 |
|---|---|---|
| Windows | 10(1809, 빌드 17763) 이상, 64비트(x64) | 11 |
| 메모리 | 8GB (다른 프로그램을 닫고) | 16GB |
| 그래픽 카드 | 없어도 된다. 없으면 CPU로 받아쓴다(훨씬 느리다) | NVIDIA, 그래픽 메모리 6GB 이상 |
| 디스크 | 빈 공간 약 10GB | 〃 + 녹화를 둘 자리 |

- 받아쓰기가 쓰는 메모리(잰 값): GPU 없이 2분짜리에서 최고 3.2GB, 세 시간짜리에서 최고 4.2GB. GPU로는 메모리 3.1GB, 그래픽 메모리 약 4GB.
- GPU 없이 걸리는 시간(요즘 나온 데스크톱 CPU, 스레드 4개에서 잼): 2분 18초짜리가 45~55초. 모델을 올리는 시간까지다.
  노트북(Intel Core i7-1360P, 메모리 16GB, 전원 연결)에서는 77분 회의 하나가 회의 길이의 절반쯤 걸렸다. 메모리는 절반쯤 진행할 때까지만 보았고, 그때까지 최고 5.2GB였다.
  **재지 않은 것:** 이보다 느린 저전력 CPU, 배터리로 돌릴 때, 메모리가 8GB인 PC, 그래픽 메모리가 4GB인 NVIDIA 카드. 느린 CPU에서는 회의 길이보다 오래 걸릴 수 있다.
- Intel과 AMD의 내장 그래픽은 받아쓰기에 쓰지 않는다.
- 회의록을 로컬 LLM으로 쓰면 메모리가 더 든다([local-llm.md](local-llm.ko.md)). 녹화만 하는 데는 이만큼 필요 없다.

미리 깔아 둘 것은 보통 없다. Microsoft Visual C++ 재배포 가능 패키지(x64)가 없으면 설치가 시작하기 전에 멈추고 받을 곳을 알려 준다. [문제 해결](#문제-해결)을 본다.

### 옵션

`irm … | iex`에는 인자를 줄 수 없어서 환경 변수로 준다. 같은 PowerShell 창에서 먼저 넣는다.

```
$env:SCRIBE_ARGS = "--no-models --no-open --desktop"
```

| 옵션 | 뜻 |
|---|---|
| `--no-models` | 모델을 지금 받지 않는다. 나중에 `scribe.cmd models`, 또는 「녹화 준비」 화면 |
| `--no-open` | 끝에 앱을 열지 않는다 |
| `--desktop` | 바탕 화면에도 바로 가기를 만든다 |

| 환경 변수 | 뜻 |
|---|---|
| `SCRIBE_DIR` | 프로그램 폴더(기본 `%LOCALAPPDATA%\local-meeting-scribe`). 비었거나 이 프로그램이 깔린 폴더여야 한다 |
| `SCRIBE_PACKAGE` | 받지 않고 이 zip을 쓴다(옆에 `.sha256`이 있어야 한다) |
| `SCRIBE_PYTHON_PACKAGE` | Python을 받지 않고 이 파일(고정된 판의 `.nupkg`)을 쓴다. 확인 값과 서명은 똑같이 본다 |

## 무엇이 어디에 놓이나

| 무엇 | 어디 | 제거할 때 |
|---|---|---|
| 프로그램(소스, `.venv`, `.tools`의 Python과 WebView2 파일, 앱의 캐시) | `%LOCALAPPDATA%\local-meeting-scribe` | 지운다. 그 안에 직접 넣은 파일은 남긴다 |
| 시작 메뉴 바로 가기 | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Meeting Scribe.lnk` (`--desktop`이면 바탕 화면에도) | 지운다 |
| 설치가 남기는 쪽지 | `%APPDATA%\local-meeting-scribe\install.json` | 지운다 |
| 이 PC의 설정 | `%APPDATA%\local-meeting-scribe\machine.toml` | `--all`일 때만 지운다 |
| 저장한 API 키 | Windows 자격 증명 관리자의 `local-meeting-scribe` | 둔다. 제거하기 전에 설정에서 그 서비스의 연결을 끊는다 |
| 내 데이터(용어 마스터, 목소리) | 기본 `%USERPROFILE%\meeting-scribe-data`. 설정에서 바꾼다 | 두고, 어디 있는지 알려 준다 |
| 녹화와 결과 | 기본 `%USERPROFILE%\Videos\meeting-scribe`. 설정에서 바꾼다 | 두고, 어디 있는지 알려 준다 |
| 모델 | `%USERPROFILE%\.cache\huggingface\hub` (다른 도구와 같이 쓰는 자리) | 두고, 어디 있는지 알려 준다 |

지금 위치는 `<프로그램 폴더>\scribe.cmd locations`로 본다.

## 앱 열기

시작 메뉴 → 「Meeting Scribe」. 창을 닫아도 앱은 시계 옆 알림 영역에 남아 녹화를 이어 간다. 끝내려면 아이콘을 오른쪽 클릭 → 「끝내기」.

- 앱 창을 띄울 수 없는 PC(WebView2가 없거나 회사 정책이 PowerShell을 막은 PC)에서는 알림 영역 아이콘과 브라우저 탭으로 열린다.
- 명령줄: 프로그램 폴더의 `scribe.cmd`, `transcribe.cmd`, `record.cmd`, `diarize.cmd`. Mac의 `*.sh`와 같은 명령이다.

## 업데이트

옆 칸 맨 아래의 「업데이트 확인」, 또는 「녹화 준비」 화면 맨 아래의 「업데이트…」. 아무것도 받기 전에 새 판이 있는지 작은 창에서 알려 준다.

- 새 판이 있으면 「업데이트 시작」. 앱이 끝나고, PowerShell 창이 같은 설치를 돌린 뒤 앱을 다시 연다.
- 이미 최신이면 그렇다고 알리고 앱은 켜진 채로 둔다. 프로그램이 이상하면 「다시 설치」로 같은 판을 다시 깐다.
- 확인하지 못하면 「GitHub에서 확인」이 릴리스 페이지를 연다. 설치하지는 않는다.
- 녹화 중에는 하지 않는다. 받아쓰기나 회의록을 만드는 중이면 업데이트가 그 일을 멈춘다.

PowerShell에서: 설치할 때 쓴 한 줄을 다시 실행한다. 앱이 켜져 있으면 먼저 끝내라고 알려 준다.

- 설정, 데이터, 녹화, 모델은 그대로 둔다. 새 판에서 없어진 프로그램 파일만 지운다.
- Python과 패키지는 고정된 판이 바뀌었을 때만 다시 받는다.
- 프로그램 폴더가 git 저장소면 덮어쓰지 않고 멈춘다. `git pull`을 쓴다.
- 지금 판은 옆 칸 맨 아래에 보이고, `<프로그램 폴더>\scribe.cmd version`으로도 본다.

## 제거

PowerShell에서:

```powershell
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"          # 프로그램, 바로 가기, 쪽지
& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd" --all    # 이 PC의 설정까지
```

묻고 나서 지운다(`--yes`면 묻지 않는다). 먼저 앱을 끝낸다. 프로그램 폴더에서는 설치가 놓은 것만 지운다: 그 안에 직접 넣은 파일(예: 거기에 둔 녹화 폴더)이 있으면 그 파일과 폴더를 남기고 어디인지 알려 준다. 내 데이터, 녹화, 모델은 두고 어디 있는지 알려 준다. 직접 지울 것: API 키(위의 표), 따로 깐 Ollama.

## 문제 해결

- **Windows의 보안 기능이 파일을 막았다.** Smart App Control이나 회사 정책이 패키지 안의 파일을 막은 것이다. 처음 보는 파일을 한 번 막았다가 허용하는 일이 있어서 설치는 세 번까지 해 본다. 그래도 막히면 어느 패키지인지 알리고 멈춘다. 보안 설정을 끄거나 바꾸지 않는다.
- **zip을 직접 풀었는데 켜지지 않는다.** 이 zip은 설치가 받아 가는 묶음이라, 풀기만 해서는 설치되지 않는다. 한 줄 설치를 실행한다.
- **Windows가 `.cmd` 파일을 열지 묻는다.** Windows는 브라우저로 받은 zip에서 나온 파일에 표시를 붙인다. 설치는 그 표시를 지우지 않고 알려만 준다.
- **실행하기 전에 스크립트를 읽고 싶다.** `irm <위 주소> -OutFile get.ps1`로 받아 읽은 뒤 `iex (Get-Content -Raw get.ps1)`을 실행한다. (`.\get.ps1`은 실행 정책이 막는 PC가 있다. 글자로 넘기면 정책을 바꾸지 않고 돈다.)
- **Microsoft Visual C++ 재배포 가능 패키지(x64)가 없다.** 받아쓰기 패키지가 쓰는 Microsoft의 런타임이다. 이미 있는 PC가 많지만 새 PC에는 없을 수 있다. <https://aka.ms/vc14/vc_redist.x64.exe>(Microsoft의 고정 주소)에서 받아 설치한 뒤 설치를 다시 실행한다. 관리자 권한이 필요해서 이 설치가 대신 깔지 않는다.
- **앱이 열리지 않는다.** 까닭을 알리는 창에서 「예」를 누르면 최신 판을 다시 설치한다. 그 창도 나오지 않으면 설치할 때 쓴 한 줄을 다시 실행한다. 회의 자료와 설정은 그대로다.
- **받아쓰기가 느리다.** NVIDIA 카드가 없으면 CPU로 받아쓴다. 시작할 때 알려 준다.
- **녹화가 안 된다.** `<프로그램 폴더>\record.cmd --check`를 실행한다. 차례로 안내받으려면 `record.cmd --setup`.
