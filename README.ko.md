# local-meeting-scribe

[English](README.md) · **한국어** · [日本語](README.ja.md) · [中文](README.zh-CN.md)

회의를 녹화(소리만, 또는 화면+소리)하고 받아쓰기, 화자별로 나눈 받아쓰기, 회의록을 만든다. Mac(Apple Silicon)과 Windows(64비트)에서 동작한다.

- **어느 회의 도구에서나 쓴다.** PC에서 나는 소리와 내 마이크를 따로 담으므로 주최자가 아니어도 된다.
- **기본은 로컬이다.** 녹화, 받아쓰기, 화자 구분은 이 PC에서 처리한다. 회의록은 고른 모델이 쓴다. 로컬 LLM이 아닌 외부 AI를 사용하면 회의 내용이 해당 서버를 거친다.
- **한국어, 일본어, 영어를 받아쓴다.** Whisper가 틀리기 쉬운 이름과 전문 용어는 용어 마스터(용어 목록)로 잡는다.
- **시각이 붙은 회의록.** 결정 사항, 할 일, 미해결 사항마다 녹음의 그 대목으로 가는 시각이 붙는다.
- 이미 있는 녹화(mp4, mov, m4a, wav …)도 그대로 받아쓴다.

## 설치

보통은 미리 깔아 둘 것이 없다. 설치는 PC에 깔린 Python을 바꾸지 않고, 관리자 권한을 묻지 않는다. (새 Windows PC에는 Microsoft의 Visual C++ 런타임이 없을 수 있다. 그때는 설치가 멈추고 받을 곳을 알려 준다.)

| | Mac | Windows |
|---|---|---|
| 시스템 | Apple Silicon, macOS 15 이상 | Windows 10(1809) 이상, 64비트(x64) |
| 메모리 | 최소 8GB(긴 회의에서는 다른 앱을 닫는다), 권장 16GB | 같다 |
| 그래픽 | 따로 필요 없다 | 그래픽 메모리 6GB 이상인 NVIDIA 카드를 권장한다. 없어도 되지만 훨씬 느리다 |
| 디스크 | 빈 공간 약 5GB | 빈 공간 약 10GB(약 4.5GB를 받는다) |
| 방법 | [dmg 더블클릭, 또는 터미널 한 줄](#mac) | [PowerShell 한 줄](#windows) |

Intel·AMD의 내장 그래픽은 받아쓰기에 쓰지 않고 CPU로 처리한다. 녹화만 하는 데는 이만큼 필요 없고, 회의록을 로컬 모델로 쓰면 더 든다. 자세한 것: [Mac](docs/install.ko.md#사양), [Windows](docs/install-windows.ko.md#사양).

공식 파일은 이 저장소의 [릴리스 페이지](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)와 아래의 설치 한 줄로만 받는다.

### Mac

길이 둘 있고, 어느 쪽으로 해도 같은 것이 설치된다.

#### 받아서 더블클릭

1. [릴리스 페이지](https://github.com/Jihun-s/local-meeting-scribe/releases/latest)에서 `Meeting-Scribe-mac-arm64.dmg`를 받아 연다.
2. 열린 창에서 「Meeting Scribe」를 더블클릭한다. (창에 이 순서가 그림으로 나와 있다.)
3. **처음 한 번은 macOS가 막는다.** Apple의 유료 개발자 서명을 받지 않은 앱이라서다. 「완료」를 누른 뒤
   디스크 이미지 창의 **「Open Security Settings」**를 더블클릭하고 「열기」(시스템 설정 → 개인정보 보호 및 보안이 열린다) → 맨 아래 「보안」의 **「그래도 열기」** → 한 번 더 「그래도 열기」 → Mac 로그인 암호.
   (이 단추는 macOS가 앱을 막은 뒤에만 나오고 한 시간쯤만 보인다. 안 보이면 앱을 한 번 더 더블클릭한다.)
4. 앱이 열리면 「설치 시작」을 누른다. 프로그램과 받아쓰기 모델(약 3.5GB)을 받고, 앱을 사용자 폴더의 응용 프로그램(`~/Applications`)에 둔 뒤 거기서 다시 열어 녹화 권한을 차례로 안내한다. 그 뒤에는 디스크 이미지를 꺼내고 지워도 된다.
   이전 버전이 깔려 있으면 단추가 「업데이트 시작」이다. 회의 자료, 설정, 받은 모델은 그대로 둔다.

#### 터미널 한 줄 (macOS의 경고가 없다)

터미널(응용 프로그램 → 유틸리티 → 터미널)을 열고 아래 한 줄을 붙여 넣는다.

```
curl -fsSL https://raw.githubusercontent.com/Jihun-s/local-meeting-scribe/main/get.sh | bash
```

- 프로그램은 `~/.local/share/local-meeting-scribe`에, 앱은 `~/Applications/Meeting Scribe.app`에 놓인다.
- 받아쓰기 모델(약 3.1GB)까지 받으므로 처음에는 내려받는 시간만큼 걸린다.
- 끝나면 앱이 열린다. 다음부터는 Spotlight나 홈 폴더의 「응용 프로그램」 폴더(`~/Applications`)에서 「Meeting Scribe」를 찾는다.

### Windows

시작 메뉴에서 PowerShell을 열고 아래 한 줄을 붙여 넣는다.

```
powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
```

- 레지스트리, PATH, 보안 설정을 건드리지 않는다. 끝나면 앱이 열린다. 다음부터는 시작 메뉴에서 「Meeting Scribe」를 연다.
- 처음에는 약 4.5GB를 받는다(패키지 1.4GB, 모델 3.1GB).

### 처음 열면

「녹화 준비」 화면이 뜬다.

- **Mac**: macOS는 화면이나 소리를 녹음하는 앱을 사용자가 직접 켜게 한다. 화면이 한 번 차례로 안내한다.

  1. **화면 및 시스템 오디오 녹음**: 「켜러 가기」를 누르고, macOS가 물으면 「시스템 설정 열기」를 골라 목록에서 Meeting Scribe를 켠다. (소리만 녹음할 때도 필요하다. 이 권한으로 PC의 소리를 받는다.)
  2. **마이크**: 「허용 요청」. 내 목소리를 따로 담는다. 건너뛰어도 된다.
  3. **시험 녹음 5초**: 소리가 실제로 담겼는지 알려 준다.

- **Windows**: 따로 켤 것은 없다. 마이크가 Windows 설정에서 막혀 있으면 화면이 알려 주고 그 설정 화면을 연다.

이미 있는 파일만 받아쓸 거라면 권한이 필요 없다. 「파일 가져오기…」를 쓴다.

회의록에는 언어 모델이 필요하다(받아쓰기와 화자 구분에는 필요 없다). 앱의 설정 → 「모델 연결」에서 아래 가운데 하나를 고른다. 이미 쓰고 있는 것이 있으면 그것을 고르면 된다.

| 고르는 것 | 준비할 것 |
|---|---|
| **Ollama (권장)** | [Ollama](https://ollama.com)를 깔고, 앱에서 권장 모델 **`gemma4:12b`**(약 8GB)를 받는다 |
| Claude, Codex | 이 컴퓨터에 깔려 있고 로그인해 둔 Claude 또는 Codex 명령줄 도구 |
| API 키로 쓰는 서비스 | OpenAI, Claude, Gemini, Grok 가운데 하나의 API 키 |
| OpenAI 호환 서버 | LM Studio, llama.cpp 같은 서버의 주소 |

자세한 것은 [docs/minutes.ko.md](docs/minutes.ko.md).

### 업데이트, 제거

업데이트해도 설정, 데이터, 녹화, 모델은 그대로 둔다. 제거는 프로그램과 앱을 지운다. 데이터, 녹화, 모델은 그대로 두고 어디 있는지 알려 준다.

| | Mac | Windows |
|---|---|---|
| 업데이트 | 앱 왼쪽 맨 아래의 「업데이트 확인」, 또는 설치 한 줄을 다시 실행 | 같다 |
| 제거 | `~/.local/share/local-meeting-scribe/uninstall.sh` | `& "$env:LOCALAPPDATA\local-meeting-scribe\uninstall.cmd"` (PowerShell) |
| 더 자세히 | [docs/install.ko.md](docs/install.ko.md) | [docs/install-windows.ko.md](docs/install-windows.ko.md) |

새 버전이 Mac 앱 자체를 바꾸면 macOS가 녹화 권한을 다시 켜게 할 수 있다. 그때는 설치가 알려 준다.

### 자주 묻는 것

- **네트워크는 언제 쓰나?** 설치할 때, 업데이트를 확인할 때(눌렀을 때), 모델을 받을 때 쓴다. Windows의 앱 창은 Microsoft Edge WebView2를 쓰며, 이것이 업데이트 등으로 Microsoft에 스스로 접속할 수 있다.
  로컬 LLM이 아닌 외부 AI를 사용하면 회의 내용(받아쓴 글자, 화자 이름, 고른 용어 목록)이 해당 서버를 거친다. 음성·영상은 보내지 않는다.
- **OpenAI, Grok처럼 API 키를 쓰는 서비스를 쓸 수 있나?** 된다. 설정에서 「API 키로 쓰는 서비스」를 고르고 OpenAI, Claude, Gemini, Grok 가운데 하나를 골라, 거기서 만든 키를 붙여 넣는다. 키는 이 PC의 비밀번호 보관함에 두고, 요금은 쓴 만큼 그 회사가 청구한다. [docs/minutes.ko.md](docs/minutes.ko.md)
- **스크립트를 실행하기 전에 읽고 싶다.** Mac은 `curl -fsSL <위 주소> -o get.sh`로 받아 읽은 뒤 `bash get.sh`. Windows는 릴리스 페이지의 `get.ps1`을 받아 읽는다.
- **(Mac) 권한 목록에 Meeting Scribe가 없다.** 준비 화면의 「Finder에서 앱 보기」로 앱을 띄운 뒤, 목록 아래의 `+`로 고르거나 목록에 끌어다 놓는다.
- **(Mac) 켜져 있는데도 「안 됨」으로 나온다.** 업데이트로 앱이 바뀐 뒤에 그럴 수 있다. 목록에서 Meeting Scribe를 지우고(−) 다시 켠 뒤 앱을 다시 연다.
- **문제를 찾았다.** 이 저장소에 이슈를 연다. 이슈는 공개되므로 회의 내용이나 키를 붙여 넣지 않는다. 보안 문제는 비공개로 알린다: 저장소의 Security 탭 → 「Report a vulnerability」.

더 보기: [Mac](docs/install.ko.md#문제-해결) · [Windows](docs/install-windows.ko.md#문제-해결).

### 소스에서 설치 (Mac, 개발용)

```
git clone https://github.com/Jihun-s/local-meeting-scribe.git
cd local-meeting-scribe
./install.sh
```

녹화 도구와 앱을 그 Mac에서 만들므로 Xcode 명령줄 도구(`xcode-select --install`)가 필요하다.

## 쓰는 법

**앱에서**: 왼쪽 위의 「소리만 녹음…」 또는 「화면 포함…」을 누른다(창이 좁으면 위 막대의 「새 녹화」. 왼쪽 칸의 나머지는 「메뉴」로 연다). 끝내면 골라 둔 받아쓰기, 화자 구분, 회의록이 이어진다. 지난 회의, 듣기, 화자 이름, 용어 제안, 번역, 설정이 모두 같은 창에 있다. [앱 사용법](docs/app.ko.md)

**명령줄에서**(프로그램 폴더에서. Windows는 같은 이름의 `.cmd`: `record.cmd`, `transcribe.cmd`, `scribe.cmd`):

```
./record.sh --name "주간 회의"                     # 소리만. 화면까지는 --video. Ctrl-C로 끝낸다
./transcribe.sh <녹화 파일> --diarize --minutes --terms <용어 마스터>
./record.sh --then minutes --terms <용어 마스터>     # 녹화부터 회의록까지 한 번에
```

녹화 폴더 안에 회의마다 폴더가 하나씩 달별로 생긴다(`2026-12/<이름>/`). 녹화와 결과가 모두 그 안에 놓인다. 회의 보관함을 정했으면 결과는 보관함 안의 같은 꼴의 폴더에 놓인다. 파일 이름의 끝은 앱의 언어와 상관없이 영어다. [폴더와 파일 이름](docs/app.ko.md#폴더와-파일-이름)

| 파일 | 내용 |
|---|---|
| `<이름>.txt`, `<이름>.srt` | 받아쓰기(줄마다 시각) |
| `<이름>_speakers.txt` | 화자별로 나눈 받아쓰기 |
| `<이름>_minutes.md` | 회의록: 요약, 주제, 결정 사항, 할 일, 미해결 사항 |
| `<이름>_minutes.<언어>.md` | 앱에서 저장한 회의록 번역 |
| `<이름>_term-suggestions.txt` | 모델이 잘못 받아썼다고 본 용어. 받아들이기 전에는 용어 마스터에 넣지 않는다 |

사용법: [앱](docs/app.ko.md) · [녹화](docs/record.ko.md) · [받아쓰기와 용어 마스터](docs/transcribe.ko.md) · [회의록과 모델](docs/minutes.ko.md) · [화자 이름](docs/speakers.ko.md) · [로컬 모델 고르기](docs/local-llm.ko.md)

> 받아쓰기와 회의록은 사람이 확인하지 않은 초안이다. 숫자, 사람 이름, 결정 사항은 녹음으로 확인한다.
>
> **녹음한다는 것을 참석자에게 알린다.** 이 프로그램은 상대에게 알리지 않는다. 녹음해도 되는지, 누구의 동의가 필요한지는 나라와 조직의 규정에 따라 다르다.

## 언어

- 앱의 화면: 한국어, 영어, 일본어, 중국어(간체). 시스템 언어로 열리고(넷에 없으면 영어), 오른쪽 위의 상자에서 바꾸면 그 선택을 기억한다.
- 아직 한국어뿐인 것: 설치와 제거 프로그램, 메뉴 막대·알림 영역의 메뉴, 업데이트 창, 파일 고르기 창의 제목, 명령줄의 글과 앱에 보이는 명령의 출력.
- 문서: 영어와 한국어. 이 페이지는 일본어와 중국어도 있다.

## 알아 둘 한계

- 통화가 시작된 것을 알아채지 못한다. 녹화는 직접 시작하고 끝낸다.
- Whisper는 하지 않은 말을 적을 때가 있다. 잡음이나 긴 침묵에서 특히 그렇다.
- 화자 구분은 비슷한 목소리를 묶는 것이다. 한 사람이 둘로 나뉘거나 두 사람이 하나가 될 수 있다. 추정한 이름은 틀릴 수 있다.
- 재지 않은 것: 메모리 8GB인 컴퓨터(Mac과 Windows 모두), 저전력 노트북, 그래픽 메모리 4GB인 NVIDIA 카드. Mac의 실제 통화에서 화면과 마이크를 함께 녹화하는 것은 아직 해 보지 않았다.
- 앱과 설치 프로그램에 코드 서명이 없다. 그래서 macOS는 dmg에 경고를 띄우고, Windows의 Smart App Control은 일부 파일을 막을 수 있다.

## 구성

| 부분 | 쓰는 것 |
|---|---|
| 녹화 | Mac: ScreenCaptureKit. Windows: WASAPI(소리), GDI(화면). 드라이버나 가상 오디오 장치를 깔지 않는다 |
| 받아쓰기 | Whisper large-v3. Mac: mlx-whisper. Windows: faster-whisper(NVIDIA 카드가 있으면 CUDA, 없으면 CPU) |
| 화자 구분 | Silero VAD, WeSpeaker(CPU) |
| 회의록, 용어 제안, 번역 | 고른 모델: Ollama, OpenAI 호환 서버, Claude·Codex 명령줄 도구, API 키로 쓰는 서비스(OpenAI, Claude, Gemini, Grok) |
| 앱 | `127.0.0.1`에서만 열리는 화면을 창에 띄운다 |

모델은 Hugging Face에서 한 번 받아 `~/.cache/huggingface/hub`에 둔다.

## 라이선스

[GPL-3.0-or-later](LICENSE)이고, 덧붙인 조건은 [NOTICE](NOTICE)에 있다. Copyright (c) 2026 Jihun-s.

회사에서도 쓸 수 있고, 고치고 나눠도 된다. 복사본이나 고친 판을 남에게 줄 때는 소스 코드와 함께 같은 라이선스로 주고, 만든 사람의 이름과 이 페이지의 링크를 남기고, 고쳤다는 것을 밝힌다. 고친 판을 공식 판처럼 내지 않는다. 보증은 없다.

다른 사람의 코드와 모델에 대한 고지: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

이 프로젝트는 글에 나오는 제품의 회사들과 관계가 없고 그 회사들의 승인을 받은 것도 아니다. 제품 이름은 각 소유자의 것이다.
