# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""설정을 합친다: 기본값 ← 데이터 폴더의 config.toml ← 이 PC의 machine.toml (뒤가 이긴다).

데이터 폴더의 config.toml에서는 [minutes]만 읽는다: 그 폴더는 동기화하거나 남에게 받을 수 있는데, 나머지 표는 실행할 명령과
회의 내용을 보낼 주소, 폴더를 정한다. 거기에 적힌 다른 표는 없는 것과 같다.

  [brain]   생각하는 역할(애드온). machine.toml에 적는다.
  [minutes] 회의록 설정. 보통 데이터 폴더의 config.toml에 적는다.
  [recording] 녹화 폴더와 녹화 뒤에 이어서 할 일. machine.toml에 적는다.
  [app]     화면(앱)의 동작. machine.toml에 적는다.
  [library] 회의 보관함(회의별 글자 결과를 두는 폴더). PC마다 경로가 다르므로 machine.toml에 적는다.
"""
import copy

import home

RECOMMENDED_MODEL = "gemma4:12b"  # 로컬 LLM 권장 모델. 근거는 docs/local-llm.md

DEFAULTS = {
    "brain": {
        "provider": "none",     # none | ollama | openai | command | claude | codex (이 PC에 깔린 그 회사의 앱이나 명령줄 도구)
                                # | openai-api | claude-api | gemini-api | grok-api (API 키로. 키는 OS의 비밀번호 보관함에 있다)
        "base_url": "",         # ollama: 생략 시 http://127.0.0.1:11434 / openai: OpenAI 호환 서버 주소(…/v1)
        "model": "",
        "num_ctx": 8192,        # ollama: 문맥 길이(토큰). 조각 + 프롬프트 + 답이 들어가야 한다
        "think": False,         # ollama: 생각하는 모델의 생각 단계
        "max_tokens": 3000,     # 답 하나의 길이 상한(토큰). 답이 끝없이 길어질 때 여기서 끊는다
        "options": {},          # 요청에 그대로 더할 값 (ollama는 options 안에, openai는 본문에. API 키로 쓰는 서비스에는 쓰지 않는다)
        "command": [],          # command: 표준 입력 → 표준 출력
        "allow_remote": False,  # 이 PC가 아닌 주소 허용
        "timeout": 600,         # 요청 하나의 제한 시간(초)
    },
    "recording": {
        "dir": "",                                # 녹화를 둘 폴더. 비우면 ~/Movies/meeting-scribe
        "then": "none",                           # 녹화가 끝나면: none | transcribe(받아쓰기 + 화자 구분) | minutes(회의록까지)
        "terms": "",                              # 이어서 받아쓸 때 쓸 용어 마스터 이름
        "search": [],                             # 녹화를 더 찾아볼 폴더들 (외장 디스크, 옛 녹화 폴더)
        "trusted_apps": [],                       # 화면 녹화 대상을 묻지 않고 잡아도 되는 회의 앱(식별자). 손으로 적는다(화면에는 이것을 더하는 단추가 없다)
    },
    "library": {
        "dir": "",                                # 회의 보관함. 비우면 결과를 녹화 파일 옆에 둔다
    },
    "app": {
        "stop_ollama": "ask",                    # 앱이 띄운 Ollama를 끝낼 때: ask(묻는다) | yes(같이 끈다) | no(그대로 둔다)
        "language": "",                          # 화면 언어: ko | en | ja | zh. 비우면 화면을 여는 쪽(시스템)의 언어를 따른다
        "check_updates": True,                   # 새 버전이 나왔는지 앱이 스스로 확인한다(릴리스 주소만 본다). 끄면 밖으로 묻지 않는다
        "label": "",                             # 앱 이름 옆에 보일 짧은 글(예: TEST). 환경을 구분할 때 손으로 적는다. 12자까지
    },
    "translate": {
        "provider": "same",                       # 화면에서 번역해 볼 때 쓸 모델: same([brain]과 같다) | ollama | claude | codex | openai-api | claude-api | gemini-api | grok-api
        "model": "",                              # ollama: 모델 이름 / claude: haiku | sonnet | opus / codex: 그 도구의 모델 이름(비우면 기본)
    },
    "vendors": {
        "connected": [],                          # 화면에서 연결을 확인한 다른 회사의 모델: "claude", "codex", "openai-api" 등. 고르는 곳들에 이것만 나온다
    },
    "minutes": {
        "language": "same",                       # same | ko | ja | en
        "chunk_chars": 3000,
    },
}


SHARED = ("minutes",)   # 데이터 폴더의 config.toml에서 읽는 표


def _data_config():
    return home.read_toml(home.data_dir() / "config.toml")


def not_read():
    """데이터 폴더의 config.toml에 있지만 읽지 않는 표의 이름들 (이 PC의 machine.toml에 적어야 한다)"""
    return [name for name in _data_config() if name in DEFAULTS and name not in SHARED]


def load():
    merged = copy.deepcopy(DEFAULTS)
    for source, sections in ((_data_config(), SHARED), (home.machine_config(), tuple(merged))):
        for section in sections:
            values = source.get(section)
            if isinstance(values, dict):
                merged[section].update(values)
    return merged
