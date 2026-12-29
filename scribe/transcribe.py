# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""로컬 받아쓰기. 엔진(Mac: mlx-whisper, Windows: faster-whisper)으로 받아쓰고, 필요하면 diarize.py로 화자를 붙인다.

이 파일은 앞단이다: 인자, 용어, 소리 읽기, 사람이 보는 줄과 앱이 읽는 진행 줄, 규칙 치환, 결과 파일, 뒤 차례(화자 구분 → 회의록).
모델을 읽고 받아쓰는 일은 엔진이 한다(engines.py에 약속, engine_mlx.py · engine_fw.py에 엔진마다의 설정과 까닭).

- 모델: 기본 large-v3(약 3.1GB). 최초 1회만 내려받고 이후엔 캐시(~/.cache/huggingface/hub)를 쓴다. 음성은 밖으로 보내지 않는다.
- 디코딩: ffmpeg을 쓰지 않고 diarize.load_audio()(PyAV 내장 디코더, 16kHz mono float32)로 읽은 배열을 엔진에 넘긴다.
- 말소리만 골라 받아쓰고(VAD) 시각을 원래 파일 기준으로 되돌린다. --no-vad로 끌 수 있다.

사용 (Mac은 transcribe.sh, Windows는 transcribe.cmd):
    transcribe.sh <파일> [--lang ko|ja|en] [--model large-v3] [--out <폴더>] [--diarize] [--speakers N] [--minutes]
                  [--terms <값>] [--no-replace] [--no-vad]
    --terms <이름>            → <데이터 폴더>/terms/<이름>.txt  (데이터 폴더: scribe.sh where / scribe.cmd where)
    --terms ~/용어.txt        → 파일
    --terms "용어1,용어2"      → 쉼표 목록
    용어 파일 형식과 쓰임(힌트, 규칙 치환)은 terms.py. 정식 표기를 위에서부터 223토큰까지 힌트로 넣고,
    `=` 뒤에 적힌 잘못된 표기는 받아쓴 글에서 정식 표기로 바꾼다(--no-replace로 끔).
결과: 입력 파일과 같은 폴더(또는 --out)에 <이름>.txt (줄마다 [hh:mm:ss] 텍스트), <이름>.srt
    그 이름으로 다른 파일이 이미 있으면 덮어쓰지 않고 <이름>_set-aside.txt 같은 이름으로 바꿔 둔다.
"""
import argparse
import os
import sys
import time

import engines
import filenames
import home
import progress
import terms as term_master
from diarize import SR, load_audio, ts
from engines import model_repo  # noqa: F401  (다른 곳이 이 이름으로 찾는다: models.py의 설명, tests/test_models.py)
from transcript import hms_ms, line_printer, make_room, progress_printer, real_segments, result_name, srt_ts  # noqa: F401  (같은 까닭)


def main(argv=None, engine=None):
    engine = engine or engines.load()   # 이때 엔진 패키지가 올라온다
    ap = argparse.ArgumentParser(description=f"로컬 받아쓰기 ({engine.ABOUT})")
    ap.add_argument("media", help="동영상/음성 파일")
    ap.add_argument("--lang", help="언어 코드 (ko, ja, en …). 생략 시 말소리 앞 30초로 판정")
    ap.add_argument("--model", default="large-v3", help="모델 이름 (기본 large-v3) 또는 HF 저장소/로컬 폴더")
    ap.add_argument("--out", help="결과 폴더 (생략 시 입력 파일과 같은 폴더)")
    ap.add_argument("--diarize", action="store_true", help="받아쓰기 후 화자 구분")
    ap.add_argument("--speakers", type=int, help="화자 수 (지정하면 화자 구분도 켜진다)")
    ap.add_argument("--terms", help="용어 마스터: 이름(<데이터 폴더>/terms/<이름>.txt) · 파일 경로 · 쉼표 목록")
    ap.add_argument("--no-replace", action="store_true", help="용어 마스터의 규칙 치환(= 뒤의 표기 → 정식 표기)을 끈다")
    ap.add_argument("--minutes", action="store_true", help="받아쓰기 뒤에 회의록과 용어 제안까지 만든다 (애드온 필요)")
    ap.add_argument("--no-vad", action="store_true", help="VAD(무음 잘라내기)를 끈다. 작은 목소리가 빠질 때만")
    a = ap.parse_args(argv)

    src = os.path.abspath(a.media)
    if not os.path.isfile(src):
        sys.exit(f"파일이 없습니다: {src}")
    out_dir = os.path.abspath(a.out) if a.out else os.path.dirname(src)
    os.makedirs(out_dir, exist_ok=True)
    name = result_name(src)
    txt_path = os.path.join(out_dir, name + ".txt")
    srt_path = os.path.join(out_dir, name + ".srt")

    loaded = None
    if a.terms:  # 모델(3GB)을 읽기 전에 용어부터 확인한다
        try:
            loaded = term_master.load(a.terms, home.data_dir())
        except FileNotFoundError as e:
            sys.exit(str(e))
        if not loaded.terms:
            sys.exit(f"용어가 비어 있습니다: {loaded.file or a.terms}")

    t0 = time.time()
    print(f"[모델 로드] {a.model} ({engine.ABOUT})", flush=True)
    progress.emit("load")
    eng = engine.load(a.model)

    try:   # 소리는 모델 뒤에 읽는다: 못 읽는 파일이어도 [모델 로드] 줄은 나온 뒤다
        audio = load_audio(src)
    except Exception as e:
        sys.exit(f"음성을 읽지 못했습니다: {src}\n{type(e).__name__}: {e}")
    if audio.size == 0:
        sys.exit(f"음성이 비어 있습니다: {src}")

    lang = eng.prepare(audio, a.lang, vad=not a.no_vad)   # 말소리 찾기, 언어 판정
    print(f"[언어] {lang or '-'} / 길이 {hms_ms(len(audio) / SR)}", flush=True)

    fix = show = None  # 규칙 치환: fix는 결과 파일용(횟수를 센다), show는 진행 출력용
    hot, words = [], ""   # 용어 힌트: 토큰과 글자. 엔진이 제게 맞는 것을 쓴다
    if loaded:
        hot, used = term_master.hint(loaded.terms, eng.encode)
        words = "、".join(t.canonical for t in loaded.terms[:used])
        n = len(loaded.terms)
        count = f"{n}개" if used == n else f"{n}개 중 {used}개 힌트"
        print(f"[용어] {count} / {len(hot)}토큰 ({loaded.file.name if loaded.file else '쉼표 목록'})", flush=True)
        if loaded.looked:
            print(f"  ({loaded.looked} 파일이 없어 「{a.terms}」를 용어 하나로 읽었습니다)", flush=True)
        if not a.no_replace:
            fix, show = term_master.Replacer(loaded.terms), term_master.Replacer(loaded.terms)

    segs = []
    if eng.has_speech:
        total = len(audio) / SR
        progress.emit("transcribe", 0.0, total)
        # 도는 동안 나오는 줄은 진행을 보이는 것이고(show), 결과 파일에는 엔진이 끝나고 돌려준 구간만 들어간다(fix)
        for s in eng.transcribe(line_printer(show or (lambda s: s), total), tokens=hot, words=words):
            segs.append({"start": s["start"], "end": s["end"], "text": fix(s["text"]) if fix else s["text"]})

    aside = make_room(txt_path, srt_path)
    if aside:
        note = f"이름이 같은 파일이 이미 있어 덮어쓰지 않고 이름을 바꿔 저장했습니다: {', '.join(map(filenames.tail, aside))}"
        print("\n  ".join([f"[알림] {note}", *map(str, aside)]), flush=True)
        progress.tell(note)
    with open(txt_path, "w", encoding="utf-8") as f:
        for s in segs:
            f.write(f"[{ts(s['start'])}] {s['text']}\n")
    with open(srt_path, "w", encoding="utf-8") as f:
        for i, s in enumerate(segs, 1):
            f.write(f"{i}\n{srt_ts(s['start'])} --> {srt_ts(s['end'])}\n{s['text']}\n\n")

    if fix and fix.counts:
        print("[치환] " + ", ".join(fix.summary()), flush=True)
    print(f"[완료] {time.time() - t0:.0f}초\n  {txt_path}\n  {srt_path}", flush=True)

    if a.diarize or a.speakers:
        from diarize import run
        progress.emit("diarize")

        run(src, srt=srt_path, speakers=a.speakers, out=str(filenames.find(out_dir, name, filenames.SPEAKERS)))

    if a.minutes:
        import cli

        sys.exit(cli.main(["minutes", txt_path] + (["--terms", a.terms] if a.terms else [])))


if __name__ == "__main__":
    main()
