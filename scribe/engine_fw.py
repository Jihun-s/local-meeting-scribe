# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later AND MIT
# by_parts is adapted from faster-whisper, Copyright (c) 2023 SYSTRAN,
# under the MIT License: see THIRD-PARTY-NOTICES.md
"""받아쓰기 엔진 — Windows: faster-whisper(CTranslate2). 약속은 engines.py.

- 모델: Hugging Face `Systran/faster-whisper-<이름>` (기본 large-v3, 약 3.1GB)
  최초 1회만 내려받고 이후엔 캐시(~/.cache/huggingface/hub)를 쓴다. 음성은 밖으로 보내지 않는다.
- 장치: NVIDIA GPU(CUDA, float16)가 있으면 쓰고, 없으면 CPU(int8)로 받아쓴다(훨씬 느리다).
- 설정: vad_filter=True, beam_size=5, condition_on_previous_text=False, 용어 힌트는 hotwords.
  · condition_on_previous_text=False: 앞 구간 결과에 끌려 같은 문장을 되풀이하는 오류(반복 루프)를 막는다.
  · hotwords: 30초 구간마다 프롬프트 앞에 용어를 넣어 고유명사 표기를 맞춘다. 「、」로 이은 글자를 그대로 준다.
    라이브러리는 그 앞에 빈칸 하나를 붙여 토큰으로 바꾸는데, terms.hint가 세는 글자와 같아서 [용어] 줄의 토큰 수가 실제와 맞는다.
- vad_filter=True를 라이브러리에 맡기지 않고 같은 순서로 나눠 부른다. 받아쓰기 전에 언어와 힌트의 토큰 수를 말해야 하기 때문이다:
  prepare가 말소리 찾기(한 번)와 언어 판정을 하고, transcribe는 말소리만 받아쓴 뒤 시각을 원래 파일 기준으로 되돌린다.
  라이브러리 안에서 하는 일(get_speech_timestamps → collect_chunks → detect_language → restore_speech_timestamps)과 같다.
- 같은 소리를 두 번 받아써도 구간의 시각과 글자가 조금 다를 수 있다(GPU에서 본 것).
"""
import os
import sys
from pathlib import Path

import numpy as np

import engines
import quiet  # noqa: F401  (faster_whisper가 huggingface_hub를 불러오기 전에)
import words
from diarize import SR   # onnxruntime의 사용 기록 보내기도 여기서 꺼진다: faster_whisper보다 먼저 불러온다

ABOUT = "faster-whisper"


def _add_nvidia_dlls():
    """가상 환경 안의 NVIDIA 라이브러리(cuBLAS, cuDNN)를 CTranslate2가 찾게 한다. 패키지로 깔린 것은 Windows가 스스로 찾지 못한다."""
    if sys.platform != "win32":
        return
    for site in {Path(sys.prefix) / "Lib" / "site-packages", Path(np.__file__).resolve().parents[1]}:
        for sub in ("cublas", "cudnn", "cuda_nvrtc"):
            folder = site / "nvidia" / sub / "bin"
            if folder.is_dir():
                os.add_dll_directory(str(folder))
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


_add_nvidia_dlls()


def model_dir(name, fetch=True):
    """모델이 놓인 폴더. 캐시에 있으면 네트워크에 묻지 않는다. 없으면 받는다고 알리고 받는다(fetch=False면 받지 않고 None)."""
    if os.path.isdir(name):
        return name
    from faster_whisper.utils import download_model

    repo = engines.model_repo(name, "fw")
    try:
        return download_model(repo, local_files_only=True)
    except Exception:
        if not fetch:
            return None
        print(f"[모델] 최초 1회 다운로드: {repo} (large-v3는 약 3.1GB)", flush=True)
        return download_model(repo)


def pick_device(cuda_devices):
    """(장치, 계산 꼴). NVIDIA GPU가 있으면 그것으로"""
    return ("cuda", "float16") if cuda_devices > 0 else ("cpu", "int8")


def _ids(tokenizer, text):
    return tokenizer.encode(text, add_special_tokens=False).ids


_plain = None


def encode(text):
    """모델을 읽지 않고 센다: 받아 둔 기본 모델(large-v3)의 tokenizer.json. 모델이 아직 없으면 Unavailable"""
    global _plain
    if _plain is None:
        folder = model_dir("large-v3", fetch=False)
        file = os.path.join(folder, "tokenizer.json") if folder else None
        if not file or not os.path.isfile(file):
            raise engines.Unavailable(f"받아쓰기 모델이 아직 이 PC에 없어 토큰 수를 세지 못했습니다 (모델 받기: {words.tool('scribe')} models)")
        import tokenizers

        _plain = tokenizers.Tokenizer.from_file(file)
    return _ids(_plain, text)


FRAMES = 6000   # 특징을 한 번에 계산하는 프레임 수 (10ms에 하나 → 1분)


def by_parts(extractor):
    """특징(로그 멜)을 1분씩 나눠 계산하는 것으로 바꾼다. 값은 비트까지 같다.
    faster-whisper는 소리 전체를 한 번에 계산해 메모리를 소리의 열세 배쯤 쓴다: 세 시간짜리에서 최고 11.7GB였다(2026-12-24)."""
    from faster_whisper.feature_extractor import FeatureExtractor

    class Parts(FeatureExtractor):
        def __call__(self, waveform, padding=160, chunk_length=None):
            if chunk_length is not None:
                self.n_samples = chunk_length * self.sampling_rate
                self.nb_max_frames = self.n_samples // self.hop_length
            sound = np.pad(np.asarray(waveform, dtype=np.float32), (0, padding))
            sound = np.pad(sound, self.n_fft // 2, mode="reflect")   # 원래 것의 center=True
            window = np.hanning(self.n_fft + 1)[:-1].astype("float32")
            count = (len(sound) - self.n_fft) // self.hop_length      # 원래 것도 마지막 프레임은 버린다
            out = np.empty((self.mel_filters.shape[0], count), dtype=np.float32)
            for at in range(0, max(count - FRAMES, 0) + 1, FRAMES):
                n = FRAMES if count - at >= 2 * FRAMES else count - at   # 짧은 나머지는 마지막 조각에 붙인다: 작은 행렬은 계산법이 달라 끝자리가 달라진다
                part = sound[at * self.hop_length:(at + n - 1) * self.hop_length + self.n_fft]
                stft = self.stft(part, self.n_fft, self.hop_length, window=window, center=False, return_complex=True).astype("complex64")
                out[:, at:at + n] = np.log10(np.clip(self.mel_filters @ (np.abs(stft) ** 2), a_min=1e-10, a_max=None))
            np.maximum(out, out.max() - 8.0, out=out)   # 바닥은 전체에서 가장 큰 값으로 정한다
            out += 4.0
            out /= 4.0
            return out

    parts = Parts.__new__(Parts)
    parts.__dict__.update(extractor.__dict__)
    return parts


class Engine:
    def __init__(self, name):
        import ctranslate2
        from faster_whisper import WhisperModel

        path = model_dir(name)
        device, compute = pick_device(ctranslate2.get_cuda_device_count())
        if device == "cuda":
            try:
                self.model = WhisperModel(path, device=device, compute_type=compute)
            except Exception as e:   # GPU는 있는데 쓰지 못한다 (드라이버, 라이브러리)
                print(f"  GPU를 쓰지 못했습니다: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}", flush=True)
                device, compute = pick_device(0)
        if device == "cpu":
            print("  NVIDIA GPU를 쓰지 않고 CPU로 받아씁니다. GPU보다 훨씬 느립니다.", flush=True)
            self.model = WhisperModel(path, device=device, compute_type=compute)
        self.model.feature_extractor = by_parts(self.model.feature_extractor)
        self.device = device
        self.speech, self.chunks, self.lang = None, None, None

    def prepare(self, audio, lang=None, vad=True):
        self.chunks = None
        if not vad:
            self.speech = audio
        else:   # transcribe(vad_filter=True)가 안에서 하는 것과 같다 (기본 VadOptions)
            from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps

            chunks = get_speech_timestamps(audio, VadOptions())
            if chunks:
                pieces, _ = collect_chunks(audio, chunks)
                self.speech, self.chunks = np.concatenate(pieces, axis=0), chunks
            else:
                self.speech = audio[:0]
        if not lang and self.speech.size:   # 말소리의 앞 30초로 판정한다
            lang = self.model.detect_language(audio=self.speech)[0]
        self.lang = lang
        return lang

    @property
    def has_speech(self):
        return bool(self.speech.size)

    def encode(self, text):
        return _ids(self.model.hf_tokenizer, text)

    def transcribe(self, on_line, tokens=None, words=None):
        if not self.speech.size:
            return []
        segments, _ = self.model.transcribe(
            self.speech, language=self.lang, vad_filter=False,   # 말소리는 prepare가 이미 골랐다
            beam_size=5,
            condition_on_previous_text=False,  # True면 앞 구간에 끌려 같은 문장을 되풀이한다
            hotwords=words or None,
        )
        if self.chunks:
            from faster_whisper.transcribe import restore_speech_timestamps

            segments = restore_speech_timestamps(segments, self.chunks, SR)   # 시각을 원래 파일 기준으로
        out = []
        for s in segments:   # 구간은 받아쓰는 대로 하나씩 나온다
            text = s.text.strip()
            if not text:
                continue
            on_line(s.start, text)
            if s.end > s.start:
                out.append({"start": s.start, "end": s.end, "text": text})
        return out


def load(name):
    return Engine(name)
