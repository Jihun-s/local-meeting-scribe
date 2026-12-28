# 회의록과 모델

[English](minutes.md) · **한국어**

받아쓰기 결과에서 회의록과 용어 제안을 만드는 단계다. 큰 언어 모델(LLM)을 쓰고, 어떤 모델을 쓸지는 고른다. 모델이 없어도 받아쓰기, 화자 구분, 용어 치환은 된다.

앱에서는 설정 → 「모델 연결」에서 모델을 고른다. 명령줄에서는 이렇게 한다(Windows는 `scribe.cmd`, `transcribe.cmd`).

```
./scribe.sh minutes <파일> [--terms <이름>] [--lang ko|ja|en] [--model <모델>] [--out <폴더>]
./transcribe.sh <파일> --diarize --terms <이름> --minutes     # 녹화에서 회의록까지 한 번에
```

`<파일>`은 녹화나 받아쓰기 결과(`.txt`, `_speakers.txt`) 어느 것이든 된다. 결과는 받아쓰기 파일 옆에 생긴다.

| 파일 | 내용 |
|---|---|
| `<이름>_minutes.md` | 개요, 안건(시간순), 결정 사항, 할 일, 미해결·확인 사항, 용어 메모. 모든 항목에 `[hh:mm:ss]` |
| `<이름>_term-suggestions.txt` | 용어 마스터에 넣을 후보. [용어 제안](#용어-제안) 참고 |

- 받아쓰기 파일은 고치지 않는다.
- 회의록은 받아쓰기에서 가장 많이 쓴 언어로 쓴다: 한국어, 일본어, 영어 가운데 하나이고, 그 밖의 언어로 한 회의는 영어로 쓴다. `--lang`이나 설정으로 셋 가운데 고를 수도 있다.
- 화자는 목소리 묶음(화자A, B…)으로 적는다. 이름을 확정하면 이름으로, 목소리로 추정한 것은 `이름?`으로 적는다([speakers.md](speakers.ko.md)).
- 회의록은 초안이다. 숫자, 이름, 결정 사항은 시각을 보고 녹음에서 확인한다.
- `.md` 파일은 손으로 고쳐도 된다. 화자에게 이름을 붙이거나 앱에서 용어 제안을 받아들여 회의록이 달라질 때, 그리고 회의록을 다시 만들 때 파일을 새로 쓴다. 고친 곳이 있었으면 먼저 옆에 `<이름>_minutes.edited.md`로 남기고(다음 것은 `.edited.2.md` …) 알려 준다. 새 파일에는 고친 내용이 들어 있지 않다.

## 모델 고르기

| 앱에서 고르는 것 | `provider` | 무엇을 쓰나 | 글을 처리하는 곳 |
|---|---|---|---|
| 쓰지 않음 | `none` (기본) | 모델을 쓰지 않는다 | – |
| Ollama | `ollama` | 이 컴퓨터의 [Ollama](https://ollama.com/) | 이 컴퓨터 |
| OpenAI 호환 서버 | `openai` | LM Studio, llama.cpp 같은 서버나, 같은 방식으로 부르는 다른 주소 | 그 주소의 서버 |
| Claude | `claude` | 이 컴퓨터에 깔려 있고 로그인해 둔 Claude 명령줄 도구 | Anthropic의 서버 (그 도구에 로그인한 계정으로) |
| Codex | `codex` | 이 컴퓨터에 깔려 있고 로그인해 둔 Codex 명령줄 도구 | OpenAI의 서버 (그 도구에 로그인한 계정으로) |
| API 키로 쓰는 서비스 | `openai-api`, `claude-api`, `gemini-api`, `grok-api` | 그 회사의 API. 거기서 만든 키로 부른다 | 그 회사의 서버 |
| 명령 (설정 파일로만) | `command` | 아무 명령. 프롬프트를 표준 입력으로 받고 표준 출력으로 답한다 | 그 명령에 달려 있다 |

### 「모델」과 「주소」

AI 프로그램은 질문을 기다리는 작은 서버로 돌 수 있다. 웹 페이지처럼 주소가 있고, 앱은 그 **주소**로 글을 보내면서 어느 **모델**이 답할지 이름을 적는다.

- **Ollama**: 주소를 비워 둔다. 앱이 이미 안다(`http://127.0.0.1:11434`). 받아 둔 모델이 목록에 나온다. Ollama의 클라우드 모델(이름이 `-cloud`나 `:cloud`로 끝난다)은 목록에 없다. Ollama의 서버에서 돌아 회의 내용이 해당 서버를 거치기 때문이다. 그래도 쓰려면 설정 파일에 그 이름과 `allow_remote = true`를 적는다.
- **LM Studio, llama.cpp 등**: 그 프로그램에서 서버를 켜고, 거기 나오는 주소(예: `http://127.0.0.1:1234/v1`)와 올린 모델의 이름을 옮겨 적는다.
- `127.0.0.1`은 「이 컴퓨터」라는 뜻이다. 다른 주소를 적으면 회의 내용이 해당 서버를 거친다는 것을 확인받는다(설정 파일에서는 `allow_remote = true`).

「연결하기」는 고른 것을 저장하고, 짧은 시험 문장 하나를 보내 답이 오는지 본다.

### 로컬 모델 (Ollama)

권장하는 방식이다. Ollama를 깔고, 앱에서 Ollama를 고른 뒤 권장 모델을 받는 단추를 누른다. 명령줄에서는 이렇게 한다.

```
brew install ollama            # Windows, Linux는 ollama.com 참고
ollama serve                   # 서버를 띄운다
./scribe.sh brain setup        # 권장 모델(gemma4:12b, 약 8GB)을 받고, 설정을 저장하고, 시험한다
./scribe.sh brain check        # 나중에 연결을 다시 시험한다
```

다른 모델을 쓰려면 `./scribe.sh brain setup --model <모델>`. 어떤 모델이 맞는지는 [local-llm.md](local-llm.ko.md).

### OpenAI 호환 서버

```toml
[brain]
provider = "openai"
base_url = "http://127.0.0.1:1234/v1"
model = "서버에 올린 모델 이름"
```

서버 쪽에서 문맥 길이를 8,000토큰 이상으로 잡는다. 서버에 API 키가 필요하면 앱에서 넣는다. 그 주소의 것으로만 보관하고, `https`로만(또는 이 컴퓨터로만) 보낸다.

### Claude와 Codex

고를 수 있는 것이고, 권장은 로컬 모델이다. 로컬 LLM이 아닌 외부 AI를 사용하면 회의 내용이 해당 서버를 거친다. 인터넷이 필요하고 그 계정의 사용량을 쓴다. 그 회의에 써도 되는지는 소속 조직의 규정을 먼저 확인한다.

- 이 방식에는 API 키가 필요 없고, 프로그램은 로그인 정보를 읽지 않는다. 그 회사의 명령줄 도구를 고치지 않은 채로 실행하고, 도구가 자기 로그인을 쓴다.
- 쓰는 요금제의 약관이 이렇게 쓰는 것을 허락하는지 확인한다. 두 회사 모두 자동화에는 API 키를 권한다(다음 절).
- 터미널에서 한 번 로그인한다: `claude auth login` 또는 `codex login`. Mac에서는 데스크톱 앱에 로그인한 것만으로는 되지 않는다. Windows에서는 데스크톱 앱에 딸려 온 도구도 찾는다.
- 로그인은 시간이 지나면 끝날 수 있다. 나중에 연결이 실패하면 다시 로그인한다.
- 받아쓴 글에는 다른 사람이 한 말이 들어 있으므로, 그 말대로 무엇을 할 수 없는 상태로 부른다. Claude는 도구를 모두 끄고 부른다. Codex는 셸, 웹 검색, 연결된 앱, 플러그인을 끄고, 읽기 전용 샌드박스로, 빈 폴더에서, 사용자의 Codex 설정과 기록 없이 부른다. 셸을 끌 수 없는 판의 Codex는 쓰지 않는다. 부르는 꼴은 `scribe/vendors.py`에 고정돼 있다.

### API 키로 쓰는 서비스

설정 → 「모델 연결」에서 「API 키로 쓰는 서비스」를 고른다.

1. 서비스를 고르고, 키를 만드는 링크를 연다. 키를 복사한다.
2. 키를 붙여 넣고 모델을 고른 뒤 「연결하기」를 누른다. 짧은 시험 문장 하나를 보낸다. 답이 와야 키를 보관한다.
3. 그 뒤로는 회의록을 쓰는 모델과 번역 모델을 고르는 곳에 그 서비스가 나온다.

| 서비스 | 키 만드는 곳 | 먼저 보이는 모델 |
|---|---|---|
| OpenAI API | [platform.openai.com](https://platform.openai.com/api-keys) | `gpt-6.2-sol`(기본), `gpt-6.3-astra`, `gpt-6.1-terra`, `gpt-6-luna` |
| Claude API | [platform.claude.com](https://platform.claude.com/keys/api-keys) | `claude-sonnet-5-6`(기본), `claude-opus-5-6`, `claude-haiku-5-5` |
| Gemini API | [aistudio.google.com](https://aistudio.google.com/apikey) | `gemini-3.8-flash`(기본), `gemini-helium`, `gemini-3.5-flash-lite` |
| Grok API | [console.x.ai](https://console.x.ai) | `grok-4.7`(기본), `grok-4.3` |

- 연결할 때 그 키로 쓸 수 있는 모델을 서비스에 물어 목록에 넣는다. 다른 모델 이름을 직접 적을 수도 있다.
- **요금**: 쓴 만큼 그 회사가 청구한다. ChatGPT나 Claude 같은 월 구독에는 API 사용이 들어 있지 않다.
- **키를 두는 곳**: Windows의 자격 증명 관리자나 macOS의 키체인에 `local-meeting-scribe`라는 이름으로 둔다. 설정 파일이나 기록에는 적지 않고, 화면은 보관돼 있다는 것만 안다. 「연결 끊기」를 누르면 지운다. 앱을 제거해도 키는 남으므로, 먼저 연결을 끊거나 그 보관함에서 지운다.
- **보내는 것**: 회의록에는 받아쓴 글자, 화자 이름, 고른 용어 목록(맞는 표기와 `#` 뒤의 메모), 시키는 글. 번역에는 번역할 줄과 시키는 글. 음성과 영상은 보내지 않는다. OpenAI와 Grok에는 답을 저장하지 말라고 같이 적어 보낸다. 요청을 얼마나 보관하는지는 회사마다 규정이 따로 있다.
- **Gemini의 무료 등급**: 입력한 내용이 Google의 제품 개선에 쓰일 수 있고 사람이 검토할 수도 있다. 회의에는 유료 등급의 키를 쓴다.
- 연결하는 꼴은 2026년 12월의 각 회사 공식 문서를 따랐다. 가짜 서버와 거절되는 키로 시험했고, 요금을 낸 키로는 시험하지 못했다. 안 되는 것이 있으면 화면에 나온 글과 함께 이슈로 알려 주기 바란다.

목록에 없는 서비스는, 그런 주소를 주면 「OpenAI 호환 서버」를 고른다. 아니면 그 서비스를 대신 부르는 명령을 설정 파일에 적는다.

```toml
[brain]
provider = "command"
command = ["명령", "옵션"]
```

### 설정 전체

```toml
[brain]                     # 이 컴퓨터의 machine.toml (자리는 ./scribe.sh where 가 보여 준다)
provider = "ollama"         # none | ollama | openai | command | claude | codex | openai-api | claude-api | gemini-api | grok-api
model = "gemma4:12b"        # claude: haiku | sonnet | opus / claude, codex, *-api: 비우면 기본 모델
base_url = ""               # ollama: 비우면 http://127.0.0.1:11434 / openai: 필수
num_ctx = 8192              # ollama: 문맥 길이(토큰)
think = false               # ollama: 생각하는 모델이 생각하게 둔다 (느려진다)
max_tokens = 3000           # 답 하나의 길이 상한(토큰)
options = { }               # 요청에 더할 값 (ollama, openai)
command = []                # provider = "command"일 때
allow_remote = false        # 이 컴퓨터가 아닌 주소를 허락한다
timeout = 600               # 요청 하나의 제한 시간(초)

[minutes]                   # 데이터 폴더의 config.toml (machine.toml이 이긴다)
language = "same"           # same(받아쓰기와 같은 언어) | ko | ja | en
chunk_chars = 3000          # 한 번에 모델에 주는 받아쓰기 분량(글자)
```

데이터 폴더의 `config.toml`로는 `[minutes]`만 정할 수 있다. 나머지는 모두 이 컴퓨터의 `machine.toml`에서만 읽는다. 그래서 복사하거나 남에게 받은 데이터 폴더가 모델, 주소, 명령을 정하지 못한다.

## 회의록을 만드는 순서

1. 받아쓰기를 약 3,000자씩 자른다.
2. 조각마다 모델이 주제, 결정, 할 일, 미해결 사항, 잘못 적힌 것으로 보이는 용어를 적는다.
3. 프로그램이 그것을 확인한다. 시각은 그 조각에 있는 것이어야 하고, 받아쓰기에 없는 낱말에 대한 제안은 버린다. 읽을 수 없거나 늦은 답은 한 번 다시 묻는다. 그래도 안 되면 그 구간을 회의록 끝에 처리하지 못한 구간으로 적고 나머지를 계속한다.
4. 프로그램이 모두 합치고, 모델이 제목과 개요를 쓴다.

모델은 늘 작은 조각만 보므로, 작은 로컬 모델로도 긴 회의를 다룰 수 있다.

## 용어 제안

회의록을 만들 때마다 모델이 용어를 제안하고, 사용자가 고른다. 앱에서는 「용어 제안」 탭을 쓴다. 파일에서는 이렇게 한다.

```text
Kubernetes = クバネティス   # 3 times, first at [00:10:06] “…クバネティスの設定は…”
- ステージング   # new term, 5 times, first at [00:02:11] “…”
```

- 받아들일 줄은 그대로 두고, 거절할 줄은 앞에 `-`를 붙이고, 이번에 건너뛸 줄은 지운다.
- `정식 표기 = 받아쓰기에 나온 표기`는 낱말을 고친다. `=`가 없는 줄은 새 용어다.
- 횟수, 시각, 예문은 모델이 말한 것이 아니라 프로그램이 센 것이다.

```
./scribe.sh terms accept --terms <목록> <이름>_term-suggestions.txt     # 남긴 줄을 용어 마스터에 넣는다
./scribe.sh terms apply  --terms <목록> <받아쓴 파일>…                 # 이미 받아쓴 파일에 목록을 적용
```

거절한 줄은 `<목록>.rejected.txt`에 남고 다시 제안되지 않는다.
