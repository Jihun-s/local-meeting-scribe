# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""화면 언어: 고를 수 있는 언어와, 어느 것으로 열지 정하는 법.

글은 static/text.<언어>.js에 있다. 한국어(text.ko.js)가 바탕이고 다른 언어가 그 위에 덮는다.
"""

NAMES = {"ko": "한국어", "en": "English", "ja": "日本語", "zh": "中文"}   # 고르는 상자에 그 언어의 글자로 보인다. 순서대로 나온다
BASE = "ko"       # 글의 바탕. 다른 언어에 빠진 글은 이 언어로 나온다
FALLBACK = "en"   # 시스템 언어가 위에 없을 때
_TAGS = {"zh": "zh-Hans"}   # <html lang>에 적는 이름(간체)


def tag(code):
    return _TAGS.get(code, code)


def _wanted(header):
    """Accept-Language를 좋아하는 순서의 언어들로: 'ja-JP,ja;q=0.9,en;q=0.8' → ['ja', 'ja', 'en']"""
    found = []
    for at, part in enumerate((header or "").split(",")):
        name, _, rest = part.strip().partition(";")
        weight = 1.0
        for param in rest.split(";"):
            key, _, value = param.strip().partition("=")
            if key == "q":
                try:
                    weight = float(value)
                except ValueError:
                    weight = 0.0
        primary = name.strip().lower().split("-")[0]
        if primary and weight > 0:
            found.append((-weight, at, primary))
    return [primary for _, _, primary in sorted(found)]


def pick(saved, header):
    """어느 언어로 열까: 이 PC에 적어 둔 것 → 화면을 여는 쪽의 언어(Accept-Language) → 영어.

    언어를 아예 말하지 않는 요청은 브라우저가 아니다(스크립트, 테스트): 코드에 적힌 글 그대로인 한국어로 답한다.
    """
    if saved in NAMES:
        return saved
    if not (header or "").strip():
        return BASE
    for primary in _wanted(header):
        if primary in NAMES:
            return primary
    return FALLBACK
