# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""오래 걸리는 일(받아쓰기, 회의록)을 한 번에 하나씩 돌린다.

지금의 명령을 자식 프로세스로 그대로 돌린다: 시험해 둔 길을 타고, 끝나면 모델이 쓰던 메모리가 풀린다.
진행은 명령이 내는 진행 줄(`@progress …`, progress.py)로만 읽는다. 상태는 메모리에만 둔다:
어디까지 됐는지는 결과 파일이 있는지로 알 수 있으므로, 앱을 다시 켜면 남은 일만 다시 시키면 된다.
"""
import collections
import itertools
import os
import subprocess
import threading
import time

import progress

ACTIVE = ("queued", "running")
KEEP = 30          # 끝난 일은 이만큼만 기억한다
TAIL = 30          # 사람이 읽는 출력의 마지막 줄 수 (실패했을 때 보여 준다)
KILL_AFTER = 5.0   # 멈추라고 한 뒤 이만큼 기다려도 안 끝나면 강제로 끝낸다


class Jobs:
    def __init__(self, on_done=lambda job: None):
        self._lock = threading.Condition()
        self._jobs = collections.OrderedDict()   # id → job
        self._ids = itertools.count(1)
        self._closed = False
        self._on_done = on_done
        self._worker = threading.Thread(target=self._work, daemon=True)
        self._worker.start()

    # --- 바깥에서 ---

    def add(self, key, kind, title, argv, env=None):
        """일을 줄에 세운다. 같은 회의(key)의 일이 이미 줄에 있거나 돌고 있으면 그 일을 돌려준다."""
        with self._lock:
            for job in self._jobs.values():
                if job["key"] == key and job["state"] in ACTIVE:
                    return self._public(job)
            job = {"id": f"j{next(self._ids)}", "key": key, "kind": kind, "title": title, "state": "queued",
                   "stage": None, "done": None, "total": None, "code": None, "tail": collections.deque(maxlen=TAIL),
                   "started": None, "ended": None,   # 돌기 시작한 때와 끝난 때 (time.time). 줄에 서 있던 시간은 넣지 않는다
                   "_argv": [str(a) for a in argv], "_env": dict(env or {}), "_proc": None, "_stop": False}
            self._jobs[job["id"]] = job
            finished = [i for i, j in self._jobs.items() if j["state"] not in ACTIVE]
            for old in finished[:-KEEP]:
                del self._jobs[old]
            self._lock.notify_all()
            return self._public(job)

    def get(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return self._public(job) if job else None

    def active(self, key):
        with self._lock:
            return next((self._public(j) for j in self._jobs.values() if j["key"] == key and j["state"] in ACTIVE), None)

    def latest(self, key):
        """그 회의의 마지막 일 (끝났든 아니든). 없으면 None"""
        with self._lock:
            return next((self._public(j) for j in reversed(self._jobs.values()) if j["key"] == key), None)

    def snapshot(self):
        with self._lock:
            return [self._public(j) for j in self._jobs.values()]

    def cancel(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["state"] not in ACTIVE:
                return False
            job["_stop"] = True
            if job["state"] == "queued":
                job["state"] = "cancelled"
            proc = job["_proc"]
        if proc is not None:
            self._stop(proc)
        return True

    def close(self):
        """앱을 끝낼 때: 줄을 비우고 도는 일을 멈춘다."""
        with self._lock:
            self._closed = True
            ids = [i for i, j in self._jobs.items() if j["state"] in ACTIVE]
            self._lock.notify_all()
        for job_id in ids:
            self.cancel(job_id)
        self._worker.join(KILL_AFTER + 5)

    # --- 안에서 ---

    @staticmethod
    def _public(job):
        return {k: (list(v) if k == "tail" else v) for k, v in job.items() if not k.startswith("_")}

    @staticmethod
    def _stop(proc):
        if proc.poll() is None:
            proc.terminate()
            late = threading.Timer(KILL_AFTER, lambda: proc.poll() is None and proc.kill())
            late.daemon = True   # 앱을 끝낼 때 다 될 때까지 기다리지 않게. close()는 도는 일이 끝날 때까지 기다린다
            late.start()

    def _next(self):
        with self._lock:
            while True:
                if self._closed:
                    return None
                job = next((j for j in self._jobs.values() if j["state"] == "queued"), None)
                if job:
                    job["state"] = "running"
                    job["started"] = time.time()
                    return job
                self._lock.wait()

    def _work(self):
        while True:
            job = self._next()
            if job is None:
                return
            code = None
            try:
                proc = subprocess.Popen(
                    job["_argv"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                    errors="replace", env={**os.environ, "PYTHONUTF8": "1", **job["_env"], "SCRIBE_PROGRESS": "1"})
            except OSError as e:
                with self._lock:
                    job["tail"].append(f"실행하지 못했습니다: {e}")
            else:
                with self._lock:
                    job["_proc"] = proc
                    stop = job["_stop"]
                if stop:  # 시작하는 사이에 취소됐다
                    self._stop(proc)
                with proc.stdout:
                    for raw in proc.stdout:
                        line = raw.rstrip("\n")
                        mark = progress.parse(line)
                        with self._lock:
                            if mark and "message" in mark:   # 끝난 뒤에도 화면에 남길 말. 말이 있는 일에만 이 자리가 있다
                                job["message"] = "\n".join(filter(None, [job.get("message"), mark["message"]]))
                            elif mark:
                                job.update(stage=mark["stage"], done=mark.get("done"), total=mark.get("total"))
                            elif line.strip():
                                job["tail"].append(line)
                code = proc.wait()
            with self._lock:
                job["_proc"] = None
                job["ended"] = time.time()
                job["code"] = None if job["_stop"] else code
                job["state"] = "cancelled" if job["_stop"] else "done" if code == 0 else "failed"
                done = self._public(job)
            try:
                self._on_done(done)
            except Exception:  # 알림이 실패해도 다음 일은 돌아야 한다
                pass
