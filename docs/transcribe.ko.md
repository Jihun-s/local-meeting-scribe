# 받아쓰기, 화자 구분, 용어 마스터

[English](transcribe.md) · **한국어**

받아쓰기와 화자 구분은 이 컴퓨터 안에서 한다. 회의록은 따로 고른 모델을 쓰는 다른 단계다([minutes.md](minutes.ko.md)).

| 단계 | Mac | Windows | 모델 |
|---|---|---|---|
| 말소리 찾기 | Silero VAD, CPU | Silero VAD(faster-whisper에 들어 있다), CPU | Silero VAD, MIT |
| 받아쓰기 | mlx-whisper, Apple GPU | faster-whisper, NVIDIA GPU 또는 CPU | Whisper large-v3, 약 3.1GB |
| 화자 구분 | WeSpeaker, CPU | 같다 | WeSpeaker ResNet34, 26.5MB, CC-BY-4.0 |

모델은 처음 한 번 `~/.cache/huggingface/hub`에 내려받는다. ffmpeg은 필요 없다.

## 실행

앱에서는 회의를 열고 「받아쓰고 회의록까지 만들기」를 누른다. 명령줄에서는 이렇게 한다(Windows는 `transcribe.cmd`, `diarize.cmd`, `scribe.cmd`).

```
./transcribe.sh <파일> [--lang ko|ja|en] [--out <폴더>] [--diarize] [--speakers N] [--terms <값>] [--minutes] [--no-replace] [--no-vad]
./diarize.sh <녹화> [--srt <파일>] [--speakers N] [--threshold 0.5]
```

- 결과: `<이름>.txt`(줄마다 `[hh:mm:ss] 텍스트`), `<이름>.srt`, `--diarize`를 주면 `<이름>_speakers.txt`도. 이 프로그램이 쓴 그대로가 아닌 `<이름>.txt`나 `<이름>.srt`가 이미 있으면(직접 적은 메모, 손으로 고친 받아쓰기) 덮어쓰지 않고 `<이름>_set-aside.txt`, `.srt`로 이름을 바꾼 뒤 알려 준다.
- `--lang`: 생략하면 말소리 앞 30초로 언어를 정한다.
- `--speakers N`: 사람 수를 알면 적는다. 가장 많이 말한 N묶음만 남기고 나머지는 가장 가까운 묶음에 붙인다. 적지 않으면 수를 추정하고, 전체 발언 시간의 2%가 안 되는 묶음은 가장 가까운 화자에 붙인다.
- `--minutes`: 회의록과 용어 제안까지 만든다([minutes.md](minutes.ko.md)).
- `--no-vad`: 작은 목소리가 통째로 빠졌을 때만. 말소리 찾기를 끄면 잡음 섞인 긴 무음에서 Whisper가 문장을 지어낼 수 있다.

## 용어 마스터 (`--terms`)

용어 마스터는 회의에 나오는 제품 이름과 전문 용어의 목록이다. 앱의 「용어 마스터」에서 만들거나 텍스트 파일로 만든다. `--terms <값>`은 아래 순서로 찾는다.

1. 목록의 이름: 데이터 폴더의 `terms/<값>.txt` (데이터 폴더 위치는 `./scribe.sh where`로 보고, `./scribe.sh init <폴더>`로 정한다)
2. 파일 경로
3. 쉼표로 나눈 용어: `--terms "용어1,용어2"`

UTF-8, 한 줄에 용어 하나. 위에 있을수록 우선한다. `#`은 줄 맨 앞이나 공백 뒤에서만 설명의 시작이다. 잘못된 표기는 `,` 또는 `、`로 나눈다.

```text
Kubernetes = クバネティス, クーベネティス   # = 뒤는 잘못 받아쓰이는 표기. # 뒤는 설명
ステージング
C#
```

세 가지로 쓰인다.

- **힌트.** 정식 표기를 위에서부터 223토큰까지 Whisper에 알려 준다. 용어 중간에서 자르지 않는다. 몇 개가 들어갔는지는 실행할 때 나온다.
- **치환.** `=` 뒤의 잘못된 표기를 결과(`.txt`, `.srt`, `_speakers.txt`)에서 정식 표기로 바꾼다. 정확히 일치하는 표기만, 긴 것부터 바꾸고, 영문 표기는 다른 낱말의 일부일 때 건드리지 않는다. `--no-replace`로 끈다.
- **회의록.** 회의록을 쓰는 모델에 정식 표기와 `#` 뒤의 메모를 함께 준다.

```
./scribe.sh terms check <목록>                         # 힌트에 들어가는 범위와 생길 수 있는 문제
./scribe.sh terms apply --terms <목록> <받아쓴 파일>…   # 이미 받아쓴 파일에 목록을 적용
```

사람 이름과 문서 번호 같은 것은 넣지 않는 편이 좋다. 힌트가 되어 아무도 말하지 않은 곳에 끼어들 수 있다.

## Mac과 Windows의 차이

결과의 형식은 같지만, 엔진이 달라서 글자는 조금 다를 수 있다. Windows는 빔 서치를 쓰고 Mac의 엔진에는 그것이 없어서, Mac에서 이름과 숫자가 조금 더 자주 틀릴 수 있다.
