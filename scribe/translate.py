# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""그 자리에서 번역해 보기: 회의록이나 받아쓰기의 줄들을 연결한 모델로 번역한다.

여기에는 파일도 화면도 없다: 프롬프트, 한 번에 보낼 만큼 끊기, 모델의 답 읽기뿐이다.
번역을 저장하지도 않는다(캐시에 남기는 것은 앱 서버가 한다). 원문은 건드리지 않는다.
"""
import json

import services
import vendors

LANGS = {"ko": "Korean", "ja": "Japanese", "en": "English", "zh": "Simplified Chinese"}
NOTE = {"ko": "번역: {model} · 원문: {name}", "ja": "翻訳：{model} · 原文：{name}", "en": "Translated by {model} · Original: {name}", "zh": "翻译：{model} · 原文：{name}"}   # 파일로 저장한 번역의 끝줄
SAME_WORD = 8    # 이만큼 짧은 한자뿐인 줄(「参加者」)은 일본어와 중국어가 같을 수 있다
PARALLEL = 3    # 다른 회사의 모델(Claude, Codex)에 동시에 물을 토막 수. 시간은 모델이 토막 하나를 다 쓰는 데 든다: 하나씩 물으면 그것이 그대로 더해진다
BUDGET = 1200   # Ollama에 한 번에 보낼 글자 수. 번역은 받은 만큼을 새로 쓴다: 답이 max_tokens(3000)에서 잘리면 형식이 깨져 통째로 버려진다
SCHEMA = {"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "items": {
    "type": "object", "required": ["i", "text"], "properties": {"i": {"type": "integer"}, "text": {"type": "string"}}}}}}
# 원문의 언어를 말해 주고 "그 언어로 다시 쓰라"고 한다: 말해 주지 않으면 답의 꼴이 입력과 같아서 모델이 줄을 그대로 돌려주기도 한다.
SYSTEM = """You are a translator. Translate each line below from {source} into {language}. The lines come from a meeting (minutes or a transcript).
The input is JSON: {{"items": [{{"i": <number>, "text": "<line>"}}, ...]}}.
Answer with JSON only, in the same shape: one item for every input item, with the same "i" and, in "text", that line rewritten in {language}.
Rules:
- The "text" you return must be written in {language}. Do not copy a line that is in another language.
- Translate faithfully. Do not add, drop, summarize or explain anything.
- Keep time marks like [00:12:34], numbers, URLs, file names and product names exactly as they are.
- Keep people's names as written. Keep the line's tone (spoken lines stay spoken).
- A line that is already in {language} stays as it is."""


def kind(text):
    """한 줄의 언어를 글자의 종류로 본다 → "ko" | "ja" | "en" | "han"(한자뿐: 일본어일 수도 중국어일 수도) | ""(글자가 없다)"""
    hangul = kana = han = latin = 0
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3 or 0x1100 <= code <= 0x11FF or 0x3130 <= code <= 0x318F:
            hangul += 1
        elif 0x3040 <= code <= 0x30FF or 0xFF66 <= code <= 0xFF9F:
            kana += 1
        elif 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF:
            han += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    if hangul and hangul >= kana:
        return "ko"
    if kana:
        return "ja"
    if han:
        return "han"
    return "en" if latin else ""


def _han_side(ja, han):
    """한자뿐인 줄이 han개, 가나가 있는 줄이 ja개일 때 한자뿐인 줄의 언어. 중국어에는 가나가 없고, 일본어 회의록은 머리글이 한자뿐일 때가 많다"""
    return "ja" if ja and ja * 4 >= han else "zh"


def main_language(texts):
    """가장 많은 줄의 언어 ("ko" | "ja" | "en" | "zh"). 알 수 없으면 "" """
    count = {}
    for text in texts:
        k = kind(text)
        if k:
            count[k] = count.get(k, 0) + 1
    han = count.pop("han", 0)
    if han:
        side = _han_side(count.get("ja", 0), han)
        count[side] = count.get(side, 0) + han
    return max(count, key=count.get) if count else ""


def source(items):
    """보낼 줄들이 주로 어느 언어인가 → 모델에게 말해 줄 이름 ({번호: 원문})"""
    counts = {}
    for text in items.values():
        k = kind(text)
        if k:
            counts[k] = counts.get(k, 0) + 1
    if counts.get("han") and counts.get("ja"):   # 한자뿐인 줄만 있으면 어느 쪽인지 모른다고 말해 준다
        han = counts.pop("han")
        side = _han_side(counts["ja"], han)
        counts[side] = counts.get(side, 0) + han
    best = max(counts, key=counts.get) if counts else ""
    return {"han": "Japanese or Chinese"}.get(best) or LANGS.get(best) or "their original language"


def needed(texts, lang):
    """lang으로 번역해야 하는 줄의 번호들(순서대로). 이미 그 언어인 줄과 글자가 없는 줄은 뺀다.
    한자뿐인 줄은 회의의 주된 언어가 일본어나 중국어일 때 그 언어로 본다."""
    main = main_language(texts)
    out = []
    for i, text in enumerate(texts):
        k = kind(text)
        if k == "han":
            k = main if main in ("ja", "zh") else "?"
        if k and k != lang:
            out.append(i)
    return out


def take(texts, todo, budget=BUDGET, turns=None):
    """todo(번역할 줄의 번호들, 순서대로)의 앞에서 한 번에 보낼 만큼: 글자 수가 budget에 들어가는 데까지(적어도 하나).
    turns(줄마다의 화자)가 있으면 화자가 바뀌는 곳에서 끊는다: 넘치는 줄이 앞줄과 같은 사람의 말이면 그 사람의 말이 시작된 곳까지 물린다."""
    out, size = [], 0
    for i in todo:
        n = len(texts[i].strip())
        if out and size + n > budget:
            if turns and turns[i] is not None and turns[i] == turns[out[-1]]:
                for k in range(len(out) - 1, 0, -1):
                    if turns[out[k]] != turns[out[k - 1]]:
                        return out[:k]
            return out
        out.append(i)
        size += n
    return out


def batches(texts, todo, budget=BUDGET, turns=None, count=1):
    """todo의 앞에서 동시에 물을 토막들: take가 끊는 대로 이어서, 많아야 count개. 토막마다 번역할 줄의 번호들(순서대로)"""
    out, rest = [], list(todo)
    while rest and len(out) < count:
        want = take(texts, rest, budget, turns)   # 적어도 하나를 준다
        out.append(want)
        rest = rest[len(want):]
    return out


PROVIDERS = ("same", "ollama", *vendors.VENDORS, *services.SERVICES)   # [translate] provider. same: 회의록을 쓰는 모델([brain])과 같다
Unavailable = vendors.Unavailable   # 고른 번역 모델을 쓸 수 없다. 글은 화면에 그대로 보여 준다


def brain_conf(conf, finder=None, workdir=None):
    """설정 전체 → (번역에 쓸 [brain] 꼴의 설정, 화면에 보일 이름 또는 None(모델이 스스로 붙인 이름을 쓴다)). 쓸 수 없으면 Unavailable"""
    base, tr = conf["brain"], conf["translate"]
    provider, model = tr.get("provider", "same"), str(tr.get("model") or "")
    if provider == "same":
        return base, None
    if provider == "ollama":
        if not model:
            raise Unavailable("번역에 사용할 Ollama 모델을 선택하세요.")
        return {**base, "provider": "ollama", "model": model, "base_url": base["base_url"] if base["provider"] == "ollama" else ""}, None
    outside = {**vendors.VENDORS, **services.SERVICES}
    if provider in outside and provider not in conf.get("vendors", {}).get("connected", ()):
        raise Unavailable(f"{outside[provider]['name']}는 설정의 「모델 연결」에서 연결한 뒤에 선택할 수 있습니다.")
    if provider in vendors.VENDORS:
        return vendors.conf(base, provider, model, finder, workdir)
    if provider in services.SERVICES:
        if model and not services.MODEL.fullmatch(model):
            raise Unavailable(f"모델 이름을 읽지 못했습니다: {model}")
        return {**base, "provider": provider, "model": model}, None
    raise Unavailable(f"알 수 없는 번역 모델 설정입니다: {provider}")


def width(conf):
    """설정 전체 → 번역 모델에 동시에 물을 토막 수. 다른 회사의 모델이면 PARALLEL, 그 밖에는 하나씩:
    이 PC의 모델(Ollama, OpenAI 호환 서버)은 한 대가 계산하므로 빨라지지 않고, 설정 파일에 손으로 적은 명령은 무엇을 부르는지 모른다."""
    provider = conf.get("translate", {}).get("provider", "same")
    if provider == "same":
        provider = conf["brain"].get("provider")
    return PARALLEL if provider in vendors.VENDORS or provider in services.SERVICES else 1


def budget(conf):
    """한 번에 보낼 글자 수. Ollama는 답의 길이 상한(max_tokens)과 문맥 길이 안에 들어오게 작게.
    그 밖에는 조금 크게: 너무 크면 답이 올 때까지 화면에 아무것도 붙지 않는다."""
    return BUDGET if conf.get("provider") == "ollama" else 1500


def run(brain, items, lang):
    """{번호: 원문} → {번호: 번역}. 모델이 빠뜨렸거나 비운 줄, 그대로 돌려준 줄, 묻지 않은 번호는 넣지 않는다. 답을 읽지 못하면 빈 것."""
    if lang not in LANGS:
        raise ValueError(f"알 수 없는 언어: {lang}")
    if not items:
        return {}
    out, copied = _ask(brain, items, lang)
    if copied:   # 번역하지 않고 그대로 돌려준 줄: 그 줄만 한 번 더 묻는다 (또 그러면 버린다: 번역이 아닌 것을 남기지 않는다)
        out.update(_ask(brain, {i: items[i] for i in copied}, lang)[0])
    return out


def _ask(brain, items, lang):
    """한 번 묻는다 → ({번호: 번역}, 다른 글자로 쓴 줄인데 원문 그대로 돌아온 번호들)"""
    user = json.dumps({"items": [{"i": i, "text": text} for i, text in items.items()]}, ensure_ascii=False)
    reply = brain.ask(SYSTEM.format(source=source(items), language=LANGS[lang]), user, schema=SCHEMA)
    start, end = reply.find("{"), reply.rfind("}")
    try:
        found = json.loads(reply[start:end + 1])["items"] if 0 <= start < end else []
    except (ValueError, KeyError, TypeError):
        found = []
    out, copied = {}, []
    for item in found if isinstance(found, list) else []:
        if not isinstance(item, dict):
            continue
        i, text = item.get("i"), item.get("text")
        if isinstance(i, int) and not isinstance(i, bool) and i in items and isinstance(text, str) and text.strip():
            k = kind(items[i])
            same = k in ("en", "", lang) or (k == "han" and lang in ("ja", "zh") and len(items[i].strip()) <= SAME_WORD)
            if text.strip() == items[i].strip() and not same:
                copied.append(i)
                continue
            out[i] = text.strip()
    return out, copied
