"""Windows 설치(tools/win/install.py)의 테스트. 임시 폴더에서 돌고, 밖의 것(Python, pip, PowerShell, 내려받기)은 가짜다.

두 OS에서 돈다(경로를 만드는 일과 차례를 본다). 진짜 PowerShell로 바로 가기를 만드는 것만 Windows에서 돈다.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools" / "win"))
import fetch_webview2  # noqa: E402
import install  # noqa: E402
import make_release  # noqa: E402
import uninstall  # noqa: E402
import support  # noqa: E402

WINDOWS = sys.platform == "win32"
FILES = {
    "VERSION": "9.9.9\n", "scribe/cli.py": "# cli\n", "scribe/app/server.py": "# server\n", "tools/win/install.py": "# install\n",
    "requirements-win.txt": "numpy==1\n", "shell/win/scribe_shell.pyw": "# shell\n", "shell/win/AppIcon.ico": "ico", "scribe.cmd": "@echo off\r\n",
    "uninstall.cmd": "@echo off\r\n",
}


def bundle(folder, files=None, manifest=None):
    """받아서 푼 묶음처럼 꾸민 폴더"""
    folder = Path(folder)
    files = dict(FILES if files is None else files)
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="")
    (folder / "MANIFEST").write_text("\n".join(sorted(files) if manifest is None else manifest) + "\n", encoding="utf-8")
    return folder


class World:
    """install.run을 대신한다: 부른 것을 적고, venv·pip·PowerShell이 일한 것처럼 꾸민다"""

    def __init__(self, tmp):
        self.calls, self.fail, self.broken, self.telemetry_off = [], set(), {}, []
        self.version, self.models, self.desktop = "3.14.11", True, Path(tmp) / "Desktop"

    def did(self, *words):
        return [c for c in self.calls if all(w in c for w in words)]

    def __call__(self, cmd, **more):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        code, out, err = 0, "", ""
        if "venv" in cmd and "-m" in cmd:
            code = self._venv(cmd)
        elif cmd[-2:] == ["pip", "--version"]:
            code = 1 if "venv-run" in self.fail else 0
        elif "pip" in cmd:
            code = 1 if "pip" in self.fail else 0
        elif "-c" in cmd and cmd[-1].startswith("# probe "):
            name = cmd[-1].split()[2]
            self.telemetry_off.append((more.get("env") or {}).get("ORT_DISABLE_TELEMETRY"))
            left = self.broken.get(name, 0)   # 몇 번 막히는가 (-1: 늘 막힌다, -2: 막힌 것이 아닌 다른 오류, -3: 막힌 것이 아닌데 DLL을 불러오지 못한다)
            if left:
                self.broken[name] = left - 1 if left > 0 else left
                code, err = (1, "ModuleNotFoundError: No module named 'x'") if left == -2 else (1 if left == -3 else 3, "ImportError: DLL load failed while importing _core: (이 PC의 언어로 적힌 글)")
        elif "models" in cmd:
            code = 0 if self.models or ("--check" not in cmd and "models" not in self.fail) else 1
        elif "-NoProfile" in cmd:
            code, out = self._powershell(more.get("input", ""), more.get("env", {}))
        return types.SimpleNamespace(returncode=code, stdout=out, stderr=err)

    def _venv(self, cmd):
        if "venv" in self.fail:
            return 1
        scripts = Path(cmd[-1]) / "Scripts"
        scripts.mkdir(parents=True)
        for name in ("python.exe", "pythonw.exe"):
            (scripts / name).write_text("", encoding="utf-8")
        (Path(cmd[-1]) / "pyvenv.cfg").write_text(f"home = {Path(cmd[0]).parent}\nversion = {self.version}\n", encoding="utf-8")
        return 0

    def _powershell(self, script, env):
        if "powershell" in self.fail:
            return 1, ""
        if script == install.DESKTOP:
            return 0, f"{self.desktop}\n"
        link, now = Path(env["SCRIBE_LNK"]), json.dumps([env["SCRIBE_LNK_TARGET"], env["SCRIBE_LNK_ARGS"]])
        if link.is_file():
            if link.read_text(encoding="utf-8") == now:
                return 0, "same\n"
            if "scribe_shell.pyw" not in link.read_text(encoding="utf-8"):
                return 0, "other\n"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.write_text(now, encoding="utf-8")
        return 0, "made\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = support.env(self.tmp)
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        quiet = contextlib.redirect_stdout(io.StringIO())   # 설치의 안내 줄이 테스트 출력에 섞이지 않게 (go()는 제 것으로 다시 잡는다)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.world = World(self.tmp)
        self.opened = []
        self.waited = []
        for name, fake in (("run", self.world), ("launch", self.opened.append), ("pause", self.waited.append), ("runtime_missing", lambda: [])):
            p = mock.patch.object(install, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.fetched = []
        for name, fake in (("present", lambda folder: (Path(folder) / "ok").is_file()), ("signed", lambda folder, *a: True),
                           ("fetch", lambda folder, *a: (self.fetched.append(folder), Path(folder).mkdir(parents=True, exist_ok=True), (Path(folder) / "ok").write_text("")))):
            p = mock.patch.object(fetch_webview2, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.src, self.dst = bundle(self.tmp / "incoming"), self.tmp / "local" / install.APP
        self.base = self.tmp / "base" / "python.exe"
        p = mock.patch.object(install, "base_python", lambda: self.base)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(install.platform, "python_version", lambda: self.world.version)
        p.start()
        self.addCleanup(p.stop)

    def go(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = install.main(["--from", str(self.src), *args])
        return code, out.getvalue(), err.getvalue()

    def link_to(self, link, target):
        """폴더를 가리키는 링크. Windows에서는 관리자 권한이 필요 없는 접합(junction)을 만든다"""
        if WINDOWS:
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        else:
            link.symlink_to(target)

    def note(self):
        return json.loads((self.tmp / "cfg" / install.APP / "install.json").read_text(encoding="utf-8"))

    def link(self):
        return self.tmp / "cfg" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Meeting Scribe.lnk"


class PlacesTest(Case):
    def test_the_program_goes_under_the_users_local_folder(self):
        self.assertEqual(install.program_dir(), self.tmp / "local" / "local-meeting-scribe")
        self.assertEqual(install.note_path(), self.tmp / "cfg" / "local-meeting-scribe" / "install.json")

    def test_scribe_dir_picks_another_folder(self):
        code, out, _ = self.go()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.dst / "scribe" / "cli.py").is_file())
        with mock.patch.dict(os.environ, {"SCRIBE_DIR": str(self.tmp / "elsewhere")}):
            self.assertEqual(self.go()[0], 0)
        self.assertTrue((self.tmp / "elsewhere" / "scribe" / "cli.py").is_file())
        self.assertEqual(self.note()["dir"], str(self.tmp / "elsewhere"))   # 쪽지가 프로그램 폴더를 알려 준다

    def test_the_note_records_the_folder_the_version_and_the_shortcut(self):
        self.go()
        self.assertEqual(self.note(), {"dir": str(self.dst), "version": "9.9.9", "shortcuts": [str(self.link())]})


class SyncTest(Case):
    def test_the_first_install_copies_what_the_list_names(self):
        (self.src / "stray.txt").write_text("not in the list", encoding="utf-8")
        self.assertEqual(install.sync(self.src, self.dst), (len(FILES), 0))
        for name in FILES:
            self.assertTrue((self.dst / name).is_file(), name)
        self.assertFalse((self.dst / "stray.txt").exists())
        self.assertEqual((self.dst / "scribe.cmd").read_bytes(), b"@echo off\r\n")   # 줄 끝을 바꾸지 않는다

    def test_an_update_keeps_the_environment_and_what_the_user_put_there(self):
        install.sync(self.src, self.dst)
        for name in (".venv/keep.txt", ".tools/python/python.exe", "my notes.txt"):
            (self.dst / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dst / name).write_text("mine", encoding="utf-8")
        newer = bundle(self.tmp / "newer", {**{k: v for k, v in FILES.items() if k != "scribe/app/server.py"}, "VERSION": "10.0.0\n", "scribe/new.py": "# new\n"})
        self.assertEqual(install.sync(newer, self.dst), (len(FILES), 1))
        self.assertEqual((self.dst / "VERSION").read_text(encoding="utf-8"), "10.0.0\n")
        self.assertTrue((self.dst / "scribe" / "new.py").is_file())
        self.assertFalse((self.dst / "scribe" / "app").exists())   # 쓰지 않게 된 파일과 비게 된 폴더
        for name in (".venv/keep.txt", ".tools/python/python.exe", "my notes.txt"):
            self.assertEqual((self.dst / name).read_text(encoding="utf-8"), "mine", name)

    def test_an_update_takes_away_the_documents_that_are_no_longer_given_out(self):
        """전의 판이 놓은 글은 새 목록에 없으면 폴더째 없어진다. 사용자가 그 옆에 둔 것은 남는다"""
        older = {**FILES, "docs/install.md": "old", "docs/notes/one.md": "old", "docs/notes/deep/two.md": "old", "docs/more/three.md": "old"}
        install.sync(bundle(self.tmp / "older", older), self.dst)
        (self.dst / "docs" / "more" / "mine.txt").write_text("mine", encoding="utf-8")
        newer = bundle(self.tmp / "newer", {**FILES, "docs/install.md": "new"})
        self.assertEqual(install.sync(newer, self.dst), (len(FILES) + 1, 3))
        self.assertEqual(sorted(p.relative_to(self.dst).as_posix() for p in (self.dst / "docs").rglob("*")), ["docs/install.md", "docs/more", "docs/more/mine.txt"])
        self.assertEqual((self.dst / "docs" / "install.md").read_text(encoding="utf-8"), "new")

    def test_an_old_list_cannot_reach_outside_the_program_folder_or_into_the_environment(self):
        install.sync(self.src, self.dst)
        outside = self.tmp / "local" / "precious.txt"
        outside.write_text("mine", encoding="utf-8")
        (self.dst / ".venv").mkdir()
        (self.dst / ".venv" / "pyvenv.cfg").write_text("mine", encoding="utf-8")
        bad = ["../precious.txt", str(outside), "/" + outside.as_posix().lstrip("/"), "scribe/../../precious.txt", ".venv/pyvenv.cfg", r"..\precious.txt", "C:/Windows/win.ini"]
        (self.dst / "MANIFEST").write_text("\n".join([*sorted(FILES), *bad]) + "\n", encoding="utf-8")
        self.assertEqual(install.names(self.dst / "MANIFEST"), sorted(FILES))
        self.assertEqual(install.sync(self.src, self.dst), (len(FILES), 0))
        self.assertEqual(outside.read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.dst / ".venv" / "pyvenv.cfg").is_file())

    def test_an_old_list_does_not_follow_a_link_the_user_made(self):
        install.sync(self.src, self.dst)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "one.md").write_text("mine", encoding="utf-8")
        self.link_to(self.dst / "docs", elsewhere)
        (self.dst / "MANIFEST").write_text("\n".join([*sorted(FILES), "docs/one.md"]) + "\n", encoding="utf-8")
        self.assertEqual(install.sync(self.src, self.dst), (len(FILES), 0))
        self.assertEqual((elsewhere / "one.md").read_text(encoding="utf-8"), "mine")

    def test_an_update_does_not_write_through_a_link_the_user_made(self):
        """프로그램 폴더 안의 폴더를 다른 곳으로 이어 두었으면, 거기에 놓는 파일은 사용자의 것을 덮어쓴다: 아무것도 놓기 전에 멈춘다"""
        install.sync(self.src, self.dst)
        elsewhere = self.tmp / "elsewhere"
        shutil.move(self.dst / "scribe" / "app", elsewhere)
        (elsewhere / "server.py").write_text("mine", encoding="utf-8")
        self.link_to(self.dst / "scribe" / "app", elsewhere)
        newer = bundle(self.tmp / "newer", {**FILES, "VERSION": "10.0.0\n"})
        with self.assertRaises(install.Stop) as stopped:
            install.sync(newer, self.dst)
        self.assertIn(str(self.dst / "scribe" / "app"), str(stopped.exception))
        self.assertEqual((elsewhere / "server.py").read_text(encoding="utf-8"), "mine")
        self.assertEqual((self.dst / "VERSION").read_text(encoding="utf-8"), FILES["VERSION"])

    def test_the_update_names_the_link_itself_not_a_folder_behind_it(self):
        """지우라고 알리는 것은 링크여야 한다. 그 안쪽을 알리면 사용자의 진짜 폴더를 지우게 된다"""
        install.sync(self.src, self.dst)
        elsewhere = self.tmp / "elsewhere"
        shutil.move(self.dst / "shell", elsewhere)
        self.link_to(self.dst / "shell", elsewhere)
        with self.assertRaises(install.Stop) as stopped:
            install.sync(self.src, self.dst)
        self.assertIn(str(self.dst / "shell") + "\n", str(stopped.exception))
        self.assertTrue((elsewhere / "win" / "scribe_shell.pyw").is_file())

    def test_what_is_not_a_bundle_is_refused(self):
        (self.src / "MANIFEST").unlink()
        code, _, err = self.go()
        self.assertEqual(code, 1)
        self.assertIn("설치 파일이 아닙니다", err)
        self.assertFalse(self.dst.exists())

    def test_a_bundle_with_a_file_missing_copies_nothing(self):
        (self.src / "scribe" / "app" / "server.py").unlink()
        code, _, err = self.go()
        self.assertEqual(code, 1)
        self.assertIn("scribe/app/server.py", err)
        self.assertFalse((self.dst / "VERSION").exists())

    def test_a_folder_holding_something_else_is_refused(self):
        self.dst.mkdir(parents=True)
        (self.dst / "thesis.docx").write_text("mine", encoding="utf-8")
        code, _, err = self.go()
        self.assertEqual(code, 1)
        self.assertIn("다른 파일이 들어 있는 폴더", err)
        self.assertEqual(sorted(p.name for p in self.dst.iterdir()), ["thesis.docx"])

    def test_a_folder_that_only_holds_what_the_fetcher_put_there_is_fine(self):
        for name in (".incoming", ".tools"):
            (self.dst / name).mkdir(parents=True)
        self.assertEqual(self.go()[0], 0)

    def test_a_git_checkout_is_refused(self):
        bundle(self.dst)
        (self.dst / ".git").mkdir()
        (self.dst / "VERSION").write_text("dev\n", encoding="utf-8")
        code, _, err = self.go()
        self.assertEqual(code, 1)
        self.assertIn("git pull", err)
        self.assertEqual((self.dst / "VERSION").read_text(encoding="utf-8"), "dev\n")

    def test_the_bundle_cannot_be_installed_onto_itself(self):
        code, _, err = self.go("--dir", str(self.src))
        self.assertEqual(code, 1)
        self.assertIn("폴더가 같습니다", err)


class VenvTest(Case):
    def setUp(self):
        super().setUp()
        install.sync(self.src, self.dst)

    def test_it_is_made_with_the_python_that_runs_the_installer(self):
        self.assertTrue(install.make_venv(self.dst))
        self.assertEqual(self.world.calls[-1], [str(self.base), "-I", "-m", "venv", str(self.dst / ".venv")])

    def test_one_that_works_is_left_alone(self):
        install.make_venv(self.dst)
        (self.dst / ".venv" / "mark").write_text("x", encoding="utf-8")
        self.assertFalse(install.make_venv(self.dst))
        self.assertEqual(len(self.world.did("-m", "venv")), 1)
        self.assertTrue((self.dst / ".venv" / "mark").is_file())

    def test_one_whose_pip_does_not_run_is_made_again(self):
        """python만 돌고 pip이 없으면(만들다 끊긴 것) 패키지를 깔 수 없다: 그대로 두면 다시 설치해도 늘 같은 자리에서 멈춘다"""
        install.make_venv(self.dst)
        self.assertTrue(install.venv_ok(self.dst, self.base, self.world.version))
        self.assertEqual(self.world.calls[-1], [str(install.venv_python(self.dst)), "-I", "-X", "utf8", "-m", "pip", "--version"])

    def test_one_that_no_longer_runs_or_came_from_another_python_is_made_again(self):
        for spoil in ("gone", "run", "version", "home"):
            with self.subTest(spoil):
                install.make_venv(self.dst)
                before = len(self.world.did("-m", "venv"))
                self.world.fail.discard("venv-run")
                if spoil == "gone":
                    install.venv_python(self.dst).unlink()
                elif spoil == "run":
                    self.world.fail.add("venv-run")
                elif spoil == "version":
                    self.world.version = "3.14.12"
                else:
                    self.base = self.tmp / "other" / "python.exe"
                (self.dst / ".venv" / "old").write_text("x", encoding="utf-8")
                made = install.make_venv(self.dst) if spoil != "run" else None
                if spoil == "run":
                    self.assertFalse(install.venv_ok(self.dst, self.base, self.world.version))
                    self.world.fail.discard("venv-run")
                    continue
                self.assertTrue(made)
                self.assertEqual(len(self.world.did("-m", "venv")), before + 1)
                self.assertFalse((self.dst / ".venv" / "old").exists())

    def test_a_python_that_cannot_make_one_stops_the_install(self):
        self.world.fail.add("venv")
        with self.assertRaises(install.Stop):
            install.make_venv(self.dst)

    def test_a_blocked_python_is_reported_as_blocked_without_advice_to_switch_protection_off(self):
        error = OSError("blocked")
        error.winerror = 4551
        with mock.patch.object(install, "run", mock.Mock(side_effect=error)), self.assertRaises(install.Stop) as stop:
            install.make_venv(self.dst)
        self.assertIn("보안 기능이 이 파일의 실행을 막았습니다", str(stop.exception))
        self.assertIn("보안 설정은 바꾸지 말고", str(stop.exception))

    def test_no_python_is_looked_for_on_the_pc(self):
        self.go()
        allowed = {str(self.base), str(install.venv_python(self.dst))}
        for call in self.world.calls:
            self.assertTrue(call[0] in allowed or call[0].lower().endswith("powershell.exe"), call)   # python, py, pip, uv를 이름으로 부르지 않는다


class PackagesTest(Case):
    def setUp(self):
        super().setUp()
        install.sync(self.src, self.dst)
        install.make_venv(self.dst)

    def test_pinned_packages_go_in_through_the_python_never_through_a_launcher(self):
        self.assertTrue(install.packages(self.dst))
        pip = self.world.did("pip", "install")
        self.assertEqual(len(pip), 1)
        self.assertEqual(pip[0][:7], [str(install.venv_python(self.dst)), "-I", "-X", "utf8", "-m", "pip", "install"])   # utf8: 코드 페이지에 없는 글자가 든 경로를 찍다 죽지 않게
        self.assertIn("--no-deps", pip[0])
        self.assertEqual(pip[0][pip[0].index("-r") + 1], str(self.dst / "requirements-win.txt"))
        self.assertEqual([c[-1].split()[2] for c in self.world.calls if c[-1].startswith("# probe ")], list(install.CHECK))
        self.assertEqual(self.world.telemetry_off, ["1"] * len(install.CHECK))   # 불러와 보는 것만으로 사용 기록을 보내지 않게
        self.assertFalse((self.dst / ".tools" / "pip-cache").exists())

    def test_the_same_list_is_not_installed_twice_but_is_still_tried(self):
        install.packages(self.dst)
        self.assertFalse(install.packages(self.dst))
        self.assertEqual(len(self.world.did("pip", "install")), 1)
        self.assertEqual(len([c for c in self.world.calls if c[-1].startswith("# probe ")]), 2 * len(install.CHECK))
        (self.dst / "requirements-win.txt").write_text("numpy==2\n", encoding="utf-8")
        self.assertTrue(install.packages(self.dst))
        self.assertEqual(len(self.world.did("pip", "install")), 2)

    def test_a_failed_install_stops_and_is_tried_again_next_time(self):
        self.world.fail.add("pip")
        with self.assertRaises(install.Stop):
            install.packages(self.dst)
        self.world.fail.clear()
        self.assertTrue(install.packages(self.dst))

    def test_a_package_that_cannot_load_its_libraries_points_to_the_runtime(self):
        self.world.broken["onnxruntime"] = -3
        with self.assertRaises(install.Stop) as stop:
            install.packages(self.dst)
        self.assertIn(install.RUNTIME_URL, str(stop.exception))

    def test_a_package_windows_blocks_is_named_and_not_marked_as_installed(self):
        self.world.broken["av"] = -1
        with self.assertRaises(install.Stop) as stop:
            install.packages(self.dst)
        said = str(stop.exception)
        self.assertIn("패키지 av", said)
        self.assertIn("보안 기능이 이 파일의 실행을 막았습니다", said)   # 오류 글이 어느 나라 말이든 알아본다
        self.assertNotIn("끄", said)
        self.assertEqual(len(self.waited), install.TRIES - 1)   # 몇 번 다시 해 본 뒤에 멈춘다
        self.world.broken.clear()
        self.assertTrue(install.packages(self.dst))   # 표시가 남지 않아 다시 깐다

    def test_a_package_blocked_only_the_first_time_it_is_seen_passes_on_another_try(self):
        self.world.broken["av"] = 1
        self.assertTrue(install.packages(self.dst))
        self.assertEqual(self.waited, [3])

    def test_a_package_that_fails_for_another_reason_is_not_called_blocked(self):
        self.world.broken["numpy"] = -2
        with self.assertRaises(install.Stop) as stop:
            install.packages(self.dst)
        self.assertIn("패키지 numpy", str(stop.exception))
        self.assertNotIn("보안 기능", str(stop.exception))

    def test_the_probe_runs_as_it_is_written(self):
        ok = subprocess.run([sys.executable, "-c", install.PROBE.format(name="json")], capture_output=True, text=True)
        missing = subprocess.run([sys.executable, "-c", install.PROBE.format(name="no_such_module_here")], capture_output=True, text=True)
        self.assertEqual((ok.returncode, missing.returncode), (0, 1))
        self.assertIn("no_such_module_here", missing.stderr)

    def test_the_users_own_cache_folder_is_used_and_left_alone(self):
        cache = self.tmp / "my cache"
        cache.mkdir()
        with mock.patch.dict(os.environ, {"PIP_CACHE_DIR": str(cache)}):
            install.packages(self.dst)
        self.assertNotIn("--cache-dir", self.world.did("pip", "install")[0])
        self.assertTrue(cache.is_dir())


class ShortcutTest(Case):
    def setUp(self):
        super().setUp()
        install.sync(self.src, self.dst)

    def test_it_goes_into_the_start_menu_and_opens_the_shell_without_a_console(self):
        links, notes = install.shortcuts(self.dst)
        self.assertEqual((links, notes), ([str(self.link())], []))
        target, args = json.loads(self.link().read_text(encoding="utf-8"))
        self.assertEqual(target, str(self.dst / ".venv" / "Scripts" / "pythonw.exe"))
        self.assertEqual(args, f'"{self.dst / "shell" / "win" / "scribe_shell.pyw"}"')
        call = self.world.did("-NoProfile")[0]
        self.assertNotIn("-ExecutionPolicy", call)   # 실행 정책을 건드리지 않는다
        self.assertFalse(any(part.endswith(".ps1") for part in call))   # 스크립트 파일을 실행하지 않는다

    def test_the_same_shortcut_is_left_as_it_is(self):
        install.shortcuts(self.dst)
        self.assertEqual(install.shortcut(self.dst, self.link()), "same")

    def test_a_shortcut_of_the_same_name_to_another_program_is_not_overwritten(self):
        self.link().parent.mkdir(parents=True)
        self.link().write_text("another program", encoding="utf-8")
        links, notes = install.shortcuts(self.dst)
        self.assertEqual(links, [])
        self.assertIn("다른 프로그램", notes[0])
        self.assertEqual(self.link().read_text(encoding="utf-8"), "another program")

    def test_the_desktop_gets_one_only_when_asked(self):
        self.assertEqual(len(install.shortcuts(self.dst)[0]), 1)
        self.assertFalse(self.world.desktop.exists())
        links, _ = install.shortcuts(self.dst, desktop=True)
        self.assertEqual(links, [str(self.link()), str(self.world.desktop / "Meeting Scribe.lnk")])

    def test_without_powershell_the_install_says_so_and_how_to_open(self):
        self.world.fail.add("powershell")
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("바로 가기를 만들지 못했습니다", out)
        self.assertIn("scribe.cmd", out)
        self.assertEqual(self.note()["shortcuts"], [])

    def test_the_script_handed_to_powershell_is_plain_ascii(self):
        (install.SHORTCUT + install.DESKTOP).encode("ascii")


class InstallTest(Case):
    def test_without_the_visual_cpp_runtime_it_stops_before_anything_is_put_down(self):
        with mock.patch.object(install, "runtime_missing", lambda: ["msvcp140.dll"]), self.assertRaises(install.Stop) as stop:
            install.install(install.options(["--from", str(self.src), "--dir", str(self.dst)]))
        self.assertIn(install.RUNTIME_URL, str(stop.exception))
        self.assertIn("Visual C++", str(stop.exception))
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.world.calls, [])

    def test_a_first_install_ends_with_a_shortcut_that_can_be_opened(self):
        code, out, err = self.go()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(install.venv_python(self.dst, window=True).is_file())
        self.assertTrue(self.link().is_file())
        self.assertIn("설치가 끝났습니다", out)
        self.assertEqual(self.fetched, [self.dst / ".tools" / "webview2"])
        self.assertIn("앱을 엽니다", out)
        self.assertEqual(self.opened, [[install.venv_python(self.dst, window=True), self.dst / "shell" / "win" / "scribe_shell.pyw"]])

    def test_the_app_is_not_opened_when_told_not_to(self):
        for args in (["--no-open"], ["--open", "--no-open"], ["--no-open", "--open"]):   # Mac의 install.sh처럼 --no-open이 이긴다
            code, out, err = self.go(*args)
            self.assertEqual((code, err, self.opened), (0, "", []), args)
            self.assertNotIn("앱을 엽니다", out)

    def test_an_app_that_cannot_be_started_does_not_fail_the_install(self):
        with mock.patch.object(install, "launch", side_effect=OSError("막혔습니다")):
            code, out, err = self.go()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("앱을 열지 못했습니다", out)
        self.assertTrue(self.link().is_file())

    def test_open_is_still_taken(self):   # 0.4.6까지의 앱이 업데이트할 때 준다
        code, _, err = self.go("--open", "--no-models")
        self.assertEqual((code, err, len(self.opened)), (0, "", 1))

    def test_models_are_fetched_only_when_missing_and_never_with_no_models(self):
        self.go()
        self.assertEqual([c[2:] for c in self.world.did("models")], [["models", "--check"]])
        self.world.models = False
        self.go()
        self.assertEqual([c[2:] for c in self.world.did("models")][1:], [["models", "--check"], ["models"]])
        before = len(self.world.did("models"))
        code, out, _ = self.go("--no-models")
        self.assertEqual(len(self.world.did("models")), before)
        self.assertIn("--no-models", out)

    def test_models_that_do_not_come_do_not_stop_the_install(self):
        self.world.models = False
        self.world.fail.add("models")
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("모델을 모두 내려받지 못했습니다", out)
        self.assertTrue(self.link().is_file())

    def test_running_it_again_changes_nothing(self):
        self.go()
        calls = len(self.world.did("-m", "venv")), len(self.world.did("pip", "install")), len(self.fetched)
        note = self.note()
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual((len(self.world.did("-m", "venv")), len(self.world.did("pip", "install")), len(self.fetched)), calls)
        self.assertEqual(self.note(), note)
        self.assertIn("이미 있는 환경을 사용합니다", out)
        self.assertIn("이미 설치되어 있습니다", out)

    def test_failed_packages_stop_before_the_shortcut(self):
        self.world.fail.add("pip")
        code, _, err = self.go()
        self.assertEqual(code, 1)
        self.assertIn("패키지를 설치하지 못했습니다", err)
        self.assertFalse(self.link().exists())
        self.assertFalse((self.tmp / "cfg" / install.APP / "install.json").exists())
        self.assertEqual(self.opened, [])

    def test_an_unknown_option_is_refused_before_anything_is_done(self):
        code, _, err = self.go("--force")
        self.assertEqual(code, 2)
        self.assertIn("알 수 없는 옵션입니다: --force", err)
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.world.calls, [])

    def test_without_the_window_libraries_the_install_goes_on(self):
        with mock.patch.object(fetch_webview2, "fetch", mock.Mock(side_effect=OSError("no network"))):
            code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("창 대신 브라우저로 열리고", out)
        self.assertTrue(self.link().is_file())

    def test_window_libraries_with_a_wrong_signature_are_not_kept(self):
        with mock.patch.object(fetch_webview2, "signed", lambda folder, *a: False):
            code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("서명이 올바르지 않아", out)
        self.assertFalse((self.dst / ".tools" / "webview2").exists())

    def test_window_libraries_stay_when_the_signature_could_not_be_asked(self):
        self.assertEqual(self.go()[0], 0)
        with mock.patch.object(fetch_webview2, "signed", lambda folder, *a: None):
            code, out, _ = self.go()   # 업데이트: 잘 쓰던 파일이 이미 있다
        self.assertEqual(code, 0)
        self.assertTrue((self.dst / ".tools" / "webview2" / "ok").is_file())
        self.assertIn("서명을 확인하지 못했습니다", out)
        self.assertNotIn("브라우저로 열리고", out)


class RemoveTest(Case):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.go()[0], 0)
        self.config = self.tmp / "cfg" / install.APP
        (self.config / "machine.toml").write_text("[data]\n", encoding="utf-8")
        self.data = self.tmp / "home" / "meeting-scribe-data"
        self.data.mkdir(parents=True)
        (self.data / "terms.txt").write_text("mine", encoding="utf-8")
        p = mock.patch.object(uninstall, "running", lambda: False)
        p.start()
        self.addCleanup(p.stop)

    def remove(self, *args, answer="y", own=None):
        out, asked = io.StringIO(), []
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = uninstall.main(list(args), own=own or self.tmp / "elsewhere", ask=lambda q: (asked.append(q), answer)[1])
        return code, out.getvalue(), asked

    def test_the_program_the_shortcut_and_the_note_go_and_the_users_things_stay(self):
        code, out, asked = self.remove("--yes")
        self.assertEqual((code, asked), (0, []))
        self.assertFalse(self.dst.exists())
        self.assertFalse(self.link().exists())
        self.assertFalse((self.config / "install.json").exists())
        self.assertTrue((self.config / "machine.toml").is_file())   # 설정은 둔다
        self.assertEqual((self.data / "terms.txt").read_text(encoding="utf-8"), "mine")
        self.assertIn(str(self.data), out)   # 두는 것이 어디 있는지 알려 준다

    def test_it_tells_where_moved_folders_are_before_the_settings_go(self):
        spots = {name: self.tmp / "옮긴 곳" / name for name in ("data", "library", "recording", "older")}
        (self.config / "machine.toml").write_text(
            f"data_dir = '{spots['data']}'\n[library]\ndir = '{spots['library']}'\n[recording]\ndir = '{spots['recording']}'\nsearch = ['{spots['older']}']\n", encoding="utf-8")
        out = self.remove("--all", answer="n")[1]
        for name, path in spots.items():
            self.assertIn(str(path), out, name)
        with mock.patch.object(uninstall, "places", lambda: []):   # 물어보지 못하면 기본 자리를 말한다
            self.assertIn(str(self.data), self.remove(answer="n")[1])

    def test_settings_go_only_with_all(self):
        self.assertEqual(self.remove("--all", "--yes")[0], 0)
        self.assertFalse(self.config.exists())
        self.assertTrue((self.data / "terms.txt").is_file())

    def test_it_asks_first_and_anything_but_yes_removes_nothing(self):
        for answer in ("", "n", "maybe"):
            code, out, asked = self.remove(answer=answer)
            self.assertEqual((code, len(asked)), (1, 1))
            self.assertIn(str(self.dst), out)   # 묻기 전에 무엇을 지울지 보여 준다
            self.assertTrue(self.link().is_file())
            self.assertTrue((self.dst / "VERSION").is_file())
        self.assertEqual(self.remove(answer="y")[0], 0)
        self.assertFalse(self.dst.exists())

    def test_a_git_checkout_is_never_removed(self):
        (self.dst / ".git").mkdir()
        code, out, _ = self.remove("--yes")
        self.assertEqual(code, 0)
        self.assertIn("git 저장소이므로 그대로 두었습니다", out)
        self.assertTrue((self.dst / "VERSION").is_file())
        self.assertFalse(self.link().exists())

    def test_a_folder_that_is_not_this_program_is_never_removed(self):
        other = self.tmp / "documents"
        other.mkdir()
        (other / "thesis.docx").write_text("mine", encoding="utf-8")
        note = self.config / "install.json"
        note.write_text(json.dumps({"dir": str(other), "shortcuts": [str(other / "thesis.docx"), str(self.link())]}), encoding="utf-8")
        code, out, _ = self.remove("--yes")
        self.assertEqual(code, 0)
        self.assertIn("이 프로그램의 폴더가 아니라서", out)
        self.assertEqual((other / "thesis.docx").read_text(encoding="utf-8"), "mine")   # 쪽지에 적혀 있어도 바로 가기가 아닌 것은 지우지 않는다
        self.assertFalse(self.link().exists())

    def test_removing_the_folder_it_runs_from_leaves_the_rest_to_the_batch_file(self):
        code, out, _ = self.remove("--yes", own=self.dst)
        self.assertEqual(code, uninstall.LEFT)
        self.assertEqual([p.name for p in self.dst.iterdir()], ["uninstall.cmd"])

    def leave(self, *names):
        """사용자가 프로그램 폴더 안에 넣어 둔 파일"""
        for name in names:
            (self.dst / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dst / name).write_text("mine", encoding="utf-8")
        return sorted(names)

    def left(self):
        return sorted(p.relative_to(self.dst).as_posix() for p in uninstall.walk(self.dst)[0])

    def batch_ends(self):
        """uninstall.cmd의 마지막 줄이 하는 일을 그 줄에 적힌 대로 한다 (cmd.exe가 없는 PC에서도 끝까지 견준다)"""
        first, away, *steps, last = (ROOT / "uninstall.cmd").read_text(encoding="utf-8").splitlines()[-1].split(" & ")
        self.assertEqual((first, away, last), ("(goto) 2>nul", 'cd /d "%TEMP%"', "ver >nul"))
        for step in steps:
            verb, path = re.fullmatch(r'(?:\(if exist "[^"]*" )?(rmdir /s /q|rmdir|del /f /q) "(%ROOT%[^"]*)"(?: 2>nul|\))?', step).groups()
            path = Path(path.replace("\\", "/").replace("%ROOT%", self.dst.as_posix()))
            if verb == "rmdir /s /q":
                shutil.rmtree(path, ignore_errors=True)
            elif verb == "rmdir":
                with contextlib.suppress(OSError):
                    path.rmdir()   # 빈 폴더만 지운다
            else:
                path.unlink(missing_ok=True)

    def test_what_the_user_keeps_inside_the_program_folder_survives_and_is_named(self):
        """녹화 폴더나 데이터 폴더를 프로그램 폴더 안으로 정해 두었거나, 문서 옆에 메모를 넣어 둔 경우"""
        for own in (None, self.dst):   # 다른 자리에서 돌 때, 그 폴더의 uninstall.cmd로 돌 때
            with self.subTest(own=own):
                shutil.rmtree(self.dst)
                self.assertEqual(self.go()[0], 0)
                mine = self.leave("recordings/주간 회의.mp4", "scribe/메모.txt", "data/terms/a.txt", "my tool/__pycache__/x.pyc", "맨 위.txt")
                _, out, _ = self.remove(answer="n")
                self.assertIn(f"직접 넣은 파일이 있어 폴더는 남깁니다: {self.dst}", out.split("남겨 둘 항목")[1])   # 묻기 전에 말한다
                code, out, _ = self.remove("--yes", own=own)
                self.assertEqual(code, uninstall.LEFT if own else 0)
                self.assertIn(f"직접 넣은 파일이 있어 폴더를 남겼습니다: {self.dst}", out)
                self.assertIn("외 2개", out)
                if own:
                    self.assertIn("uninstall.cmd", self.left())
                    self.batch_ends()
                self.assertEqual(self.left(), mine)

    def test_what_the_program_and_the_installer_leave_behind_goes_with_it(self):
        """목록에 없어도 설치와 실행이 만든 것이면 사용자의 것이 아니다. 비게 된 폴더도 남기지 않는다"""
        for own in (None, self.dst):
            with self.subTest(own=own):
                self.assertEqual(self.go()[0], 0)
                self.leave("scribe/__pycache__/cli.cpython-314.pyc", "tools/win/__pycache__/install.cpython-314.pyc.4321", "scribe/gone/__pycache__/old.cpython-313.pyc",
                           ".incoming/bundle/x", ".tools/python/python.exe", "Cache/shell.log", "Cache/listen/a.m4a")
                (self.dst / "빈 폴더" / "안").mkdir(parents=True)
                _, out, _ = self.remove(answer="n")
                self.assertNotIn("직접 넣은", out)
                self.assertIn(str(self.dst / "Cache"), out)
                code, out, _ = self.remove("--yes", own=own)
                self.assertEqual(code, uninstall.LEFT if own else 0)
                if own:
                    self.batch_ends()
                self.assertFalse(self.dst.exists())

    def test_a_folder_the_user_made_is_left_whole(self):
        """사용자가 넣은 폴더는 안의 빈 폴더까지 그의 것이다: 데이터 폴더를 git으로 관리하면 빈 refs 폴더가 없어지는 것만으로 저장소가 깨진다"""
        self.leave("data/.git/HEAD", "scribe/내 도구/a.txt")
        for name in ("data/.git/refs/heads", "scribe/내 도구/빈 곳", "scribe/빈 곳", "빈 폴더/안"):
            (self.dst / name).mkdir(parents=True)
        self.assertEqual(self.remove("--yes")[0], 0)
        self.assertEqual(sorted(p.relative_to(self.dst).as_posix() for p in self.dst.rglob("*") if p.is_dir()),
                         ["data", "data/.git", "data/.git/refs", "data/.git/refs/heads", "scribe", "scribe/내 도구", "scribe/내 도구/빈 곳"])

    def test_the_cache_is_not_called_the_users_when_the_folder_is_known_by_another_path(self):
        """사용자 폴더를 다른 드라이브로 옮기고 접합을 둔 PC: 쪽지에는 풀린 경로가, LOCALAPPDATA에는 접합의 경로가 적혀 있다"""
        door = self.tmp / "door"
        self.link_to(door, self.dst.parent)
        self.leave("Cache/shell.log")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(door)}):
            code, out, _ = self.remove("--yes")
        self.assertEqual(code, 0)
        self.assertNotIn("직접 넣은", out)
        self.assertFalse(self.dst.exists())

    def test_a_list_cannot_send_the_removal_outside_or_through_a_link(self):
        outside = self.tmp / "documents"
        outside.mkdir()
        (outside / "one.md").write_text("mine", encoding="utf-8")
        self.link_to(self.dst / "docs", outside)
        with open(self.dst / "MANIFEST", "a", encoding="utf-8") as f:
            f.write(f"docs/one.md\n../../documents/one.md\n{outside / 'one.md'}\nscribe\nscribe/.venv\n\n")
        self.leave("scribe/mine.txt", "scribe/.venv/mine.txt")
        self.assertEqual(self.remove("--yes")[0], 0)
        self.assertEqual((outside / "one.md").read_text(encoding="utf-8"), "mine")
        self.assertEqual(self.left(), ["docs", "scribe/.venv/mine.txt", "scribe/mine.txt"])   # 링크도 사용자가 만든 것이다

    def test_a_program_folder_without_its_list_is_left_for_the_user_to_delete(self):
        """무엇이 사용자의 것인지 알 수 없다. 설치는 목록 없이는 이 폴더를 만들지 않는다"""
        (self.dst / "MANIFEST").unlink()
        before = self.left()
        code, out, _ = self.remove("--yes", own=self.dst)
        self.assertEqual(code, 0)   # 10이면 uninstall.cmd가 .venv와 자신을 지운다
        self.assertEqual(self.left(), before)
        self.assertIn("직접 지우세요", out)
        self.assertIn(str(self.dst), out)

    def test_a_file_that_cannot_be_removed_is_not_called_the_users(self):
        with mock.patch.object(Path, "unlink", mock.Mock(side_effect=PermissionError)):
            code, out, _ = self.remove("--yes")
        self.assertEqual(code, 0)
        self.assertIn("일부 파일을 지우지 못했습니다", out)
        self.assertNotIn("직접 넣은", out)

    def test_a_file_the_batch_file_will_not_remove_either_is_told(self):
        """uninstall.cmd는 .venv, .tools와 자신만 마저 지운다. 다른 것이 쓰는 중이라 남았으면 「마저 지운다」고 말하지 않는다"""
        real = Path.unlink
        def unlink(path, *a, **k):   # noqa: E306
            if path.name == "VERSION":
                raise PermissionError
            return real(path, *a, **k)
        with mock.patch.object(Path, "unlink", unlink):
            code, out, _ = self.remove("--yes", own=self.dst)
        self.assertEqual(code, uninstall.LEFT)
        self.assertIn("일부 파일을 지우지 못했습니다", out)
        self.assertNotIn("직접 넣은", out)

    def test_the_batch_file_removes_only_what_python_could_not_and_never_a_folder_with_something_in_it(self):
        lines = (ROOT / "uninstall.cmd").read_bytes().decode("utf-8").split("\r\n")
        self.assertEqual(lines[-1], "")
        self.assertEqual(lines[-2], r'(goto) 2>nul & cd /d "%TEMP%" & (if exist "%ROOT%\.venv" rmdir /s /q "%ROOT%\.venv") & (if exist "%ROOT%\.tools" rmdir /s /q "%ROOT%\.tools") & del /f /q "%ROOT%\uninstall.cmd" & rmdir "%ROOT%" 2>nul & ver >nul')
        self.assertFalse([line for line in lines[:-2] if line.startswith("cd ")])   # (goto) 앞에서 옮긴 폴더는 배치가 끝나며 되돌아간다
        for line in lines:
            if "%ROOT%" in line and not line.startswith(("set ", "rem ")):   # 폴더 이름의 &와 괄호는 따옴표 안에서만 글자다
                self.assertEqual(re.sub(r'"[^"]*"', "", line).count("%ROOT%"), 0, line)

    def test_a_running_app_is_not_pulled_from_under_itself(self):
        with mock.patch.object(uninstall, "running", lambda: True):
            code, out, asked = self.remove("--yes")
        self.assertEqual(code, 1)
        self.assertIn("앱이 켜져 있습니다", out)
        self.assertTrue((self.dst / "VERSION").is_file())

    def test_the_cache_the_app_keeps_goes_too_wherever_the_program_is(self):
        with mock.patch.dict(os.environ, {"SCRIBE_DIR": str(self.tmp / "elsewhere-program")}):
            self.assertEqual(self.go()[0], 0)
            cache = self.tmp / "local" / install.APP / "Cache"
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "shell.log").write_text("x", encoding="utf-8")
            self.assertEqual(self.remove("--yes")[0], 0)
        self.assertFalse((self.tmp / "elsewhere-program").exists())
        self.assertFalse(cache.exists())

    def test_an_unknown_option_removes_nothing(self):
        code, out, _ = self.remove("--force")
        self.assertEqual(code, 2)
        self.assertTrue((self.dst / "VERSION").is_file())


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_program_and_its_documents_go_in_and_what_is_for_the_repository_or_the_mac_stays_out(self):
        have = ["VERSION", "LICENSE", "README.md", "README.zh-CN.md", "THIRD-PARTY-NOTICES.md", "scribe/cli.py", "scribe/engine_mlx.py", "scribe/app/static/app.js",
                "scribe/prompts/summary.md", "docs/install.md", "docs/install.ko.md", "examples/data/config.toml", "examples/data/README.md",
                "recorder/win/wasapi.py", "shell/win/shell.ps1", "shell/win/AppIcon.ico", "tools/win/install.py", "tools/win/uninstall.py", "tools/win/fetch_webview2.py",
                "tools/win/pins.json", "requirements-win.txt", "scribe.cmd", "uninstall.cmd", "get.ps1"]
        out = ["tests/test_cli.py", "tests/support.py", ".gitignore", ".gitattributes", ".github/workflows/x.yml", "dist/old.zip", "shell/mac/main.swift", "recorder/mac/main.swift",
               "get.sh", "install.sh", "tools/lib.sh", "tools/make-release.sh", "tools/make-icon.swift", "tools/dmg-first-open.txt", "tools/test.cmd", "requirements-mac.txt",
               "tools/win/make_release.py", "tools/win/make_icon.py"]
        self.assertEqual(make_release.pick(have + out), sorted(have))

    def test_of_the_documents_only_the_ones_for_readers_go_in(self):
        """맨 위의 .md는 README와 THIRD-PARTY-NOTICES, docs/는 영어와 한국어가 짝인 것만. 새 작업용 글을 적는 것을 잊어도 나가지 않는다. Mac의 묶음과 같다"""
        kept = ["README.ko.md", "README.md", "THIRD-PARTY-NOTICES.md", "docs/app.ko.md", "docs/app.md"]
        others = ["NOTES.md", "docs/todo.md", "docs/만들기.ko.md", "docs/drafts/one.md", "docs/drafts/one.ko.md", "docs/picture.png"]
        self.assertEqual(make_release.pick(others + kept), kept)

    def test_the_same_files_give_the_same_zip_with_a_list_that_matches_and_nothing_of_the_pc_that_made_it(self):
        files = {"VERSION": b"1\n", "scribe/cli.py": b"# cli\n", "scribe.cmd": b"@echo off\r\n"}
        one, two = make_release.pack(files), make_release.pack(dict(reversed(list(files.items()))))
        self.assertEqual(one, two)
        with zipfile.ZipFile(io.BytesIO(one)) as z:
            self.assertEqual(z.namelist(), ["MANIFEST", "VERSION", "scribe.cmd", "scribe/cli.py"])
            self.assertEqual(z.read("MANIFEST").decode(), "VERSION\nscribe.cmd\nscribe/cli.py\n")
            self.assertEqual(z.read("scribe.cmd"), b"@echo off\r\n")
            self.assertEqual(z.comment, b"")
            for info in z.infolist():
                self.assertEqual((info.date_time, info.create_system, info.external_attr, info.extra), ((1980, 1, 1, 0, 0, 0), 0, 0o644 << 16, b""), info.filename)
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED, info.filename)   # 압축하면 만든 PC의 zlib에 따라 바이트가 달라진다
        self.assertEqual(hashlib.sha256(one).hexdigest(), "f03d7310e64d6cb9c5b5cf3f6cc29e973d0fb21016452f41d6649bb706c9aabd")   # 어느 PC, 어느 Python에서 만들어도 이 값이다

    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "git 저장소에서만 본다")
    def test_the_bundle_built_from_this_repository_installs_with_the_installer_inside_it(self):
        made = make_release.build(self.tmp / "dist", dirty=True)
        self.assertEqual([p.name for p in made], [make_release.NAME, make_release.NAME + ".sha256", "get.ps1"])
        data = made[0].read_bytes()
        self.assertEqual(made[1].read_text(encoding="ascii"), f"{hashlib.sha256(data).hexdigest()}  {make_release.NAME}\n")
        self.assertEqual(made[2].read_bytes(), (ROOT / "get.ps1").read_bytes())
        self.assertEqual(make_release.build(self.tmp / "again", dirty=True)[0].read_bytes(), data)
        with zipfile.ZipFile(made[0]) as z:
            names = z.namelist()
            z.extractall(self.tmp / "bundle")
        self.assertEqual(sorted(install.names(self.tmp / "bundle" / "MANIFEST")), sorted(n for n in names if n != "MANIFEST"))
        for name in ("VERSION", "scribe/cli.py", "scribe/app/static/app.js", "tools/win/install.py", "tools/win/uninstall.py", "tools/win/pins.json", "shell/win/scribe_shell.pyw",
                     "recorder/win/scribe_record.py", "requirements-win.txt", "scribe.cmd", "transcribe.cmd", "record.cmd", "uninstall.cmd", "get.ps1", "docs/install.md",
                     "docs/install.ko.md", "LICENSE", "README.md", "THIRD-PARTY-NOTICES.md"):
            self.assertIn(name, names)
        self.assertFalse([n for n in names if n.startswith(("tests/", "shell/mac/", "recorder/mac/", ".git")) or n.endswith(".sh")])
        install.check_bundle(self.tmp / "bundle")   # 설치가 묶음으로 알아본다

    @unittest.skipUnless(shutil.which("git"), "git이 있어야 본다")
    def test_committed_files_come_out_with_the_line_ends_the_repository_asks_for(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        (repo / ".gitattributes").write_bytes(b"* text=auto eol=lf\n*.cmd text eol=crlf\n")
        (repo / "run.cmd").write_bytes(b"@echo off\necho hi\n")
        (repo / "a.py").write_bytes(b"x = 1\n")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            subprocess.run([*git, *args], cwd=str(repo), check=True, capture_output=True)
        got = make_release.committed(["run.cmd", "a.py"], root=repo)
        self.assertEqual(got, {"run.cmd": b"@echo off\r\necho hi\r\n", "a.py": b"x = 1\n"})
        (repo / "a.py").write_bytes(b"x = 2\n")
        with self.assertRaises(SystemExit):   # 커밋하지 않은 것이 있으면 만들지 않는다
            make_release.build(self.tmp / "out", root=repo)


class GetScriptTextTest(unittest.TestCase):
    TEXT = (ROOT / "get.ps1").read_bytes()

    def test_it_is_plain_ascii_with_unix_line_ends(self):
        self.TEXT.decode("ascii")
        self.assertNotIn(b"\r", self.TEXT)

    def test_every_message_it_shows_is_in_the_table_and_is_korean(self):
        import re
        text = self.TEXT.decode("ascii")
        table = json.loads(text.split("ConvertFrom-Json @'\n", 1)[1].split("\n'@", 1)[0])
        used = set(re.findall(r"\$T\.([a-z]+)", text))
        self.assertEqual(used, set(table))
        for key, said in table.items():
            self.assertTrue(any("가" <= ch <= "힣" for ch in said), key)

    def test_it_leaves_the_pcs_settings_alone(self):
        text = self.TEXT.decode("ascii").lower()
        for banned in ("executionpolicy", "unblock-file", "hkcu:", "hklm:", "setx", "setenvironmentvariable", "runas", "set-mppreference", "zone.identifier",
                       "get-command python", "where.exe", "py.exe", "windowsapps"):
            self.assertNotIn(banned, text.split("function install-meetingscribe", 1)[1], banned)
        self.assertNotIn("\nexit", text)   # 붙여 넣은 PowerShell 창을 닫지 않는다


STUB = """import json, os, sys
from pathlib import Path
args = sys.argv[1:]
there = Path(args[args.index("--dir") + 1])
Path(there, "handed.json").write_text(json.dumps({"argv": args, "flags": [sys.flags.isolated, sys.flags.utf8_mode],
    "bundle": sorted(os.listdir(args[args.index("--from") + 1]))}), encoding="utf-8")
print("설치 본체가 돌았습니다")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
"""


@unittest.skipUnless(WINDOWS, "진짜 PowerShell로 get.ps1을 돌린다")
class GetScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.name = f"scribe-get-test-{os.getpid()}"
        files = {"VERSION": b"9.9.9\n", "scribe/cli.py": b"# cli\n", "tools/win/install.py": STUB.encode("utf-8"), "tools/win/pins.json": (ROOT / "tools" / "win" / "pins.json").read_bytes()}
        self.zip = self.tmp / "dl" / make_release.NAME
        self.zip.parent.mkdir()
        self.zip.write_bytes(make_release.pack(files))
        (self.tmp / "dl" / (make_release.NAME + ".sha256")).write_text(f"{hashlib.sha256(self.zip.read_bytes()).hexdigest()}  {make_release.NAME}\n", encoding="ascii")
        self.env = support.env(self.tmp, SCRIBE_PACKAGE=self.zip, SCRIBE_PYTHON=sys.executable, SCRIBE_SHELL_NAME=self.name, GET=ROOT / "get.ps1", PYTHONDONTWRITEBYTECODE="1")
        for key in ("SCRIBE_DIR", "SCRIBE_ARGS", "SCRIBE_FROM_APP", "SCRIBE_BASE_URL", "SCRIBE_PYTHON_PACKAGE"):
            self.env.pop(key, None)
        self.dst = self.tmp / "local" / "local-meeting-scribe"

    def get(self):
        command = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; iex (Get-Content -Raw -LiteralPath $env:GET); exit $LASTEXITCODE"
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env, cwd=str(self.tmp), timeout=120)
        return done.returncode, done.stdout + done.stderr

    def handed(self, folder=None):
        return json.loads(((folder or self.dst) / "handed.json").read_text(encoding="utf-8"))

    def test_it_unpacks_into_the_default_folder_and_hands_over_to_the_installer(self):
        self.env["SCRIBE_ARGS"] = "--no-models  --open"
        code, said = self.get()
        self.assertEqual(code, 0, said)
        got = self.handed()
        self.assertEqual(got["argv"], ["--from", str(self.dst / ".incoming" / "bundle"), "--dir", str(self.dst), "--no-models", "--open"])
        self.assertEqual(got["flags"], [1, 1])   # PC의 파이썬 설정에서 떨어져(-I), UTF-8로
        self.assertEqual(got["bundle"], ["MANIFEST", "VERSION", "scribe", "tools"])
        self.assertIn("설치 본체가 돌았습니다", said)
        self.assertFalse((self.dst / ".incoming").exists())   # 받은 것을 남기지 않는다
        self.assertFalse((self.dst / ".tools").exists())   # SCRIBE_PYTHON이 있으면 Python을 받지 않는다

    def test_the_installers_exit_code_comes_back(self):
        self.env["STUB_EXIT"] = "3"
        code, said = self.get()
        self.assertEqual(code, 3, said)
        self.assertIn("설치가 끝나지 않았습니다", said)
        self.assertFalse((self.dst / ".incoming").exists())

    def test_a_damaged_download_installs_nothing(self):
        self.zip.write_bytes(self.zip.read_bytes() + b"x")
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("체크섬이 맞지 않습니다", said)
        self.assertFalse((self.dst / "handed.json").exists())
        self.assertFalse((self.dst / ".incoming").exists())

    def test_a_download_that_is_not_there_is_named(self):
        self.env["SCRIBE_PACKAGE"] = str(self.tmp / "dl" / "nothing.zip")
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("내려받지 못했습니다", said)
        self.assertIn("nothing.zip", said)

    def test_what_is_not_the_bundle_is_refused(self):
        self.zip.write_bytes(make_release.pack({"readme.txt": b"hello"}))
        (self.tmp / "dl" / (make_release.NAME + ".sha256")).write_text(hashlib.sha256(self.zip.read_bytes()).hexdigest() + "\n", encoding="ascii")
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("설치 파일이 아닙니다", said)

    def test_the_folder_can_be_chosen_and_running_it_again_updates(self):
        there = self.tmp / "my programs" / "scribe"
        self.env["SCRIBE_DIR"] = str(there)
        self.assertEqual(self.get()[0], 0)
        self.assertEqual(self.handed(there)["argv"][3], str(there))
        self.assertFalse(self.dst.exists())
        for name in ("VERSION", "scribe/cli.py"):   # 깔린 프로그램처럼
            (there / name).parent.mkdir(parents=True, exist_ok=True)
            (there / name).write_text("x", encoding="utf-8")
        (there / "handed.json").unlink()
        self.assertEqual(self.get()[0], 0)
        self.assertTrue((there / "handed.json").is_file())

    def test_a_folder_with_something_else_in_it_and_a_git_checkout_are_refused(self):
        self.dst.mkdir(parents=True)
        (self.dst / "thesis.docx").write_text("mine", encoding="utf-8")
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("다른 파일이 들어 있는 폴더", said)
        self.assertEqual([p.name for p in self.dst.iterdir()], ["thesis.docx"])
        (self.dst / "thesis.docx").unlink()
        (self.dst / ".git").mkdir()
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("git pull", said)
        self.assertEqual([p.name for p in self.dst.iterdir()], [".git"])

    def test_it_does_not_update_under_a_running_app(self):
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        mutex = k.CreateMutexW(None, False, f"Local\\{self.name}-shell")
        self.addCleanup(lambda: k.CloseHandle(ctypes.c_void_p(mutex)))
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("앱이 켜져 있습니다", said)
        self.assertFalse(self.dst.exists())

    def test_a_python_download_that_is_not_the_pinned_one_is_not_used(self):
        del self.env["SCRIBE_PYTHON"]
        fake = self.tmp / "dl" / "python.nupkg"
        fake.write_bytes(make_release.pack({"tools/python.exe": b"MZ not python"}))
        self.env["SCRIBE_PYTHON_PACKAGE"] = str(fake)
        code, said = self.get()
        self.assertEqual(code, 1, said)
        self.assertIn("체크섬이 맞지 않습니다", said)
        self.assertFalse((self.dst / ".tools").exists())
        self.assertFalse((self.dst / "handed.json").exists())
        self.assertFalse((self.dst / ".incoming").exists())


@unittest.skipUnless(WINDOWS, "진짜 PowerShell로 get.ps1을 돌린다")
class LatestVersionTest(unittest.TestCase):
    """SCRIBE_LATEST=1: 릴리스의 최신 판 번호만 알린다. 앱의 업데이트 창이 받기 전에 묻는다 (get.sh --latest와 같은 답)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = support.env(self.tmp, SCRIBE_LATEST="1", SCRIBE_SHELL_NAME=f"scribe-latest-test-{os.getpid()}", GET=ROOT / "get.ps1")
        for key in ("SCRIBE_DIR", "SCRIBE_ARGS", "SCRIBE_FROM_APP", "SCRIBE_BASE_URL", "SCRIBE_PACKAGE", "SCRIBE_PYTHON", "SCRIBE_PYTHON_PACKAGE"):
            self.env.pop(key, None)

    def releases(self, status, location=None, then=None):
        """GitHub의 releases/latest처럼 머리만 답하는 작은 서버 → (릴리스 주소, 받은 것들). location이 /로 시작하면 이 서버의 다른 길이고, then은 그다음 길들이다"""
        import http.server
        import threading
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                seen.append((self.command, self.path))
                first = self.path == "/o/r/releases/latest"
                to = location if first else (then or {}).get(self.path)
                self.send_response(status if first else 302 if to else 200)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()
            do_GET = do_HEAD

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/o/r/releases", seen

    def latest(self, **env):
        command = "iex (Get-Content -Raw -LiteralPath $env:GET); exit $LASTEXITCODE"
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**self.env, **{k: str(v) for k, v in env.items()}}, cwd=str(self.tmp), timeout=60)
        self.assertEqual(done.stderr, "")
        return done.returncode, done.stdout.strip()

    def test_it_reads_the_version_from_where_the_latest_release_points_and_installs_nothing(self):
        url, seen = self.releases(302, "https://github.com/o/r/releases/tag/v0.10.2")
        self.assertEqual(self.latest(SCRIBE_RELEASES=url), (0, "0.10.2"))
        self.assertEqual(seen, [("HEAD", "/o/r/releases/latest")])   # 머리만 묻고, 넘겨주는 곳으로 따라가지 않는다
        self.assertFalse((self.tmp / "local" / "local-meeting-scribe").exists())

    def test_it_follows_a_repository_that_was_renamed(self):
        """저장소의 이름을 바꾸면 GitHub는 새 이름의 releases/latest로 먼저 넘긴다. 이미 깔린 앱은 옛 이름을 묻는다"""
        for new in ("/o/new/releases/latest", "latest?new", None):
            with self.subTest(new=new):
                url, seen = self.releases(301, new or "/o/r/releases/latest", then={"/o/new/releases/latest": "https://github.com/o/new/releases/tag/v0.10.3",
                                                                                    "/o/r/releases/latest?new": "/o/new/releases/latest"})
                self.assertEqual(self.latest(SCRIBE_RELEASES=url), (0, "0.10.3") if new else (1, ""))
                self.assertLessEqual(len(seen), 5)   # 제자리를 도는 주소에서는 그만둔다
                self.assertEqual({command for command, _ in seen}, {"HEAD"})

    def test_it_says_nothing_when_the_releases_cannot_be_read(self):
        for status, location in ((404, None), (200, None), (302, "/o/r/releases"), (302, "/login?to=/tag/v1.2.3/x"),
                                 (302, "https://github.com/o/r/releases/tag/vnext"), (302, "https://github.com/o/r/releases/tag/v1..2")):
            with self.subTest(status=status, location=location):
                self.assertEqual(self.latest(SCRIBE_RELEASES=self.releases(status, location)[0]), (1, ""))
        self.assertEqual(self.latest(SCRIBE_RELEASES="http://127.0.0.1:9/nothing"), (1, ""))   # 닿지 않는다

    def test_a_package_on_this_pc_tells_its_own_version(self):
        away = "http://127.0.0.1:9/nothing"
        package = self.tmp / "묶음 1.zip"
        package.write_bytes(make_release.pack({"VERSION": b"0.9.1\n", "scribe/cli.py": b"# cli\n"}))
        self.assertEqual(self.latest(SCRIBE_PACKAGE=package, SCRIBE_RELEASES=away), (0, "0.9.1"))
        package.write_bytes(make_release.pack({"readme.txt": b"hello"}))
        self.assertEqual(self.latest(SCRIBE_PACKAGE=package, SCRIBE_RELEASES=away), (1, ""))   # VERSION이 없는 묶음
        self.assertEqual(self.latest(SCRIBE_PACKAGE=self.tmp / "nothing.zip", SCRIBE_RELEASES=away), (1, ""))

    def test_a_bundle_fetched_from_elsewhere_has_no_known_version(self):
        url, seen = self.releases(302, "https://github.com/o/r/releases/tag/v9.9.9")
        self.assertEqual(self.latest(SCRIBE_BASE_URL="http://127.0.0.1:9/mirror", SCRIBE_RELEASES=url), (1, ""))
        self.assertEqual(seen, [])


@unittest.skipUnless(WINDOWS, "Windows의 것(PowerShell, NTFS의 표시)으로 본다")
class RealWindowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, support.env(self.tmp), clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.dst = bundle(self.tmp / "program")

    def test_a_real_shortcut_is_made_kept_and_not_written_over_another_programs(self):
        link = self.tmp / "menu" / "Meeting Scribe.lnk"
        self.assertEqual(install.shortcut(self.dst, link), "made")
        self.assertTrue(link.is_file())
        self.assertEqual(install.shortcut(self.dst, link), "same")
        self.assertEqual(self.app_id(link), install.APP_ID)
        moved = bundle(self.tmp / "moved")
        self.assertEqual(install.shortcut(moved, link), "made")   # 이 프로그램의 것이면 새 자리로 고친다
        other = self.tmp / "menu" / "Other.lnk"
        script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L); $s.TargetPath = $env:SystemRoot + '\\notepad.exe'; $s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, env={**os.environ, "L": str(other)}, cwd=str(self.tmp))
        before = other.read_bytes()
        other.replace(link)
        self.assertEqual(install.shortcut(self.dst, link), "other")
        self.assertEqual(link.read_bytes(), before)

    def app_id(self, link):
        """바로 가기에 적힌 앱 이름. 적을 때와 다른 길(탐색기의 속성)로 읽는다"""
        script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                  "$f = (New-Object -ComObject Shell.Application).NameSpace((Split-Path -Parent $env:L)).ParseName((Split-Path -Leaf $env:L)); "
                  "[string]$f.ExtendedProperty('System.AppUserModel.ID')")
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "L": str(link)}, cwd=str(self.tmp))
        return done.stdout.strip()

    def test_a_shortcut_made_by_an_older_version_gets_the_name_of_the_app(self):
        link = self.tmp / "메뉴" / "Meeting Scribe.lnk"
        with mock.patch.object(install, "name_shortcut"):
            self.assertEqual(install.shortcut(self.dst, link), "made")
        self.assertEqual(self.app_id(link), "")
        self.assertEqual(install.shortcut(self.dst, link), "same")
        self.assertEqual(self.app_id(link), install.APP_ID)
        before = link.read_bytes()
        self.assertEqual(install.shortcut(self.dst, link), "same")
        self.assertEqual(link.read_bytes(), before)   # 이미 적혀 있으면 건드리지 않는다

    def written(self, link):
        """바로 가기에 적힌 (여는 것, 인자). 적을 때와 다른 길(탐색기의 속성)로 읽는다"""
        script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                  "$f = (New-Object -ComObject Shell.Application).NameSpace((Split-Path -Parent $env:L)).ParseName((Split-Path -Leaf $env:L)); "
                  "'System.Link.TargetParsingPath', 'System.Link.Arguments' | ForEach-Object { [string]$f.ExtendedProperty($_) }")
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "L": str(link)}, cwd=str(self.tmp))
        return tuple(done.stdout.splitlines())

    def test_folders_may_be_named_in_any_language_whatever_the_language_of_windows(self):
        """WScript.Shell은 Windows의 코드 페이지에 없는 글자를 적지 못했다(일본어 Windows의 한글 사용자 이름). 이름 셋을 다 가진 코드 페이지는 없다"""
        for name in ("한국어 폴더", "日本語のフォルダ", "José Ørsted"):
            with self.subTest(name):
                folder, link = bundle(self.tmp / name / "program"), self.tmp / name / "menu" / "Meeting Scribe.lnk"
                self.assertEqual(install.shortcut(folder, link), "made")
                self.assertEqual(self.written(link), (str(install.venv_python(folder, window=True)), f'"{install.shell_script(folder)}"'))
                self.assertEqual(self.app_id(link), install.APP_ID)
                self.assertEqual(install.shortcut(folder, link), "same")

    def test_the_environment_is_not_made_again_whatever_the_folder_is_called(self):
        """pip은 제 경로를 찍는다. 코드 페이지에 없는 글자가 들면 죽어서, 업데이트마다 환경을 새로 만들고 패키지를 다시 받았다"""
        folder = bundle(self.tmp / "한국어 日本語 José" / "program")   # 셋을 다 가진 코드 페이지는 없다
        self.assertTrue(install.make_venv(folder))
        self.assertFalse(install.make_venv(folder))

    def test_a_shortcut_written_by_wscript_is_kept_as_it_is(self):
        """0.4.6까지는 WScript.Shell로 적었다. 업데이트가 그것을 다른 것으로 보고 다시 쓰지 않는다"""
        link = self.tmp / "menu" / "Meeting Scribe.lnk"
        link.parent.mkdir()
        script = "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L); $s.TargetPath = $env:T; $s.Arguments = $env:A; $s.Save()"
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, cwd=str(self.tmp),
                       env={**os.environ, "L": str(link), "T": str(install.venv_python(self.dst, window=True)), "A": f'"{install.shell_script(self.dst)}"'})
        install.name_shortcut(link)
        before = link.read_bytes()
        self.assertEqual(install.shortcut(self.dst, link), "same")
        self.assertEqual(link.read_bytes(), before)

    def test_a_broken_file_in_its_place_is_not_written_over_but_an_empty_one_is(self):
        link = self.tmp / "menu" / "Meeting Scribe.lnk"
        link.parent.mkdir()
        link.write_text("not a shortcut", encoding="utf-8")
        self.assertEqual(install.shortcut(self.dst, link), "other")
        self.assertEqual(link.read_text(encoding="utf-8"), "not a shortcut")
        link.write_bytes(b"")   # 만들다 끊긴 것
        self.assertEqual(install.shortcut(self.dst, link), "made")

    def test_a_shortcut_that_could_not_be_made_leaves_no_file(self):
        link = self.tmp / "menu" / "Meeting Scribe.lnk"
        done = install.powershell(install.SHORTCUT, self.tmp, SCRIBE_LNK=link, SCRIBE_LNK_TARGET="C:\\" + "x" * 300,   # 너무 긴 경로는 적지 못한다
                                  SCRIBE_LNK_ARGS="a", SCRIBE_LNK_DIR=self.tmp, SCRIBE_LNK_ICON="i")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertFalse(link.exists())

    def test_a_file_that_is_not_a_shortcut_is_left_alone(self):
        fake = self.tmp / "fake.lnk"
        fake.write_text("not a shortcut", encoding="utf-8")
        self.assertFalse(install.name_shortcut(fake))
        self.assertFalse(install.name_shortcut(self.tmp / "none.lnk"))
        self.assertEqual(fake.read_text(encoding="utf-8"), "not a shortcut")
        self.assertFalse((self.tmp / "none.lnk").exists())

    def put_uninstaller(self):
        names = ("uninstall.cmd", "tools/win/uninstall.py", "tools/win/install.py")
        for name in names:
            (self.dst / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.dst / name)
        (self.dst / "MANIFEST").write_text("\n".join(sorted({*FILES, *names})) + "\n", encoding="utf-8")

    def test_the_batch_file_leaves_what_the_user_put_there_whatever_the_folder_is_called(self):
        for name in ("plain", "프로그램 (x86) & 회의"):
            with self.subTest(name):
                self.dst = bundle(self.tmp / name)
                self.put_uninstaller()
                for f in (".venv/lib/x.py", ".tools/python/x.dll", "recordings/주간 회의.mp4"):
                    (self.dst / f).parent.mkdir(parents=True)
                    (self.dst / f).write_text("x", encoding="utf-8")
                env = {**os.environ, "SCRIBE_PYTHON": sys.executable, "SCRIBE_SHELL_NAME": "scribe-uninstall-test"}
                done = subprocess.run(f'cmd /s /c ""{self.dst / "uninstall.cmd"}" --yes"', capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp))
                self.assertEqual((done.returncode, done.stderr), (0, ""))   # 비지 않은 폴더를 두는 것은 실패가 아니다
                self.assertIn("직접 넣은 파일이 있어 폴더를 남겼습니다", done.stdout)
                self.assertEqual([p.relative_to(self.dst).as_posix() for p in self.dst.rglob("*") if p.is_file()], ["recordings/주간 회의.mp4"])

    def test_the_batch_file_removes_the_program_it_sits_in(self):
        self.put_uninstaller()
        config = self.tmp / "cfg" / install.APP
        config.mkdir(parents=True)
        (config / "machine.toml").write_text("[data]\n", encoding="utf-8")
        (config / "install.json").write_text(json.dumps({"dir": str(self.dst), "shortcuts": []}), encoding="utf-8")
        env = {**os.environ, "SCRIBE_PYTHON": sys.executable, "SCRIBE_SHELL_NAME": "scribe-uninstall-test", "PYTHONDONTWRITEBYTECODE": "1"}
        asked = subprocess.run(["cmd", "/c", str(self.dst / "uninstall.cmd")], input="n\n", capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp))
        self.assertEqual(asked.returncode, 1, asked.stdout + asked.stderr)
        self.assertIn("지우지 않았습니다", asked.stdout)
        self.assertTrue((self.dst / "VERSION").is_file())
        done = subprocess.run(["cmd", "/c", str(self.dst / "uninstall.cmd"), "--yes"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.dst))   # 더블클릭하면 그 폴더에서 돈다
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertFalse(self.dst.exists())
        self.assertFalse((config / "install.json").exists())
        self.assertTrue((config / "machine.toml").is_file())

    def test_a_file_marked_as_from_the_web_is_told_apart_and_stays_marked(self):
        plain, got = self.tmp / "plain.cmd", self.tmp / "got.cmd"
        for f in (plain, got):
            f.write_text("@echo off\r\n", encoding="utf-8")
        with open(str(got) + ":Zone.Identifier", "w", encoding="ascii") as mark:
            mark.write("[ZoneTransfer]\nZoneId=3\n")
        self.assertEqual((install.marked(plain), install.marked(got)), (False, True))
        self.assertTrue(install.marked(got))   # 보기만 한다


if __name__ == "__main__":
    unittest.main()
