# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""이 PC 안에서만 열리는 화면 서버.

  - 127.0.0.1에서만 듣는다. 다른 기기에서는 들어올 수 없다.
  - 시작할 때 만든 열쇠가 든 주소(/?key=…)로 처음 들어와야 하고, 그 뒤로는 쿠키로 알아본다.
  - Host가 이 서버의 주소가 아니면 거절한다(DNS 재결합 방지). 상태를 바꾸는 요청은 Origin도 본다.
  - 화면은 밖에서 아무것도 받아 오지 않는다(Content-Security-Policy).
새 패키지 없이 표준 라이브러리만 쓴다.
"""
import hmac
import json
import os
import re
import secrets
import socket
import sys
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import about
import appdata
import brain
import filenames
import home
import permissions
import record
import relocate
import settings
import targets
import translate
import services
import vendors
import words

from . import actions, audio, connect, jobs, lang, library, ollama, pick, said, setup
from . import update
from . import projects, reveal, tidy, trash
from . import recording as capture   # App의 recording은 녹화 폴더다

STATIC = Path(__file__).resolve().parent / "static"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
COOKIE = "scribe_session"
CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
CHUNK = 256 * 1024
SMALL = 1 << 16   # 이보다 큰 본문은 들어와도 되는 요청인지 본 뒤에 읽는다
MAX_BODY = 16 * 1024 * 1024   # 화면이 보내는 요청 하나(JSON)의 크기 상한. 파일 올리기는 흘려 받으므로 해당하지 않는다
MOVING = "저장 위치를 옮기는 중입니다. 끝난 뒤에 다시 시도하세요."
BRINGING = "녹화 파일을 녹화 폴더로 옮기는 중입니다. 끝난 뒤에 다시 시도하세요."
_STATIC_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_ID = r"([0-9a-f]{16})"
UPLOAD = "/api/import"
PULL = Path(__file__).resolve().parent / "pull.py"
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
RUN_FIELDS = {"steps": str, "terms": (str, type(None)), "lang": (str, type(None)), "speakers": (int, type(None)),
              "model": (str, type(None))}


def _translate(lang, items):
    """{번호: 원문}을 번역 모델([translate]. 기본은 회의록을 쓰는 모델)로 번역한다 → ({번호: 번역}, 모델의 이름). 쓸 수 없으면 actions.Refused"""
    try:
        conf, name = translate.brain_conf(settings.load())
    except translate.Unavailable as e:
        raise actions.Refused(str(e)) from e
    made = brain.make(conf)
    if made is None:
        raise actions.Refused("회의록을 쓰는 모델이 연결돼 있지 않습니다. 설정에서 연결하면 번역할 수 있습니다.")
    if not name:
        return translate.run(made, items, lang), made.label
    made.label = name   # 클라우드의 명령줄 도구: 오류 글에 긴 명령줄 대신 이름을 적는다
    try:
        return translate.run(made, items, lang), name
    except brain.BrainError as e:
        raise brain.BrainError(f"{e}\n{name.split()[0]}에 로그인돼 있는지 확인하세요.") from e


def _translate_budget():
    """번역 모델에 한 번에 보낼 글자 수"""
    try:
        return translate.budget(translate.brain_conf(settings.load())[0])
    except translate.Unavailable:
        return translate.BUDGET


def _translate_width():
    """번역 모델에 동시에 물을 토막 수 (다른 회사의 모델이면 여럿, 이 PC의 모델이면 하나)"""
    return translate.width(settings.load())


KEPT_TRANSLATIONS = 48   # (회의, 무엇, 언어) 묶음을 이만큼까지 메모리에 둔다 (나머지는 캐시 폴더의 파일에서 다시 읽는다)


def _pick_files():
    """받아쓸 수 있는 파일을 고르는 창. App.__init__ 안에서는 library가 인자(회의 보관함)라 모듈을 가리키지 않으므로 여기에 둔다."""
    return pick.files(library.MEDIA)


class App:
    """서버가 다루는 상태: 어디를 읽는지, 열쇠, 듣기용 파일을 만드는 중인지, 돌고 있는 일."""

    translator = staticmethod(_translate)   # 번역할 줄들 → 번역 (테스트가 바꿔 끼운다)
    translate_budget = staticmethod(_translate_budget)
    translate_width = staticmethod(_translate_width)
    reveal = staticmethod(reveal.show)      # 폴더 열기 (테스트가 바꿔 끼운다)
    trash = staticmethod(trash.send)        # 지울 파일들 → 휴지통 (테스트가 바꿔 끼운다. 영구 삭제하지 않는다)

    def __init__(self, roots, cache_dir, library=None, data_dir=None, command=actions.command, defaults=None,
                 recording=None, memo=None, places=None):
        self.roots = [Path(r) for r in roots]
        self.cache_dir = Path(cache_dir)
        self.library = Path(library) if library else None      # 새 결과를 둘 회의 보관함 (없으면 녹화 옆)
        self.data_dir = Path(data_dir) if data_dir else None   # 용어 마스터가 있는 데이터 폴더
        self.command = command                                 # 화면의 요청 → 돌릴 명령
        self.defaults = dict(defaults or {})                   # 화면이 처음 골라 둘 값 (용어 마스터 등)
        self.recording = Path(recording) if recording else None   # 가져온 파일을 둘 녹화 폴더
        self.memo = Path(memo) if memo else None                # 복사하지 않고 쓰는 녹화의 자리를 적는 이 PC의 메모
        self._ui_memory = {}                                    # 설정 폴더가 없을 때의 화면 기억 (서버가 도는 동안만)
        self.places = places                                    # 설정에서 위의 자리들을 다시 읽는 함수 (저장 위치를 바꾼 뒤에 쓴다)
        self.pick = _pick_files                                 # OS의 파일 고르기 창 → 고른 경로들 (테스트가 바꿔 끼운다)
        self._picking = threading.Lock()                        # 그 창은 한 번에 하나만 띄운다
        self._bringing = threading.Lock()                       # 가져온 녹화를 녹화 폴더로 옮기는 중
        self._coming = None                                     # 그 녹화 {"path", "percent"}
        self._placing = threading.Lock()                        # 녹화 폴더에 넣는 것은 한 번에 하나: 이름이 같은 둘이 같은 자리를 고르지 않게 기다린다
        self._video = {}                                        # (녹화의 자리, 크기, 고친 때) → 화면 트랙이 있는가
        self._length = {}                                       # (녹화의 자리, 크기, 고친 때) → 길이(초)
        self._translating = threading.Lock()                    # 번역 요청은 한 번에 하나만 모델에 묻는다 (그 하나가 토막 여럿을 동시에 물을 수는 있다)
        self._translated = {}                                   # (회의 id, 무엇, 언어) → {"sign": 원문의 지문, "model": 이름, "texts": {번호: 번역}}
        self.translations = self.cache_dir / "translate"        # 번역을 남겨 두는 곳 (회의 폴더에는 쓰지 않는다)
        self.jobs = jobs.Jobs(on_done=self._job_done)
        self.update = update.Checker()                          # 새 버전이 나왔는지: 화면이 물을 때만 밖으로 묻는다
        self.recorder = capture.Recording(on_done=self._recorded)
        self.flasher = capture.Flash()
        self.listener = capture.Listening()   # 녹화 전 소리 확인
        self.setup = setup.Setup()
        self.ollama = ollama.Local()      # 앱이 띄운 Ollama 서버 (없으면 비어 있다)
        self.quit_choice = None           # 화면에서 끝낼 때 고른 것: 앱이 띄운 Ollama를 같이 끌지 (None이면 설정을 따른다)
        self.token = secrets.token_urlsafe(24)     # 주소에 넣는 열쇠
        self.session = secrets.token_urlsafe(24)   # 쿠키 값
        self._lock = threading.Lock()
        self._preparing, self._failed = set(), {}

    def close(self):
        self.listener.close()
        self.recorder.close()   # 녹화 중이면 파일을 마무리한다
        self.jobs.close()

    def reload(self):
        """저장 위치가 바뀌었다: 읽고 쓰는 자리를 설정에서 다시 읽는다."""
        if self.places is None:
            return
        now = self.places()
        self.roots, self.library, self.recording = [Path(r) for r in now["roots"]], now["library"], now["recording"]
        self.data_dir, self.defaults = now["data_dir"], dict(now["defaults"])

    def _job_done(self, job):
        if job["kind"] == "locations":
            self.reload()
        self._keep_run(job)

    def _keep_run(self, job):
        """회의의 일이 끝났다: 언제 시작해 언제 끝났는지를 그 회의의 정보 파일에 적는다(마지막 한 번만. 로그처럼 쌓이지 않는다)."""
        started, ended = job.get("started"), job.get("ended")
        if not started or not ended:   # 돌기 전에 취소된 일
            return
        m = self.meeting(job["key"])
        if m is None:                  # 회의의 일이 아니다 (모델 받기, 저장 위치 옮기기)
            return
        stamp = lambda t: datetime.fromtimestamp(int(t)).isoformat()   # noqa: E731
        actions.write_info(self.results(m), m, last_run={
            "kind": job["kind"], "state": job["state"], "started": stamp(started), "ended": stamp(started) if ended < started else stamp(ended),
            "seconds": max(0, int(ended) - int(started))})

    def moving(self):
        """저장 위치를 옮기는 중인가. 그동안에는 파일을 만드는 일을 시작하지 않는다."""
        return self.jobs.active("locations") is not None

    def _recorded(self, path, ok, options):
        """녹화가 끝났다: 그 회의를 찾아 두고, 고른 프로젝트에 두고, 고른 뒷일(받아쓰기, 회의록)을 줄에 세운다."""
        last = self.recorder.last
        last["then"] = options.get("then", "none")
        if not ok and last.get("ended") != "cut":
            return
        m = self.meeting_of(path)
        last["meeting"] = m.id if m else None
        if m is not None and options.get("project"):
            self._keep_project(options["project"])
            actions.write_info(self.results(m), m, project=options["project"])
        if m is None or last["then"] == "none" or not ok:   # 도중에 끊긴 것을 저절로 받아쓰지는 않는다
            return
        try:
            self.run(m, "all" if last["then"] == "minutes" else "transcribe", terms=options.get("terms") or None)
        except actions.Refused as e:
            last["message"] = (f"{last['message']} 이어서 할 작업은 시작하지 못했습니다: {e}" if last["message"]
                               else f"이어서 할 작업은 시작하지 못했습니다: {e}")

    def _files(self):
        return actions.remembered(self.memo) if self.memo else ()

    def meetings(self):
        hidden = self._hidden()
        return [m for m in self.everything() if not (hidden and self._is_hidden(m, hidden))]

    def everything(self):
        """지우면서 녹화만 남겨 둔 것까지, 이름을 쓰고 있는 회의 모두"""
        return library.scan(self.roots, self._files())

    # --- 회의 지우기: 결과(고르면 원본도)를 휴지통으로. 원본을 남기면 목록에서만 뺀다 ---

    def _hidden_file(self):
        return self.memo.with_name("hidden.json") if self.memo else None   # 이 PC의 것(경로를 적으므로 동기화되는 데이터 폴더에 두지 않는다)

    def _hidden(self):
        """지운 회의의 남겨 둔 녹화들 [(경로, 크기)]"""
        path = self._hidden_file()
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path else {}
            return [(Path(e["path"]), e["bytes"]) for e in data.get("files", []) if isinstance(e, dict)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def _write_hidden(self, entries):
        path = self._hidden_file()
        if not entries:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "files": [{"path": str(p), "bytes": n} for p, n in entries]}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    @staticmethod
    def _is_hidden(m, hidden):
        """결과가 없고, 녹화가 숨긴 것과 같은 자리·크기인가 (결과를 휴지통에서 되살리면 다시 보인다)"""
        if m.media is None or "srt" in m.files:
            return False
        try:
            size = m.media.stat().st_size
        except OSError:
            return False
        return any(n == size and library.same_path(p, m.media) for p, n in hidden)

    def unhide(self, path):
        """그 녹화를 다시 가져왔다: 숨긴 목록에서 뺀다."""
        hidden = self._hidden()
        left = [(p, n) for p, n in hidden if not library.same_path(p, path)]
        if len(left) != len(hidden):
            self._write_hidden(left)

    def delete(self, m, media=False):
        """회의를 지운다 → {"trashed": 보낸 파일 수, "kept": 남긴 녹화의 이름}. 지울 수 없으면 actions.Refused (아무것도 바뀌지 않는다)"""
        if self.moving():
            raise actions.Refused(MOVING)
        if self.jobs.active(m.id) is not None:
            raise actions.Refused("그 회의의 작업이 진행 중이라 지울 수 없습니다. 끝난 뒤에 지워 주세요.")
        self._refuse_while_bringing(m)
        if self.being_recorded(m):
            raise actions.Refused("녹화 중인 파일이라 지울 수 없습니다.")
        files = [p for p in m.files.values() if p and Path(p).is_file()] + library.extras(m)
        keep = m.media if (m.media is not None and not media) else None
        if m.media is not None and media:
            files.append(m.media)
        if keep is not None and library.inside(keep, self.roots) and self._hidden_file() is None:
            raise actions.Refused("이 PC의 설정 폴더를 찾지 못했습니다.")
        listen = self._listen_path(m)
        keep_size = keep.stat().st_size if keep is not None else None
        try:
            self.trash(files)
        except trash.Unavailable as e:
            raise actions.Refused(str(e)) from None
        if self.memo and m.media is not None:
            actions.forget(self.memo, m.media)
        if keep is not None and library.inside(keep, self.roots):
            self._write_hidden([*self._hidden(), (keep.resolve(), keep_size)])
        emptied = {appdata.home(p) for p in files if Path(p) != m.media or library.inside(p, self.roots)}   # 앱의 것이 아닌 폴더는 비어도 둔다
        for folder in emptied:   # 비게 된 app-data와 회의별 폴더(<이름>/)만 지운다
            try:
                (folder / appdata.FOLDER).rmdir()
            except OSError:
                pass
            if library.nfc(folder.name) == library.nfc(record.folder_name(m.base)) and not any(library.same_path(folder, r) for r in self._fixed()):
                record.drop_empty(folder, *self._fixed())
        self._forget_translations(m.id)
        if listen is not None and media:
            listen.unlink(missing_ok=True)
        return {"trashed": len(files), "kept": keep.name if keep is not None else None}

    def being_recorded(self, m):
        """지금 녹화하고 있는 파일인가. 10초마다 자라므로 목록에는 이미 보인다"""
        rec = self.recorder.status()
        return bool(m.media is not None and rec.get("state", "idle") != "idle" and rec.get("file") and library.nfc(rec["file"]) == library.nfc(m.media.name))

    def _fixed(self):
        """지우지 않는 폴더: 훑는 폴더, 보관함, 녹화 폴더"""
        return [*self.roots, *(p for p in (self.library, self.recording) if p)]

    def _forget_translations(self, ident):
        for key in [k for k in self._translated if k[0] == ident]:
            del self._translated[key]
        for p in self.translations.glob(f"{ident}.*.json") if self.translations.is_dir() else ():
            p.unlink(missing_ok=True)

    def bring(self, path, move=False):
        """이 PC에 있는 녹화를 가져온다 → (녹화의 자리, 이미 있는 녹화라 고른 파일을 그대로 두었는가). 할 수 없으면 actions.Refused"""
        p, everything = actions.recording_file(path), self.everything()
        if not move or (self.recording and library.inside(p, [self.recording])):
            here, already = actions.import_path(self.memo, path, everything)
            return here, already or move
        if self.moving():
            raise actions.Refused(MOVING)
        m = next((m for m in everything if m.media is not None and library.same_path(m.media, p)), None)
        if m is not None and self.jobs.active(m.id) is not None:
            raise actions.Refused("그 회의의 작업이 진행 중이라 옮길 수 없습니다. 끝난 뒤에 다시 시도하세요.")
        if not self._bringing.acquire(blocking=False):
            raise actions.Refused(BRINGING)
        try:
            self._coming = {"path": p, "percent": 0}
            listen = self._listen_path(m) if m is not None else None
            with self._placing:
                dest, moved = actions.move_in(self.memo, p, self.recording, self.library is None, self.everything(), self._brought)
            if moved and listen is not None:
                self._keep_listen(listen, dest)
            return dest, not moved
        finally:
            self._coming = None
            self._bringing.release()

    def _brought(self, done, size):
        self._coming["percent"] = 100 * done // size if size else 100

    def _refuse_while_bringing(self, m):
        """녹화를 옮기는 중인 회의면 actions.Refused"""
        coming = self._coming
        if coming and m.media is not None and library.same_path(m.media, coming["path"]):
            raise actions.Refused(BRINGING)

    def _keep_listen(self, listen, media):
        """듣기용 파일의 이름은 녹화의 자리에서 나온다: 녹화가 옮겨 가면 다시 만들지 않게 따라간다"""
        if listen.is_file():
            try:
                listen.replace(audio.listen_path(media, self.cache_dir))
            except OSError:
                pass

    def meeting_of(self, media):
        """그 녹화 파일의 회의"""
        return next((m for m in self.meetings() if m.media and library.same_path(m.media, media)), None)

    def summary(self, m):
        return {**library.summary(m), **self.media_facts(m), "job": self.jobs.latest(m.id)}

    def media_facts(self, m):
        """녹화의 길이(초)와 크기(바이트). 이 PC에 녹화가 없으면 둘 다 None. 길이는 (자리, 크기, 고친 때)로 기억해 둔다."""
        try:
            stat = m.media.stat() if m.media else None
        except OSError:
            stat = None
        if stat is None:
            return {"length": None, "size": None}
        key = (library.nfc(m.media), stat.st_size, stat.st_mtime_ns)
        with self._lock:
            if key in self._length:
                return {"length": self._length[key], "size": stat.st_size}
        found = audio.length(m.media)
        with self._lock:
            if len(self._length) > 500:
                self._length.clear()
            self._length[key] = found
        return {"length": found, "size": stat.st_size}

    def _translation_file(self, key):
        return self.translations / "{}.{}.{}.json".format(*key)

    def _kept(self, m, what, lang, source):
        """남겨 둔 번역 {"sign", "model", "texts": {번호: 번역}}. 메모리에 없으면 캐시 폴더에서 읽는다. 원문이 바뀌었으면 빈 것으로 시작한다."""
        stat = source.stat()
        named = lambda name: filenames.current(m.base, library.nfc(name))   # noqa: E731  정리하면서 이름만 바뀐 것은 같은 원문이다
        sign = [named(source.name), stat.st_size, stat.st_mtime_ns]   # 폴더는 보지 않는다: 회의를 폴더로 정리해도 번역이 이어진다
        key = (m.id, what, lang)
        with self._lock:
            kept = self._translated.pop(key, None)
            if kept is None:
                try:
                    data = json.loads(self._translation_file(key).read_text(encoding="utf-8"))
                    was = data["sign"]   # 전의 판은 경로 전체를 적었다
                    kept = {"sign": [named(Path(was[0]).name), *was[1:]], "model": data.get("model"), "texts": {int(i): str(text) for i, text in data["texts"].items()}}
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    kept = None
            if kept is None or kept["sign"] != sign:
                kept = {"sign": sign, "model": None, "texts": {}}
            self._translated[key] = kept   # 방금 쓴 것이 맨 뒤
            for old in list(self._translated)[:-KEPT_TRANSLATIONS]:
                del self._translated[old]
        return kept

    def _keep_translation(self, key, kept):
        self.translations.mkdir(parents=True, exist_ok=True)
        path = self._translation_file(key)
        part = path.with_name(path.name + ".part")
        with self._lock:
            body = json.dumps({"sign": kept["sign"], "model": kept["model"], "texts": {str(i): text for i, text in sorted(kept["texts"].items())}}, ensure_ascii=False)
        part.write_text(body, encoding="utf-8")
        part.replace(path)

    def translation_status(self, m):
        """회의 상세에 넣을 것: 회의록·받아쓰기마다 원문의 주된 언어와, 언어마다 번역할 줄 수(need)·해 둔 줄 수(done)"""
        out = {}
        for what in ("minutes", "transcript"):
            source, texts, _ = library.translatable(m, what)
            if source is None:
                continue
            langs = {}
            for lang in translate.LANGS:
                need, kept = translate.needed(texts, lang), self._kept(m, what, lang, source)["texts"]
                langs[lang] = {"need": len(need), "done": sum(1 for i in need if i in kept)}
            out[what] = {"main": translate.main_language(texts), "langs": langs}
        return out

    def forget_translation(self, m, what, lang):
        key = (m.id, what, lang)
        with self._lock:
            self._translated.pop(key, None)
        self._translation_file(key).unlink(missing_ok=True)

    def translation(self, m, what, lang, start, ask=True):
        """start부터 순서대로 번역해 답할 것을 만든다 → {items, end, next, need, done, model, asked, got}(asked·got: 이번에 모델에 물은 줄과 받은 줄). 번역할 글이 없으면 actions.Refused
        ask가 거짓이면 모델에 묻지 않고 해 둔 것만 답한다(언어를 고르기만 했을 때).
        한 번 부르면 토막 하나를 묻는다(translate.take가 끊는 만큼: 화자가 바뀌는 곳). 다른 회사의 모델이면 이어진 토막 여럿을 동시에 묻는다
        (translate_width. 시간은 모델이 토막 하나를 쓰는 데 든다). 토막 순서대로 받아 적다가 읽지 못했거나 오류가 난 토막에서 멈추고,
        그 뒤 토막의 답은 버린다(적어 두면 end보다 뒤에 번역된 줄이 생겨 화면에 가지 않는다). 해 둔 줄은 묻지 않는다.
        items: start~end에서 번역이 있는 줄 모두. end까지는 끝난 것이다(번역할 것이 없는 줄, 모델이 빠뜨린 줄 포함). next: 이어서 물을 번호(없으면 None)"""
        source, texts, turns = library.translatable(m, what)
        if source is None:
            raise actions.Refused("번역할 내용이 아직 없습니다.")
        key = (m.id, what, lang)
        kept = self._kept(m, what, lang, source)
        need = translate.needed(texts, lang)
        end, model, asked, answered = len(texts) - 1, None, 0, 0
        if ask and any(i >= start and i not in kept["texts"] for i in need):
            with self._translating:
                todo = [i for i in need if i >= start and i not in kept["texts"]]   # 기다리는 사이에 다른 요청이 채웠을 수 있다
                wants = translate.batches(texts, todo, self.translate_budget(), turns, self.translate_width())
                for want, answer in zip(wants, self._ask_parts(lang, texts, wants)):
                    if isinstance(answer, Exception):   # 이 토막에서 오류: 앞 토막들은 이미 적어 두었다
                        raise answer
                    got, model = answer
                    cut = not got and len(want) > 1
                    if cut:   # 답을 하나도 읽지 못했다(긴 답이 잘려 형식이 깨졌을 수 있다): 첫 줄만 다시
                        want = want[:1]
                        got, model = self.translator(lang, {i: texts[i].strip() for i in want})
                    asked, answered = asked + len(want), answered + len(got)
                    if got:
                        with self._lock:
                            kept["texts"].update(got)
                            kept["model"] = model
                        self._keep_translation(key, kept)
                    end = want[-1]
                    if cut:   # 여기서 멈춘다: 뒤 토막의 답은 버린다
                        break
        with self._lock:
            done = dict(kept["texts"])
        items = []
        for i in need:
            if start <= i <= end and i in done:
                item = {"i": i, "text": done[i]}
                if what == "minutes":
                    item["parts"] = library.as_parts(done[i])
                items.append(item)
        rest = [i for i in need if (i > end if ask else i >= start) and i not in done]   # 보기만 할 때: 아직 안 한 첫 줄부터
        return {"items": items, "end": end, "next": rest[0] if rest else None, "need": len(need),
                "done": sum(1 for i in need if i in done), "model": model or kept["model"], "asked": asked, "got": answered}

    def _ask_parts(self, lang, texts, wants):
        """토막들(줄 번호의 목록들)을 번역 모델에 동시에 묻는다 → 토막 순서대로 (번역, 모델의 이름) 또는 그 토막에서 난 오류.
        오류를 바로 내지 않는 것은 앞 토막의 답을 버리지 않으려는 것이다(부른 쪽이 순서대로 보다가 다시 낸다)."""
        def one(want):
            try:
                return self.translator(lang, {i: texts[i].strip() for i in want})
            except Exception as e:
                return e

        if len(wants) < 2:
            return [one(want) for want in wants]
        with ThreadPoolExecutor(max_workers=len(wants)) as pool:
            return list(pool.map(one, wants))

    def save_translation(self, m, lang, overwrite=False):
        """다 된 회의록 번역을 회의록 옆에 <이름>_minutes.<언어>.md로 쓴다 → 파일. 원문은 건드리지 않는다.
        같은 이름의 파일이 있고 내용이 다르면 overwrite일 때만 덮어쓴다(손으로 고쳤을 수 있다) → 아니면 FileExistsError"""
        source, texts, _ = library.translatable(m, "minutes")
        if source is None:
            raise actions.Refused("번역할 내용이 아직 없습니다.")
        kept = self._kept(m, "minutes", lang, source)
        with self._lock:
            done, model = dict(kept["texts"]), kept["model"]
        need = translate.needed(texts, lang)
        if not need or any(i not in done for i in need):
            raise actions.Refused("번역이 끝난 뒤에 저장할 수 있습니다.")
        note = translate.NOTE[lang].format(model=model or "?", name=library.nfc(source.name))
        text = library.translated_markdown(source.read_text(encoding="utf-8-sig"), {i: done[i] for i in need}, note)
        path = filenames.find(source.parent, m.base, filenames.saved(lang))
        part = path.with_name(path.name + ".part")
        try:
            if path.exists() and not overwrite and path.read_text(encoding="utf-8-sig", errors="replace") != text:
                raise FileExistsError(path.name)
            part.write_text(text, encoding="utf-8")
            part.replace(path)
        except FileExistsError:
            raise
        except OSError:
            part.unlink(missing_ok=True)
            raise actions.Refused("파일을 저장하지 못했습니다. 다른 프로그램에서 열어 두었다면 닫고 다시 시도하세요.") from None
        return path

    def show_folder(self, m):
        """그 회의의 폴더를 연다. 회의록(없으면 받아쓰기, 녹화)을 골라 둔다"""
        kinds = [m.files.get(k) for k in ("minutes", "speakers", "txt", "srt")] + [m.media]
        path = next((Path(p) for p in kinds if p and Path(p).is_file()), None)
        if path is None:
            raise actions.Refused("이 회의의 파일을 찾지 못했습니다.")
        try:
            self.reveal(path)
        except reveal.Unavailable as e:
            raise actions.Refused(str(e)) from None

    # --- 회의 폴더 정리 ---

    def mixed(self):
        """달별 폴더 밖에 있거나 json이 결과 옆에 있는 회의들: 회의 보관함에서, 정하지 않았으면 녹화 폴더에서 (보관함을 정했으면 녹화 폴더에는 녹화만 있다)"""
        root = self.library or self.recording
        return tidy.mixed(self.meetings(), root) if root else []

    def tidy(self):
        """달별 폴더 밖에 있는 회의들을 회의별 폴더로 → {"moved": 수, "left": 그대로 둔 회의의 이름들}"""
        if self.moving():
            raise actions.Refused(MOVING)
        if self.recorder.status()["state"] != "idle":
            raise actions.Refused("녹화 중에는 정리할 수 없습니다. 끝난 뒤에 다시 시도하세요.")
        if self._bringing.locked():
            raise actions.Refused(BRINGING)
        if any(j["state"] in jobs.ACTIVE for j in self.jobs.snapshot()):
            raise actions.Refused("처리 중인 작업이 끝난 뒤에 다시 시도하세요.")
        moved, left = 0, []
        for m, files in self.mixed():
            listen = self._listen_path(m)
            went = tidy.gather(m, files, self.library or self.recording)
            if went is None:
                left.append(m.base)
                continue
            moved += 1
            if m.media in went and listen is not None:
                self._keep_listen(listen, went[m.media])
        return {"moved": moved, "left": left}

    def results(self, m):
        """이 회의의 결과를 둘 폴더 (actions.output_folder)"""
        return actions.output_folder(m, self.library, self.recording, self.roots)

    def results_kind(self, m):
        """결과를 두는 곳을 화면에 말해 줄 이름: library(회의 보관함) | recording(녹화 폴더의 회의별 폴더: 복사하지 않고 쓰는 파일) |
        folder(녹화 폴더의 회의별 폴더: 녹화 폴더의 맨 위에 있는 옛 녹화) | beside(녹화 파일 옆)"""
        folder = self.results(m)
        if self.library and library.inside(folder, [self.library]):
            return "library"
        if m.media is not None and library.same_path(folder, m.media.parent):
            return "beside"
        if self.recording and library.inside(folder, [self.recording]):
            return "folder" if m.media is not None and library.inside(m.media, [self.recording]) else "recording"
        return "beside"

    def run(self, m, steps, terms=None, lang=None, speakers=None, model=None):
        """일을 줄에 세운다 → 일. 할 수 없으면 actions.Refused"""
        if self.moving():
            raise actions.Refused(MOVING)
        self._refuse_while_bringing(m)
        folder = self.results(m)
        if "srt" not in m.files and self._name_taken(m, folder):
            raise actions.Refused(actions.SAME_NAME)
        kind, argv = self.command(m, steps, folder, terms=terms, lang=lang, speakers=speakers, model=model)
        if self.jobs.active(m.id) is None:   # 이미 도는 일이 있으면 그 일을 돌려줄 뿐, 파일은 건드리지 않는다
            if steps == "minutes":
                actions.keep_previous(m)
                if terms:
                    actions.write_info(folder, m, terms=terms)
            else:
                actions.write_info(folder, m, lang=lang, terms=terms)
        return self.jobs.add(m.id, kind, m.base, argv)

    def _name_taken(self, m, folder):
        """이름이 같은 다른 회의의 결과가 이미 있거나 만드는 중인가. 녹화와 같은 폴더에 쓰는 것이면 그 폴더만 본다(사람이 폴더로 나눠 둔 것)"""
        beside = m.media is not None and library.same_path(folder, m.media.parent)
        return any(o.id != m.id and library.same_name(o.base, m.base) and (not beside or library.same_path(o.folder, folder))
                   and ("srt" in o.files or self.jobs.active(o.id)) for o in self.meetings())

    def meeting(self, ident):
        return next((m for m in self.meetings() if m.id == ident), None)

    # --- 회의 묶기: 프로젝트(가상 폴더)와 고정. 파일은 옮기지 않고 정보 파일에만 적는다 ---

    def projects(self):
        return projects.listing(projects.load(self.data_dir), [s["project"] for s in map(library.summary, self.meetings())])

    # --- 이 PC 화면의 기억: 녹화·가져오기의 보관할 곳, 접어 둔 프로젝트 ---
    # 화면의 브라우저 저장소는 주소(포트)마다 따로인데 앱은 켤 때마다 빈 포트를 고른다. 그래서 서버가 설정 폴더에 적는다

    def _ui_file(self):
        return self.memo.with_name("ui.json") if self.memo else None

    def ui(self):
        """→ {"place": 보관할 곳("" = 미분류), "closed": [접어 둔 프로젝트]}"""
        path = self._ui_file()
        if path is None:
            data = self._ui_memory
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
        data = data if isinstance(data, dict) else {}
        closed = data.get("closed")
        return {"place": data.get("place") if isinstance(data.get("place"), str) else "",
                "closed": [c for c in closed if isinstance(c, str)] if isinstance(closed, list) else []}

    def remember_ui(self, **changes):
        data = {**self.ui(), **changes}
        path = self._ui_file()
        if path is None:
            self._ui_memory = data
            return data
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)
        return data

    def _keep_project(self, path):
        if path:
            kept = projects.load(self.data_dir)
            if path not in kept:
                projects.save(self.data_dir, [*kept, path])

    def place(self, m, project=None, pinned=None):
        """회의를 프로젝트에 둔다(""이면 미분류) · 고정한다 → 새 요약. 둘 수 없으면 actions.Refused"""
        if self.moving():
            raise actions.Refused(MOVING)
        if project is not None:
            project = projects.clean(project)
            self._keep_project(project)
        if project is None and pinned is None:
            return self.summary(m)
        actions.write_info(self.results(m), m, project=project, pinned=None if pinned is None else (True if pinned else ""))
        return self.summary(self.meeting(m.id) or m)

    def change_projects(self, add=None, rename=None, to=None, remove=None):
        """프로젝트 만들기 · 이름 바꾸기(아래와 회의까지) · 지우기(회의는 윗단으로) → 목록. 할 수 없으면 actions.Refused"""
        if self.moving():
            raise actions.Refused(MOVING)
        if add is not None:
            path = projects.clean(add)
            if not path:
                raise actions.Refused("프로젝트 이름을 입력해 주세요.")
            self._keep_project(path)
            return self.projects()
        old = projects.clean(rename if rename is not None else remove or "")
        if not old or old not in self.projects():
            raise actions.Refused("그 프로젝트가 없습니다.")
        if rename is not None:
            new = projects.clean(to or "")
            if not new:
                raise actions.Refused("프로젝트 이름을 입력해 주세요.")
            if projects.inside(new, old) and new != old:
                raise actions.Refused("프로젝트를 자신의 하위로 옮길 수 없습니다.")
            where = lambda p: projects.moved(p, old, new)   # noqa: E731
        else:
            up = old.rpartition("/")[0]
            where = lambda p: up   # noqa: E731   지운 프로젝트의 회의는 윗단으로(맨 윗단이면 미분류)
        kept = projects.load(self.data_dir)
        kept = [where(p) if projects.inside(p, old) else p for p in kept] if rename is not None else [p for p in kept if not projects.inside(p, old)]
        if rename is not None:
            kept.append(projects.moved(old, old, new))
        elif up:
            kept.append(up)
        projects.save(self.data_dir, [p for p in kept if p])
        for m in self.meetings():
            project = library.summary(m)["project"]
            if projects.inside(project, old):
                actions.write_info(self.results(m), m, project=where(project))
        return self.projects()

    def rename(self, m, title):
        """회의의 제목을 적는다(빈 글자면 지운다) → 새 요약. 파일 이름은 그대로다. 적을 수 없으면 actions.Refused"""
        title = actions.clean_title(title)
        if title or "info" in m.files:
            actions.write_info(self.results(m), m, title=title)
        return self.summary(self.meeting(m.id) or m)

    def _listen_path(self, m):
        try:
            return audio.listen_path(m.media, self.cache_dir) if m.media else None
        except OSError:
            return None

    def sweep_listen(self):
        """원본 녹화가 없어진 듣기용 사본과 쓰다 만 조각을 지운다 → 지운 수. 앱 밖에서 녹화를 지우거나 이름을 바꾸면 사본만 남는다.
        찾아보는 폴더 가운데 없거나 열 수 없는 것이 있으면(뽑아 둔 디스크, 막힌 폴더) 아무것도 지우지 않는다.
        제자리에서 쓰는 녹화가 뽑아 둔 디스크에 있으면 그 사본은 지워지고, 다음에 들을 때 다시 만든다. 번역은 다시 만들기 비싸므로 건드리지 않는다"""
        try:
            if not self.cache_dir.is_dir():
                return 0
            for root in self.roots:
                with os.scandir(root):   # 없거나 열 수 없으면 OSError: 그 안의 회의를 볼 수 없으니 지우지 않는다
                    pass
            kept = {path.name for path in map(self._listen_path, self.everything()) if path is not None}
            gone = [p for p in self.cache_dir.iterdir()
                    if p.suffix in (".m4a", ".part") and p.with_suffix(".m4a").name not in kept and p.is_file()]   # 아는 녹화의 조각은 지금 쓰는 중일 수 있다
        except OSError:
            return 0
        done = 0
        for p in gone:
            try:
                p.unlink()
                done += 1
            except OSError:
                pass
        return done

    def has_video(self, m):
        """이 회의의 녹화에 화면이 있는가. 파일을 열어 보므로 (자리, 크기, 고친 때)로 기억해 둔다."""
        if m.media is None:
            return False
        try:
            stat = m.media.stat()
        except OSError:
            return False
        key = (library.nfc(m.media), stat.st_size, stat.st_mtime_ns)
        with self._lock:
            if key in self._video:
                return self._video[key]
        found = audio.has_video(m.media)
        with self._lock:
            if len(self._video) > 500:
                self._video.clear()
            self._video[key] = found
        return found

    def audio_state(self, m):
        dest = self._listen_path(m)
        if dest is None:
            return "none"
        if dest.exists():
            return "ready"
        with self._lock:
            if dest in self._preparing:
                return "preparing"
            return "failed" if dest in self._failed else "missing"

    def prepare_audio(self, m):
        """듣기용 파일을 뒤에서 만들기 시작한다 → 지금 상태"""
        dest = self._listen_path(m)
        if dest is None:
            return "none"
        with self._lock:
            if dest.exists():
                return "ready"
            if dest in self._preparing:
                return "preparing"
            self._preparing.add(dest)
            self._failed.pop(dest, None)

        def work():
            try:
                audio.build(m.media, dest)
            except Exception as e:  # 읽지 못하는 파일 등. 화면에는 "듣기를 준비하지 못했습니다"로 보인다
                with self._lock:
                    self._failed[dest] = str(e)
            finally:
                with self._lock:
                    self._preparing.discard(dest)

        threading.Thread(target=work, daemon=True).start()
        return "preparing"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "local-meeting-scribe"
    sys_version = ""

    def log_message(self, *args):  # 요청마다 줄을 찍지 않는다 (회의 id가 터미널에 남지 않게)
        pass

    # --- 답 보내기 ---

    def _head(self, code, ctype, length, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()

    def _told_in(self):
        """서버의 글을 옮길 언어. 설정을 읽지 못하면 한국어 그대로 보낸다(글을 옮기려다 답을 못 보내면 안 된다)"""
        try:
            return self._language()
        except Exception:
            return lang.BASE

    def _text(self, code, text, extra=()):
        if said.HANGUL.search(text):   # 서버의 글은 한국어로 적혀 있다: 보내는 문턱에서 화면 언어로
            text = said.tell(text, self._told_in())
        body = text.encode("utf-8")
        self._head(code, "text/plain; charset=utf-8", len(body), extra)
        self.wfile.write(body)

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False)
        if said.might(body):   # 거절 사유 같은 서버의 글이 들어 있다: 화면 언어로 (사용자의 글은 건드리지 않는다)
            language = self._told_in()
            if language != lang.BASE:
                body = json.dumps(said.through(data, language), ensure_ascii=False)
        body = body.encode("utf-8")
        self._head(code, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _file(self, path, ctype, span=None):
        size = path.stat().st_size
        first, last = span or (0, size - 1)
        extra = [("Accept-Ranges", "bytes")]
        if span:
            extra.append(("Content-Range", f"bytes {first}-{last}/{size}"))
        self._head(206 if span else 200, ctype, last - first + 1, extra)
        with open(path, "rb") as f:
            f.seek(first)
            left = last - first + 1
            while left > 0:
                data = f.read(min(CHUNK, left))
                if not data:
                    break
                try:
                    self.wfile.write(data)
                except ConnectionError:   # 듣거나 보던 쪽이 그만 받았다 (다른 곳으로 옮기면 브라우저가 끊고 새로 묻는다)
                    self.close_connection = True
                    return
                left -= len(data)

    # --- 들어와도 되는 요청인지 ---

    def _enter(self):
        """True면 계속한다(본문은 self.body). False면 이미 답했다. 큰 본문은 들어와도 되는 요청인지 본 뒤에 읽는다(아무나 메모리를 채우지 못하게)."""
        self.url, self.body = urlsplit(self.path), b""
        self.streamed = self.command == "POST" and self.url.path == UPLOAD   # 큰 파일: 본문을 메모리에 올리지 않고 흘려 받는다
        length = self.headers.get("Content-Length") or "0"
        if self.streamed:
            if self._allowed():
                self.close_connection = True   # 거절하면 본문을 읽지 않은 채 연결을 닫는다
                return True
        elif self.headers.get("Transfer-Encoding"):
            self._text(411, "요청의 크기를 알 수 없습니다.")
        elif not (length.isascii() and length.isdigit()):   # 본문이 어디서 끝나는지 모른다
            self._text(400, "요청을 읽지 못했습니다.")
        elif int(length) <= SMALL:   # 먼저 읽어 둔다: 읽지 않고 닫으면 거절한 까닭이 보낸 쪽에 닿지 않을 수 있다
            self.body = self.rfile.read(int(length))
            return self._allowed()
        elif self._allowed():
            if int(length) <= MAX_BODY:
                self.body = self.rfile.read(int(length))
                return True
            self._text(413, "요청이 너무 큽니다.")
        self._leave_body()
        return False

    def _leave_body(self):
        """답은 보냈고 본문은 쓰지 않는다: 연결을 닫는다. 조금은 읽어 버린다(읽지 않은 것이 남은 채 닫으면 상대가 답을 못 받는다)"""
        if not (self.headers.get("Content-Length") or self.headers.get("Transfer-Encoding")):
            return
        self.close_connection = True
        try:
            self.connection.settimeout(0.5)
            self.rfile.read(min(int(self.headers.get("Content-Length") or CHUNK), CHUNK))
        except (OSError, ValueError):
            pass

    def _allowed(self):
        """우리 화면이 보낸 요청인가: 주소, 보낸 화면, 열쇠를 본다. False면 이미 답했다."""
        app = self.server.app
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            self._text(403, "이 주소로는 접속할 수 없습니다.")
            return False
        origin = self.headers.get("Origin")
        if self.command != "GET" and origin is not None and origin not in {f"http://{h}" for h in hosts}:
            self._text(403, "이 화면에서 보낸 요청이 아닙니다.")
            return False
        key = parse_qs(self.url.query).get("key", [None])[0]
        if self.command == "GET" and self.url.path == "/" and key is not None:
            if hmac.compare_digest(key.encode("utf-8"), app.token.encode("utf-8")):   # 글자째 견주면 ASCII가 아닌 값에서 죽는다
                self._text(303, "", [("Location", "/"),
                                     ("Set-Cookie", f"{COOKIE}={app.session}; HttpOnly; SameSite=Strict; Path=/")])
            else:
                self._text(403, "접속 키가 맞지 않습니다. 앱을 다시 열어 주세요.")
            return False
        # 우리 것만 읽는다: 127.0.0.1의 다른 도구가 둔 쿠키가 같이 오고(쿠키는 포트를 가리지 않는다), SimpleCookie는 못 읽는 것을 만나면 뒤를 다 버린다
        given = [value for name, _, value in (c.strip().partition("=") for c in (self.headers.get("Cookie") or "").split(";")) if name == COOKIE]
        if not any(hmac.compare_digest(value.encode("utf-8", "replace"), app.session.encode("utf-8")) for value in given):
            self._text(403, "앱이 연 주소로 접속해야 합니다. 앱을 다시 열어 주세요.")
            return False
        return True

    # --- 길 ---

    def do_GET(self):
        if not self._enter():
            return
        path = self.url.path
        if path == "/":
            return self._index()
        if path.startswith("/static/"):
            return self._static(unquote(path[len("/static/"):]))
        self._route(GET)

    def do_POST(self):
        if self._enter():
            self._route(POST)

    def _route(self, table):
        for pattern, name in table:
            hit = re.fullmatch(pattern, self.url.path)
            if hit:
                try:
                    return getattr(self, name)(*hit.groups())
                except OSError as e:   # 쓸 수 없는 폴더, 빠진 디스크, 가득 찬 디스크. 화면은 까닭 없이 「앱이 켜져 있는지」를 물었다
                    if table is not POST or isinstance(e, (ConnectionError, TimeoutError, urllib.error.URLError)):
                        raise
                    why = e.strerror or str(e)
                    return self._json(409, {"error": f"폴더에 쓰지 못했습니다: {e.filename} ({why})" if e.filename else f"파일을 쓰지 못했습니다: {why}"})
        self._text(404, "없는 주소입니다.")

    def _language(self):
        """이 요청에 보일 화면 언어: 이 PC에 적어 둔 것 → 여는 쪽의 언어 → 영어"""
        return lang.pick(settings.load()["app"]["language"], self.headers.get("Accept-Language"))

    def _index(self):
        """화면의 틀. 언어를 여기서 정해 넣는다: 글자 파일은 바탕(한국어) 위에 그 언어의 것을 덮는다."""
        code = self._language()
        page = (STATIC / "index.html").read_text(encoding="utf-8").replace('<html lang="ko">', f'<html lang="{lang.tag(code)}">', 1)
        base = f'<script src="/static/text.{lang.BASE}.js"></script>\n'
        if code != lang.BASE:
            page = page.replace(base, base + f'<script src="/static/text.{code}.js"></script>\n', 1)
        body = page.encode("utf-8")
        self._head(200, TYPES[".html"], len(body))
        self.wfile.write(body)

    def _static(self, name):
        path = STATIC / name
        if not _STATIC_NAME.match(name) or path.suffix not in TYPES or not path.is_file():
            return self._text(404, "없는 파일입니다.")
        self._file(path, TYPES[path.suffix])

    def _meeting(self, ident):
        m = self.server.app.meeting(ident)
        if m is None:
            self._text(404, "없는 회의입니다.")
        return m

    def _fields(self, spec):
        """본문(JSON)을 읽는다. 모르는 항목이나 틀린 형이면 400으로 답하고 None"""
        try:
            data = json.loads(self.body or b"{}")
        except ValueError:
            data = None
        ok = isinstance(data, dict) and set(data) <= set(spec) and all(
            isinstance(v, spec[k]) and (spec[k] is bool or not isinstance(v, bool)) for k, v in data.items())   # True는 수가 아니다
        if not ok:
            self._text(400, "요청을 읽지 못했습니다.")
            return None
        return data

    def meetings(self):
        app = self.server.app
        self._json(200, [app.summary(m) for m in app.meetings()])

    def options(self):
        app = self.server.app
        self._json(200, {"masters": actions.masters(app.data_dir) if app.data_dir else [], "library": app.library is not None,
                         "defaults": app.defaults, "people": actions.people(app.data_dir), "picker": pick.available(),
                         "recording": self._recording_defaults(), "platform": words.SYSTEM, "app": self._app_prefs(), "label": self._label(),
                         "language": self._language(), "languages": [[code, name] for code, name in lang.NAMES.items()],
                         "version": about.version(),
                         "about": {"copyright": about.COPYRIGHT, "home": about.HOME, "license": about.LICENSE}})

    def _app_prefs(self):
        conf = settings.load()["app"]
        return {"stop_ollama": conf["stop_ollama"], "check_updates": conf["check_updates"] is not False}

    def _label(self):
        """앱 이름 옆에 보일 환경 라벨(machine.toml의 [app] label). 화면에서 바꾸는 곳은 없다"""
        label = settings.load()["app"].get("label")
        return label.strip()[:12] if isinstance(label, str) else ""

    def update_state(self):
        """새 버전이 나왔는가. 꺼 두었으면 밖으로 묻지 않는다"""
        current, page = about.version(), about.RELEASES + "/latest"
        if not self._app_prefs()["check_updates"]:
            return self._json(200, {"enabled": False, "current": current, "latest": None, "newer": False, "page": page})
        latest = self.server.app.update.latest()
        self._json(200, {"enabled": True, "current": current, "latest": latest, "newer": update.newer(latest, current), "page": page})

    def _recording_defaults(self):
        conf = settings.load()["recording"]
        return {"available": record.available() and self.server.app.recording is not None,
                "then": conf["then"] if conf["then"] in record.THEN else "none", "terms": conf["terms"]}

    # --- 녹화 ---

    def record_status(self):
        self._json(200, self.server.app.recorder.status())

    def record_inputs(self):
        """녹음 입력 기기 목록. 새 녹화 화면이 3초마다 묻는다(꽂고 뽑는 것을 따라간다)"""
        self._json(200, record.inputs() or {"inputs": None, "default": None})

    def record_outputs(self):
        """출력 기기 목록과 녹화 전 소리 확인을 할 수 있는가. 새 녹화 화면이 3초마다 묻는다"""
        self._json(200, record.outputs() or {"outputs": None, "default": None, "listen": False})

    def record_listen_status(self):
        """듣기의 크기와 시험의 차례. 새 녹화 화면이 0.25초마다 묻는다(묻지 않으면 듣기가 끝난다)"""
        self._json(200, self.server.app.listener.status())

    def record_listen(self):
        data = self._fields({"mic": bool, "mic_device": str, "output_device": str})
        if data is None:
            return
        if any(key in data and not record.device_ok(data[key]) for key in ("mic_device", "output_device")):
            return self._text(400, "요청을 읽지 못했습니다.")
        app = self.server.app
        if app.recorder.status()["state"] != "idle":
            return self._json(409, {"error": "녹화하는 동안에는 소리 확인을 하지 않습니다."})
        mic = data.get("mic", True) and permissions.status().get("mic", "granted") == "granted"   # 아직 묻지 않은 Mac에서 묻는 창을 띄우지 않게
        try:
            self._json(200, app.listener.start(mic=mic, mic_device=data.get("mic_device"), output_device=data.get("output_device")))
        except capture.Refused as e:
            self._json(409, {"error": str(e)})

    def record_listen_do(self):
        data = self._fields({"what": str})
        if data is None:
            return
        try:
            self.server.app.listener.do(data.get("what", ""))
        except capture.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, self.server.app.listener.status())

    def record_listen_stop(self):
        self.server.app.listener.stop()
        self._json(200, self.server.app.listener.status())

    def record_targets(self):
        app = self.server.app
        try:
            found = targets.listing()
        except targets.Unavailable as e:
            return self._json(409, {"error": str(e)})
        self._json(200, targets.recommend(found, targets.rules(app.data_dir), trusted=settings.load()["recording"]["trusted_apps"]))

    def record_start(self):
        data = self._fields({"video": str, "window": int, "app": str, "display": int, "audio": str, "audio_app": str,
                             "mic": bool, "mic_device": str, "output_device": str, "name": str, "then": str, "terms": str, "trust": str,
                             "project": str})
        if data is None:
            return
        if any(key in data and not record.device_ok(data[key]) for key in ("mic_device", "output_device")):
            return self._text(400, "요청을 읽지 못했습니다.")
        app = self.server.app
        if app.recording is None:
            return self._json(409, {"error": "녹화 폴더가 지정되지 않았습니다."})
        if app.moving():
            return self._json(409, {"error": MOVING})
        then, terms, trust = data.get("then", "none"), data.get("terms", ""), data.get("trust", "")
        try:
            args = targets.arguments(data)
            if trust:
                targets.arguments({"video": "app", "app": trust})   # 식별자 모양인지만 본다
        except ValueError as e:
            return self._json(409, {"error": str(e)})
        if then not in record.THEN:
            return self._json(409, {"error": "녹화 후에 할 작업을 읽지 못했습니다."})
        if terms and terms not in (actions.masters(app.data_dir) if app.data_dir else []):
            return self._json(409, {"error": f"없는 용어 마스터입니다: {terms}"})
        if len(data.get("name", "")) > 80:
            return self._json(409, {"error": "제목이 너무 깁니다."})
        try:
            project = projects.clean(data.get("project", ""))
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        if permissions.status().get("screen", "granted") != "granted":   # 답을 못 얻으면 실행 파일이 스스로 판단한다
            return self._json(409, {"error": "녹화 권한이 아직 없습니다. 준비 화면에서 순서대로 켜 주세요.", "need": "setup"})
        app.listener.stop()   # 같은 기기를 두 프로세스가 열지 않게
        try:
            status = app.recorder.start(app.recording, args=args, mic=data.get("mic", True), name=data.get("name"),
                                        options={"then": then, "terms": terms, "project": project}, mic_device=data.get("mic_device"),
                                        output_device=data.get("output_device"), own=app.library is None)
        except capture.Refused as e:
            return self._json(409, {"error": str(e)})
        if trust:
            known = list(settings.load()["recording"]["trusted_apps"])
            if trust not in known:
                home.write_table("recording", {"trusted_apps": known + [trust]})
        self._json(200, status)

    def record_stop(self):
        self._json(200, self.server.app.recorder.stop())

    def record_keep(self):
        """찍던 창이 닫혔어도 끝내지 않고 소리를 계속 녹음한다"""
        if self._fields({}) is None:
            return
        try:
            self._json(200, self.server.app.recorder.keep_going())
        except capture.Refused as e:
            self._json(409, {"error": str(e)})

    def record_mute(self):
        """녹음 중에 PC 소리나 마이크를 끄고 켠다. 녹화 도구가 답한 뒤의 상태를 준다"""
        data = self._fields({"track": str, "off": bool})
        if data is None:
            return
        if data.get("track") not in capture.TRACKS or "off" not in data:
            return self._json(409, {"error": "끄거나 켤 소리를 읽지 못했습니다."})
        try:
            status = self.server.app.recorder.mute(data["track"], data["off"])
        except capture.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, status)

    def record_mic(self):
        """녹음 중에 마이크를 바꾼다. 녹화 도구가 새 기기를 띄운 뒤의 상태를 준다. 못 바꾸면 409와 까닭(앞의 기기로 그대로 녹음한다)"""
        data = self._fields({"device": str})
        if data is None:
            return
        if not record.device_ok(data.get("device")):
            return self._text(400, "요청을 읽지 못했습니다.")
        try:
            status = self.server.app.recorder.switch_mic(data["device"])
        except capture.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, status)

    def record_flash(self):
        """고르는 화면에서 고른 것을 실제 화면에 잠깐 깜빡여 보인다. 녹화하는 동안에는 그리지 않는다(녹화에 찍히지 않게)"""
        data = self._fields({"video": str, "window": int, "app": str, "display": int})
        if data is None:
            return
        try:
            args = targets.flash_arguments(data)
        except ValueError as e:
            return self._json(409, {"error": str(e)})
        app = self.server.app
        if app.recorder.status()["state"] != "idle":
            return self._json(409, {"error": "녹화하는 동안에는 화면에 표시하지 않습니다."})
        self._json(200, {"shown": app.flasher.show(args)})

    def preferences(self):
        """이 PC의 기본값: 녹화가 끝나면 할 일과 그때 쓸 용어 마스터, 끝낼 때 앱이 띄운 Ollama를 끌지, 화면 언어, 새 버전을 스스로 확인할지"""
        data = self._fields({"then": str, "terms": str, "stop_ollama": str, "language": str, "check_updates": bool})
        if data is None:
            return
        app = self.server.app
        if "then" in data and data["then"] not in record.THEN:
            return self._json(409, {"error": "녹화 후에 할 작업을 읽지 못했습니다."})
        if data.get("terms") and data["terms"] not in (actions.masters(app.data_dir) if app.data_dir else []):
            return self._json(409, {"error": f"없는 용어 마스터입니다: {data['terms']}"})
        if "stop_ollama" in data and data["stop_ollama"] not in ("ask", "yes", "no"):
            return self._json(409, {"error": "Ollama를 어떻게 할지를 읽지 못했습니다."})
        if "language" in data and data["language"] not in lang.NAMES:
            return self._json(409, {"error": f"선택할 수 없는 언어입니다: {data['language']}"})
        rec = {k: data[k] for k in ("then", "terms") if k in data}
        if rec:
            home.write_table("recording", rec)
        if "stop_ollama" in data:
            home.write_table("app", {"stop_ollama": data["stop_ollama"]})
        if "language" in data:
            home.write_table("app", {"language": data["language"]})
        if "check_updates" in data:
            home.write_table("app", {"check_updates": data["check_updates"]})
        app.reload()
        self._json(200, {"recording": self._recording_defaults(), "app": self._app_prefs(), "language": self._language()})

    # --- 저장 위치 ---

    def _locations(self):
        return {**relocate.current(), "job": self.server.app.jobs.latest("locations"), "mixed": len(self.server.app.mixed())}

    def locations(self):
        self._json(200, self._locations())

    def locations_tidy(self):
        if self._fields({}) is None:
            return
        try:
            done = self.server.app.tidy()
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, {**done, **self._locations()})

    def locations_change(self):
        data = self._fields({"kind": str, "path": str, "mode": str})
        if data is None:
            return
        app = self.server.app
        kind, mode = data.get("kind", ""), data.get("mode", "")
        try:
            if app.moving():
                raise relocate.Refused(MOVING)
            if app.recorder.status()["state"] != "idle":
                raise relocate.Refused("녹화 중에는 저장 위치를 바꿀 수 없습니다.")
            if app._bringing.locked():
                raise relocate.Refused(BRINGING)
            if any(j["state"] in jobs.ACTIVE for j in app.jobs.snapshot()):
                raise relocate.Refused("처리 중인 작업이 끝난 뒤에 다시 시도하세요.")
            old, new = relocate.target(kind, data.get("path", ""), mode)
            if mode == "move" and old is not None and old.is_dir():
                clash = relocate.plan(kind, old, new)["conflicts"]
                if clash:
                    raise relocate.Conflict(c.as_posix() for c in clash)
                app.jobs.add("locations", "locations", relocate.KINDS[kind],
                             [sys.executable, str(actions.SCRIBE / "cli.py"), "locations", "move", kind, str(new)])
                return self._json(202, self._locations())
            relocate.change(kind, new, mode)
        except relocate.Conflict as e:
            return self._json(409, {"error": str(e), "conflicts": e.names})
        except relocate.Refused as e:
            return self._json(409, {"error": str(e)})
        app.reload()
        self._json(200, self._locations())

    # --- 준비 화면 ---

    def setup_state(self):
        self._json(200, self.server.app.setup.state())

    def setup_ask(self):
        data = self._fields({"kind": str})
        if data is None:
            return
        try:
            self.server.app.setup.ask(data.get("kind"))
        except setup.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(202, self.server.app.setup.state())

    def setup_reveal(self):
        if self._fields({}) is None:
            return
        try:
            self.server.app.setup.reveal()
        except setup.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, self.server.app.setup.state())

    def setup_forget(self):
        data = self._fields({"kind": str})
        if data is None:
            return
        try:
            self.server.app.setup.forget(data.get("kind"))
        except setup.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(202, self.server.app.setup.state())

    def setup_trial(self):
        app = self.server.app
        try:
            app.setup.trial(busy=app.recorder.status()["state"] != "idle")
        except setup.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(202, app.setup.state())

    def _act(self, do, *args, **kw):
        """사람이 정한 것을 실행하고 한 일을 답한다. 할 수 없으면 그 까닭을 409로"""
        try:
            self._json(200, do(*args, **kw))
        except actions.Refused as e:
            self._json(409, {"error": str(e)})

    def speakers(self, ident):
        m = self._meeting(ident)
        data = self._fields({"names": dict}) if m else None
        if data is None:
            return
        names = data.get("names") or {}
        if not names or not all(isinstance(k, str) and isinstance(v, str) and len(v) <= 100 for k, v in names.items()):
            return self._text(400, "요청을 읽지 못했습니다.")
        self._act(actions.name_speakers, m, names)

    def proposals(self, ident):
        m = self._meeting(ident)
        data = self._fields({"terms": str, "accept": list, "reject": list}) if m else None
        if data is None:
            return
        accept, reject = data.get("accept") or [], data.get("reject") or []
        ok = all(isinstance(r, str) for r in reject) and all(
            isinstance(a, dict) and isinstance(a.get("id"), str) and set(a) <= {"id", "canonical"}
            and isinstance(a.get("canonical", ""), str) for a in accept)
        if not ok or not (accept or reject):
            return self._text(400, "요청을 읽지 못했습니다.")
        self._act(actions.decide_proposals, m, self.server.app.data_dir, data.get("terms", ""), accept, reject)

    def terms(self):
        name = parse_qs(self.url.query).get("name", [""])[0]
        self._act(actions.read_master, self.server.app.data_dir, name)

    def terms_save(self):
        data = self._fields({"name": str, "text": str, "anyway": bool})
        if data is not None:
            self._act(actions.save_master, self.server.app.data_dir, data.get("name", ""), data.get("text", ""),
                      anyway=data.get("anyway", False))

    def terms_check(self):
        data = self._fields({"name": str})
        if data is not None:
            self._act(actions.check_master, self.server.app.data_dir, data.get("name", ""))

    def run(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields(RUN_FIELDS)
        if data is None:
            return
        if "steps" not in data:
            return self._text(400, "요청을 읽지 못했습니다.")
        if self.server.app.being_recorded(m):   # App.run이 아니라 여기서: 녹화가 끝날 때의 뒷일은 아직 녹화 중으로 보이는 동안 줄에 선다
            return self._json(409, {"error": "녹화 중인 파일입니다. 녹화를 끝낸 뒤에 받아쓰세요."})
        try:
            job = self.server.app.run(m, **data)
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(202, job)

    def jobs(self):
        self._json(200, self.server.app.jobs.snapshot())

    def _here(self, path, **more):
        """가져온 녹화 → 화면에 줄 답. kept: 이미 있는 녹화라, 가져온 파일을 따로 두지 않았는가"""
        self.server.app.unhide(path)
        m = self.server.app.meeting_of(path)
        return {"id": m.id if m else None, "name": Path(path).name, **more}

    def _receive(self, part, length):
        """본문을 part로 흘려 받는다. 다 받았으면 True"""
        left = length
        try:
            with open(part, "wb") as f:
                while left > 0:
                    data = self.rfile.read(min(CHUNK, left))
                    if not data:
                        break
                    f.write(data)
                    left -= len(data)
        except OSError:
            left = -1
        if left != 0:   # 중간에 끊겼다: 반쯤 받은 파일을 남기지 않는다
            self._drop(part)
        return left == 0

    def _drop(self, part):
        part.unlink(missing_ok=True)
        record.drop_empty(part.parent, self.server.app.recording)

    def import_upload(self):
        app = self.server.app
        name = parse_qs(self.url.query).get("name", [""])[0]
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._text(411, "파일 크기를 알 수 없습니다.")
        with app._placing:
            self._import_upload(app, name, length)

    def _import_upload(self, app, name, length):
        try:
            if app.moving():
                raise actions.Refused(MOVING)
            dest, alike = actions.import_target(app.recording, name, length, own=app.library is None, meetings=app.everything())
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        part = dest.with_name(dest.name + ".part")
        if self._receive(part, length):
            there = next((p for p in alike if actions.same_content(part, p)), None)
            if there:
                self._drop(part)
            else:
                os.replace(part, dest)
            self.close_connection = False
            self._json(201, self._here(there or dest, kept=there is not None))

    def import_path(self):
        data = self._fields({"path": str, "move": bool})
        if data is None:
            return
        try:
            path, kept = self.server.app.bring(data.get("path", ""), data.get("move", False))
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(201, self._here(path, kept=kept))

    def import_progress(self):
        coming = self.server.app._coming
        self._json(200, {"name": coming["path"].name, "percent": coming["percent"]} if coming else {"name": None, "percent": 0})

    def import_pick(self):
        """OS의 파일 고르기 창을 띄우고, 고른 파일을 그 자리에서 쓰게 기억한다(복사하지 않는다). move면 녹화 폴더로 옮긴다."""
        data, app = self._fields({"move": bool}), self.server.app
        if data is None:
            return
        if not pick.available():
            return self._json(409, {"error": "이 PC에서는 파일 선택 창을 열 수 없습니다. 파일의 전체 경로를 입력해 주세요."})
        if not app._picking.acquire(blocking=False):
            return self._json(409, {"error": "파일 선택 창이 이미 열려 있습니다."})
        try:
            chosen = app.pick()
        except pick.Unavailable as e:
            return self._json(409, {"error": str(e)})
        finally:
            app._picking.release()
        picked = []
        for path in chosen:
            try:
                here, kept = app.bring(path, data.get("move", False))
                picked.append(self._here(here, kept=kept))
            except actions.Refused as e:
                picked.append({"name": Path(path).name, "error": str(e)})
        self._json(200, {"picked": picked})

    def _brain(self):
        app = self.server.app
        return {**connect.status(), "started": app.ollama.started, "pull": app.jobs.latest("pull")}

    def brain(self):
        self._json(200, self._brain())

    def ollama_start(self):
        app = self.server.app
        try:
            app.ollama.url = connect.ollama_base()
            if not connect.is_local(app.ollama.url):
                raise ollama.Refused("이 PC의 Ollama만 시작할 수 있습니다.")
            app.ollama.start()
        except ollama.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, self._brain())

    def ollama_pull(self):
        data = self._fields({"model": str})
        if data is None:
            return
        model = data.get("model", "")
        if not _MODEL.match(model) or ".." in model:
            return self._json(409, {"error": "모델 이름을 읽지 못했습니다."})
        self._json(202, self.server.app.jobs.add("pull", "pull", model, [sys.executable, str(PULL), model, connect.ollama_base()]))

    def quit(self):
        data = self._fields({"stop_ollama": bool, "remember": bool})
        if data is None:
            return
        app = self.server.app
        if "stop_ollama" in data:
            app.quit_choice = data["stop_ollama"]
            if data.get("remember"):
                home.write_table("app", {"stop_ollama": "yes" if data["stop_ollama"] else "no"})
        self._json(200, {"bye": True})
        threading.Thread(target=self.server.shutdown, daemon=True).start()   # 답을 보낸 뒤 서버를 멈춘다

    def brain_save(self):
        data = self._fields(connect.FIELDS)
        if data is None:
            return
        try:
            connect.save(data)
        except connect.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, self._brain())

    def brain_check(self):
        self._json(200, connect.check())

    def place(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields({"project": str, "pinned": bool})
        if data is None:
            return
        try:
            self._json(200, self.server.app.place(m, project=data.get("project"), pinned=data.get("pinned")))
        except actions.Refused as e:
            self._json(409, {"error": str(e)})

    def project_list(self):
        app = self.server.app
        known, ui = app.projects(), app.ui()
        self._json(200, {"projects": known, "place": ui["place"] if ui["place"] in known else "", "closed": ui["closed"]})

    def ui_save(self):
        data = self._fields({"place": str, "closed": list})
        if data is None:
            return
        closed = data.get("closed", [])
        if len(data.get("place", "")) > 200 or len(closed) > 500 or not all(isinstance(c, str) and len(c) <= 200 for c in closed):
            return self._text(400, "요청을 읽지 못했습니다.")
        self._json(200, self.server.app.remember_ui(**data))

    def project_change(self):
        data = self._fields({"add": str, "rename": str, "to": str, "remove": str})
        if data is None:
            return
        if not any(k in data for k in ("add", "rename", "remove")):
            return self._json(409, {"error": "무엇을 할지 읽지 못했습니다."})
        try:
            self._json(200, {"projects": self.server.app.change_projects(**data)})
        except actions.Refused as e:
            self._json(409, {"error": str(e)})

    def delete(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields({"media": bool})
        if data is None:
            return
        try:
            self._json(200, {"ok": True, **self.server.app.delete(m, media=data.get("media", False))})
        except actions.Refused as e:
            self._json(409, {"error": str(e)})

    def title(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields({"title": str})
        if data is None:
            return
        try:
            self._json(200, self.server.app.rename(m, data.get("title", "")))
        except actions.Refused as e:
            self._json(409, {"error": str(e)})

    def translation_save(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields({"lang": str, "overwrite": bool})
        if data is None:
            return
        if data.get("lang") not in translate.LANGS:
            return self._text(400, "요청을 읽지 못했습니다.")
        try:
            path = self.server.app.save_translation(m, data["lang"], overwrite=data.get("overwrite", False))
        except FileExistsError:
            return self._json(409, {"error": "같은 이름의 파일이 있고 내용이 다릅니다. 덮어쓰면 그 파일의 지금 내용은 사라집니다.", "exists": True})
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, {"name": path.name})

    def show_folder(self, ident):
        m = self._meeting(ident)
        if not m or self._fields({}) is None:
            return
        try:
            self.server.app.show_folder(m)
        except actions.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, {"ok": True})

    def translation(self, ident):
        """회의록이나 받아쓰기를 순서대로 한 토막 번역해 답한다(원문은 건드리지 않는다. 번역은 캐시 폴더에 남긴다)."""
        m = self._meeting(ident)
        if not m:
            return
        data = self._fields({"what": str, "lang": str, "start": int, "forget": bool, "kept": bool})
        if data is None:
            return
        what, lang = data.get("what"), data.get("lang")
        if what not in ("minutes", "transcript") or lang not in translate.LANGS:
            return self._text(400, "요청을 읽지 못했습니다.")
        app = self.server.app
        if data.get("forget"):
            app.forget_translation(m, what, lang)
            return self._json(200, app.translation_status(m))
        try:
            self._json(200, app.translation(m, what, lang, max(0, data.get("start", 0)), ask=not data.get("kept")))
        except (actions.Refused, brain.BrainError) as e:
            self._json(409, {"error": str(e)})

    def translate_model(self):
        self._json(200, connect.translate_status())

    def translate_model_save(self):
        data = self._fields(connect.TRANSLATE_FIELDS)
        if data is None:
            return
        try:
            self._json(200, connect.translate_save(data))
        except connect.Refused as e:
            self._json(409, {"error": str(e)})

    def vendors_status(self):
        """Claude·Codex를 찾았는지만 (Ollama는 묻지 않아 가볍다): 설정 화면이 앱이 켜진 뒤에 설치한 도구를 알아채려고 다시 묻는다"""
        self._json(200, connect.vendor_status())

    def vendor(self):
        data = self._fields(connect.VENDOR_FIELDS)
        if data is None:
            return
        name, on = data.get("name"), data.get("on")
        off = on is False and (name in services.SERVICES or name == "openai")   # API 키로 쓰는 것은 여기서 끊기만 한다
        if not (off or (name in vendors.VENDORS and on is not None)):
            return self._text(400, "요청을 읽지 못했습니다.")
        try:
            connect.forget_key() if name == "openai" else connect.vendor_connect(name, on)   # 연결은 그 도구를 한 번 불러 본다 (수 초)
        except connect.Refused as e:
            return self._json(409, {"error": str(e)})
        self._json(200, self._brain())

    def job_cancel(self, job_id):
        self._json(200, {"cancelled": self.server.app.jobs.cancel(job_id)})

    def meeting(self, ident):
        m = self._meeting(ident)
        if m:
            app = self.server.app
            self._json(200, {**library.detail(m), **app.media_facts(m), "audio": app.audio_state(m), "video": app.has_video(m), "job": app.jobs.latest(m.id),
                                  "translation": app.translation_status(m), "results": app.results_kind(m)})

    def audio_status(self, ident):
        m = self._meeting(ident)
        if m:
            self._json(200, {"state": self.server.app.audio_state(m)})

    def audio_prepare(self, ident):
        m = self._meeting(ident)
        if m:
            self._json(200, {"state": self.server.app.prepare_audio(m)})

    def audio_file(self, ident):
        m = self._meeting(ident)
        if not m:
            return
        app = self.server.app
        state = app.audio_state(m)
        if state != "ready":
            return self._json(404 if state == "none" else 409, {"state": state})
        path = audio.listen_path(m.media, app.cache_dir)
        try:
            span = audio.parse_range(self.headers.get("Range"), path.stat().st_size)
        except audio.BadRange:
            return self._text(416, "", [("Content-Range", f"bytes */{path.stat().st_size}")])
        self._file(path, "audio/mp4", span)

    def video_file(self, ident):
        """화면이 든 녹화의 원본을 그대로 내보낸다(복사·변환 없음). 화면은 이것을 소리 없이 틀고, 소리는 듣기용 파일을 쓴다."""
        m = self._meeting(ident)
        if not m:
            return
        if not self.server.app.has_video(m):
            return self._text(404, "이 회의에는 화면 녹화가 없습니다.")
        size = m.media.stat().st_size
        try:
            span = audio.parse_range(self.headers.get("Range"), size)
        except audio.BadRange:
            return self._text(416, "", [("Content-Range", f"bytes */{size}")])
        self._file(m.media, audio.VIDEO_TYPES.get(m.media.suffix.lower(), "video/mp4"), span)


GET = [
    (r"/api/meetings", "meetings"),
    (r"/api/projects", "project_list"),
    (r"/api/options", "options"),
    (r"/api/update", "update_state"),
    (r"/api/jobs", "jobs"),
    (r"/api/brain", "brain"),
    (r"/api/translate", "translate_model"),
    (r"/api/terms", "terms"),
    (r"/api/record", "record_status"),
    (r"/api/setup", "setup_state"),
    (r"/api/locations", "locations"),
    (r"/api/import/progress", "import_progress"),
    (r"/api/record/targets", "record_targets"),
    (r"/api/record/inputs", "record_inputs"),
    (r"/api/record/outputs", "record_outputs"),
    (r"/api/record/listen", "record_listen_status"),
    (r"/api/vendors", "vendors_status"),
    (rf"/api/meetings/{_ID}", "meeting"),
    (rf"/api/meetings/{_ID}/audio/status", "audio_status"),
    (rf"/api/meetings/{_ID}/audio", "audio_file"),
    (rf"/api/meetings/{_ID}/video", "video_file"),
]
POST = [
    (rf"/api/meetings/{_ID}/audio/prepare", "audio_prepare"),
    (rf"/api/meetings/{_ID}/run", "run"),
    (rf"/api/meetings/{_ID}/speakers", "speakers"),
    (rf"/api/meetings/{_ID}/title", "title"),
    (rf"/api/meetings/{_ID}/delete", "delete"),
    (rf"/api/meetings/{_ID}/place", "place"),
    (r"/api/projects", "project_change"),
    (r"/api/ui", "ui_save"),
    (rf"/api/meetings/{_ID}/translate", "translation"),
    (rf"/api/meetings/{_ID}/translate/save", "translation_save"),
    (rf"/api/meetings/{_ID}/reveal", "show_folder"),
    (rf"/api/meetings/{_ID}/proposals", "proposals"),
    (r"/api/terms", "terms_save"),
    (r"/api/terms/check", "terms_check"),
    (r"/api/jobs/(j\d+)/cancel", "job_cancel"),
    (r"/api/brain", "brain_save"),
    (r"/api/translate", "translate_model_save"),
    (r"/api/vendors", "vendor"),
    (UPLOAD, "import_upload"),
    (r"/api/import/path", "import_path"),
    (r"/api/import/pick", "import_pick"),
    (r"/api/brain/check", "brain_check"),
    (r"/api/brain/ollama/start", "ollama_start"),
    (r"/api/brain/ollama/pull", "ollama_pull"),
    (r"/api/quit", "quit"),
    (r"/api/record/start", "record_start"),
    (r"/api/record/stop", "record_stop"),
    (r"/api/record/mute", "record_mute"),
    (r"/api/record/keep", "record_keep"),
    (r"/api/record/mic", "record_mic"),
    (r"/api/record/flash", "record_flash"),
    (r"/api/record/listen", "record_listen"),
    (r"/api/record/listen/do", "record_listen_do"),
    (r"/api/record/listen/stop", "record_listen_stop"),
    (r"/api/locations", "locations_change"),
    (r"/api/locations/tidy", "locations_tidy"),
    (r"/api/settings", "preferences"),
    (r"/api/setup/ask", "setup_ask"),
    (r"/api/setup/trial", "setup_trial"),
    (r"/api/setup/reveal", "setup_reveal"),
    (r"/api/setup/forget", "setup_forget"),
]


class Server(ThreadingHTTPServer):
    """이 포트를 혼자 쓴다. Windows의 SO_REUSEADDR는 뜻이 달라서, 돌고 있는 서버의 포트를 다른 프로그램(다른 계정의 것도)이
    함께 쓰며 요청을 가로챌 수 있다: 켜지 않고 SO_EXCLUSIVEADDRUSE로 막는다. Mac에서는 끝낸 포트를 바로 다시 쓰려고 켠다."""
    allow_reuse_address = os.name != "nt"
    exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)   # Windows에만 있다

    def server_bind(self):
        if self.exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, self.exclusive, 1)
        super().server_bind()


def make_server(app, port=0):
    """127.0.0.1에 서버를 만든다(아직 돌리지 않는다). port가 0이면 빈 포트를 고른다."""
    httpd = Server(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    httpd.app = app
    return httpd


def address(httpd, key=True):
    port = httpd.server_address[1]
    return f"http://127.0.0.1:{port}/" + (f"?key={httpd.app.token}" if key else "")
