# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""새 버전이 나왔는지 본다. 알리기만 한다: 내려받거나 설치하지 않는다.

릴리스의 latest 주소가 어디로 이어지는지만 본다(…/tag/v<버전>). get.sh의 --latest와 같은 방법이다: API가 아니라 로그인과 횟수 제한이 없다.
보내는 것은 그 주소에 대한 요청뿐이다. 회의 내용, 설치된 버전, 이 PC의 정보를 보내지 않는다.
답은 몇 시간 기억한다. 화면을 열 때마다 밖으로 묻지 않는다.
"""
import http.client
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

import about
import brain

FRESH = 6 * 3600     # 받은 답을 믿는 시간(초)
RETRY = 30 * 60      # 답을 받지 못했을 때 다시 묻기까지
TIMEOUT = 6          # 한 번 묻는 데 기다리는 시간
HOPS = 5             # 따라가는 주소의 수(저장소 이름이 바뀌었을 때 한 번 더 넘긴다)
TAG = re.compile(r"/releases/tag/v(\d+(?:\.\d+)*)$")


def from_address(url):
    """…/releases/tag/v0.4.9 → "0.4.9". 릴리스의 주소가 아니면 None"""
    m = TAG.search(url or "")
    return m.group(1) if m else None


def _numbers(version):
    try:
        return tuple(int(part) for part in version.split("."))
    except (AttributeError, ValueError):
        return None


def newer(latest, current):
    a, b = _numbers(latest), _numbers(current)
    return bool(a and b and a > b)


def fetch():
    """latest 주소가 끝내 이어지는 주소. 알 수 없으면 None"""
    url = about.RELEASES + "/latest"
    host = urlsplit(url).hostname
    for _ in range(HOPS):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "local-meeting-scribe"})
        try:
            with brain.open_url(req, TIMEOUT):   # 인터넷으로 가는 요청은 모두 이 한 곳을 거친다. 넘기라는 답은 따라가지 않고 오류로 온다
                return url   # 더 넘기지 않는다: 여기가 끝이다
        except urllib.error.HTTPError as e:
            there = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
            if not there:
                return None
            url = urljoin(url, there)
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname != host:
                return None   # 다른 곳으로 넘기면 따라가지 않는다
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            return None
    return None


class Checker:
    """최신 버전을 묻고 기억한다. 한 번에 하나만 묻는다."""

    def __init__(self, fetch=fetch, clock=time.monotonic):
        self.fetch, self.clock = fetch, clock
        self._lock = threading.Lock()
        self._at = None
        self._latest = None

    def latest(self):
        with self._lock:
            now = self.clock()
            if self._at is not None and now - self._at < (FRESH if self._latest else RETRY):
                return self._latest
            try:
                found = from_address(self.fetch())
            except Exception:   # 알림 하나 때문에 화면이 서지 않게 한다
                found = None
            self._latest, self._at = found, now
            return found
