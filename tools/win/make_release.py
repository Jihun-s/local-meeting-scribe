# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows 배포 묶음 만들기 (Mac의 tools/make-release.sh와 같은 일).

    python tools/win/make_release.py [--out <폴더>] [--dirty]

만드는 것(기본 dist\\): local-meeting-scribe-win-x64.zip, 그 .sha256, get.ps1.
묶음의 내용은 커밋된 것 그대로다(git archive). 같은 커밋이면 어느 PC에서 만들어도 같은 zip이 나오고(압축하지 않는다), 만든 PC의 이름·경로·시각이 들어가지 않는다.
작업 폴더에 커밋하지 않은 것이 있으면 만들지 않는다(--dirty를 주면 작업 폴더의 파일로 만든다: 시험용).
올리기: Mac이 만든 릴리스에 같은 태그의 커밋으로 만든 셋을 더한다(gh release upload).
"""
import hashlib
import io
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = "local-meeting-scribe-win-x64.zip"
SKIP_DIRS = (".", "tests/", "dist/", "shell/mac/", "recorder/mac/")   # ".": git 설정 같은 숨긴 파일과 폴더
SKIP_NAMES = ("requirements-mac.txt", "tools/win/make_release.py", "tools/win/make_icon.py")
PAGES = re.compile(r"(README(\.[\w-]+)?|THIRD-PARTY-NOTICES)\.md")   # 맨 위의 .md 가운데 받는 사람이 읽는 것
USAGE = "사용법: make_release.py [--out <폴더>] [--dirty]"


def for_readers(paths):
    """글 가운데 받는 사람이 읽는 것만 남긴다: 맨 위의 .md는 README와 THIRD-PARTY-NOTICES, docs/는 영어와 한국어가 짝인 것(<이름>.md와 <이름>.ko.md).
    뺄 것을 적어 두면 새로 만든 작업용 글을 적는 것을 잊었을 때 그대로 나간다. Mac의 tools/make-release.sh와 같은 규칙이다."""
    paths = list(paths)
    have = set(paths)

    def ok(path):
        if path.startswith("docs/"):
            name = path.removesuffix(".md").removesuffix(".ko")
            return path.count("/") == 1 and path.endswith(".md") and {f"{name}.md", f"{name}.ko.md"} <= have
        return "/" in path or not path.endswith(".md") or bool(PAGES.fullmatch(path))
    return [p for p in paths if ok(p)]


def pick(paths):
    """저장소의 파일 가운데 Windows 묶음에 들어갈 것"""
    out = []
    for path in for_readers(paths):
        if path.startswith(SKIP_DIRS) or path in SKIP_NAMES or path.endswith(".sh"):
            continue
        if path.startswith("tools/") and not path.startswith("tools/win/"):   # Mac의 도구와 개발용 스크립트
            continue
        out.append(path)
    return sorted(out)


def git(*args, root=ROOT):
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, check=True).stdout


def committed(paths, root=ROOT):
    """커밋된 내용 (줄 끝은 .gitattributes대로: 배치 파일만 CRLF)"""
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", "HEAD", "--", *paths, root=root))) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}


def working(paths, root=ROOT):
    return {p: (Path(root) / p).read_bytes() for p in paths}


def pack(files):
    """돌려주는 것: zip의 바이트. 순서·시각·권한을 고정하고, 압축하지 않는다.

    압축하면 만든 PC의 zlib에 따라 바이트가 달라진다(2026-12-17: 같은 커밋인데 Mac의 zlib 1.2.12와 Windows의 zlib-ng가 다른 zip을 냈다).
    묶음은 거의 글 파일이라 압축하지 않아도 1MB 남짓이다. 그래야 어느 PC에서 만들어도 같은 zip이고, 받은 사람이 커밋에서 다시 만들어 견줄 수 있다.
    """
    files = {**files, "MANIFEST": ("\n".join(sorted(files)) + "\n").encode("utf-8")}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type, info.create_system, info.external_attr = zipfile.ZIP_STORED, 0, 0o644 << 16   # 0으로 두면 zipfile이 제 값으로 채운다
            z.writestr(info, files[name])
    return data.getvalue()


def build(out, dirty=False, root=ROOT):
    """돌려주는 것: 만든 파일들"""
    root, out = Path(root), Path(out)
    if not dirty and git("status", "--porcelain", root=root).strip():
        raise SystemExit("커밋하지 않은 변경이 있습니다. 커밋한 뒤 다시 실행하세요 (시험용으로 만들 때만 --dirty를 붙입니다).")
    paths = pick(git("ls-files", "-z", *(["-c", "-o", "--exclude-standard"] if dirty else []), root=root).decode("utf-8").split("\0"))   # dirty: 아직 담지 않은 새 파일도
    paths = [p for p in paths if p]
    files = working(paths, root) if dirty else committed(paths, root)
    missing = sorted(set(paths) - set(files))
    if missing or "tools/win/install.py" not in files or "get.ps1" not in files:
        raise SystemExit(f"zip에 넣을 파일이 없습니다: {', '.join(missing) or 'tools/win/install.py, get.ps1'}")
    data = pack(files)
    out.mkdir(parents=True, exist_ok=True)
    made = [out / NAME, out / (NAME + ".sha256"), out / "get.ps1"]
    made[0].write_bytes(data)
    made[1].write_bytes(f"{hashlib.sha256(data).hexdigest()}  {NAME}\n".encode("ascii"))
    made[2].write_bytes(files["get.ps1"])
    return made


def main(argv):
    out, dirty, args = ROOT / "dist", False, list(argv)
    while args:
        a = args.pop(0)
        if a == "--out" and args:
            out = Path(args.pop(0))
        elif a == "--dirty":
            dirty = True
        else:
            print(f"알 수 없는 옵션입니다: {a}\n{USAGE}", file=sys.stderr)
            return 2
    for path in build(out, dirty):
        print(f"  {path}  ({path.stat().st_size:,} 바이트)")
    print("올리기: Mac이 만든 같은 버전의 릴리스에 이 파일 세 개를 추가합니다(gh release upload).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
