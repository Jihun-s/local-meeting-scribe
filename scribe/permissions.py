# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""녹화 권한 안내.

무엇을 켜야 하는지 말하고, 그 설정 화면을 열고, 켜졌는지 스스로 확인하고, 시험 녹음으로 소리가 담기는지 보여 준다.
권한을 대신 켜지는 않는다(macOS가 허락하지 않는다). 판정은 녹화 실행 파일이 한다(`--permissions`, `--ask`).

Windows는 PC 소리를 잡는 데 묻지 않고 마이크도 앱마다 켜지 않는다. 그래서 걸음이 둘이고(마이크, 시험 녹음) 글이 다르다.
어느 쪽인지는 부를 때 words.SYSTEM을 본다.
"""
import math
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import home
import record
import words

SETTINGS = {
    "screen": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "mic": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
    "sound": "x-apple.systempreferences:com.apple.Sound-Settings.extension",   # 녹음 장치(마이크)가 없을 때
}
TITLE = {"screen": "화면 및 시스템 오디오 녹음", "mic": "마이크"}
SILENT_DB = -60.0  # 트랙의 가장 큰 소리가 이보다 작으면 소리가 없는 것으로 본다
SOUND = "/System/Library/Sounds/Glass.aiff"
WIN_SETTINGS = {"mic": "ms-settings:privacy-microphone", "sound": "ms-settings:sound"}   # Windows 설정 앱의 그 쪽을 여는 주소
TCC = {"screen": "ScreenCapture"}   # tccutil이 아는 이름. 마이크는 macOS가 묻는 창에서 허용하면 기록이 새로 적히므로 지우지 않는다
TCCUTIL = "/usr/bin/tccutil"
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")
MARK = "setup-tried"   # Windows: 시험 녹음을 해 봤다는 표시(빈 파일). 이 PC의 설정 폴더에 둔다


def again():
    """안내를 처음부터 다시 받는 명령"""
    return f"{words.run('record')} --setup"


def parse(text):
    """실행 파일의 한 줄 답 `screen=granted|missing mic=granted|denied|unasked`. 그런 줄이 없으면 {}."""
    for line in text.splitlines():
        parts = dict(p.split("=", 1) for p in line.split() if "=" in p)
        if "screen" in parts and "mic" in parts:
            return {"screen": parts["screen"], "mic": parts["mic"]}
    return {}


def _recorder(*args, timeout=None):
    try:
        done = subprocess.run(record.command(*args), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse(done.stdout)


def status():
    return _recorder("--permissions", timeout=20)


def ask(kind):
    """macOS에 요청한다. 처음이면 묻는 창이 뜨고, 사용자가 답할 때까지 기다린다."""
    return _recorder("--ask", kind)


def app_name(command):
    """실행 파일 경로가 들어 있는 앱의 이름. 앱 안의 도우미 앱은 바깥 앱으로 친다."""
    head, sep, _ = command.partition(".app/")
    return (head.rsplit("/", 1)[-1] or None) if sep else None


def app_path(command):
    """실행 파일 경로가 들어 있는 앱(꾸러미)의 경로. 앱 안의 도우미 앱은 바깥 앱으로 친다."""
    head, sep, _ = command.partition(".app/")
    return head + ".app" if sep and head.rsplit("/", 1)[-1] else None


def _ps(pid):
    if words.SYSTEM == "win":   # Windows는 마이크를 앱마다 켜지 않는다. 찾을 앱이 없다
        return None
    try:
        out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    ppid, _, command = out.partition(" ")
    return (int(ppid), command.strip()) if ppid.isdigit() else None


def _host(pid, lookup, pick):
    """부모를 거슬러 올라가 처음 나오는 앱에서 pick이 고른 것"""
    pid = pid or os.getppid()
    for _ in range(32):
        row = lookup(pid)
        if not row:
            return None
        ppid, command = row
        found = pick(command)
        if found or ppid <= 1:
            return found
        pid = ppid
    return None


def host_app(pid=None, lookup=_ps):
    """이 명령을 실행한 앱. macOS는 권한을 그 앱에 준다. 부모를 거슬러 올라가 처음 나오는 앱이다."""
    return _host(pid, lookup, app_name)


def host_app_path(pid=None, lookup=_ps):
    """그 앱이 놓인 곳 (Finder에 띄워, 설정의 권한 목록에 + 로 넣거나 끌어다 놓게 한다)"""
    return _host(pid, lookup, app_path)


def reveal_host(path=None):
    """권한을 받을 앱을 Finder에 띄운다. 아무것도 바꾸지 않는다. 띄웠으면 True"""
    path = path or host_app_path()
    if not path:
        return False
    subprocess.call(["open", "-R", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def bundle_id(app):
    """그 앱(꾸러미)의 번들 식별자. 앱의 Info.plist에서 읽는다. 읽지 못하거나 글자·숫자·점·줄표 말고 다른 것이 섞였으면 None"""
    if not app:
        return None
    try:
        with open(Path(app) / "Contents" / "Info.plist", "rb") as f:
            found = plistlib.load(f).get("CFBundleIdentifier")
    except Exception:   # 없는 파일, plist가 아닌 파일, 사전이 아닌 plist
        return None
    return found if isinstance(found, str) and _IDENTIFIER.fullmatch(found) else None


def forget(kind, app=None):
    """그 앱의 이전 권한 기록을 지운다 (Mac, 화면 녹화만). 지웠으면 True.

    macOS는 권한을 준 앱의 지문을 함께 적어 둔다. 개발자 서명이 없는 앱은 실행 파일이 바뀌면(업데이트, 재설치) 그 지문과 맞지 않게 되어,
    설정의 목록에는 켜져 있는데 권한은 없는 것으로 나온다. 목록의 스위치는 허용 여부만 바꾸고 지문은 그대로 둔다.
    기록을 지우면 다음에 켤 때 지금 앱의 지문으로 새로 적힌다. 그 앱의 그 권한만 지운다.
    """
    service = TCC.get(kind)
    if words.SYSTEM == "win" or not service:
        return False
    identifier = bundle_id(app or host_app_path())
    if not identifier:
        return False
    try:
        done = subprocess.run([TCCUTIL, "reset", service, identifier], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def open_settings(kind):
    if words.SYSTEM == "win":
        try:
            os.startfile(WIN_SETTINGS[kind])
        except OSError:
            pass
        return
    subprocess.call(["open", SETTINGS[kind]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _beep():
    import winsound
    winsound.Beep(880, 400)   # 소리 구성표가 「소리 없음」이어도 난다


def play_sound():
    if words.SYSTEM == "win":
        threading.Thread(target=_beep, daemon=True).start()
        return
    if Path(SOUND).is_file() and shutil.which("afplay"):
        subprocess.Popen(["afplay", SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _target():
    app = host_app()
    return f"「{app}」" if app else "이 명령을 실행한 앱(터미널 등)"


def _wait(kind, timeout, every):
    waited = 0
    while waited < timeout:
        time.sleep(every)
        waited += every
        if status().get(kind) == "granted":
            return True
    return False


def ensure_screen(timeout=300, every=2):
    """1단계. 녹화해도 되면 True. 상태를 못 읽으면(옛 실행 파일) 실행 파일에 맡기고 True."""
    if words.SYSTEM == "win":   # 묻지 않는다. 말할 것도 없다
        return True
    now = status()
    if not now or now["screen"] == "granted":
        if now:
            print("  허용됨", flush=True)
        return True
    target = _target()
    where = f"시스템 설정 → 개인정보 보호 및 보안 → 「{TITLE['screen']}」"
    if not interactive():
        print(f"{TITLE['screen']} 권한이 없습니다.\n  {where}에서 {target}을(를) 켠 뒤 다시 실행하세요.\n  차례로 안내받으려면: {again()}")
        return False
    print(f"  {TITLE['screen']} 권한이 필요합니다. (소리만 녹음할 때도 PC 소리를 이 권한으로 받습니다)", flush=True)
    if ask("screen").get("screen") == "granted":
        print("  → 허용됨", flush=True)
        return True
    open_settings("screen")
    print(f"  설정 화면을 열었습니다. {where}\n"
          f"  목록에서 {target}을(를) 켜세요. 목록에 없으면 아래의 + 로 추가합니다.\n"
          f"  macOS가 앱을 종료한 뒤 다시 열라고 하면 그렇게 하고, 다시 연 뒤 같은 명령을 한 번 더 실행하세요.\n"
          f"  켜질 때까지 기다립니다… (그만두려면 Ctrl-C)", flush=True)
    try:
        ok = _wait("screen", timeout, every)
    except KeyboardInterrupt:
        print()
        ok = False
    if ok:
        print("  → 허용됨", flush=True)
        return True
    print(f"  아직 켜지지 않았습니다. 켠 뒤 다시 실행하세요: {again()}")
    return False


def ensure_mic(timeout=300, every=2):
    """마이크 단계. 마이크 상태(granted · denied · unasked · nodevice · unknown)를 돌려준다. 마이크 없이도 녹화는 된다."""
    win = words.SYSTEM == "win"
    now = status().get("mic")
    if now is None:
        return "unknown"
    if now == "nodevice":   # Windows: 꽂힌 녹음 장치가 없다. 설정에서 켤 것이 없으니 기다리지 않는다
        print(f"  녹음 장치(마이크)가 없습니다. 마이크 없이 녹화합니다. 상대방의 소리만 녹음됩니다.\n"
              f"  마이크나 헤드셋을 꽂은 뒤 확인하려면: {again()}", flush=True)
        return now
    if now == "unasked":
        if not interactive():
            return now
        print("  macOS가 묻는 창에서 「허용」을 누르세요.", flush=True)
        now = ask("mic").get("mic", now)
    if now == "granted":
        print("  쓸 수 있음" if win else "  허용됨", flush=True)
        return now
    if not interactive():
        return now
    open_settings("mic")
    how = ("  마이크가 막혀 있습니다. 설정 화면을 열었습니다. 「마이크 액세스」와 「데스크톱 앱이 마이크에 액세스하도록 허용」을 켜세요." if win
           else f"  마이크가 꺼져 있습니다. 설정 화면을 열었습니다. 목록에서 {_target()}을(를) 켜세요.")
    print(f"{how}\n"
          f"  켜질 때까지 기다립니다… (마이크 없이 녹화하려면 Ctrl-C)", flush=True)
    try:
        ok = _wait("mic", timeout, every)
    except KeyboardInterrupt:
        print()
        ok = False
    if ok:
        print("  → 허용됨", flush=True)
        return "granted"
    print(f"  마이크 없이 녹화합니다. 상대방의 소리만 녹음됩니다. 나중에 켜려면: {again()}")
    return "denied"


def levels(path):
    """소리 트랙마다 가장 큰 소리의 크기(dBFS, 0이 최대). 트랙 순서대로."""
    import av
    import numpy as np

    with av.open(str(path)) as c:
        streams = list(c.streams.audio)
        order = [s.index for s in streams]
        peak = {i: 0.0 for i in order}
        for packet in c.demux(streams):
            for frame in packet.decode():
                data = frame.to_ndarray()
                if data.size:
                    value = float(np.abs(data.astype(np.float64)).max())
                    if data.dtype.kind == "i":
                        value /= float(np.iinfo(data.dtype).max)
                    peak[packet.stream.index] = max(peak[packet.stream.index], value)
    return [20 * math.log10(max(peak[i], 1e-9)) for i in order]


def _mark():
    return home.machine_config_path().parent / MARK


def tried():
    """시험 녹음을 해 본 적이 있는가. Windows만 적어 둔다(처음 켠 사람을 알아볼 권한 상태가 없다). Mac은 None"""
    return _mark().is_file() if words.SYSTEM == "win" else None


def mark_tried():
    if words.SYSTEM != "win":
        return
    try:
        _mark().parent.mkdir(parents=True, exist_ok=True)
        _mark().touch()
    except OSError:
        pass


def trial_result(seconds=5):
    """잠깐 녹음해 트랙마다 가장 큰 소리를 잰다 → {"ok", "error", "system", "mic"} (dB, 트랙이 없으면 None). 시험 파일은 지운다.

    ok는 PC 소리가 담겼다는 뜻이다. 아무것도 찍지 않는다(명령줄은 trial, 화면은 이 값을 쓴다).
    """
    folder = Path(tempfile.mkdtemp(prefix="scribe-trial-"))
    out = folder / "trial.mov"
    try:
        proc = subprocess.Popen(record.command("--out", out, "--seconds", seconds),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        play_sound()
        try:
            said, err = proc.communicate(timeout=seconds + 60)
        except subprocess.TimeoutExpired:
            proc.kill()
            said, err = proc.communicate()
        if proc.returncode != 0 or not out.exists():
            detail = (err.strip() or said.strip()).splitlines()[-1:] or [f"종료 코드 {proc.returncode}"]
            return {"ok": False, "error": detail[0], "system": None, "mic": None}
        found = re.search(r"트랙: ([a-z, ]+)", said)
        names = [n for n in (found.group(1).split(", ") if found else ["system", "mic"]) if n != "video"]
        by = dict(zip(names, levels(out)))
        system, mic = by.get("system"), by.get("mic")
        return {"ok": system is not None and system > SILENT_DB, "error": None, "system": system, "mic": mic}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def trial(seconds=5):
    """3단계. 잠깐 녹음해 트랙마다 소리가 담겼는지 말한다. PC 소리가 담겼으면 True."""
    got = trial_result(seconds)
    if got["error"]:
        print(f"  시험 녹음을 하지 못했습니다: {got['error']}")
        return False
    mark_tried()
    win = words.SYSTEM == "win"
    system, mic = got["system"], got["mic"]
    if got["ok"]:
        print(f"  PC 소리: 담김 (가장 큰 소리 {system:.0f}dB)")
    else:
        print("  PC 소리: 소리가 담기지 않았습니다. 알림음이 들렸는지, "
              + ("PC의 소리 장치가 켜져 있는지" if win else "Mac의 소리가 꺼져 있지 않은지") + " 확인하고 다시 해 보세요.")
    if mic is None:
        print("  마이크: 트랙이 없습니다. " + ("마이크가 꽂혀 있는지, 설정에서 켜져 있는지 확인하세요." if win else "마이크 권한과 입력 장치를 확인하세요.")
              + " (이 상태로는 PC에서 나는 소리만 녹음됩니다)")
    elif mic <= SILENT_DB:
        print("  마이크: 트랙은 있지만 소리가 없습니다. 입력 장치와 음소거를 확인하세요.")
    else:
        print(f"  마이크: 담김 (가장 큰 소리 {mic:.0f}dB)")
    return got["ok"]


def setup():
    """세 단계를 차례로. 끝까지 갔으면 0, 권한이 없어 멈췄으면 2, 시험 녹음이 실패했으면 1."""
    if words.SYSTEM == "win":
        return _setup_win()
    print("[녹화 준비 1/3] 화면 및 시스템 오디오 녹음 권한", flush=True)
    if not ensure_screen():
        return 2
    print("[녹화 준비 2/3] 마이크 권한", flush=True)
    ensure_mic()
    print("[녹화 준비 3/3] 시험 녹음 5초 — 알림음이 한 번 납니다. 마이크에 대고 아무 말이나 해 보세요.", flush=True)
    if not trial(seconds=5):
        print(f"  고친 뒤 다시: {again()}")
        return 1
    print("[녹화 준비 끝] 이제 녹화할 수 있습니다: ./record.sh   (화면까지: ./record.sh --video)")
    return 0


def _setup_win():
    """Windows는 두 걸음이다: PC 소리는 묻지 않는다. 글에 cp949에 없는 글자(긴 줄표)를 쓰지 않는다."""
    print("[녹화 준비 1/2] 마이크", flush=True)
    ensure_mic()
    print("[녹화 준비 2/2] 시험 녹음 5초: 알림음이 한 번 납니다. 마이크에 대고 아무 말이나 해 보세요.", flush=True)
    if not trial(seconds=5):
        print(f"  고친 뒤 다시: {again()}")
        return 1
    print(f"[녹화 준비 끝] 이제 녹화할 수 있습니다: {words.run('record')}   (화면까지: {words.run('record')} --video)")
    return 0
