# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""scribe.sh(Windows는 scribe.cmd)의 명령: 데이터 폴더, 용어 마스터, 회의록, 화자 이름, 녹화, 앱 화면, 저장 위치, 모델.

명령의 목록과 인자는 --help에 있다(scribe.sh --help, scribe.sh <명령> --help).
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import brain
import filenames
import home
import minutes
import permissions
import progress
import proposals
import record
import relocate
import settings
import speakers
import terms
import words

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "data"
REJECTED = proposals.REJECTED


def cmd_init(a):
    target = Path(a.folder).expanduser().resolve() if a.folder else home.data_dir()
    (target / "terms").mkdir(parents=True, exist_ok=True)
    copied = 0
    for src in sorted(EXAMPLES.rglob("*")):
        dst = target / src.relative_to(EXAMPLES)
        if src.is_file() and not dst.exists():  # 이미 있는 파일은 덮어쓰지 않는다
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            copied += 1
    cfg = home.write_data_dir(target)
    print(f"[데이터 폴더] {target}")
    print(f"  예시 파일 {copied}개 복사 (이미 있는 파일은 그대로)")
    print(f"  이 PC의 설정: {cfg}")
    if os.environ.get(home.ENV):
        print(f"  주의: 환경 변수 {home.ENV}가 설정돼 있어 그 값이 먼저 쓰입니다")
    return 0


def cmd_locations(a):
    if not a.mode:
        now = relocate.current()
        fixed = f"  (환경 변수 {home.ENV}로 지정돼 있습니다)" if now["data"]["fixed"] else ""
        print(f"[데이터 폴더] {now['data']['dir']}{fixed}\n  용어 마스터, 화자 목소리, 공통 설정")
        print(f"[회의 보관함] {now['library']['dir'] or '(지정하지 않음: 녹화 폴더에 회의마다 폴더를 하나씩 만듭니다)'}\n  회의별 텍스트 결과")
        print(f"[녹화 폴더] {now['recording']['dir']}\n  녹화 원본" + "".join(f"\n  더 찾아보는 곳: {p}" for p in now["recording"]["search"]))
        print(f"  바꾸려면: {words.tool('scribe')} locations move|use <data|library|recording> <새 폴더>")
        return 0
    if not a.kind or not a.folder:
        print(f"사용법: {words.tool('scribe')} locations move|use <data|library|recording> <새 폴더>")
        return 1
    name, old = relocate.KINDS.get(a.kind, a.kind), relocate.folder(a.kind)
    progress.emit("move")
    try:
        done = relocate.change(a.kind, a.folder, a.mode, progress=lambda done, total: progress.emit("move", done, total))
    except relocate.Conflict as e:
        print(f"{name}: {e}\n  " + "\n  ".join(e.names) + "\n  한쪽의 이름을 바꾸거나 지운 뒤 다시 실행하세요. 아무것도 옮기지 않았고 설정도 그대로입니다.")
        return 1
    except relocate.Refused as e:
        print(f"{name}: {e}")
        return 1
    except OSError as e:
        print(f"{name}: 끝까지 옮기지 못했습니다: {e}\n  잃은 파일은 없고 설정도 그대로입니다. 다른 프로그램에서 연 파일이 있으면 닫고 다시 실행하세요. 이어서 합니다.")
        return 1
    where = relocate.folder(a.kind)
    if done is None:
        print(f"[{name}] 이제 여기를 씁니다: {where}\n  기존 것은 옮기지 않았습니다.")
        return 0
    arrived = done["moved"] + done["already"]
    print(f"[{name}] " + (f"{done['moved']}개를 옮겼습니다" if arrived else "옮길 것이 없었습니다. 이제 여기를 씁니다")
          + (f" (이미 와 있던 것 {done['already']}개)" if done["already"] else "") + f": {where}")
    if done["left"]:
        print(f"  다른 파일 {done['left']}개는 옛 폴더에 그대로 두었습니다: {old}")
    if done["kept"]:
        print("  옛 폴더에 회의나 녹화가 남아 있어 앱이 그 폴더도 계속 찾아봅니다.")
    progress.emit("moved", arrived, arrived + done["left"])   # 화면은 이 수를 제 언어로 말한다
    return 0


def cmd_version(a):
    import about
    print(f"local-meeting-scribe {about.version()}")
    print(f"{about.NOTICE}  {about.HOME}")
    return 0


def cmd_models(a):
    """모델이 이 PC에 있는지 보고(--check), 없는 것을 받는다"""
    import models
    if not a.check:
        models.fetch(lambda line: print(line, flush=True))
    missing = 0
    for m in models.status():
        missing += not m["present"]
        print(f"  {m['title']}: {'있음' if m['present'] else '없음'}  ({m['repo']}, {m['size']})")
    return 1 if missing else 0


def _tell_broken(path):
    broken = ", ".join(map(str, home.broken_lines(path)))
    if broken:
        print(f"  설정 파일에서 읽지 못한 줄: {broken} ({path})")


def cmd_where(a):
    d = home.data_dir()
    print(f"[데이터 폴더] {d}  ({home.data_dir_source()})")
    _tell_broken(home.machine_config_path())   # data_dir 줄을 읽지 못해 기본 폴더를 보고 있을 수 있다
    if not d.is_dir():
        print(f"  폴더가 없습니다. {words.tool('scribe')} init <폴더> 로 만드세요.")
        return 0
    names = sorted(p.stem for p in (d / "terms").glob("*.txt") if not p.name.endswith(REJECTED))
    print("  용어 목록: " + (", ".join(names) if names else "(없음)"))
    if settings.not_read():
        tables = ", ".join(f"[{name}]" for name in settings.not_read())
        print(f"  config.toml의 {tables} 표는 읽지 않습니다. 이 PC의 machine.toml로 옮기세요: {home.machine_config_path()}")
    _tell_broken(d / "config.toml")
    conf = settings.load()["brain"]
    what = {"none": "없음 (회의록을 만들려면 [brain] 설정이 필요)", "command": " ".join(map(str, conf["command"]))}
    print(f"[애드온] {conf['provider']}: {what.get(conf['provider'], conf['model'])}  ({home.machine_config_path()})")
    return 0


def _load(value):
    try:
        loaded = terms.load(value, home.data_dir())
    except FileNotFoundError as e:
        print(e)
        return None
    if loaded.looked:
        print(f"({loaded.looked} 파일이 없어 「{value}」를 용어 하나로 읽었습니다)")
    return loaded


def cmd_terms_check(a):
    loaded = _load(a.value)
    if loaded is None:
        return 1
    import engines  # 토큰 수를 셀 때만 엔진이 필요하다

    try:
        tokens, used = terms.hint(loaded.terms, engines.load().encode)
        uncounted = None
    except engines.Unavailable as e:   # 받아쓰기 모델이 아직 없는 PC: 토큰 수만 빼고 나머지는 본다
        tokens, used, uncounted = [], len(loaded.terms), str(e)
    n = len(loaded.terms)
    print(f"[용어 목록] {loaded.file or '쉼표 목록'}")
    print(f"  용어 {n}개, 잘못된 표기 {sum(len(t.aliases) for t in loaded.terms)}개")
    scope = "전부" if used == n else f"위에서부터 {used}개"
    print(f"  힌트: {uncounted}" if uncounted else f"  힌트: {scope} / {len(tokens)}토큰 (한도 {terms.HINT_LIMIT})")
    if used < n:
        print("  힌트에 못 들어간 용어: " + ", ".join(t.canonical for t in loaded.terms[used:]))
    problems = terms.check(loaded.terms)
    for p in problems:
        print(f"  문제: {p}")
    if not problems:
        print("  문제 없음")
    return 0


def cmd_terms_apply(a):
    loaded = _load(a.terms)
    if loaded is None:
        return 1
    replacer = terms.Replacer(loaded.terms)
    if not replacer.active:
        print("잘못된 표기(= 뒤)가 적힌 용어가 없어 바꿀 것이 없습니다.")
        return 0
    code = 0
    for name in a.files:
        path = Path(name)
        if not path.is_file():
            print(f"파일이 없습니다: {path}")
            code = 1
            continue
        before = sum(replacer.counts.values())
        old = path.read_text(encoding="utf-8")
        new = terms.apply_to_lines(old, replacer)
        if new != old:
            path.write_text(new, encoding="utf-8")
        print(f"[치환] {path.name}: {sum(replacer.counts.values()) - before}곳")
    if replacer.counts:
        print("  " + ", ".join(replacer.summary()))
    return code


def _master_path(value):
    """--terms 값이 가리키는 마스터 파일 (없어도 됨). 쉼표 목록이면 None."""
    try:
        loaded = terms.load(value, home.data_dir())
    except FileNotFoundError:
        return Path(value)
    return loaded.file or loaded.looked


def _rejected_path(master):
    return proposals.rejected_path(master)


NO_BRAIN = """애드온이 설정되지 않았습니다.
  로컬 LLM(Ollama)을 쓰려면: {scribe} brain setup   (모델을 받고 설정까지 한다)
  직접 적으려면 이 PC의 설정 파일에 [brain]을 적는다: {path}
    [brain]
    provider = "ollama"
    model = "gemma4:12b"
  다른 선택지와 모델 고르기: docs/minutes.md, docs/local-llm.md"""


NO_MODEL = "받아쓰기 결과는 저장돼 있습니다. 회의록을 쓸 모델이 연결되어 있지 않습니다. 설정에서 모델을 연결한 뒤 「회의록 만들기」를 누르세요."   # 화면에 보이는 말


def _brain(model=None):
    conf = settings.load()["brain"]
    if model:
        conf["model"] = model
    try:
        b = brain.make(conf)
    except brain.BrainError as e:
        print(e)
        progress.tell(str(e))
        return None
    if b is None:
        progress.tell(NO_MODEL)
        print(NO_BRAIN.format(path=home.machine_config_path(), scribe=words.run("scribe")))
    return b


def cmd_minutes(a):
    b = _brain(a.model)
    if b is None:
        return 1
    master, rejected, name = [], set(), None
    if a.terms:
        loaded = _load(a.terms)
        if loaded is None:
            return 1
        master, path = loaded.terms, _master_path(a.terms)
        if path is not None:
            name = a.terms
            if _rejected_path(path).is_file():
                rejected = proposals.rejected_pairs(_rejected_path(path).read_text(encoding="utf-8-sig"))
    conf = settings.load()["minutes"]
    try:
        r = minutes.run(a.file, b, master=master, terms_name=name, rejected=rejected, lang=a.lang or conf["language"],
                        chunk_chars=conf["chunk_chars"], out_dir=a.out, say=lambda m: print(m, flush=True),
                        on_part=lambda done, total: progress.emit("minutes", done, total))
    except (FileNotFoundError, ValueError, brain.BrainError) as e:
        print(e)
        if isinstance(e, brain.BrainError):
            progress.tell(str(e))
        return 1
    print(f"[회의록 완료] {r['seconds']:.0f}초 / 주제 {r['topics']} · 결정 {r['decisions']} · 할 일 {r['actions']} · 미해결 {r['open']}"
          + (f" / 건너뛴 조각 {r['skipped']}개" if r["skipped"] else ""))
    print(f"  {r['minutes']}\n  {r['proposals']}  (용어 제안 {r['proposed']}개)")
    if r["kept"]:
        _say_kept(r["kept"])
    return 0


def _say_kept(kept):
    print(f"[알림] {minutes.kept_note(kept)}\n  {kept}")
    progress.tell(minutes.kept_note(kept))


def cmd_terms_accept(a):
    path = _master_path(a.terms)
    if path is None:
        print("쉼표 목록에는 반영할 수 없습니다. --terms 에 이름이나 파일 경로를 주세요.")
        return 1
    if os.name == "nt" and ":" in path.name:   # 「:」 뒤는 다른 스트림으로 읽힌다
        print(f"용어 마스터 이름으로 사용할 수 없습니다: {a.terms}")
        return 1
    try:
        accepted, rejected = proposals.parse(Path(a.file).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        print(f"파일이 없습니다: {a.file}")
        return 1
    n_terms, n_aliases, rpath, problems = proposals.accept(path, accepted, rejected)
    print(f"[반영] 새 용어 {n_terms}개, 새 표기 {n_aliases}개 → {path}")
    if rpath:
        print(f"  거절 {len(rejected)}개 → {rpath} (다시 제안하지 않습니다)")
    for problem in problems:
        print(f"  확인: {problem}")
    if n_aliases:
        print(f"  이미 받아쓴 파일에 반영: {words.tool('scribe')} terms apply --terms {a.terms} <파일>…")
    return 0


def cmd_brain_check(a):
    conf = settings.load()["brain"]
    print(f"[애드온] provider = {conf['provider']}  ({home.machine_config_path()})")
    b = _brain(a.model)
    if b is None:
        return 1
    t0 = time.time()
    try:
        reply = b.ask("This is a connection test.", "Reply with the single word OK.")
    except brain.BrainError as e:
        print(e)
        return 1
    print(f"  {b.label}\n  답: {reply[:80]}  ({time.time() - t0:.1f}초)")
    return 0


def cmd_brain_setup(a):
    """로컬 LLM(Ollama) 한 번에 준비: 모델을 받고, 이 PC 설정에 적고, 연결을 확인한다."""
    path = home.machine_config_path()
    current = home.machine_config().get("brain", {})
    if current.get("provider", "none") not in ("none", "ollama"):
        print(f"이 PC에는 이미 다른 애드온이 설정돼 있습니다: provider = {current['provider']}\n  바꾸려면 설정 파일을 직접 고치세요: {path}")
        return 1
    exe = shutil.which("ollama")
    if exe is None:
        print("Ollama가 없습니다. 먼저 설치하고 서버를 띄운 뒤 다시 실행하세요.\n" + words.ollama_setup())
        return 1
    model = a.model or current.get("model") or settings.RECOMMENDED_MODEL
    print(f"[모델 받기] {model}  (이미 있으면 바로 끝난다)", flush=True)
    if subprocess.call([exe, "pull", model]) != 0:
        print("모델을 받지 못했습니다. Ollama 서버가 떠 있는지 확인하세요: ollama serve")
        return 1
    home.write_table("brain", {"provider": "ollama", "model": model})
    print(f"[설정] {path}\n  [brain] provider = ollama, model = {model}", flush=True)
    return cmd_brain_check(argparse.Namespace(model=None))


def app_roots(extra=()):
    """앱이 회의를 찾는 폴더: 회의 보관함(정했으면) → 녹화 폴더 → 더 찾아볼 폴더([recording] search) → 따로 준 폴더"""
    return relocate.places(extra)["roots"]


def app_library():
    """새 결과를 둘 회의 보관함. 정하지 않았으면 None (결과를 녹화 옆에 둔다)"""
    return relocate.folder("library")


def stop_ollama(choice, setting, ask):
    """앱이 띄운 Ollama를 끝낼 때 같이 끌지. 화면에서 고른 것 → 설정(yes | no) → 그 밖에는 묻는다"""
    if choice is not None:
        return choice
    if setting in ("yes", "no"):
        return setting == "yes"
    return ask()


def _ask_in_terminal():
    if not sys.stdin.isatty():
        return False   # 물을 수 없으면 그대로 둔다
    try:
        return input("앱이 띄운 Ollama 서버도 같이 끌까요? [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def _own_stdin():
    """표준 입력을 지켜볼 번호. Windows에서는 사본을 이 프로세스만 쥐고, 표준 입력 자리는 빈 것(NUL)으로 바꿔 둔다.

    Windows에서는 읽고 있는 파이프를 자식이 표준 입력으로 물려받으면 자식이 시작하다가 멈춘다(읽기가 끝날 때까지).
    서버가 부르는 녹화 도구(--permissions, --targets)가 그렇게 20~30초씩 걸렸다. Mac에서는 아무것도 바꾸지 않는다.
    """
    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):   # 표준 입력 없이 띄워졌다(sys.stdin이 None). 닫힌 입력과 같게 다룬다: 곧바로 끝낸다
        return None
    if os.name != "nt":
        return fd
    own = os.dup(fd)   # 물려주지 않는 사본
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, fd)
    os.close(null)
    return own


def cmd_app(a):
    import webbrowser

    from app import server

    places = lambda: relocate.places(a.library or ())   # noqa: E731
    now = places()
    app = server.App(now["roots"], home.cache_dir() / "listen", library=now["library"], data_dir=now["data_dir"],
                     defaults=now["defaults"], recording=now["recording"],
                     memo=home.machine_config_path().with_name("recordings.json"), places=places)
    httpd = server.make_server(app, a.port)
    threading.Thread(target=app.sweep_listen, daemon=True).start()   # 원본이 없어진 듣기용 사본을 치운다 (말없이, 화면을 기다리게 하지 않고)
    print(f"[앱] {server.address(httpd)}", flush=True)
    print("  이 PC 안에서만 열립니다. 끝내려면 Ctrl-C", flush=True)
    if not a.no_browser:
        webbrowser.open(server.address(httpd))
    if a.stop_on_eof:   # 이 서버를 띄운 쪽(셸 앱)이 사라지면 입력이 닫힌다. 그때 Ctrl-C와 같은 길로 끝낸다
        fd = _own_stdin()

        def watch():
            try:
                while fd is not None and os.read(fd, 4096):   # sys.stdin으로 읽으면 끝날 때 이 스레드가 쥔 잠금 때문에 파이썬이 비정상 종료한다
                    pass
            except (OSError, ValueError):
                pass
            httpd.shutdown()
        threading.Thread(target=watch, daemon=True).start()
    if hasattr(signal, "SIGBREAK"):   # Windows: 다른 프로그램이 이 서버만 골라 끝낼 때 보낼 수 있는 것은 Ctrl-Break다. Ctrl-C와 같은 길로 끝낸다
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        app.close()   # 돌던 일을 멈춘다
        if app.ollama.started:   # 원래 떠 있던 Ollama는 건드리지 않는다
            if stop_ollama(app.quit_choice, settings.load()["app"]["stop_ollama"], _ask_in_terminal):
                app.ollama.stop()
                print("[앱] 앱이 띄운 Ollama 서버를 껐습니다.")
            else:
                print(f"[앱] 앱이 띄운 Ollama 서버는 그대로 둡니다. 끄려면: {words.ollama_stop()}")
    return 0


def cmd_record(a):
    if not record.available():
        print(f"녹화 실행 파일이 없습니다: {record.binary()}\n  {words.reinstall()}")
        return 1
    if a.setup:
        return permissions.setup()
    if a.check:
        code = record.run(["--check"])
        if code != 0:
            print(f"  차례로 안내받으려면: {permissions.again()}")
        return code
    conf = settings.load()["recording"]
    then = a.then or conf["then"]
    if then not in record.THEN:
        print(f"설정 [recording] then 이 잘못됐습니다: {then!r}\n  {' · '.join(record.THEN)} 중 하나를 적습니다.")
        return 1
    if not permissions.ensure_screen():  # 권한이 없으면 그 자리에서 안내하고, 켜지면 이어서 녹화한다
        return 2
    shelf = app_library()   # 회의 보관함이 정해져 있으면 결과를 그 안의 회의별 폴더에 두고, 없으면 녹화부터 회의별 폴더 안에 만든다 (앱과 같은 자리)
    now = datetime.now()
    out = record.path(now, name=a.name, out=a.out, configured=conf["dir"], own=shelf is None)
    root = record.path(now, out=a.out, configured=conf["dir"]).parent
    out.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout.flush()
    code = record.run(["--out", out] + (["--video"] if a.video else []) + (["--no-mic"] if a.no_mic else [])
                      + (["--seconds", a.seconds] if a.seconds else []))
    if not out.exists():
        record.drop_empty(out.parent, root)
    if code < 0:  # 신호로 죽었다. 10초마다 파일에 쓰므로 그때까지의 내용은 남아 있을 수 있다
        print(f"녹화 도구가 비정상 종료했습니다 (신호 {-code}).\n"
              f"  그때까지의 녹화가 남아 있으면 여기에 있습니다: {out}")
        return 1
    if code != 0:
        return code
    again = f"{words.run('transcribe')} \"{out}\" --diarize --minutes   (용어 마스터가 있으면 --terms <이름>)"
    argv = record.follow_up(out, then, terms=a.terms or conf["terms"], lang=a.lang, speakers=a.speakers,
                            out_dir=record.own_folder(shelf, Path(out).stem, now) if shelf else None)
    if argv is None:
        print(f"[다음] {again}")
        return 0
    print("[이어서] 받아쓰기 → 화자 구분" + (" → 회의록" if then == "minutes" else ""), flush=True)
    code = record.launch(argv)
    if code != 0:
        print(f"이어지는 처리가 끝나지 못했습니다. 녹화는 남아 있습니다: {out}\n  다시 하려면: {again}")
    return code


def _speaker_file(value):
    try:
        base, txt, spk = minutes.find_transcript(value)
    except FileNotFoundError as e:
        print(e)
        return None
    if spk is None:
        print(f"화자 구분 결과가 없습니다: {txt.with_name(base + filenames.SPEAKERS)}\n  먼저 {words.tool('diarize')} <원본 파일> 로 화자를 구분하세요.")
    return spk


def _redraw_minutes(spk):
    """이름이 바뀌었으니 회의록도 따라가게 한다 (애드온 없이)"""
    md = filenames.find(spk.parent, filenames.split(spk.name, filenames.SPEAKERS), filenames.MINUTES)
    if not md.is_file():
        return
    done = minutes.redraw(md)
    if done:
        print(f"  회의록의 이름도 바꿨습니다: {md}")
        if done["kept"]:
            _say_kept(done["kept"])
    else:
        print(f"  회의록은 예전 형식이라 이름이 그대로입니다. 바꾸려면 회의록을 다시 만듭니다: {words.tool('scribe')} minutes \"{spk}\"")


def cmd_speakers_name(a):
    spk = _speaker_file(a.file)
    if spk is None:
        return 1
    pairs = {}
    try:
        for item in a.names:
            label, _, name = item.partition("=")
            pairs[re.sub(filenames.WHO, "", label.strip()).upper()] = speakers.check_name(name)
        done = speakers.rename(spk, pairs, learn=not a.no_learn)
    except ValueError as e:
        print(f"{e}\n  이렇게 적습니다: A=이름 B=이름")
        return 1
    print("[이름] " + ", ".join(f"화자{k}={v}" for k, v in done["named"].items()) + f"\n  {spk}")
    if not a.no_learn:
        if not done["voices"]:
            print(f"  목소리 정보(_speakers.json)가 없어 기억하지는 못했습니다. {words.tool('diarize')} 로 화자 구분을 다시 하면 생깁니다.")
        elif done["learned"]:
            print(f"  목소리를 기억했습니다: {', '.join(done['learned'])} → {speakers.master_path()}")
    _redraw_minutes(spk)
    return 0


def cmd_speakers_match(a):
    spk = _speaker_file(a.file)
    if spk is None:
        return 1
    side = speakers.clusters_path(spk)
    if not side.is_file():
        print(f"목소리 정보(_speakers.json)가 없습니다. {words.tool('diarize')} 로 화자 구분을 다시 하면 생깁니다.")
        return 1
    vectors, _, _ = speakers.load_clusters(side)
    found = speakers.match(vectors, speakers.people(speakers.load(speakers.master_path())))
    text = spk.read_text(encoding="utf-8-sig")
    confirmed, _ = speakers.read_names(text)
    spk.write_text(speakers.write_names(text, confirmed, found), encoding="utf-8")
    shown = [f"화자{k}={v[0]} {v[1]:.2f}" for k, v in sorted(found.items(), key=lambda kv: (len(kv[0]), kv[0])) if k not in confirmed]
    print("[화자 이름(추정)] " + (", ".join(shown) if shown else "(아는 목소리 없음)") + f"\n  {spk}")
    _redraw_minutes(spk)
    return 0


def _voices():
    """목소리 마스터. 읽지 못하면 그렇다고 알리고 None (등록된 사람이 없다고 하지 않게)"""
    path = speakers.master_path()
    if speakers.unreadable(path):
        print(f"목소리 마스터를 읽지 못했습니다(깨졌거나 열 수 없는 파일): {path}")
        return None
    return speakers.load(path)


def cmd_speakers_list(a):
    master = _voices()
    if master is None:
        return 1
    print(f"[목소리 마스터] {speakers.master_path()}")
    if not master["people"]:
        print(f"  (등록된 사람 없음)  {words.tool('scribe')} speakers name <파일> A=이름 으로 등록합니다.")
    for name, p in master["people"].items():
        voices = p["voices"]
        print(f"  {name}: 목소리 {len(voices)}개, 마지막 {max(v['date'] for v in voices)} ({voices[-1]['from']})")
    return 0


def cmd_speakers_forget(a):
    master = _voices()
    if master is None:
        return 1
    if not speakers.forget(master, a.name):
        print(f"등록되지 않은 이름입니다: {a.name}")
        return 1
    speakers.save(speakers.master_path(), master)
    print(f"[삭제] {a.name}의 목소리를 지웠습니다.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog=words.tool("scribe"), description="로컬 데이터 폴더, 용어 마스터, 회의록, 녹화")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="데이터 폴더를 만들고 이 PC에 위치를 적는다")
    p.add_argument("folder", nargs="?", help="데이터 폴더 (생략 시 지금 설정된 위치)")
    p.set_defaults(func=cmd_init)
    p = sub.add_parser("version", help="이 프로그램의 버전")
    p.set_defaults(func=cmd_version)
    p = sub.add_parser("models", help="받아쓰기·화자 구분 모델을 미리 받는다 (설치할 때. 받지 않아도 처음 쓸 때 받는다)")
    p.add_argument("--check", action="store_true", help="받지 않고 있는지만 본다")
    p.set_defaults(func=cmd_models)
    p = sub.add_parser("where", help="지금 쓰는 데이터 폴더")
    p.set_defaults(func=cmd_where)
    p = sub.add_parser("locations", help="저장 위치(데이터 폴더 · 회의 보관함 · 녹화 폴더)를 보거나 바꾼다")
    p.add_argument("mode", nargs="?", choices=relocate.MODES, help="move: 회의(data는 이 프로그램의 파일)를 새 위치로 옮긴다. 다른 파일은 둔다 / use: 새 위치만 쓴다")
    p.add_argument("kind", nargs="?", choices=list(relocate.KINDS))
    p.add_argument("folder", nargs="?", help="새 폴더 (전체 경로)")
    p.set_defaults(func=cmd_locations)
    t = sub.add_parser("terms", help="용어 마스터").add_subparsers(dest="terms_cmd", required=True)
    p = t.add_parser("check", help="용어 목록 점검")
    p.add_argument("value", help="이름 · 파일 경로 · 쉼표 목록")
    p.set_defaults(func=cmd_terms_check)
    p = t.add_parser("apply", help="이미 받아쓴 파일에 규칙 치환을 다시 적용")
    p.add_argument("--terms", required=True, help="이름 · 파일 경로 · 쉼표 목록")
    p.add_argument("files", nargs="+", help=".txt · .srt · _speakers.txt")
    p.set_defaults(func=cmd_terms_apply)
    p = t.add_parser("accept", help="용어 제안 파일을 마스터에 반영 (- 로 시작하는 줄은 거절)")
    p.add_argument("--terms", required=True, help="이름 · 파일 경로")
    p.add_argument("file", help="<이름>_term-suggestions.txt")
    p.set_defaults(func=cmd_terms_accept)
    p = sub.add_parser("minutes", help="받아쓰기에서 회의록과 용어 제안을 만든다 (애드온 필요)")
    p.add_argument("file", help="원본 동영상/음성 또는 받아쓰기 결과(.txt · _speakers.txt)")
    p.add_argument("--terms", help="용어 마스터: 이름 · 파일 경로 · 쉼표 목록")
    p.add_argument("--lang", choices=["ko", "ja", "en"], help="회의록 언어 (생략 시 설정, 기본은 받아쓰기와 같은 언어)")
    p.add_argument("--out", help="결과 폴더 (생략 시 받아쓰기 파일과 같은 폴더)")
    p.add_argument("--model", help="이번 실행에만 쓸 모델 (설정의 [brain] model 대신)")
    p.set_defaults(func=cmd_minutes)
    p = sub.add_parser("record", help="회의 녹화 (소리만 또는 화면 + 소리). Ctrl-C로 끝낸다")
    p.add_argument("--video", action="store_true", help="화면도 함께 녹화 (생략 시 소리만)")
    p.add_argument("--name", help="파일 이름에 붙일 제목")
    p.add_argument("--out", help=f"녹화를 둘 폴더 (생략 시 설정 [recording] dir, 기본 {record.DEFAULT_DIR.as_posix()})")
    p.add_argument("--no-mic", action="store_true", help="내 마이크는 녹음하지 않는다")
    p.add_argument("--check", action="store_true", help="권한 상태만 확인")
    p.add_argument("--setup", action="store_true", help="처음 한 번: 권한을 차례로 안내하고 시험 녹음으로 확인한다")
    p.add_argument("--seconds", type=int, help="이 시간(초)이 지나면 스스로 끝낸다 (생략 시 Ctrl-C까지)")
    p.add_argument("--then", choices=record.THEN,
                   help="녹화가 끝나면 이어서: transcribe(받아쓰기 + 화자 구분) · minutes(회의록까지). 생략 시 설정 [recording] then")
    p.add_argument("--terms", help="이어서 받아쓸 때 쓸 용어 마스터 (생략 시 설정 [recording] terms)")
    p.add_argument("--lang", help="이어서 받아쓸 때의 언어 (ko, ja, en …)")
    p.add_argument("--speakers", type=int, help="이어서 화자 구분할 때의 화자 수")
    p.set_defaults(func=cmd_record)
    s = sub.add_parser("speakers", help="화자 이름 (목소리 마스터)").add_subparsers(dest="speakers_cmd", required=True)
    p = s.add_parser("name", help="화자에 이름을 붙이고 그 목소리를 기억한다")
    p.add_argument("file", help="원본 또는 받아쓰기 결과 (_speakers.txt가 옆에 있어야 한다)")
    p.add_argument("names", nargs="+", metavar="A=이름", help="화자 글자=이름")
    p.add_argument("--no-learn", action="store_true", help="이름만 적고 목소리는 기억하지 않는다")
    p.set_defaults(func=cmd_speakers_name)
    p = s.add_parser("match", help="목소리 마스터와 대조해 추정 이름을 적는다")
    p.add_argument("file")
    p.set_defaults(func=cmd_speakers_match)
    p = s.add_parser("list", help="등록된 사람")
    p.set_defaults(func=cmd_speakers_list)
    p = s.add_parser("forget", help="한 사람의 목소리를 지운다")
    p.add_argument("name")
    p.set_defaults(func=cmd_speakers_forget)
    b = sub.add_parser("brain", help="애드온(LLM)").add_subparsers(dest="brain_cmd", required=True)
    p = b.add_parser("check", help="애드온 설정과 연결 확인")
    p.add_argument("--model", help="이번 확인에만 쓸 모델")
    p.set_defaults(func=cmd_brain_check)
    p = b.add_parser("setup", help="로컬 LLM(Ollama) 준비: 모델을 받고 이 PC 설정에 적는다")
    p.add_argument("--model", help=f"받을 모델 (생략 시 설정된 모델, 없으면 {settings.RECOMMENDED_MODEL})")
    p.set_defaults(func=cmd_brain_setup)
    p = sub.add_parser("app", help="화면으로 쓰기: 이 PC 안에서만 열리는 화면을 띄운다")
    p.add_argument("--port", type=int, default=0, help="포트 (생략 시 빈 포트)")
    p.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않고 주소만 알려 준다")
    p.add_argument("--stop-on-eof", action="store_true", help="표준 입력이 닫히면 끝낸다 (셸 앱이 쓴다)")
    p.add_argument("--library", action="append", metavar="폴더", help="회의를 더 찾아볼 폴더 (여러 번 줄 수 있다)")
    p.set_defaults(func=cmd_app)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
