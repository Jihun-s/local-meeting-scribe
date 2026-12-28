# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ollama 모델 받기: `python pull.py <모델> [서버 주소]`. 앱의 작업 줄이 돌린다(진행 줄은 progress.py)."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brain  # noqa: E402
import progress  # noqa: E402


def main(argv):
    model, base = argv[0], (argv[1] if len(argv) > 1 else "http://127.0.0.1:11434").rstrip("/")
    if urlparse(base).hostname not in brain.LOCAL_HOSTS:
        print(f"이 PC의 Ollama가 아닙니다: {base}")
        return 1
    print(f"[모델 받기] {model}", flush=True)
    progress.emit("pull")
    req = urllib.request.Request(base + "/api/pull", data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    last, status = None, ""
    try:
        with brain.open_url(req, 600) as res:
            for raw in res:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if line.get("error"):
                    print(f"받지 못했습니다: {line['error']}", flush=True)
                    return 1
                if line.get("status") and line["status"] != status:
                    status = line["status"]
                    print(f"  {status}", flush=True)
                total, done = line.get("total"), line.get("completed")
                if isinstance(total, int) and isinstance(done, int) and total > 0:
                    mark = (done * 200 // total, total)   # 0.5%마다 한 줄
                    if mark != last:
                        last = mark
                        progress.emit("pull", done, total)
    except (urllib.error.URLError, OSError) as e:
        print(f"Ollama 서버에 연결하지 못했습니다 ({base}): {e}", flush=True)
        return 1
    print("[모델 받기 완료]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
