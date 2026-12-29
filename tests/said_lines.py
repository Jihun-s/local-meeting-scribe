"""서버가 화면에 보내는 한국어 글을 코드에서 모은다. 테스트(test_app_said.py)와 번역 점검이 같이 쓴다.

  python tests/said_lines.py            모은 글을 JSON으로 (번역할 목록)
  python tests/said_lines.py en         그 언어의 표(scribe/app/said_en.py)에서 틀린 곳을 JSON으로. 없으면 []

글의 단위는 한 줄이다: 문자열을 줄로 나누고 앞뒤 빈칸을 뗀 것. f-string의 값 자리는 {} 로 적는다.
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scribe"
HANGUL = re.compile(r"[가-힣]")
FILE = re.compile(r"[^\s「」“”\"'()（），。、]*\.(md|txt|srt|toml|json)(?![A-Za-z])")   # 파일 이름은 진짜 이름 그대로 적는다

# 이 모듈들의 한글 문자열은 하나도 빠짐없이 번역 표에 있거나 NOT_SAID에 있어야 한다 (새 글을 더하면 테스트가 묻는다).
# scribe/app 의 모듈은 새로 생겨도 들어온다. 빼는 것: 표 자신, 언어 이름, 따로 도는 내려받기 도우미(그 말은 명령의 진행 글이다).
SKIP = {"lang.py", "said.py", "pull.py"}
OUTSIDE = ["brain.py", "keys.py", "relocate.py", "services.py", "targets.py", "translate.py", "vendors.py", "words.py"]

# 명령줄과 같이 쓰는 모듈에서 화면까지 오는 글 (그 모듈의 나머지는 터미널의 글이다). 글이 바뀌면 여기와 표를 같이 고친다.
ELSEWHERE = {
    "cli.py": ["받아쓰기 결과는 저장돼 있습니다. 회의록을 쓸 모델이 연결되어 있지 않습니다. 설정에서 모델을 연결한 뒤 「회의록 만들기」를 누르세요."],
    "minutes.py": ["직접 수정한 회의록은 같은 폴더에 「{}」로 보관했습니다. 새로 작성한 회의록에는 수정한 내용이 포함돼 있지 않습니다."],
    "transcribe.py": ["이름이 같은 파일이 이미 있어 덮어쓰지 않고 이름을 바꿔 저장했습니다: {}"],
    "speakers.py": ["이름으로 사용할 수 없습니다: {} (비어 있거나 = , # 이 들어 있음)", "이 회의에 화자{}는 없습니다. 있는 화자: {}"],
    "terms.py": ["용어 파일이 없습니다: {}",
                 "「{}」: 「{}」의 잘못된 표기로 등록돼 있지만 다른 용어의 정식 표기입니다. 바꾸지 않습니다",
                 "「{}」: 「{}」와 「{}」 양쪽에 등록돼 있습니다. 먼저 나온 「{}」로 바꿉니다",
                 "「{}」: 한 글자짜리 표기라서 의도하지 않은 곳이 바뀔 수 있습니다"],
}

# 화면에 보내는 글이 아닌 것
NOT_SAID = {
    # 파일 이름과 문서의 표시 (자료다: 언어가 바뀌어도 같아야 한다)
    "번역: {model} · 원문: {name}",
    # 녹화 도구가 한 말을 읽는 열쇠
    "[녹화 중]", "[녹화 끝]", "[녹화 끝] ", "[녹화 중단] ", r"\[녹화 끝\] (\S+) / (\S+)MB / 트랙: (.*)", "녹화 알림이 가지 않습니다",
    # 파일 고르기 창(운영체제의 창)에 주는 글: 앱 창의 글과 같이 다룬다
    "녹화·녹음 파일 고르기", "녹화·녹음 파일", "모든 파일",
    # 코드 안에서만 쓰는 말 (잡아서 다른 글로 바꾼다)
    "목록이 아니다",
}


def modules():
    return sorted(p for p in (ROOT / "app").glob("*.py") if p.name not in SKIP and not p.name.startswith("said_")) + [ROOT / n for n in OUTSIDE]


def template(node):
    """문자열 하나의 틀: 값 자리는 {}"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def lines(text):
    return [s for s in (raw.strip() for raw in text.split("\n")) if HANGUL.search(s)]


def strings(path):
    """파일의 한글 문자열을 (줄 번호, 틀)로. 설명글(docstring)은 뺀다. f-string 안에 든 문자열도 따로 나온다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    out = []

    def walk(node):
        text = template(node)
        if text is not None and id(node) not in docs and HANGUL.search(text):
            out.append((node.lineno, text))
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    walk(part.value)
            return
        for child in ast.iter_child_nodes(node):
            walk(child)

    walk(tree)
    return out


def found():
    """{한 줄의 틀: ["파일:줄", …]} — 화면에 보내는 글 전부"""
    out = {}
    for path in modules():
        for lineno, text in strings(path):
            for line in lines(text):
                if line not in NOT_SAID and text not in NOT_SAID:
                    out.setdefault(line, []).append(f"{path.relative_to(ROOT).as_posix()}:{lineno}")
    for name, wanted in ELSEWHERE.items():
        have = {line: lineno for lineno, text in strings(ROOT / name) for line in lines(text)}
        for line in wanted:
            out.setdefault(line, []).append(f"{name}:{have.get(line, 0)}")   # 줄 번호 0: 코드에서 사라졌다
    return out


def problems(lang):
    """그 언어의 표가 모은 글과 어긋나는 곳"""
    sys.path.insert(0, str(ROOT))
    from app import said
    table, want, out = said.table(lang), found(), []
    for line, where in want.items():
        if "{" in line.replace("{}", "") or "}" in line.replace("{}", ""):
            out.append({"where": where[0], "problem": f"글에 중괄호가 있다(값 자리와 헷갈린다): {line}"})
        if where[-1].endswith(":0"):
            out.append({"where": where[-1], "problem": f"ELSEWHERE의 글이 코드에 없다: {line}"})
        if line not in table:
            out.append({"where": where[0], "problem": f"표에 없다: {line}"})
            continue
        slots, there = line.count("{}"), table[line]
        used = sorted({int(n) for n in re.findall(r"\{(\d+)\}", there)})
        if re.sub(r"\{\d+\}", "", there).count("{") or re.sub(r"\{\d+\}", "", there).count("}"):
            out.append({"where": where[0], "problem": f"값 자리는 {{0}} {{1}} 꼴로만 적는다: {there}"})
        elif used != list(range(slots)):
            out.append({"where": where[0], "problem": f"값 자리가 맞지 않다(바탕 {slots}개, 번역 {used}): {line}"})
        if HANGUL.search(FILE.sub("", there)):
            out.append({"where": where[0], "problem": f"한글이 섞여 있다: {there}"})
        if "\n" in there or there != there.strip():
            out.append({"where": where[0], "problem": f"한 줄로, 앞뒤 빈칸 없이 적는다: {there!r}"})
    for line in table:
        if line not in want:
            out.append({"where": "표", "problem": f"코드에 없는 글이다: {line}"})
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(problems(sys.argv[1]), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(found(), ensure_ascii=False, indent=1))
