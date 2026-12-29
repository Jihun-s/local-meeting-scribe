# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""OS마다 다른 말: 사람에게 보여 주는 글 가운데 명령 이름처럼 Mac과 Windows에서 달라지는 것을 여기서 고른다.

Mac에서 나오는 글자는 그대로다. 화면(브라우저)의 글은 여기가 아니라 app/static/text.ko.js에 있다.
"""
import sys

SYSTEM = "win" if sys.platform == "win32" else "mac"   # 부를 때마다 본다(테스트가 바꿔 끼워 두 OS의 글을 다 본다)


def tool(name):
    """래퍼 명령의 이름: scribe.sh / scribe.cmd"""
    return f"{name}.cmd" if SYSTEM == "win" else f"{name}.sh"


def run(name):
    """프로그램 폴더에서 그 명령을 치는 꼴: ./scribe.sh / scribe.cmd"""
    return f"{name}.cmd" if SYSTEM == "win" else f"./{name}.sh"


def reinstall():
    """녹화 도구가 없을 때 무엇을 하면 되는지"""
    if SYSTEM == "win":
        return "설치를 다시 실행하세요."
    return "설치를 다시 실행하세요(설치할 때 사용한 명령, 또는 프로그램 폴더의 install.sh. 소스에서 설치했다면 먼저 xcode-select --install)."


def ollama_stop():
    """앱이 띄운 Ollama 서버를 두고 끝낼 때 알려 주는, 그 서버를 끄는 명령"""
    return "taskkill /IM ollama.exe /F" if SYSTEM == "win" else "pkill -f 'ollama serve'"


def ollama_setup():
    """Ollama가 없을 때 명령줄이 알려 주는 두 줄: 설치하는 법과 서버를 띄우는 법"""
    if SYSTEM == "win":
        return ("  Windows: https://ollama.com 에서 내려받아 설치합니다\n"
                "  서버: Ollama 앱을 켜 두거나, 다른 창에서 ollama serve")
    return ("  Mac: brew install ollama   (또는 https://ollama.com 에서 내려받기)\n"
            "  서버: ollama serve   (다른 터미널에서 계속 실행해 둡니다)")


def ollama_missing():
    """Ollama가 없을 때 화면에 보이는 글 (화면의 글 text.ko.js의 notInstalled와 같은 말)"""
    if SYSTEM == "win":
        return "Ollama가 설치돼 있지 않습니다. https://ollama.com 에서 내려받아 설치하세요."
    return "Ollama가 설치돼 있지 않습니다. https://ollama.com 에서 내려받거나 터미널에서 brew install ollama 로 설치하세요."


def vendor_missing(name, command):
    """다른 회사의 도구(Claude, Codex)를 이 PC에서 찾지 못했을 때"""
    if SYSTEM == "win":
        return f"이 PC에서 {name}를 찾지 못했습니다. {name} 앱이나 명령줄 도구(`{command}`)를 설치하고 로그인하세요."
    return f"이 PC에서 {name}를 찾지 못했습니다. {name} 명령줄 도구(`{command}`)를 설치하고 터미널에서 한 번 실행해 로그인하세요."


def vendor_login(name, command, status, login):
    """그 도구를 불렀는데 답이 오지 않았을 때 덧붙이는 안내. status · login: 그 도구의 로그인 확인 · 로그인 명령에 붙는 말.
    Mac에서는 데스크톱 앱에 로그인해 둔 것만으로는 명령줄 도구가 로그인되지 않는다(Claude로 확인): 앱을 열라고 하지 않는다.
    터미널에서 도구를 열어 보는 것으로는 로그인이 끝났는지 알기 어렵다(저장된 로그인이 끝나 있던 일이 있었다): 확인하는 명령을 알려 준다."""
    if SYSTEM == "win":
        return f"{name}가 설치돼 있고 로그인돼 있는지 확인하세요 ({name} 앱을 열거나, 터미널에서 `{command}`를 한 번 실행)."
    return (f"{name} 명령줄 도구에 로그인돼 있는지 터미널에서 `{command} {status}`로 확인하세요. "
            f"로그인돼 있지 않으면 `{command} {login}`으로 로그인한 뒤 다시 연결하세요.")
