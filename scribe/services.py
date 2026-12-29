# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""API 키로 쓰는 외부 AI(OpenAI, Claude, Gemini, Grok): 서비스의 표, 요청과 답의 꼴, 오류의 뜻. 접속은 brain.py가 한다.

꼴은 각 회사의 공식 문서를 따랐다(2026-12-24에 읽음).
진짜 키로는 시험하지 못했다. 그래서 꼭 필요한 값만 보낸다: temperature와 생각의 세기는 거절하는 모델이 있어 보내지 않는다.
"""
import json
import re

MODEL = re.compile(r"[A-Za-z0-9][\w.:/-]{0,99}")

# style: 부르는 꼴(request · answer) / reserve: 생각하는 데 쓰는 토큰이 답의 길이 상한에 들어가는 곳에서 더 주는 몫
# models: 고르는 곳에 보일 이름(연결할 때 받은 목록에 없는 것은 뺀다) / list: 지금 있는 모델의 목록을 묻는 길
SERVICES = {
    "openai-api": {"name": "OpenAI API", "base_url": "https://api.openai.com/v1", "style": "responses", "reserve": 25000, "list": "/models",
                   "key_page": "https://platform.openai.com/api-keys", "default": "gpt-6.2-sol",
                   "models": ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna")},
    "claude-api": {"name": "Claude API", "base_url": "https://api.anthropic.com/v1", "style": "messages", "reserve": 25000, "list": "/models?limit=100",
                   "key_page": "https://platform.claude.com/keys/api-keys", "default": "claude-sonnet-5-6",
                   "models": ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5")},
    "gemini-api": {"name": "Gemini API", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "style": "chat", "reserve": 25000, "list": "/models",
                   "key_page": "https://aistudio.google.com/apikey", "default": "gemini-3.8-flash",
                   "models": ("gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite")},
    "grok-api": {"name": "Grok API", "base_url": "https://api.grok.com/v1", "style": "responses", "reserve": 0, "list": "/language-models",
                 "key_page": "https://console.x.ai", "default": "grok-4.7", "models": ("grok-4.7", "grok-4.3")},
}


def headers(style, secret):
    return {"x-api-key": secret, "anthropic-version": "2026-10-21"} if style == "messages" else {"Authorization": f"Bearer {secret}"}


def closed(schema):
    """형식을 strict의 규칙에 맞춘다: 모든 객체에 additionalProperties: false (모든 항목이 required인 것은 테스트가 본다)"""
    if isinstance(schema, list):
        return [closed(one) for one in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: closed(v) for k, v in schema.items()}
    return {**out, "additionalProperties": False} if out.get("type") == "object" else out


def in_words(schema):
    """형식을 받지 않는 모델에게 글로 적어 주는 말"""
    return "\n\nReply with one JSON object only, matching this JSON Schema:\n" + json.dumps(schema, ensure_ascii=False)


def request(style, model, system, user, schema, limit, reserve, dropped=()):
    """→ (주소 뒤에 붙는 길, 본문, 보낸 것 가운데 뺄 수 있는 것들). dropped: 이 서비스가 받지 않는다고 한 것"""
    sent = {"limit"} - set(dropped)
    if schema is not None and "schema" in dropped:
        user, schema = user + in_words(schema), None
    if schema is not None:
        sent, schema = sent | {"schema"}, closed(schema)
    size = limit + reserve
    if style == "messages":   # 길이 상한이 꼭 있어야 한다: 받지 않으면 빼는 대신 생각의 몫을 줄인다
        body = {"model": model, "max_tokens": size if "limit" in sent else limit, "system": [{"type": "text", "text": system}],
                "messages": [{"role": "user", "content": user}]}
        if schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
        return "/messages", body, sent
    if style == "responses":
        # store: 서비스 쪽에 답을 남겨 두지 않게 (기본값은 남긴다). 거절해도 빼고 다시 보내지 않는다: 그 말이 오류로 보인다
        body = {"model": model, "instructions": system, "input": user, "store": False}
        if "limit" in sent:
            body["max_output_tokens"] = size
        if schema:
            body["text"] = {"format": {"type": "json_schema", "name": "reply", "schema": schema, "strict": True}}
        return "/responses", body, sent
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "limit" in sent:
        body["max_completion_tokens"] = size
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema, "strict": True}}
    return "/chat/completions", body, sent


def _dicts(value):
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def answer(style, data):
    """답 → (글, 까닭). 까닭: None | "cut"(길이 상한에서 끊김) | "refused"(답하기를 거절함). 읽을 수 없는 꼴이면 ("", None)"""
    data = data if isinstance(data, dict) else {}
    if style == "messages":
        text = "".join(str(p.get("text") or "") for p in _dicts(data.get("content")) if p.get("type") == "text")
        stop = data.get("stop_reason")
        return text, "refused" if stop == "refusal" else "cut" if stop in ("max_tokens", "model_context_window_exceeded") else None
    if style == "responses":
        parts = [p for item in _dicts(data.get("output")) if item.get("type") == "message" for p in _dicts(item.get("content"))]
        text = "".join(str(p.get("text") or "") for p in parts if p.get("type") == "output_text")
        reason = data.get("incomplete_details")
        reason = reason.get("reason") if isinstance(reason, dict) else None
        if reason == "content_filter" or (not text and any(p.get("type") == "refusal" for p in parts)):
            return text, "refused"
        return text, "cut" if data.get("status") == "incomplete" else None
    choice = (_dicts(data.get("choices")) or [{}])[0]
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    stop, text = choice.get("finish_reason"), message.get("content")
    text = text if isinstance(text, str) else ""
    return text, "refused" if stop == "content_filter" or (not text and message.get("refusal")) else "cut" if stop == "length" else None


def detail(raw):
    """오류 본문 → (사람이 읽을 글, 뜻을 찾아볼 글). 꼴이 회사마다 다르다: {"error": {"message": …}} / {"error": "글", "code": …} / 목록에 든 것"""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw.strip()[:300], raw.lower()
    if isinstance(data, list):
        data = data[0] if data else {}
    error = data.get("error") if isinstance(data, dict) else None
    text = error.get("message") if isinstance(error, dict) else error
    return str(text or raw).strip()[:300], raw.lower()


_MONEY = ("insufficient_quota", "credit_balance", "spend_limit", "billing", "payment_required", "quota_exceeded", "credit balance", "credits")
_FIELDS = {"schema": r"response_format|output_config|text\.format|schema", "limit": r"max_output_tokens|max_completion_tokens|max_tokens"}


def soon(raw):
    """"Please retry in 12.4s"처럼 글로 적어 준 기다릴 초(올림). 없으면 None"""
    found = re.search(r"retry in (\d+)(\.\d+)?\s*s", raw, re.I)
    return int(found[1]) + bool(found[2]) if found else None


def explain(name, model, code, raw):
    """거절 → (화면에 보일 글, 다시 물어도 소용없는가)"""
    text, low = detail(raw)
    if "anthropic-workspace-id" in low:
        return f"이 키에는 작업 공간이 지정돼 있지 않습니다: {name}. 해당 서비스의 콘솔에서 작업 공간을 지정한 키를 새로 만드세요.", True
    passing = code == 429 and soon(raw) is not None   # 1분당 한도 같은 것: 돈 이야기가 섞여 있어도 곧 풀린다
    if code == 402 or (code in (400, 403, 429) and not passing and any(word in low for word in _MONEY)):
        return f"{name}의 사용 한도를 모두 사용했거나 남은 크레딧이 없습니다. 해당 서비스의 결제 화면을 확인하세요.", True
    if code == 401 or (code == 400 and re.search(r"api[ _-]?key", low)):
        return f"API 키가 맞지 않습니다: {name}. 키를 다시 확인하고 연결하세요.", True
    if code == 404 or "model_not_found" in low or (code == 400 and "model" in low and re.search(r"not found|not exist", low)):
        return f"{name}에 그런 모델이 없습니다: {model}. 모델 이름을 확인하세요.", True
    if code == 403:
        return f"이 키로는 사용할 수 없습니다 ({name}): {text}", True
    if code == 429:
        return f"요청이 많아 {name}의 응답을 받지 못했습니다. 잠시 후에 다시 시도하세요.", False
    if code >= 500:
        return f"{name} 서버가 지금 응답하지 않습니다 (오류 {code}). 잠시 후에 다시 시도하세요.", False
    return f"{name}가 요청을 거부했습니다 (오류 {code}): {text}", False


def unwanted(code, raw, sent):
    """우리가 보낸 값의 이름을 대며 거절했으면 그 값, 아니면 None"""
    if code not in (400, 422):
        return None
    return next((field for field in ("schema", "limit") if field in sent and re.search(_FIELDS[field], raw.lower())), None)


_NOT_TEXT = re.compile(r"embed|whisper|tts|audio|realtime|image|dall-|moderation|sora|transcri|veo|live|aqa|robotics|lyria|voice|video|computer|babbage|davinci|instruct", re.I)


def names(data):
    """모델 목록의 답 → 글을 쓰는 모델의 이름들. 종류를 알려 주는 곳(Grok)은 그것으로, 아니면 이름으로 거른다."""
    data = data if isinstance(data, dict) else {}
    out = []
    for one in _dicts(data.get("data") or data.get("models")):
        name, kinds = one.get("id"), one.get("output_modalities")
        name = name.removeprefix("models/") if isinstance(name, str) else ""
        if MODEL.fullmatch(name) and ("text" in kinds if isinstance(kinds, list) else not _NOT_TEXT.search(name)) and name not in out:
            out.append(name)
    return out
