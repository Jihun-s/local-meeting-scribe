# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""생각하는 역할(애드온): 프롬프트를 받아 답을 돌려준다. 그 밖의 일은 하지 않는다.

  none     LLM을 쓰지 않는다 (make가 None을 돌려준다)
  ollama   내 PC의 Ollama (자체 API). 문맥 길이와 생각 단계를 요청마다 정한다.
  openai   OpenAI 호환 서버 (LM Studio, llama.cpp …). 그 주소에 보관해 둔 API 키가 있으면 같이 보낸다(keys.py).
           ollama·openai 모두 localhost가 아닌 주소는 allow_remote = true 없이는 거부한다.
  openai-api · claude-api · gemini-api · grok-api   API 키로 쓰는 외부 AI (services.py)
  command  명령줄 도구. 프롬프트를 표준 입력으로 넘기고 표준 출력을 답으로 받는다.
           Claude Code·Codex처럼 외부 AI를 부르는 도구를 적으면 회의 내용이 해당 서버를 거친다.

설정은 settings.py의 [brain].
"""
import functools
import http.client
import json
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import keys
import services
import vendors

LOCAL_HOSTS = keys.LOCAL_HOSTS
_THINK = re.compile(r"<think>.*?</think>", re.S)


MAX_TOKENS = 3000  # 답 하나의 길이 상한. 형식을 강제한 답이 공백만 끝없이 내는 일이 있어, 거기서 끊고 다시 묻는다


class BrainError(Exception):
    pass


def _local_only(url, conf):
    host = urlparse(url).hostname
    if host not in LOCAL_HOSTS and not conf.get("allow_remote"):
        raise BrainError(
            f"{host}는 이 PC가 아닌 주소입니다. 회의 내용이 해당 서버를 거칩니다. 그대로 사용하려면 [brain]에 allow_remote = true 를 추가하세요."
        )
    return host


def _need_model(conf):
    if not conf.get("model"):
        raise BrainError('[brain]에 model 을 지정해야 합니다. 예: model = "gemma4:12b"')
    return conf["model"]


class _Stay(urllib.request.HTTPRedirectHandler):
    """다른 주소로 넘기라는 답을 따라가지 않는다(오류로 알린다): 표준 라이브러리는 머리글의 API 키까지 들고 따라간다."""

    def redirect_request(self, *args):
        return None


@functools.cache
def _tls():
    context = ssl.create_default_context()
    try:   # 이 OS의 인증서에 더해 certifi의 것도 믿는다: 갓 깐 PC에는 아직 없는 루트 인증서가 있다
        import certifi

        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return context


def open_url(req, timeout):
    """요청 하나를 보낸다. 이 PC의 서버(LOCAL_HOSTS)에는 시스템의 프록시를 쓰지 않는다: 표준 라이브러리는 127.0.0.1로 가는 회의 내용과 키도 프록시로 보낸다."""
    more = [urllib.request.HTTPSHandler(context=_tls())] if req.type == "https" else []
    if urlparse(req.full_url).hostname in LOCAL_HOSTS:
        more.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(_Stay, *more).open(req, timeout=timeout)


def _post(url, body, timeout, headers=None, secret=None):
    """body가 None이면 GET. 거절(HTTP 오류)이면 BrainError에 code, detail(본문), wait(기다리라는 초)를 붙인다. secret은 오류 글에서 지운다."""
    if secret and not keys.may_send(url):
        raise BrainError(f"API 키는 https 주소에만 보냅니다: {urlparse(url).hostname}")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with open_url(req, timeout) as res:
            return json.load(res)
    except urllib.error.HTTPError as e:
        with e:
            detail = e.read(20000).decode("utf-8", "replace")
        detail = detail.replace(secret, "…") if secret else detail
        err = BrainError(f"애드온 서버 오류 {e.code}: {detail[:300]}")
        wait = (e.headers.get("Retry-After") or "").strip()
        err.code, err.detail, err.wait = e.code, detail, int(wait) if wait.isascii() and wait.isdigit() else None
        raise err from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:   # HTTPException: 답이 오다가 끊겼다
        if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
            raise BrainError(f"애드온이 제한 시간({timeout:g}초) 안에 응답을 마치지 못했습니다 ({url})") from e
        raise BrainError(f"애드온 서버에 연결하지 못했습니다 ({url}): {e}") from e
    except ValueError as e:
        raise BrainError(f"애드온 서버의 응답을 읽지 못했습니다: {e}") from e


def _content(data, *path):
    try:
        for key in path:
            data = data[key]
    except (KeyError, IndexError, TypeError) as e:
        raise BrainError(f"애드온 서버의 응답을 읽지 못했습니다: {e!r}") from e
    return _THINK.sub("", data or "").strip()


def _messages(system, user):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def ollama_cloud(name):
    """Ollama의 클라우드 모델인가. 이 PC의 Ollama에 물어도 Ollama의 서버가 답한다"""
    return name.lower().endswith(("-cloud", ":cloud"))


class OllamaBrain:
    """Ollama의 자체 API. 문맥 길이(num_ctx)와 생각 단계(think)를 요청마다 정할 수 있다."""

    def __init__(self, conf):
        base = (conf.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
        self.url = base + "/api/chat"
        host = _local_only(self.url, conf)
        self.model = _need_model(conf)
        if ollama_cloud(self.model) and not conf.get("allow_remote"):
            raise BrainError(f"{self.model}는 Ollama의 클라우드 모델(외부 AI)입니다. 회의 내용이 해당 서버를 거칩니다. 그대로 사용하려면 [brain]에 allow_remote = true 를 추가하세요.")
        self.think = bool(conf.get("think", False))
        self.options = {"num_ctx": conf.get("num_ctx", 8192), "temperature": 0.2,
                        "num_predict": conf.get("max_tokens", MAX_TOKENS), **(conf.get("options") or {})}
        self.timeout = conf.get("timeout", 600)
        self.label = f"{self.model} (ollama, {host})"

    def ask(self, system, user, schema=None):
        body = {"model": self.model, "messages": _messages(system, user), "stream": False,
                "think": self.think, "options": self.options}
        if schema is not None:
            body["format"] = schema
        try:
            data = _post(self.url, body, self.timeout)
        except BrainError as e:
            if getattr(e, "code", None) == 404:
                raise BrainError(f"{e}\n  모델이 없으면 먼저 내려받으세요: ollama pull {self.model}") from None
            raise
        return _content(data, "message", "content")


class OpenAIBrain:
    """OpenAI 호환 서버 (LM Studio, llama.cpp, 회사의 서버 등). 이 주소에 보관해 둔 API 키가 있으면 같이 보낸다."""

    def __init__(self, conf, secret=None):
        if not conf.get("base_url"):
            raise BrainError('[brain]에 base_url 을 지정해야 합니다. 예: base_url = "http://127.0.0.1:1234/v1"')
        self.url = conf["base_url"].rstrip("/") + "/chat/completions"
        self.host = _local_only(self.url, conf)
        self.model = _need_model(conf)
        self.options = {"max_tokens": conf.get("max_tokens", MAX_TOKENS), **(conf.get("options") or {})}
        self.timeout = conf.get("timeout", 600)
        self.label = f"{self.model} ({self.host})"
        self.secret, self.dropped = secret, set()

    def _body(self, system, user, schema):
        body = {"model": self.model, "messages": _messages(system, user), "temperature": 0.2, "stream": False}
        if schema is not None and "schema" in self.dropped:
            body["messages"] = _messages(system, user + services.in_words(schema))
        elif schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": schema, "strict": True},
            }
        body.update(self.options)
        if "temperature" in self.dropped:
            body.pop("temperature", None)
        if "max_tokens" in self.dropped and "max_tokens" in body:   # 생각하는 모델은 새 이름만 받는다
            body["max_completion_tokens"] = body.pop("max_tokens")
        return body

    def ask(self, system, user, schema=None):
        if self.secret is None:
            self.secret = (keys.get(self.url) if keys.may_send(self.url) else None) or ""
        headers = {"Authorization": f"Bearer {self.secret}"} if self.secret else None
        while True:
            body = self._body(system, user, schema)
            try:
                return _content(_post(self.url, body, self.timeout, headers, self.secret), "choices", 0, "message", "content")
            except BrainError as e:
                code = getattr(e, "code", None)
                if code == 401:
                    raise BrainError(services.explain(self.host, self.model, code, e.detail)[0] if self.secret
                                     else f"이 서버에는 API 키가 필요합니다: {self.host}. 설정의 「모델 연결」에서 키를 입력하세요.") from None
                field = _unwanted(code, getattr(e, "detail", ""), body)
                if field is None or field in self.dropped:
                    raise
                self.dropped.add(field)


def _unwanted(code, detail, body):
    """보낸 값의 이름을 대며 거절했으면 그 값 (빼거나 새 이름으로 바꿔 다시 묻는다)"""
    if code not in (400, 422):
        return None
    for field, name in (("temperature", "temperature"), ("max_tokens", "max_tokens"), ("schema", "response_format")):
        if name in body and name in detail:
            return field
    return None


_sleep = time.sleep   # 테스트가 바꿔 끼운다


class ServiceBrain:
    """API 키로 쓰는 외부 AI. 주소는 표에 정해져 있고(설정으로 바꾸지 못한다), 키는 보관함에서 꺼낸다."""

    WAITS = (2, 8)   # 잠시 받지 못할 때 기다리는 초 (서비스가 말해 주면 그만큼. 많아야 30)

    def __init__(self, conf, secret=None, retries=len(WAITS)):
        key = conf["provider"]
        self.service = service = services.SERVICES[key]
        self.model = str(conf.get("model") or service["default"])
        if not services.MODEL.fullmatch(self.model):
            raise BrainError(f"모델 이름을 읽지 못했습니다: {self.model}")
        self.limit = conf.get("max_tokens", MAX_TOKENS)
        self.timeout = conf.get("timeout", 600)   # options는 쓰지 않는다: Ollama나 내 서버에 맞춰 적은 것이 남아 있으면 서비스가 거절한다
        self.secret, self.retries, self.dropped = secret, retries, set()
        self.label = f"{service['name']} {self.model}"

    def ask(self, system, user, schema=None):
        name, style, base = self.service["name"], self.service["style"], self.service["base_url"]
        self.secret = self.secret or keys.get(base)
        if not self.secret:
            raise BrainError(f"저장된 API 키가 없습니다: {name}. 설정의 「모델 연결」에서 키를 입력하고 연결하세요.")
        tried = 0
        while True:
            path, body, sent = services.request(style, self.model, system, user, schema, self.limit, self.service["reserve"], self.dropped)
            try:
                data = _post(base + path, body, self.timeout, services.headers(style, self.secret), self.secret)
                break
            except BrainError as e:
                code = getattr(e, "code", None)
                if code is None:
                    raise
                text, hopeless = services.explain(name, self.model, code, e.detail)
                field = None if hopeless else services.unwanted(code, e.detail, sent)
                if field:
                    self.dropped.add(field)
                elif not hopeless and (code == 429 or code >= 500) and tried < self.retries:
                    wait = services.soon(e.detail) if e.wait is None else e.wait
                    _sleep(min(self.WAITS[tried] if wait is None else wait, 30))
                    tried += 1
                else:
                    raise BrainError(text) from None
        text, why = services.answer(style, data)
        text = _THINK.sub("", text).strip()
        if why == "refused":
            raise BrainError(f"모델이 이 내용에 대한 응답을 거부했습니다: {self.label}")
        if not text:
            raise BrainError(f"응답이 길이 제한에 걸려 중간에 끊겼습니다: {self.label}" if why == "cut" else f"빈 응답이 왔습니다: {self.label}")
        return text


def service_models(key, secret):
    """지금 있는 모델의 이름들 (연결할 때 한 번 묻는다). 받지 못하면 빈 목록"""
    service = services.SERVICES[key]
    try:
        return services.names(_post(service["base_url"] + service["list"], None, 20, services.headers(service["style"], secret), secret))
    except BrainError:
        return []


class CommandBrain:
    def __init__(self, conf):
        self.command = [str(c) for c in conf.get("command") or []]
        if not self.command:
            raise BrainError("[brain]에 command 를 지정해야 합니다. 예: command = [\"claude\", \"-p\"]")
        self.timeout = conf.get("timeout", 600)
        self.label = " ".join(self.command)

    def ask(self, system, user, schema=None):
        prompt = system + "\n\n" + user
        if schema is not None:
            prompt += services.in_words(schema)
        try:
            done = subprocess.run(
                self.command, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=self.timeout
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise BrainError(f"애드온 명령을 실행하지 못했습니다 ({self.label}): {e}") from e
        if done.returncode != 0:
            detail = (done.stderr.strip() or done.stdout.strip())[-300:]
            raise BrainError(f"애드온 명령이 실패했습니다 ({self.label}, 종료 코드 {done.returncode}): {detail}")
        return _THINK.sub("", done.stdout).strip()


def make(conf, secret=None, **more):
    """[brain] 설정으로 애드온을 만든다. provider가 none이면 None. secret: 아직 보관하지 않은 API 키(연결을 확인할 때)"""
    provider = conf.get("provider", "none")
    if provider == "none":
        return None
    if provider == "ollama":
        return OllamaBrain(conf)
    if provider == "openai":
        return OpenAIBrain(conf, secret)
    if provider in services.SERVICES:
        return ServiceBrain(conf, secret, **more)
    if provider == "command":
        return CommandBrain(conf)
    if provider in vendors.VENDORS:   # 이 PC에 깔린 그 회사의 앱이나 명령줄 도구를 찾아 명령으로 부른다 (자리는 판마다 바뀌므로 부를 때마다 찾는다)
        try:
            made_conf, name = vendors.conf(conf, provider, str(conf.get("model") or ""))
        except vendors.Unavailable as e:
            raise BrainError(str(e)) from e
        made = CommandBrain(made_conf)
        made.label = name   # 오류 글과 화면에 긴 명령줄 대신 이름을 적는다
        return made
    raise BrainError(f"알 수 없는 provider: {provider} (none | ollama | openai | command | {' | '.join([*vendors.VENDORS, *services.SERVICES])})")
