"""테스트용 가짜 LLM: 표준 입력으로 프롬프트를 받아 정해진 JSON을 낸다 (command 애드온으로 쓴다).

환경 변수 FAKE_LLM_LOG가 있으면 받은 프롬프트를 그 파일에 덧붙인다.
환경 변수 FAKE_LLM_BAD가 있으면 그 글자가 든 조각에는 JSON이 아닌 답을 낸다.
환경 변수 FAKE_LLM_CRASH가 있으면 그 글자가 든 조각에서는 오류로 끝난다 (서버가 답하지 못한 경우).
환경 변수 FAKE_LLM_NO_SUMMARY가 있으면 요약 요청에서 오류로 끝난다.
"""
import json
import os
import re
import sys

prompt = sys.stdin.read()
if os.environ.get("FAKE_LLM_LOG"):
    with open(os.environ["FAKE_LLM_LOG"], "a", encoding="utf-8") as f:
        f.write(prompt + "\n=====\n")

if '"should_be"' not in prompt:  # 요약 요청
    if os.environ.get("FAKE_LLM_NO_SUMMARY"):
        sys.exit("summary failed")
    print(json.dumps({"title": "リリース打合せ", "summary": "金曜にリリースすることを決めた。"}, ensure_ascii=False))
    sys.exit(0)

part = prompt.split("Transcript part", 1)[1]
crash = os.environ.get("FAKE_LLM_CRASH")
if crash and crash in part:
    sys.exit("timed out")
bad = os.environ.get("FAKE_LLM_BAD")
if bad and bad in part:
    print("すみません、うまく読めませんでした。")
    sys.exit(0)

times = re.findall(r"^\[(\d\d:\d\d:\d\d)\]", part, re.M)
notes = {"topics": [{"t": times[0], "title": "リリース", "points": ["金曜に出す"]}], "decisions": [], "actions": [],
         "open": [], "term_fixes": [], "new_terms": []}
if "金曜" in part:
    notes["decisions"].append({"t": times[0], "text": "金曜にリリースする"})
if "クバネティス" in part:
    notes["term_fixes"].append({"t": times[0], "seen": "クバネティス", "should_be": "Kubernetes", "why": "製品名"})
    notes["term_fixes"].append({"t": times[0], "seen": "言っていない言葉", "should_be": "X", "why": ""})
if "ステージング" in part:
    notes["new_terms"].append("ステージング")
print("```json\n" + json.dumps(notes, ensure_ascii=False) + "\n```")
