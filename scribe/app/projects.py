# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""회의를 묶는 프로젝트(가상 폴더). 파일은 옮기지 않는다: 회의가 어디에 속하는지는 그 회의의 <이름>_info.json의 project에,
빈 프로젝트도 남도록 프로젝트 목록은 데이터 폴더의 projects.json에 적는다."""
import json
from pathlib import Path

from .actions import Refused

PART_MAX = 40   # 한 칸의 글자 수
DEPTH_MAX = 4   # 단의 수
FILE = "projects.json"


def clean(path):
    """화면에서 받은 경로 → 「A/B」 꼴. 빈 글자면 ""(미분류). 프로젝트가 될 수 없으면 Refused"""
    parts = [p.strip() for p in str(path).split("/")]
    parts = [p for p in parts if p]
    if len(parts) > DEPTH_MAX:
        raise Refused(f"프로젝트는 {DEPTH_MAX}단계까지 만들 수 있습니다.")
    for part in parts:
        if len(part) > PART_MAX:
            raise Refused(f"프로젝트 이름은 한 단계에 {PART_MAX}자까지 입력할 수 있습니다.")
        if "\\" in part or any(ord(c) < 32 or ord(c) == 127 for c in part):
            raise Refused("프로젝트 이름에 줄바꿈, 제어 문자, 역슬래시를 넣을 수 없습니다.")
    return "/".join(parts)


def of_note(note):
    """정보 파일의 내용 → (project 또는 None, pinned). 읽을 수 없는 값은 없는 것으로 본다"""
    project = note.get("project")
    try:
        project = clean(project) or None if isinstance(project, str) else None
    except Refused:
        project = None
    return project, note.get("pinned") is True


def inside(project, top):
    """project가 top이거나 그 아래인가"""
    return isinstance(project, str) and (project == top or project.startswith(top + "/"))


def parents(path):
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


def listing(kept, used):
    """보일 프로젝트: 목록 파일의 것 + 회의에 적힌 것 + 그 윗단들. 가나다순(윗단이 먼저)"""
    names = {p for path in [*kept, *used] if path for p in parents(path)}
    return sorted(names, key=lambda p: p.split("/"))


def load(data_dir):
    if not data_dir:
        return []
    try:
        data = json.loads((Path(data_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found, kept = [], data.get("projects") if isinstance(data, dict) else None
    for path in kept if isinstance(kept, list) else []:
        try:
            path = clean(path) if isinstance(path, str) else ""
        except Refused:
            continue
        if path and path not in found:
            found.append(path)
    return found


def _version(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return 1
    return found if isinstance(found, int) else 1


def save(data_dir, kept):
    if not data_dir:
        return
    folder = Path(data_dir)
    if _version(folder / FILE) > 1:   # 데이터 폴더를 같이 쓰는 다른 PC가 먼저 업데이트했다. 옛 꼴로 덮어쓰면 그 목록이 사라진다
        raise Refused("프로젝트 목록이 더 최신 버전의 프로그램에서 저장됐습니다. 이 PC의 Meeting Scribe를 업데이트한 뒤에 변경해 주세요.")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / FILE).write_text(json.dumps({"version": 1, "projects": sorted(set(kept), key=lambda p: p.split("/"))},
                                          ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def moved(project, old, new):
    """이름을 old → new로 바꿀 때 project의 새 경로 (new가 ""이면 미분류)"""
    rest = project[len(old):]
    return (new + rest).lstrip("/") if new else rest.lstrip("/")
