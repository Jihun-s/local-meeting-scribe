# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""이 PC의 Ollama 서버를 앱이 대신 띄운다. 앱이 띄운 것만 기억하고, 끌 때도 그것만 끈다."""
import os
import shutil
import subprocess
import time
from urllib.parse import urlparse

import words

from . import connect


class Refused(Exception):
    """할 수 없는 일. 글은 화면에 그대로 보여 준다."""


class Local:
    def __init__(self, exe=None, url=None):
        self.exe, self.url, self.proc = exe, url, None

    @property
    def started(self):
        """앱이 띄운 서버가 지금 떠 있는가"""
        return self.proc is not None and self.proc.poll() is None

    def start(self, wait=10.0):
        url = self.url or connect.OLLAMA_URL
        if connect.ollama_models(url) is not None:
            return   # 이미 떠 있다. 우리가 띄운 것이 아니므로 기억하지 않는다
        exe = self.exe or shutil.which("ollama")
        if exe is None:
            raise Refused(words.ollama_missing())
        try:
            self.proc = subprocess.Popen([str(exe), "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env={**os.environ, "OLLAMA_HOST": urlparse(url).netloc})
        except OSError as e:
            raise Refused(f"Ollama 서버를 시작하지 못했습니다: {e}") from e
        deadline = time.time() + wait
        while time.time() < deadline and self.proc.poll() is None:
            if connect.ollama_models(url, timeout=0.5) is not None:
                return
            time.sleep(0.2)
        self.stop()
        raise Refused("Ollama 서버가 시작되지 않았습니다. 터미널에서 ollama serve 를 실행해 어떤 메시지가 나오는지 확인해 주세요.")

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)
