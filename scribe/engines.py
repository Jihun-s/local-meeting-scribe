# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""받아쓰기 엔진 고르기. Mac은 mlx-whisper(engine_mlx.py), 그 밖(Windows)은 faster-whisper(engine_fw.py).

이 파일은 가볍게 둔다: 화면 서버와 models.py가 모델 이름만 물을 때 엔진 패키지(mlx, faster-whisper)가 올라오지 않아야 한다.
엔진 모듈은 load()로 실제로 고른 뒤에만 불러온다.

엔진 모듈이 내주는 것 (사람이 보는 줄과 @progress는 앞단 transcribe.py가 낸다. 엔진은 모델을 읽을 때 알릴 것만 말한다):

  ABOUT                         [모델 로드] 줄의 괄호 안과 --help에 적는 이름
  encode(글자) → 토큰            모델을 읽지 않고 센다 (scribe terms check). 셀 수 없으면 Unavailable(까닭)
  load(모델 이름) → 엔진         모델을 읽는다. 처음이면 받는다고 알린다

  엔진.prepare(소리, 언어, vad) → 언어
      말소리를 찾고(vad=False면 소리 전체) 언어를 정한다. 말소리가 없고 언어도 받지 않았으면 None
  엔진.has_speech               받아쓸 말소리가 있는가 (prepare 뒤)
  엔진.encode(글자) → 토큰       읽은 모델의 토크나이저로 센다 (prepare 뒤: 정해진 언어를 쓴다)
  엔진.transcribe(on_line, tokens=…, words=…) → [{"start", "end", "text"}]
      시각은 원래 파일 기준(초). 도는 동안 on_line(시작 시각, 글자)를 부른다. 진행을 보이는 줄일 뿐이라,
      부른 횟수가 돌려주는 구간 수와 같지 않을 수 있다. 용어 힌트는 토큰(tokens)과 글자(words: 「、」로 이은 용어)로
      둘 다 받는다. 엔진이 제게 맞는 것을 쓴다.
"""
import importlib
import os
import sys

NAME = "mlx" if sys.platform == "darwin" else "fw"
REPOS = {"mlx": "mlx-community/whisper-{}-mlx", "fw": "Systran/faster-whisper-{}"}   # Hugging Face 저장소 이름
# 저장소에서 그 엔진이 읽는 파일. 없으면 저장소 전체다. faster-whisper는 이것만 받으므로(faster_whisper.utils.download_model과 같은 목록),
# 모델이 있는지 볼 때 저장소 전체를 요구하면 그 엔진이 받아 둔 모델을 「없음」으로 본다.
FILES = {"fw": ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")}


class Unavailable(Exception):
    """지금은 할 수 없다. 글은 사람에게 그대로 보여 준다."""


def model_repo(name, engine=None):
    """모델 이름(large-v3 …)이 가리키는 저장소. 저장소 이름이나 폴더를 주면 그대로다."""
    if "/" in name or os.path.isdir(name):
        return name
    return REPOS[engine or NAME].format(name)


def load(engine=None):
    """엔진 모듈. 이때 엔진 패키지가 올라온다."""
    return importlib.import_module("engine_" + (engine or NAME))
