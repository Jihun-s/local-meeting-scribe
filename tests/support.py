"""테스트가 같이 쓰는 도우미: 진짜 사용자 폴더를 건드리지 않는 환경, 설정 파일에 경로 적기, 가짜 실행 파일.

두 OS에서 같은 테스트가 돌게 하려는 것이다. Mac에서는 전과 같은 값이 나온다.
"""
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import home  # noqa: E402

WINDOWS = os.name == "nt"
MOVIES = "Videos" if WINDOWS else "Movies"   # 홈 아래, 녹화 폴더의 기본 자리(<홈>/<MOVIES>/meeting-scribe)


def env(root, drop=(), **more):
    """사용자 폴더와 설정 폴더를 root 아래로 돌린 환경 (os.environ을 바꿔 끼우거나 자식 프로세스에 준다).

    Mac·Linux의 파이썬은 HOME·XDG_CONFIG_HOME을, Windows의 파이썬은 USERPROFILE·APPDATA·LOCALAPPDATA를 본다.
    둘 다 돌려 두면 어느 쪽에서든 홈은 <root>/home, 설정 파일은 <root>/cfg/local-meeting-scribe/machine.toml이다.
    MEETING_SCRIBE_HOME은 물려받지 않는다(테스트가 more로 직접 줄 때만). 받은 dict는 테스트가 덮어쓰거나 지워도 된다.
    """
    root = Path(root)
    out = {k: v for k, v in os.environ.items() if k not in (home.ENV, *drop)}
    out.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"),
               XDG_CONFIG_HOME=str(root / "cfg"), APPDATA=str(root / "cfg"), LOCALAPPDATA=str(root / "local"),
               SCRIBE_KEYS_FILE=str(root / "keys.json"))   # API 키: OS의 비밀번호 보관함 대신 임시 파일
    out.update({k: str(v) for k, v in more.items()})
    return out


def toml_string(path):
    """설정 파일(TOML)에 경로를 적는 꼴. Windows 경로의 역슬래시가 이스케이프로 읽히지 않게, 프로그램이 쓰는 것과 같은 꼴로 적는다."""
    return home._toml_string(str(path))


def executable(path, source):
    """파이썬으로 쓴 가짜 실행 파일을 두고, 놓인 경로를 돌려준다.

    Mac·Linux: 확장자 없는 파일 + 셔뱅 + 실행 비트. 진짜 실행 파일처럼 직접 실행된다.
    Windows: 셔뱅이 통하지 않는다. 이름에 .py를 붙이고, 부르는 쪽(record.command)이 파이썬으로 돌린다.
    """
    path = Path(path)
    if WINDOWS:
        path = path.with_name(path.name + ".py")
    path.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def path_tool(folder, name, source):
    """PATH에서 이름으로 찾는 가짜 도구(ollama 등)를 folder에 둔다. 본문은 파이썬이다.

    Windows에서는 <이름>.cmd 한 줄이 같은 폴더의 <이름>.py를 부른다(shutil.which가 .cmd를 찾는다).
    """
    folder = Path(folder)
    script = executable(folder / name, source)
    if WINDOWS:
        (folder / f"{name}.cmd").write_text(f'@"{sys.executable}" "%~dp0{script.name}" %*\r\n', encoding="utf-8", newline="")
    return script


def search_path(*folders):
    """PATH 값: 준 폴더들이 먼저, 그 뒤에 OS의 기본 자리만 (이 PC에 깔린 진짜 도구가 섞이지 않게)"""
    system = [str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32")] if WINDOWS else ["/usr/bin", "/bin"]
    return os.pathsep.join([*map(str, folders), *system])
