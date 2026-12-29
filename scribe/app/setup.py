# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""준비 화면이 쓰는 것: 권한이 어디까지 됐는지, macOS에 요청하기, 시험 녹음.

단계와 판정은 명령줄(`./record.sh --setup`, permissions.py)과 같다. 화면은 기다리지 않고 상태를 물어 가며 그린다.
macOS가 묻는 창은 사용자가 답할 때까지 열려 있으므로, 요청과 시험 녹음은 뒤에서 돌리고 상태만 알려 준다.
"""
import threading
from pathlib import Path

import about
import models
import permissions
import record
import words

WHISPER = models.ITEMS[0]["repo"]   # 받아쓰기의 기본 모델
KINDS = ("screen", "mic")


class Refused(Exception):
    """할 수 없는 요청. 글은 화면에 그대로 보여 준다."""


def transcribe_model():
    """받아쓰기 모델이 이 PC에 받아져 있는가 (없으면 첫 받아쓰기 때 받는다)"""
    return {"name": WHISPER, "present": models.present(models.ITEMS[0])}


class Setup:
    def __init__(self):
        self._lock = threading.Lock()
        self._asking = None    # 지금 macOS에 요청 중인 권한
        self._asked = []       # 이 앱이 켜진 뒤 macOS에 한 번 물은 권한 (화면: 다음부터는 설정만 연다)
        self._forgot = []      # 이전 기록을 지운 권한 (화면: 지웠다고 알리고 다음에 할 일을 말한다)
        self._trial = None     # None | {"state": "running"} | {"state": "done", ok, error, system, mic}

    def state(self):
        with self._lock:
            asking, asked, trial = self._asking, list(self._asked), dict(self._trial) if self._trial else None
            forgot = list(self._forgot)
        available = record.available()
        return {"recorder": available, "host": permissions.host_app(), "reveal": bool(permissions.host_app_path()),
                "permissions": permissions.status() if available else {},
                "inputs": record.inputs() if available else None,
                "asking": asking, "asked": asked, "forget": self._can_forget(), "forgot": forgot, "trial": trial, "tried": permissions.tried(), "models": {"transcribe": transcribe_model()},
                "version": about.version(), "program": str(Path(__file__).resolve().parents[2])}

    def reveal(self):
        """권한을 받을 앱을 Finder에 띄운다 (설정의 목록에 그 앱이 없을 때 + 로 넣게)"""
        if not permissions.reveal_host():
            raise Refused("이 화면을 연 앱을 찾지 못했습니다.")

    def _can_forget(self):
        """이전 권한 기록을 지울 수 있는가: Mac이고, 이 화면을 띄운 앱이 누구인지 안다"""
        return words.SYSTEM != "win" and bool(permissions.bundle_id(permissions.host_app_path()))

    def forget(self, kind):
        """이전 권한 기록을 지우고 macOS에 다시 묻는다. 화면 녹화만.

        앱을 업데이트하거나 다시 설치한 뒤 설정의 목록에는 켜져 있는데 여기는 「안 됨」일 때 사용자가 누른다(permissions.forget).
        되는 권한은 지우지 않는다. 지운 뒤에는 처음 누른 것처럼 macOS에 묻는다.
        """
        if kind != "screen":
            raise Refused("알 수 없는 권한입니다.")
        if not self._can_forget():
            raise Refused("이 화면을 연 앱을 찾지 못했습니다.")
        with self._lock:
            if self._asking:
                raise Refused("이미 요청하는 중입니다. macOS가 표시한 창을 확인하세요.")
            self._asking = kind
        cleared = False
        try:
            if permissions.status().get(kind) == "granted":
                raise Refused("이미 켜져 있는 권한입니다.")
            if not permissions.forget(kind):
                raise Refused("이전 권한 기록을 지우지 못했습니다.")
            cleared = True
        finally:
            if not cleared:
                with self._lock:
                    self._asking = None
        with self._lock:
            if kind in self._asked:
                self._asked.remove(kind)   # macOS의 묻는 창이 다시 뜬다: 처음 누른 것으로 친다
            if kind not in self._forgot:
                self._forgot.append(kind)
        threading.Thread(target=self._ask, args=(kind,), daemon=True).start()

    def ask(self, kind):
        """그 권한의 다음 걸음을 뒤에서 한다: 처음에는 macOS에 묻고, 이미 물었거나 거부돼 있으면 설정 화면을 연다. 둘을 같이 하지 않는다."""
        if kind not in KINDS:
            raise Refused("알 수 없는 권한입니다.")
        with self._lock:
            if self._asking:
                raise Refused("이미 요청하는 중입니다. macOS가 표시한 창을 확인하세요.")
            self._asking = kind
        threading.Thread(target=self._ask, args=(kind,), daemon=True).start()

    def _ask(self, kind):
        try:
            now = permissions.status().get(kind)
            if now is None or now == "granted":
                return
            if kind == "screen" and kind not in self._asked:
                # 처음 누르면 macOS에 묻기만 한다. macOS의 창에 「시스템 설정 열기」가 있으므로 설정을 같이 열지 않는다.
                # 그 창은 앱마다 한 번만 뜨므로, 다음에 누르면 설정만 연다 (화면의 단추도 「설정 열기」로 바뀐다)
                with self._lock:
                    self._asked.append(kind)
                permissions.ask(kind)
                return
            if kind == "mic" and now == "unasked":
                permissions.ask(kind)   # 처음이면 macOS가 묻고, 답할 때까지 기다린다
                return
            permissions.open_settings("sound" if now == "nodevice" else kind)   # 직접 켜야 한다. 녹음 장치가 없으면(Windows) 소리 설정
        finally:
            with self._lock:
                self._asking = None

    def trial(self, busy=False):
        """시험 녹음 5초를 뒤에서 한다. 권한이 없거나 녹화 중이면 Refused"""
        if busy:
            raise Refused("녹화 중에는 시험 녹음을 할 수 없습니다.")
        if permissions.status().get("screen") != "granted":
            raise Refused("녹화 권한을 먼저 켜 주세요.")
        with self._lock:
            if self._trial and self._trial.get("state") == "running":
                raise Refused("이미 시험 녹음 중입니다.")
            self._trial = {"state": "running"}
        threading.Thread(target=self._try, daemon=True).start()

    def _try(self):
        try:
            got = permissions.trial_result(5)
        except Exception as e:   # 무엇이 잘못되든 화면이 멈춰 있지 않게 한다
            got = {"ok": False, "error": str(e), "system": None, "mic": None}
        if not got.get("error"):
            permissions.mark_tried()   # Windows: 다음부터는 준비 화면이 첫 화면이 아니다
        with self._lock:
            self._trial = {"state": "done", "ok": bool(got.get("ok")), "error": got.get("error"),
                           "system": got.get("system"), "mic": got.get("mic")}
