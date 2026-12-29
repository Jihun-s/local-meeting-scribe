# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의록을 쓰는 모델(애드온) 연결을 화면에서 보고 바꾼다.

설정은 이 PC의 machine.toml [brain]에 둔다(PC마다 설치된 모델이 다르다). 명령줄의 `brain setup`·`brain check`와 같은 설정이다.
  - 이 PC가 아닌 주소는 「회의 내용이 해당 서버를 거친다」는 확인을 받아야 저장한다(allow_remote).
  - 명령(command) 방식의 명령 줄은 화면에서 바꾸지 못한다. 화면에 온 글자가 그대로 실행되는 길을 만들지 않으려는 것이다.
    설정 파일에 손으로 적은 명령을 다시 고르는 것만 된다.
  - API 키는 OS의 비밀번호 보관함(keys.py)에만 둔다. 설정 파일에 적지 않고, 화면에는 「보관돼 있다」만 알린다. 시험 문장에 답이 온 뒤에 보관한다.
"""
import json
import shutil
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import brain
import home
import keys
import services
import settings
import translate
import vendors
import words

PROVIDERS = ("none", "ollama", "openai", "command", *vendors.VENDORS, *services.SERVICES)
OLLAMA_URL = "http://127.0.0.1:11434"
FIELDS = {"provider": str, "model": str, "base_url": str, "allow_remote": bool, "key": str}   # key: API 키. 설정 파일에는 쓰지 않는다


class Refused(Exception):
    """받을 수 없는 값. 글은 화면에 그대로 보여 준다."""


def is_local(url):
    return urlparse(url).hostname in brain.LOCAL_HOSTS


def _one_line(text):
    """설정 파일에 한 줄로 적을 수 있는 이름이나 주소인가. 줄바꿈과 보이지 않는 글자(U+2028, 짝 없는 서로게이트 …)가 들면 그 파일을 다시 읽지 못한다."""
    return text.isprintable()


def ollama_models(base_url=OLLAMA_URL, timeout=1.5):
    """떠 있는 Ollama가 이 PC에서 돌리는 모델의 이름들. 서버가 없으면 None. 클라우드 모델(남의 서버가 답한다)은 뺀다: 화면은 이 목록을 로컬 모델로 보인다"""
    try:
        with brain.open_url(urllib.request.Request(base_url.rstrip("/") + "/api/tags"), timeout) as res:
            data = json.load(res)
        return sorted(str(m["name"]) for m in data.get("models", []) if isinstance(m, dict) and m.get("name") and not m.get("remote_host") and not brain.ollama_cloud(str(m["name"])))
    except (urllib.error.URLError, OSError, ValueError, TypeError):
        return None


def ollama_base(conf=None):
    """이 설정에서 Ollama 서버의 주소 (따로 적지 않았으면 이 PC의 기본 주소)"""
    conf = settings.load()["brain"] if conf is None else conf
    return conf["base_url"].rstrip("/") if conf["provider"] == "ollama" and conf["base_url"] else OLLAMA_URL


def status(conf=None):
    """화면에 보여 줄 지금 상태"""
    conf = settings.load()["brain"] if conf is None else conf
    out = {"provider": conf["provider"], "model": conf["model"], "base_url": conf["base_url"],
           "allow_remote": bool(conf["allow_remote"]), "command": " ".join(map(str, conf["command"])),
           "ready": False, "label": None, "problem": None,
           "recommended": settings.RECOMMENDED_MODEL, "config": str(home.machine_config_path())}
    try:
        made = brain.make(conf)
        out["ready"], out["label"] = made is not None, made.label if made else None
    except brain.BrainError as e:
        out["problem"] = str(e)
    base = ollama_base(conf)
    models = ollama_models(base) if is_local(base) else None   # 이 PC가 아닌 주소에는 묻지 않는다
    out["ollama"] = {"installed": shutil.which("ollama") is not None, "running": models is not None, "models": models or []}
    out["vendors"] = vendor_status()
    out["services"] = service_status()
    out["key_saved"] = conf["provider"] == "openai" and bool(conf["base_url"]) and keys.get(conf["base_url"]) is not None
    return out


_catalogs = {}   # (도구, 실행 파일) → 모델 목록. 도구에게 묻는 것은 서버가 켜져 있는 동안 한 번


def vendor_status(connected=None):
    """다른 회사의 모델들: 이 PC에서 찾았는지(path·installed·app), 연결을 확인했는지, 고를 모델"""
    connected = settings.load()["vendors"]["connected"] if connected is None else connected
    out = {}
    for key, v in vendors.VENDORS.items():
        exe, kind = vendors.find(key)
        on = key in connected
        if exe and on and (key, exe) not in _catalogs:
            _catalogs[key, exe] = vendors.catalog(key, exe)
        out[key] = {"name": v["name"], "command": v["command"], "found": kind, "connected": on, "default": v["default"],
                    "models": _catalogs[key, exe] if exe and on else list(v["models"] or [])}
    return out


def _live_path():
    return home.cache_dir() / "service-models.json"


def _live():
    """연결할 때 받아 둔, 서비스마다 지금 있는 모델의 이름들"""
    try:
        data = json.loads(_live_path().read_text(encoding="utf-8"))
        return {k: [m for m in v if isinstance(m, str)] for k, v in data.items() if isinstance(v, list)}
    except (OSError, ValueError, AttributeError):
        return {}


def service_status(connected=None):
    """API 키로 쓰는 서비스들: 연결했는지, 고를 모델(models), 그 밖의 모델(more). 여기서 서비스에 묻지 않는다"""
    connected = settings.load()["vendors"]["connected"] if connected is None else connected
    out, live = {}, _live()
    for key, s in services.SERVICES.items():
        now = live.get(key, [])
        short = [m for m in s["models"] if m in now] or now[:6] or list(s["models"])   # 표의 이름 가운데 지금 있는 것
        out[key] = {"name": s["name"], "found": "key", "connected": key in connected, "key_page": s["key_page"], "models": short,
                    "default": s["default"] if s["default"] in short else short[0], "more": [m for m in now if m not in short]}
    return out


def _probe(conf, secret):
    """이 키로 짧은 문장 하나를 보내 본다. 안 되면 Refused"""
    try:
        more = {"retries": 0} if conf["provider"] in services.SERVICES else {}
        brain.make({**conf, "timeout": 120}, secret=secret, **more).ask("This is a connection test.", "Reply with the single word OK.")
    except brain.BrainError as e:
        raise Refused(str(e)) from e


def service_connect(key, secret, model):
    """API 키로 쓰는 서비스를 연결한다. secret이 비었으면 보관해 둔 키로. 답이 온 뒤에 키를 보관하고 연결로 적는다. 안 되면 Refused (아무것도 남기지 않는다)"""
    conf, url = settings.load(), services.SERVICES[key]["base_url"]
    try:
        secret = keys.clean(secret) if secret.strip() else keys.get(url)
        if not secret:
            raise Refused("API 키를 입력하세요.")
        _probe({**conf["brain"], "provider": key, "model": model}, secret)
        keys.put(url, secret)
    except keys.Unavailable as e:
        raise Refused(str(e)) from e
    found = brain.service_models(key, secret)
    if found:
        try:
            _live_path().parent.mkdir(parents=True, exist_ok=True)
            _live_path().write_text(json.dumps({**_live(), key: found}), encoding="utf-8")
        except OSError:   # 목록이 없어도 표의 이름으로 고를 수 있다
            pass
    home.write_table("vendors", {"connected": sorted({*_known(conf["vendors"]["connected"]), key})})


def forget_key():
    """OpenAI 호환 서버에 보관해 둔 API 키를 지운다 → 바꾼 뒤의 상태"""
    conf = settings.load()["brain"]
    if conf["provider"] == "openai" and conf["base_url"]:
        keys.drop(conf["base_url"])
    return status()


def _known(connected):
    return [k for k in connected if k in vendors.VENDORS or k in services.SERVICES]


def vendor_connect(key, on):
    """다른 회사의 모델을 연결하거나 끊는다 → 바꾼 뒤의 상태(status). 연결은 그 도구를 한 번 불러 답이 오는지 본 뒤에 적는다. 안 되면 Refused.
    API 키로 쓰는 서비스는 여기서 끊기만 한다(보관한 키도 지운다). 연결은 service_connect"""
    conf = settings.load()
    connected = [k for k in _known(conf["vendors"]["connected"]) if k != key]
    if not on:
        if key in services.SERVICES:
            keys.drop(services.SERVICES[key]["base_url"])
        home.write_table("vendors", {"connected": connected})
        if conf["brain"]["provider"] == key:        # 쓰던 것이면 쓰지 않음으로
            home.write_table("brain", {"provider": "none", "model": ""})
        if conf["translate"]["provider"] == key:    # 번역은 회의록 모델과 같게로
            home.write_table("translate", {"provider": "same", "model": ""})
        return status()
    vendor = vendors.VENDORS[key]
    try:
        made = brain.make({**conf["brain"], "provider": key, "model": vendor["probe"], "timeout": 120})
        reply = made.ask("This is a connection test. Reply with the single word OK.", "ping")
    except brain.BrainError as e:
        raise Refused(f"{e}\n{words.vendor_login(vendor['name'], vendor['command'], vendor['status'], vendor['login'])}") from e
    if not reply.strip():
        raise Refused(f"{vendor['name']}가 빈 응답을 보냈습니다. 로그인돼 있는지 확인하세요.")
    home.write_table("vendors", {"connected": sorted([*connected, key])})
    return status()


def save(values):
    """[brain]의 일부를 바꾼다 → 바꾼 뒤의 설정. 받을 수 없으면 Refused (아무것도 쓰지 않는다)"""
    if not isinstance(values, dict) or not values or set(values) - set(FIELDS):
        raise Refused("바꿀 값을 읽지 못했습니다.")
    for key, value in values.items():
        if not isinstance(value, FIELDS[key]):
            raise Refused(f"{key} 값을 읽지 못했습니다.")
    values = dict(values)
    secret = values.pop("key", "")   # 여기서 뺀다: 아래에서 values를 설정 파일에 쓴다
    conf = {**settings.load()["brain"], **values}
    if conf["provider"] not in PROVIDERS:
        raise Refused(f"알 수 없는 연결 방식입니다: {conf['provider']}")
    if conf["provider"] in vendors.VENDORS:
        try:
            vendors.conf(conf, conf["provider"], conf["model"])   # 도구가 있는지, 아는 모델인지
        except vendors.Unavailable as e:
            raise Refused(str(e)) from e
        if conf["provider"] not in settings.load()["vendors"]["connected"]:
            vendor_connect(conf["provider"], True)                # 처음 고를 때 한 번 불러 본다 (안 되면 Refused, 아무것도 쓰지 않는다)
        values = {**values, "base_url": "", "allow_remote": False}
        conf = {**conf, "base_url": ""}
    if conf["provider"] in services.SERVICES:
        model = conf["model"] or services.SERVICES[conf["provider"]]["default"]
        if not services.MODEL.fullmatch(model):
            raise Refused(f"모델 이름을 읽지 못했습니다: {model}")
        if secret.strip() or conf["provider"] not in settings.load()["vendors"]["connected"]:
            service_connect(conf["provider"], secret, model)
        home.write_table("brain", {**values, "model": model, "base_url": "", "allow_remote": False})
        return settings.load()["brain"]
    if conf["provider"] == "command" and not conf["command"]:
        raise Refused(f"명령 방식은 설정 파일에 명령을 직접 입력해야 선택할 수 있습니다: {home.machine_config_path()}")
    if len(conf["model"]) > 200 or not _one_line(conf["model"] + conf["base_url"]):
        raise Refused("모델 이름이나 주소를 읽지 못했습니다.")
    url = conf["base_url"]
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise Refused("주소는 http:// 로 시작해야 합니다. 예: http://127.0.0.1:1234/v1")
        if is_local(url):
            values = {**values, "allow_remote": False}   # 이 PC로 돌아오면 확인을 거둔다
        elif not values.get("allow_remote"):
            raise Refused(f"{parsed.hostname}는 이 PC가 아닌 주소입니다. 회의 내용이 해당 서버를 거칩니다. 확인란을 켠 뒤 다시 연결하세요.")
    if secret.strip():
        if conf["provider"] != "openai" or not url:
            raise Refused("이 연결 방식에는 API 키를 사용하지 않습니다.")
        try:
            secret = keys.clean(secret)
            if not keys.may_send(url):
                raise Refused("API 키는 https 주소에만 사용할 수 있습니다.")
            _probe({**conf, **values}, secret)
            keys.put(url, secret)
        except keys.Unavailable as e:
            raise Refused(str(e)) from e
    home.write_table("brain", values)
    return settings.load()["brain"]


def check(conf=None):
    """짧은 질문 하나로 연결을 확인한다"""
    conf = settings.load()["brain"] if conf is None else {**settings.DEFAULTS["brain"], **conf}
    try:
        made = brain.make(conf)
        if made is None:
            return {"ok": False, "error": "연결 방식을 아직 선택하지 않았습니다."}
        t0 = time.time()
        reply = made.ask("This is a connection test.", "Reply with the single word OK.")
    except brain.BrainError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "label": made.label, "reply": reply[:80], "seconds": round(time.time() - t0, 1)}


# --- 번역해 볼 때 쓸 모델 ([translate]. 기본은 회의록을 쓰는 모델과 같다) ---

TRANSLATE_FIELDS = {"provider": str, "model": str}
VENDOR_FIELDS = {"name": str, "on": bool}


def translate_status(conf=None):
    """화면에 보여 줄 번역 모델의 상태: 지금 설정, 보일 이름, 쓸 수 없는 까닭"""
    conf = settings.load() if conf is None else conf
    out = {"provider": conf["translate"]["provider"], "model": conf["translate"]["model"], "label": None, "problem": None}
    try:
        made_conf, name = translate.brain_conf(conf)
        made = brain.make(made_conf)
        out["label"] = name or (made.label if made else None)
    except (translate.Unavailable, brain.BrainError) as e:
        out["problem"] = str(e)
    return out


def translate_save(values):
    """[translate]의 모델을 바꾼다 → 바꾼 뒤의 상태. 받을 수 없으면 Refused (아무것도 쓰지 않는다)"""
    provider, model = values.get("provider", "same"), values.get("model", "").strip()
    if provider == "same":
        model = ""
    if len(model) > 200 or not _one_line(model):
        raise Refused("모델 이름이나 주소를 읽지 못했습니다.")
    conf = settings.load()
    try:
        translate.brain_conf({**conf, "translate": {**conf["translate"], "provider": provider, "model": model}})
    except translate.Unavailable as e:
        raise Refused(str(e)) from e
    home.write_table("translate", {"provider": provider, "model": model})
    return translate_status()
