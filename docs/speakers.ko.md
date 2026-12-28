# 화자 이름

[English](speakers.md) · **한국어**

화자 구분은 목소리를 묶어 `Speaker A`, `Speaker B`…로 적을 뿐, 누가 누구인지는 모른다. 이름은 사람이 한 번 정해 주고, 그 뒤로는 같은 목소리가 나오면 프로그램이 **추정**으로 붙인다.

앱에서는 「화자」 탭에서 목소리를 들어 보고 이름을 적는다. 명령줄에서는 이렇게 한다(Windows는 `transcribe.cmd`, `scribe.cmd`).

```
./transcribe.sh 회의.mov --diarize
./scribe.sh speakers name 회의.mov A=김철수 C=이영희
./scribe.sh minutes 회의.mov                      # 회의록에 이름이 들어간다
```

| 명령 | 하는 일 |
|---|---|
| `speakers name <파일> A=이름 …` | 이름을 확정하고 그 목소리를 기억한다. `--no-learn`이면 이름만 적는다 |
| `speakers match <파일>` | 기억한 목소리와 다시 대조한다 (화자 구분 때도 한다) |
| `speakers list` | 기억한 사람의 목록 |
| `speakers forget <이름>` | 그 사람의 목소리를 지운다 |

`<파일>`은 녹화, `.txt`, `.srt`, `_speakers.txt` 어느 것이든 된다.

## 결과에 어떻게 보이나

이름은 `_speakers.txt`의 첫머리 줄들에만 적는다. 그 아래의 `Speaker A:`는 그대로다.

```text
# Speaker separation (estimated) — speakers: 3 / source: 회의.mov
# Speaking time: Speaker A 00:12:40, Speaker B 00:08:15, Speaker C 00:03:30
# Names: Speaker A=김철수
# Names (guessed): Speaker B=이영희 0.72
```

- `# Names:` 사람이 확정한 이름.
- `# Names (guessed):` 목소리가 비슷해서 프로그램이 붙인 이름. 뒤의 숫자는 유사도(1에 가까울수록 비슷하다). 맞으면 확정하고, 틀리면 맞는 이름으로 확정한다.

회의록에서 확정한 이름은 그대로, 추정한 이름은 물음표를 붙여(`이영희?`) 적는다. 회의록 첫머리의 화자 줄에는 목소리 묶음도 같이 나온다: `김철수(화자A)`, `이영희?(화자B)`.

## 어떻게 알아보나

- 화자 구분이 묶음마다 목소리 벡터(숫자 256개)를 결과 폴더의 `app-data/<이름>_speakers.json`에 적는다.
- 확정한 사람의 벡터를 데이터 폴더의 `speakers/voices.json`에 회의마다 하나씩 모은다. 추정한 것은 기억하지 않는다.
- 유사도가 0.6 이상이고 둘째로 비슷한 사람보다 0.05 이상 높을 때만 이름을 추정한다. 한 사람은 한 회의에서 한 묶음에만 붙는다.

## 한계

- 기준값은 녹화 하나를 앞뒤로 나눠서 정했다. 같은 사람끼리는 유사도 0.73~0.97, 다른 사람끼리는 최고 0.54였다. 다른 날이나 다른 마이크는 더 어렵고, 그것은 재지 않았다.
- 화자 구분 자체가 틀리면 이름도 틀린다.
- 잠깐만 말한 사람은 못 알아볼 때가 많다.
- 누가 말했는지가 중요한 곳은 녹음으로 확인한다.

## 목소리는 개인 정보로 다룬다

목소리 벡터로 사람을 알아볼 수 있다. 용어 마스터를 남과 나눌 때는 데이터 폴더의 `terms/` 폴더만 준다: `speakers/voices.json`에는 목소리가, `projects.json`에는 프로젝트 이름이 들어 있다. 목소리는 `speakers forget`으로 지운다. 회의 폴더를 남에게 보내기 전에는 `app-data/<이름>_speakers.json`을 뺀다. 녹음한다고 알릴 때 이것도 같이 알린다.

Mac에서는 같은 PC의 다른 계정이 `speakers/` 폴더를 읽지 못한다. `voices.json`이 깨지면 앱은 기억한 목소리 없이 계속 돌고, 다음에 이름을 확정할 때 깨진 파일을 같은 폴더에 `voices.damaged.json`으로 남겨 두고 새로 만든다. `speakers forget`은 그 사본을 고치지 않으므로, 필요 없으면 직접 지운다.
