# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later AND MIT
# mel_by_parts is adapted from mlx-whisper, Copyright © 2023 Apple Inc., and Whisper, Copyright (c) 2022 OpenAI.
# Both are under the MIT License: see THIRD-PARTY-NOTICES.md
"""받아쓰기 엔진 — Mac(Apple Silicon): mlx-whisper(Apple GPU). 약속은 engines.py.

- 모델: Hugging Face `mlx-community/whisper-<이름>-mlx` (기본 large-v3, 약 3.1GB)
  최초 1회만 내려받고 이후엔 캐시(~/.cache/huggingface/hub)를 쓴다. 음성은 밖으로 보내지 않는다.
- Windows의 엔진(engine_fw.py: faster-whisper vad_filter=True, beam_size=5)과의 차이:
  · VAD: mlx-whisper에 없어서 vad.py(Silero VAD, faster-whisper와 같은 계산)로 말소리만 이어 붙여 받아쓰고
    시각을 원래 파일 기준으로 되돌린다.
  · 빔 서치: mlx-whisper 미구현. 탐욕 디코딩(+온도 폴백)과 기본 무음 판정(no_speech 0.6 / logprob -1.0 /
    압축률 2.4)을 쓴다.
  · condition_on_previous_text=False (faster-whisper 기본값은 True): 탐욕 디코딩에서 True로 두면 긴 녹화에서
    몇 분이 통째로 빠지고 같은 말이 되풀이됐다. False에서는 둘 다 없었다.
  · 쓰지 않는 옵션: word_timestamps(30초 창 경계에 걸친 문장을 잘라 먹음), best_of=5(폴백 구간이 5배 느려짐).
  · 용어 힌트: faster-whisper의 hotwords처럼 30초 구간마다 프롬프트 앞에 넣는다.
    mlx-whisper에는 hotwords가 없고 initial_prompt는 condition_on_previous_text=False에서 첫 구간에만 들어가서,
    모델의 decode를 감싸 매 구간 넣는다(use_hotwords).
  · 특징(로그 멜)은 Windows처럼 1분씩 나눠 계산한다(mel_by_parts). mlx-whisper는 소리 전체를 한 번에 계산한다.
"""
import dataclasses
import importlib
import os

import mlx.core as mx
import numpy as np
import quiet  # noqa: F401  (huggingface_hub보다 먼저)
from huggingface_hub import snapshot_download
from mlx_whisper.audio import HOP_LENGTH, N_FFT, N_FRAMES, N_SAMPLES, hanning, log_mel_spectrogram, mel_filters, pad_or_trim
from mlx_whisper.tokenizer import get_tokenizer

import engines
import terms as term_master
from diarize import SR
from transcript import real_segments, verbose_reader

mt = importlib.import_module("mlx_whisper.transcribe")  # 패키지가 같은 이름의 함수로 가려서 모듈을 직접 잡는다

ABOUT = "mlx-whisper, Apple GPU"


FRAMES = 6000   # 특징을 한 번에 계산하는 프레임 수 (10ms에 하나 → 1분)


def mel_by_parts(audio, n_mels=80, padding=0):
    """mlx-whisper의 log_mel_spectrogram을 1분씩 나눠 계산한다. 값은 비트까지 같다.
    원래 것은 소리 전체를 한 번에 계산한다: 세 시간짜리에서 최고 7.0GB를 쓰고, 그중 6.5GB를 받아쓰는 동안에도 쥐고 있었다(2026-12-24)."""
    sound = np.asarray(audio, dtype=np.float32)
    half = N_FFT // 2
    sound = np.pad(np.pad(sound, (0, padding)), half, mode="reflect")   # 원래 것도 뒤를 0으로 채운 다음 양 끝을 거울처럼 덧댄다
    count = (len(sound) - N_FFT) // HOP_LENGTH + 1
    window, filters = hanning(N_FFT), mel_filters(n_mels)
    out, at = [], 0
    while at < count:
        n = FRAMES if count - at >= 2 * FRAMES else count - at   # 짧은 나머지는 마지막 조각에 붙인다: 작은 행렬은 계산법이 달라 끝자리가 달라진다
        part = mx.array(sound[at * HOP_LENGTH:(at + n - 1) * HOP_LENGTH + N_FFT])
        freqs = mx.fft.rfft(mx.as_strided(part, shape=[n, N_FFT], strides=[HOP_LENGTH, 1]) * window)
        at += n
        if at == count:   # 원래 것은 마지막 프레임을 버린다. 계산은 같이 한다: GPU가 두 프레임씩 짝지어 계산해서, 미리 빼면 짝이 달라진다
            freqs = freqs[:-1]
        out.append(mx.maximum(freqs.abs().square() @ filters.T, 1e-10).log10())
        mx.eval(out[-1])   # 미루면 조각이 모두 모인 뒤에 한꺼번에 계산한다
    mel = mx.concatenate(out)
    out.clear()
    mel = (mx.maximum(mel, mel.max() - 8.0) + 4.0) / 4.0   # 바닥은 전체에서 가장 큰 값으로 정한다
    mx.eval(mel)
    mx.synchronize()   # GPU가 놓아주기를 기다려야 다 비워진다
    mx.clear_cache()
    return mel


def use_hotwords(model, tokens):
    """faster-whisper의 hotwords처럼 30초 구간마다 프롬프트 맨 앞에 용어 토큰을 넣는다."""
    decode = model.decode

    def _decode(mel, options):
        prev = list(options.prompt or [])  # condition_on_previous_text=False라 늘 비어 있다
        room = term_master.HINT_LIMIT - len(tokens)
        prompt = tokens + (prev[-room:] if prev and room > 0 else [])
        return decode(mel, dataclasses.replace(options, prompt=prompt))

    model.decode = _decode  # transcribe()가 구간마다 부르는 이 모델 객체의 decode만 바뀐다


def model_dir(repo):
    if os.path.isdir(repo):
        return repo
    try:  # 캐시가 있으면 네트워크에 묻지 않는다
        return snapshot_download(repo, local_files_only=True)
    except Exception:
        print(f"[모델] 최초 1회 다운로드: {repo} (large-v3는 약 3.1GB)", flush=True)
        return snapshot_download(repo)


_plain = None


def encode(text):
    """모델을 읽지 않고 센다: 다국어, 100개 언어, 일본어로 만든 토크나이저 (large-v3에서는 모델의 것과 같은 수가 나온다)"""
    global _plain
    if _plain is None:
        _plain = get_tokenizer(True, num_languages=100, language="ja", task="transcribe")
    return _plain.encode(text)


class Engine:
    def __init__(self, name):
        self.path = model_dir(engines.model_repo(name, "mlx"))
        self.model = mt.ModelHolder.get_model(self.path, mx.float16)  # transcribe()가 같은 경로로 이 객체를 다시 쓴다
        self.speech, self.tmap, self.tail, self.lang, self._tok = None, None, 0.0, None, None

    def prepare(self, audio, lang=None, vad=True):
        self.tail = 0.0   # 마지막 말소리 뒤에 붙인 여유(초)
        if not vad:
            self.speech, self.tmap = audio, (lambda t, is_end=False: t)
        else:
            from vad import TimeMap, speech_chunks

            chunks = speech_chunks(audio)
            self.speech = np.concatenate([audio[c["start"]:c["end"]] for c in chunks]) if chunks else audio[:0]
            self.tmap = TimeMap(chunks) if chunks else (lambda t, is_end=False: t)
            self.tail = chunks[-1]["tail"] / SR if chunks else 0.0

        if not lang and self.speech.size:  # transcribe() 내부와 같은 방식: (말소리) 앞 30초 멜 스펙트럼으로 판정
            mel = log_mel_spectrogram(self.speech[:N_SAMPLES], n_mels=self.model.dims.n_mels, padding=N_SAMPLES)
            _, probs = self.model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))
            lang = max(probs, key=probs.get)
        self.lang, self._tok = lang, None
        return lang

    @property
    def has_speech(self):
        return bool(self.speech.size)

    def encode(self, text):
        """읽은 모델의 토크나이저로 센다 (모델이 다국어인지, 언어 수, 정해진 언어)"""
        if self._tok is None:
            self._tok = get_tokenizer(self.model.is_multilingual, num_languages=self.model.num_languages,
                                      language=self.lang or "ja", task="transcribe")
        return self._tok.encode(text)

    def transcribe(self, on_line, tokens=None, words=None):
        speech, tmap, tail = self.speech, self.tmap, self.tail
        if not speech.size:
            return []
        decode = self.model.decode
        had_print, old_print = "print" in vars(mt), vars(mt).get("print")
        if tokens:
            use_hotwords(self.model, tokens)
        whole, mt.log_mel_spectrogram = mt.log_mel_spectrogram, mel_by_parts
        # 진행 줄만 우리 쪽으로 받는다 (mlx_whisper.transcribe 모듈 안의 print만 바뀐다)
        mt.print = verbose_reader(tmap, on_line, stop=len(speech) / SR - tail if tail else None)
        try:
            result = mt.transcribe(
                speech, path_or_hf_repo=self.path, language=self.lang, verbose=True,
                condition_on_previous_text=False,  # True면 구간이 통째로 빠지거나 반복 루프가 생김 (위 설명)
            )
        finally:   # 같은 모델로 다시 불려도 힌트가 겹쳐 들어가지 않게, 바꿔 끼운 것을 되돌린다
            mt.log_mel_spectrogram = whole
            if tokens:
                self.model.decode = decode
            if had_print:
                mt.print = old_print
            else:
                del mt.print
        segs = []
        for s in real_segments(result["segments"], len(speech) / SR, tail):
            st, en = tmap(s["start"]), tmap(s["end"], is_end=True)
            if s["text"].strip() and en > st:
                segs.append({"start": st, "end": en, "text": s["text"].strip()})
        return segs


def load(name):
    return Engine(name)
