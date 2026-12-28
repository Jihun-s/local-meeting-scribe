# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""받아쓰기(.srt) 구간마다 목소리 특징(화자 임베딩)을 뽑아, 같은 목소리끼리 Speaker A·B…로 묶는다.

- 화자 임베딩: WeSpeaker ResNet34 (Hugging Face `Wespeaker/wespeaker-voxceleb-resnet34-LM`, ONNX 26.5MB, CC-BY-4.0)
  최초 1회만 내려받고 이후엔 캐시(~/.cache/huggingface/hub)를 쓴다. 처리는 전부 로컬 CPU.
- 의존: av, numpy, onnxruntime, huggingface_hub (받아쓰기 venv에 이미 있음. 새 설치 없음)
- 유사도 기준(--threshold, 기본 0.5)으로 묶은 뒤, 짧은 맞장구만 모인 작은 묶음은 가장 가까운 화자에 붙인다.
  화자 수를 알면 --speakers N(발언 시간 상위 N묶음을 화자로 남김), 모르면 전체 발언의 2% 이상인 묶음을 화자로 남긴다.

사용 (Windows는 diarize.cmd, transcribe.cmd):
    diarize.sh 회의.mp4                 (같은 폴더의 회의.srt 사용)
    diarize.sh 회의.mp4 --speakers 3
    transcribe.sh 회의.mp4 --diarize    (받아쓰기 후 이어서 실행)
결과: 입력 파일 옆 `<이름>_speakers.txt`
"""
import argparse
import os
import re
import sys

import av
import numpy as np
import quiet  # noqa: F401  (huggingface_hub보다 먼저)
from huggingface_hub import hf_hub_download

import filenames
import words

# onnxruntime의 공식 빌드는 사용 기록을 Microsoft로 보내는 것이 기본값이다. 불러오기 전에 환경 변수로 끄고, 그것을 보지 않는 빌드(Windows)는 함수로 끈다.
# 여기서만 불러온다: 다른 파일은 이 ort를 쓴다 (faster-whisper가 스스로 불러오는 것도 이 뒤다)
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
import onnxruntime as ort  # noqa: E402

getattr(ort, "disable_telemetry_events", lambda: None)()

SR = 16000
REPO = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
MODEL = "voxceleb_resnet34_LM.onnx"
MIN_SEC = 1.5     # 이보다 짧은 구간은 앞뒤를 넓혀 임베딩
CHUNK_SEC = 3.0   # 긴 구간 도중 화자 교대 검사용 조각 길이
CHECK_SEC = 6.0   # 이 길이 이상 구간만 도중 교대 검사
MIN_SHARE = 0.02  # 화자 수 자동 결정 때, 전체 발언 시간의 이 비율 미만인 묶음은 가까운 화자에 붙인다


def load_audio(path):
    """파일의 모든 소리 트랙을 16kHz 모노 float32로 읽어 합친다.

    녹화 도구는 PC 소리와 마이크를 트랙 두 개로 따로 담는다. 트랙이 하나인 파일은 그 트랙 그대로다.
    """
    c = av.open(str(path))
    streams = list(c.streams.audio)
    if not streams:   # 빈 목록을 주면 demux가 화면까지 낸다
        c.close()
        raise ValueError("소리 트랙이 없는 파일입니다")
    rs = {s.index: av.AudioResampler(format="flt", layout="mono", rate=SR) for s in streams}
    out = {s.index: [] for s in streams}
    first = {}  # 트랙마다 첫 소리의 시각(초). 트랙끼리 시작이 다르면 그만큼 밀어 놓는다
    for packet in c.demux(streams):
        i = packet.stream.index
        for frame in packet.decode():
            if i not in first:
                first[i] = frame.time or 0.0
            for f in rs[i].resample(frame):
                out[i].append(f.to_ndarray().reshape(-1))
    for i, r in rs.items():
        for f in r.resample(None):
            out[i].append(f.to_ndarray().reshape(-1))
    c.close()
    tracks = {i: np.concatenate(v).astype(np.float32) for i, v in out.items() if v}
    if len(tracks) == 1:
        return next(iter(tracks.values()))
    start = min(first[i] for i in tracks)
    offsets = {i: int(round((first[i] - start) * SR)) for i in tracks}
    mix = np.zeros(max(offsets[i] + len(t) for i, t in tracks.items()), dtype=np.float32)
    for i, t in tracks.items():
        mix[offsets[i]: offsets[i] + len(t)] += t
    return np.clip(mix, -1.0, 1.0)


# --- Kaldi 호환 fbank: WeSpeaker 학습 전처리와 같은 설정 (80 mel, 25ms/10ms, hamming, preemph 0.97, CMN) ---
def _mel_banks(n_mels=80, n_fft=512, sr=SR, low=20.0):
    def mel(f):
        return 1127.0 * np.log(1.0 + f / 700.0)

    mel_low, mel_high = mel(low), mel(sr / 2)
    delta = (mel_high - mel_low) / (n_mels + 1)
    b = np.arange(n_mels)[:, None]
    left = mel_low + b * delta
    center, right = left + delta, left + 2 * delta
    m = mel((sr / n_fft) * np.arange(n_fft // 2))[None, :]
    w = np.maximum(0.0, np.minimum((m - left) / (center - left), (right - m) / (right - center)))
    return np.pad(w, ((0, 0), (0, 1)))  # (80, 257): 나이키스트 열은 0


MEL = _mel_banks()
WIN = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(400) / 399)
EPS = float(np.finfo(np.float32).eps)


def fbank(wav):
    x = wav.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    if n < 10:
        return None
    fr = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    fr = fr - fr.mean(axis=1, keepdims=True)
    prev = np.concatenate([fr[:, :1], fr[:, :-1]], axis=1)
    fr = (fr - 0.97 * prev) * WIN
    spec = np.abs(np.fft.rfft(fr, n=512)) ** 2
    feats = np.log(np.maximum(spec @ MEL.T, EPS))
    feats -= feats.mean(axis=0, keepdims=True)
    return feats.astype(np.float32)


def model_path():
    try:  # 캐시가 있으면 네트워크에 묻지 않는다
        return hf_hub_download(REPO, MODEL, local_files_only=True)
    except Exception:
        print("[화자 모델] 최초 1회 다운로드 (26.5MB)", flush=True)
        return hf_hub_download(REPO, MODEL)


class Embedder:
    def __init__(self):
        self.sess = ort.InferenceSession(model_path(), providers=["CPUExecutionProvider"])

    def __call__(self, wav):
        f = fbank(wav)
        if f is None:
            return None
        e = self.sess.run(None, {"feats": f[None]})[0][0]
        return e / (np.linalg.norm(e) + 1e-9)


def parse_srt(path):
    text = open(path, encoding="utf-8-sig").read()
    pat = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    segs = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().splitlines()
        for i, ln in enumerate(lines):
            m = pat.search(ln)
            if m:
                g = list(map(int, m.groups()))
                s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                segs.append({"start": s, "end": e, "text": " ".join(lines[i + 1:]).strip()})
                break
    return segs


def cluster(emb, n_speakers=None, threshold=0.5):
    """평균 연결 응집 클러스터링(코사인 유사도). n_speakers가 있으면 그 수까지, 없으면 최대 유사도 < threshold에서 멈춘다."""
    n = len(emb)
    sim = emb @ emb.T
    np.fill_diagonal(sim, -np.inf)
    size = np.ones(n)
    label = np.arange(n)
    k = n
    while k > 1:
        i, j = np.unravel_index(np.argmax(sim), sim.shape)
        if n_speakers is None and sim[i, j] < threshold:
            break
        if n_speakers is not None and k <= n_speakers:
            break
        new = (sim[i] * size[i] + sim[j] * size[j]) / (size[i] + size[j])
        sim[i, :] = new
        sim[:, i] = new
        sim[i, i] = -np.inf
        sim[j, :] = -np.inf
        sim[:, j] = -np.inf
        size[i] += size[j]
        label[label == j] = i
        k -= 1
    return label


def absorb_small(emb, label, dur, n_speakers=None, min_share=MIN_SHARE):
    """짧은 맞장구만 모인 작은 묶음을 가장 가까운 큰 묶음(화자)에 붙인다.
    짧은 구간은 목소리 특징이 불안정해 기준 유사도에 못 미치고 각자 한 명으로 남기 때문이다: 그대로 두면 화자가 실제보다 훨씬 많이 나온다.
    n_speakers가 있으면 발언 시간 상위 N묶음, 없으면 전체 발언의 min_share 이상인 묶음만 화자로 남긴다."""
    ids = np.unique(label)
    talk = np.array([dur[label == l].sum() for l in ids])
    if n_speakers:
        keep = ids[np.argsort(-talk)[:n_speakers]]
    else:
        keep = ids[talk >= min_share * talk.sum()]
        if len(keep) == 0:
            keep = ids[[int(np.argmax(talk))]]
    cents = np.stack([emb[label == l].mean(axis=0) for l in keep])
    cents /= np.linalg.norm(cents, axis=1, keepdims=True)
    out = label.copy()
    for i in np.where(~np.isin(label, keep))[0]:
        out[i] = keep[int(np.argmax(cents @ emb[i]))]
    return out


def label(i):
    """0→A … 25→Z, 26→AA, 27→AB … (엑셀 열 이름 방식. 27명 이상이어도 글자만 쓴다)"""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(ord("A") + r) + s
    return s


def ts(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def run(media, srt=None, speakers=None, threshold=0.5, out=None, debug=None):
    base = os.path.splitext(str(media))[0]
    srt = srt or base + ".srt"
    out = out or str(filenames.find(os.path.dirname(base), os.path.basename(base), filenames.SPEAKERS))
    if not os.path.isfile(srt):
        sys.exit(f"받아쓰기 결과(.srt)가 없습니다: {srt}\n먼저 {words.tool('transcribe')} 로 받아쓰세요.")

    segs = parse_srt(srt)
    if not segs:
        sys.exit("받아쓴 구간이 없습니다.")
    print(f"[화자 구분] {len(segs)}구간", flush=True)
    wav = load_audio(media)
    emb = Embedder()

    vecs, idx = [], []
    for k, s in enumerate(segs):
        st, en = s["start"], s["end"]
        if en - st < MIN_SEC:
            c = (st + en) / 2
            st, en = max(0.0, c - MIN_SEC / 2), c + MIN_SEC / 2
        s["emb"] = emb(wav[int(st * SR):int(en * SR)])
        s["chunks"] = []
        if s["end"] - s["start"] >= CHECK_SEC:
            t = s["start"]
            while t + CHUNK_SEC <= s["end"] + 0.5:
                cv = emb(wav[int(t * SR):int(min(t + CHUNK_SEC, s["end"]) * SR)])
                if cv is not None:
                    s["chunks"].append((t, cv))
                t += CHUNK_SEC
        if s["emb"] is not None:
            vecs.append(s["emb"])
            idx.append(k)

    E = np.stack(vecs)
    dur = np.array([segs[k]["end"] - segs[k]["start"] for k in idx])
    lab = cluster(E, None, threshold)
    if speakers and len(set(lab)) < speakers:
        lab = cluster(E, speakers, threshold)  # 묶음이 지정 인원보다 적으면 예전처럼 N명이 될 때까지만 합친다
    else:
        lab = absorb_small(E, lab, dur, speakers)

    names = {}  # 첫 등장 순으로 A, B, C…
    for l in lab:
        names.setdefault(l, label(len(names)))
    for k, l in zip(idx, lab):
        segs[k]["spk"] = names[l]
    cents = {}
    for l, nm in names.items():
        c = E[lab == l].mean(axis=0)
        cents[nm] = c / np.linalg.norm(c)

    for s in segs:
        s.setdefault("spk", "?")
        s["flag"] = ""
        own = cents.get(s["spk"])
        for t, cv in s["chunks"]:
            best = max(cents, key=lambda nm: float(cv @ cents[nm]))
            if own is not None and best != s["spk"] and float(cv @ cents[best]) - float(cv @ own) > 0.1:
                s["flag"] = filenames.maybe(ts(t), best)
                break

    talk = {}
    for s in segs:
        talk[s["spk"]] = talk.get(s["spk"], 0.0) + (s["end"] - s["start"])

    paras, cur = [], None  # 같은 화자 연속 구간은 한 단락으로
    for s in segs:
        if cur and cur["spk"] == s["spk"] and not cur["flag"] and not s["flag"]:
            cur["text"] += " " + s["text"]
        else:
            cur = {"start": s["start"], "spk": s["spk"], "text": s["text"], "flag": s["flag"]}
            paras.append(cur)

    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# Speaker separation (estimated) — speakers: {len(names)} / source: {os.path.basename(str(media))}\n")
        f.write(filenames.TALK + ", ".join(f"{filenames.speaker(k)} {ts(v)}" for k, v in sorted(talk.items(), key=lambda kv: (len(kv[0]), kv[0]))) + "\n\n")
        for p in paras:
            f.write(f"[{ts(p['start'])}] {filenames.speaker(p['spk'])}: {p['text']}{p['flag']}\n\n")

    if debug:
        with open(debug, "w", encoding="utf-8") as f:
            f.write(f"speakers={len(names)} threshold={threshold} fixed={speakers}\n")
            for k, s in enumerate(segs):
                sims = " ".join(f"{nm}={float(s['emb'] @ c):.2f}" for nm, c in cents.items()) if s["emb"] is not None else "-"
                f.write(f"{k:03d} [{ts(s['start'])}-{ts(s['end'])}] {s['spk']} {sims} | {s['text'][:30]}{s['flag']}\n")

    print(f"[화자 구분 완료] {len(names)}명\n  {out}", flush=True)
    try:  # 이름 붙이기는 덤이다. 실패해도 화자 구분 결과는 남는다
        import speakers

        guessed = speakers.after_diarize(out, cents, talk, os.path.basename(str(media)))
        if guessed:
            print("[화자 이름(추정)] " + ", ".join(guessed), flush=True)
    except Exception as e:
        print(f"[화자 이름] 건너뜀: {e}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="받아쓰기 결과에 화자 구분(추정)을 붙인다")
    ap.add_argument("media", help="원본 동영상/음성 파일")
    ap.add_argument("--srt", help="받아쓰기 .srt (생략 시 원본과 같은 이름)")
    ap.add_argument("--speakers", type=int, help="화자 수를 알면 지정 (발언 시간 상위 N묶음을 화자로 남긴다)")
    ap.add_argument("--threshold", type=float, default=0.5, help="자동 결정 시 같은 화자로 볼 최소 유사도 (기본 0.5)")
    ap.add_argument("--out", help="결과 파일 경로 (생략 시 <이름>_speakers.txt)")
    ap.add_argument("--debug", help="구간별 유사도를 쓸 파일 (기준값 조정용)")
    a = ap.parse_args()
    run(a.media, a.srt, a.speakers, a.threshold, a.out, a.debug)


if __name__ == "__main__":
    main()
