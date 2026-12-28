# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later AND MIT
# Adapted from faster-whisper, Copyright (c) 2023 SYSTRAN, and Silero VAD, Copyright (c) 2020-present Silero Team.
# Both are under the MIT License: see THIRD-PARTY-NOTICES.md
"""Silero VAD (ONNX, CPU) — faster-whisper `vad_filter=True`와 같은 방식으로 말소리 구간만 골라낸다.

- 모델: Hugging Face `onnx-community/silero-vad` 의 onnx/model.onnx (Silero VAD v5, 2.2MB, MIT)
  최초 1회만 내려받고 이후엔 캐시(~/.cache/huggingface/hub)를 쓴다. 처리는 전부 로컬 CPU.
- 구간 결정·여유·시각 복원은 faster-whisper(get_speech_timestamps / SpeechTimestampsMap)와 같은 계산이고,
  기본값도 faster-whisper VadOptions와 같다: threshold 0.5, neg_threshold 0.35, 최소 발화 0ms,
  최소 무음 2000ms, 앞뒤 여유 400ms.
"""
import bisect

import numpy as np
import quiet  # noqa: F401  (huggingface_hub보다 먼저)
from huggingface_hub import hf_hub_download

from diarize import ort   # 사용 기록 보내기를 끄고 불러온 onnxruntime

SR = 16000
WIN = 512   # 16kHz에서 32ms 창
CTX = 64    # v5 모델은 앞 창 끝 64샘플을 붙여 넣는다
REPO = "onnx-community/silero-vad"
MODEL = "onnx/model.onnx"


def model_path():
    try:  # 캐시가 있으면 네트워크에 묻지 않는다
        return hf_hub_download(REPO, MODEL, local_files_only=True)
    except Exception:
        print("[VAD 모델] 최초 1회 다운로드 (2.2MB)", flush=True)
        return hf_hub_download(REPO, MODEL)


def speech_probs(audio):
    so = ort.SessionOptions()
    so.inter_op_num_threads = so.intra_op_num_threads = 1
    sess = ort.InferenceSession(model_path(), sess_options=so, providers=["CPUExecutionProvider"])
    frames = np.pad(audio, (0, WIN - len(audio) % WIN)).reshape(-1, WIN)
    state = np.zeros((2, 1, 128), np.float32)
    ctx = np.zeros((1, CTX), np.float32)
    sr = np.array(SR, dtype=np.int64)
    out = np.empty(len(frames), np.float32)
    for i, w in enumerate(frames):
        x = np.concatenate([ctx, w[None]], axis=1)
        p, state = sess.run(None, {"input": x, "state": state, "sr": sr})
        out[i] = p[0, 0]
        ctx = x[:, -CTX:]
    return out


def speech_chunks(audio, threshold=0.5, neg_threshold=None, min_speech_ms=0, min_silence_ms=2000, pad_ms=400):
    """말소리 구간 [{start, end, tail}] (샘플 단위). tail은 말이 끝난 뒤에 붙인 여유의 길이다.
    최대 발화 길이 제한은 faster-whisper 기본값처럼 없음."""
    probs = speech_probs(audio)
    neg = max(threshold - 0.15, 0.01) if neg_threshold is None else neg_threshold
    min_speech = SR * min_speech_ms / 1000
    min_silence = SR * min_silence_ms / 1000
    pad = SR * pad_ms / 1000
    n = len(audio)

    speeches, cur, triggered, temp_end = [], {}, False, 0
    for i, p in enumerate(probs):
        pos = WIN * i
        if p >= threshold and temp_end:
            temp_end = 0
        if p >= threshold and not triggered:
            triggered = True
            cur["start"] = pos
            continue
        if p < neg and triggered:
            if not temp_end:
                temp_end = pos
            if pos - temp_end < min_silence:
                continue
            cur["end"] = temp_end
            if cur["end"] - cur["start"] > min_speech:
                speeches.append(cur)
            cur, triggered, temp_end = {}, False, 0
    if cur and n - cur["start"] > min_speech:
        cur["end"] = n
        speeches.append(cur)

    for i, s in enumerate(speeches):  # 앞뒤 여유: 사이가 좁으면 반씩 나눠 붙인다
        voiced = s["end"]
        if i == 0:
            s["start"] = int(max(0, s["start"] - pad))
        if i != len(speeches) - 1:
            gap = speeches[i + 1]["start"] - s["end"]
            if gap < 2 * pad:
                s["end"] += int(gap // 2)
                speeches[i + 1]["start"] = int(max(0, speeches[i + 1]["start"] - gap // 2))
            else:
                s["end"] = int(min(n, s["end"] + pad))
                speeches[i + 1]["start"] = int(max(0, speeches[i + 1]["start"] - pad))
        else:
            s["end"] = int(min(n, s["end"] + pad))
        s["tail"] = s["end"] - voiced
    return speeches


class TimeMap:
    """말소리만 이어 붙인 오디오의 시각(초) → 원래 파일의 시각(초)."""

    def __init__(self, chunks):
        self.ends, self.silence = [], []
        prev = silent = 0
        for c in chunks:
            silent += c["start"] - prev
            prev = c["end"]
            self.ends.append(c["end"] - silent)
            self.silence.append(silent / SR)

    def __call__(self, t, is_end=False):
        s = int(t * SR)
        if is_end and s in self.ends:
            k = self.ends.index(s)
        else:
            k = min(bisect.bisect(self.ends, s), len(self.ends) - 1)
        return round(self.silence[k] + t, 2)
