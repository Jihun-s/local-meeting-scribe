# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""API 키 보관: OS의 비밀번호 보관함(Windows 자격 증명 관리자, Mac 키체인)에만 둔다. 설정 파일이나 기록에는 쓰지 않는다.

키는 주소(https://api.example.com)마다 따로 둔다: 주소를 바꾸면 그 주소의 키를 찾으므로, 받은 곳이 아닌 서버로 가지 않는다.
테스트는 SCRIBE_KEYS_FILE이 가리키는 파일을 대신 쓴다(진짜 보관함을 건드리지 않게). 여기서는 표준 라이브러리만 쓴다.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

SERVICE = "local-meeting-scribe"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_KEY = re.compile(r"[!#-&(-\[\]-~]{1,1000}")   # 공백 없는 ASCII. 따옴표와 역슬래시는 뺀다(security에 넘기는 줄에서 뜻이 있는 글자)


class Unavailable(Exception):
    """받을 수 없는 키이거나 보관함을 쓸 수 없다. 글은 화면에 그대로 보여 준다."""


def origin(url):
    """키의 주인인 서버: 방식 + 이름 + 포트. 경로와, 주소에 적힌 이름·비밀번호는 뺀다."""
    parts = urlsplit(url)
    host, port = (parts.hostname or "").lower(), parts.port
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}" + ("" if port in (None, {"https": 443, "http": 80}.get(parts.scheme)) else f":{port}")


def may_send(url):
    """이 주소로 키를 보내도 되는가: https이거나 이 PC의 서버"""
    parts = urlsplit(url)
    return bool(parts.hostname) and (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS))


def clean(text):
    """붙여 넣은 키의 앞뒤 빈칸을 뗀다. 키로 볼 수 없으면 Unavailable"""
    text = text.strip()
    if not _KEY.fullmatch(text):
        raise Unavailable("API 키를 읽지 못했습니다. 공백이나 따옴표 없이 키만 붙여 넣으세요.")
    return text


def get(url):
    """이 주소의 키. 없거나 보관함을 쓸 수 없으면 None"""
    store = _store()
    return store.get(origin(url)) if store else None


def put(url, key):
    key = clean(key)
    if not may_send(url):
        raise Unavailable("API 키는 https 주소에만 사용할 수 있습니다.")
    store = _store()
    if store is None:
        raise Unavailable("이 운영체제에는 API 키를 저장할 보관함이 없습니다.")
    store.put(origin(url), key)


def drop(url):
    store = _store()
    if store:
        store.drop(origin(url))


def _store():
    path = os.environ.get("SCRIBE_KEYS_FILE")
    if path:
        return FileStore(path)
    if sys.platform == "win32":
        return CredentialStore()
    if sys.platform == "darwin":
        return KeychainStore()
    return None


class FileStore:
    """시험용"""

    def __init__(self, path):
        self.path = Path(path)

    def _all(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def get(self, name):
        return self._all().get(name)

    def put(self, name, key):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({**self._all(), name: key}), encoding="utf-8")

    def drop(self, name):
        left = {k: v for k, v in self._all().items() if k != name}
        if self.path.exists():
            self.path.write_text(json.dumps(left), encoding="utf-8")


class KeychainStore:
    """Mac의 키체인. 키는 명령줄에 싣지 않고 security의 표준 입력으로 준다(다른 프로그램이 ps로 볼 수 있다)."""

    TOOL = "/usr/bin/security"

    def __init__(self, run=subprocess.run):
        self._run = run

    def _call(self, args, text=None):
        try:
            return self._run([self.TOOL, *args], input=text, capture_output=True, text=True, encoding="utf-8", timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None

    def get(self, name):
        done = self._call(["find-generic-password", "-s", SERVICE, "-a", name, "-w"])
        return (done.stdout.strip() or None) if done and done.returncode == 0 else None

    def put(self, name, key):
        self._call(["-i"], f'add-generic-password -U -s "{SERVICE}" -a "{name}" -w "{key}"\n')
        if self.get(name) != key:   # security -i 는 안에서 돈 명령이 실패해도 0으로 끝날 수 있다
            raise Unavailable("키체인에 API 키를 저장하지 못했습니다. 키체인이 잠겨 있는지 확인하세요.")

    def drop(self, name):
        self._call(["delete-generic-password", "-s", SERVICE, "-a", name])


class CredentialStore:
    """Windows 자격 증명 관리자(「Windows 자격 증명」의 일반 자격 증명). 이 PC의 이 사용자만 읽는다."""

    GENERIC, THIS_PC = 1, 2

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

        self._ct, self._Credential = ctypes, Credential
        self._api = api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
        api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        for call in (api.CredReadW, api.CredWriteW, api.CredDeleteW):
            call.restype = wintypes.BOOL
        api.CredFree.argtypes, api.CredFree.restype = [ctypes.c_void_p], None

    def get(self, name):
        found = self._ct.POINTER(self._Credential)()
        if not self._api.CredReadW(f"{SERVICE}:{name}", self.GENERIC, 0, self._ct.byref(found)):
            return None
        try:
            one = found.contents
            return self._ct.string_at(one.CredentialBlob, one.CredentialBlobSize).decode("utf-16-le", "replace") or None
        finally:
            self._api.CredFree(found)

    def put(self, name, key):
        blob = key.encode("utf-16-le")
        one = self._Credential(Type=self.GENERIC, TargetName=f"{SERVICE}:{name}", CredentialBlobSize=len(blob), Persist=self.THIS_PC, UserName="API key")
        one.CredentialBlob = self._ct.cast(self._ct.create_string_buffer(blob, len(blob)), self._ct.POINTER(self._ct.c_char))
        if not self._api.CredWriteW(self._ct.byref(one), 0):
            raise Unavailable(f"자격 증명 관리자에 API 키를 저장하지 못했습니다 (오류 {self._ct.get_last_error()}).")

    def drop(self, name):
        self._api.CredDeleteW(f"{SERVICE}:{name}", self.GENERIC, 0)
