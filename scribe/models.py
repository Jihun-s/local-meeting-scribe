# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""받아쓰기·화자 구분·말소리 찾기 모델이 이 PC에 있는지 보고, 없는 것을 미리 받는다.

설치할 때 부른다(`scribe.sh models`). 받지 않아도 처음 쓸 때 받지만, 그때는 화면이 한참 멈춘 것처럼 보인다.
모델은 Hugging Face 캐시(~/.cache/huggingface/hub)에 두며, 있으면 네트워크에 묻지 않는다.

받는 동안 `[모델] <이름> 받는 중: <받은 양> / <전체> (NN%)` 줄을 낸다. 앱의 설치 화면과 준비 화면이 이 줄로 진행률을 그린다.
"""
import threading
from pathlib import Path

import quiet  # noqa: F401  (huggingface_hub보다 먼저)
from huggingface_hub import hf_hub_download, snapshot_download

import engines
import words


def items(engine=None):
    """그 엔진(생략하면 이 PC의 엔진)이 쓰는 모델들. 첫째가 받아쓰기 모델이다.
    이름은 받아쓰기 흐름이 읽는 것과 같아야 한다 (transcribe.model_repo, diarize.REPO, vad.REPO). tests/test_models.py가 확인한다."""
    engine = engine or engines.NAME
    found = [
        {"key": "transcribe", "title": "받아쓰기", "repo": engines.model_repo("large-v3", engine), "file": None, "size": "약 3.1GB"},
        {"key": "speakers", "title": "화자 구분", "repo": "Wespeaker/wespeaker-voxceleb-resnet34-LM", "file": "voxceleb_resnet34_LM.onnx", "size": "26.5MB"},
    ]
    if engine in engines.FILES:
        found[0]["only"] = engines.FILES[engine]
    if engine == "mlx":   # faster-whisper에는 말소리 찾기가 들어 있어 따로 받지 않는다
        found.append({"key": "vad", "title": "말소리 찾기", "repo": "onnx-community/silero-vad", "file": "onnx/model.onnx", "size": "2.2MB"})
    return tuple(found)


ITEMS = items()


def _get(item, local):
    if item["file"]:
        return hf_hub_download(item["repo"], item["file"], local_files_only=local)
    if item.get("only"):   # 그 엔진이 읽는 파일만 보고, 그것만 받는다
        return snapshot_download(item["repo"], local_files_only=local, allow_patterns=list(item["only"]))
    return snapshot_download(item["repo"], local_files_only=local)


def present(item):
    try:
        _get(item, True)
        return True
    except Exception:
        return False


def status():
    return [{**item, "present": present(item)} for item in ITEMS]


def cache_folder(repo):
    """그 모델이 받아지는 폴더 (Hugging Face 캐시 안)"""
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def received(folder):
    """지금까지 받은 양(바이트): 다 받은 파일과 받는 중인 파일"""
    total = 0
    try:
        for f in (Path(folder) / "blobs").iterdir():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def total_size(item):
    """그 모델의 전체 크기(바이트). 모델을 받는 곳에 묻는다. 모르면 None"""
    try:
        from huggingface_hub import HfApi
        files = HfApi().model_info(item["repo"], files_metadata=True).siblings or []
        return sum(f.size or 0 for f in files if not item["file"] or f.rfilename == item["file"]) or None
    except Exception:
        return None


def _amount(n):
    return f"{n / 1e9:.1f}GB" if n >= 1e9 else f"{round(n / 1e6)}MB"


def progress_line(item, have, total):
    if not total:
        return f"[모델] {item['title']} 받는 중: {_amount(have)}"
    return f"[모델] {item['title']} 받는 중: {_amount(have)} / {_amount(total)} ({min(99, have * 100 // total)}%)"


def _watch(item, say, stop, every):
    total, folder, last = total_size(item), cache_folder(item["repo"]), None
    while not stop.wait(every):
        line = progress_line(item, received(folder), total)
        if line != last:
            last = line
            say(line)


def fetch(say=print, every=1.0):
    """없는 모델을 받는다. 받은 것의 key 목록. 받지 못하면 그 까닭을 말하고 다음 것으로 간다(못 받은 것은 목록에 없다)."""
    got = []
    for item in ITEMS:
        if present(item):
            continue
        say(f"[모델] {item['title']} 모델을 받습니다: {item['repo']} ({item['size']})")
        stop = threading.Event()
        watcher = threading.Thread(target=_watch, args=(item, say, stop, every), daemon=True)
        watcher.start()
        try:
            _get(item, False)
        except Exception as e:
            stop.set()
            watcher.join()
            say(f"  받지 못했습니다: {e}\n  나중에 다시: {words.tool('scribe')} models  (받지 않아도 처음 쓸 때 다시 시도합니다)")
            continue
        stop.set()
        watcher.join()
        got.append(item["key"])
    return got
