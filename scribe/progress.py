# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""앱이 읽는 진행 줄. 환경 변수 SCRIBE_PROGRESS=1일 때만 낸다.

사람이 읽는 출력([hh:mm:ss] 텍스트, [완료] …)은 형식이 바뀔 수 있으므로, 앱은 이 줄만 읽는다.
  @progress {"stage": "transcribe", "done": 125.0, "total": 2587.0}
  stage: load(모델 읽기) · transcribe(초 단위) · diarize · minutes(조각 수)
  @progress {"message": "…"}   끝난 뒤에도 화면에 남길 말 (따로 남긴 파일 등). 회의의 이름 같은 사용자의 글은 넣지 않는다
"""
import json
import os

MARK = "@progress "


def emit(stage, done=None, total=None):
    if os.environ.get("SCRIBE_PROGRESS") != "1":
        return
    data = {"stage": stage}
    if done is not None:
        data["done"] = round(done, 1) if isinstance(done, float) else done
    if total is not None:
        data["total"] = round(total, 1) if isinstance(total, float) else total
    print(MARK + json.dumps(data, ensure_ascii=False), flush=True)


def tell(message):
    if os.environ.get("SCRIBE_PROGRESS") == "1":
        print(MARK + json.dumps({"message": message}, ensure_ascii=False), flush=True)


def parse(line):
    """진행 줄이면 dict(stage나 message가 있다), 아니면 None"""
    if not line.startswith(MARK):
        return None
    try:
        data = json.loads(line[len(MARK):])
    except ValueError:
        return None
    return data if isinstance(data, dict) and any(isinstance(data.get(key), str) for key in ("stage", "message")) else None
