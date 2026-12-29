"""Windows 껍데기 앱(shell/win/)의 테스트.

앞쪽은 어느 OS에서나 돈다: 주소 줄, 창을 띄울 수 있는지의 판단, PowerShell에 넘기는 글자, 아이콘과 DLL 받기.
뒤쪽(RealShellTest)은 Windows에서 WebView2 런타임과 DLL이 있을 때만 돈다. 창은 화면 밖에 띄우고 임시 홈과 가짜 녹화 도구를 쓴다.
"""
import ctypes
import hashlib
import importlib.machinery
import importlib.util
import io
import shutil
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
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
import make_icon  # noqa: E402
import support  # noqa: E402
from test_app_recording import FAKE  # noqa: E402

SHELL = ROOT / "shell" / "win" / "scribe_shell.pyw"
loader = importlib.machinery.SourceFileLoader("scribe_shell", str(SHELL))
spec = importlib.util.spec_from_loader("scribe_shell", loader)
shell = importlib.util.module_from_spec(spec)
loader.exec_module(shell)

GOOD = {"powershell": True, "policy": False, "runtime": "159.0.4402.55", "dlls": True, "marked": False}


class AddressTest(unittest.TestCase):
    def test_the_address_is_read_from_the_line_the_server_prints(self):
        self.assertEqual(shell.address("[앱] http://127.0.0.1:51234/?key=aB3_x-9\n"), "http://127.0.0.1:51234/?key=aB3_x-9")

    def test_other_lines_are_not_an_address(self):
        for line in ("", "  이 PC 안에서만 열립니다. 끝내려면 Ctrl-C", "[앱] 앱이 띄운 Ollama 서버를 껐습니다."):
            self.assertIsNone(shell.address(line), line)

    def test_an_address_of_another_shape_is_refused(self):
        """주소는 PowerShell에 넘기는 글자에 끼워 넣는다. 꼴이 다르면 쓰지 않는다."""
        for line in ("[앱] http://example.com/?key=abc", "[앱] http://127.0.0.1:80/?key=a'; calc; '", "[앱] https://127.0.0.1:80/?key=abc",
                     "[앱] http://127.0.0.1:80/?key=abc&x=1", "[앱] http://127.0.0.1:80/?key="):
            self.assertIsNone(shell.address(line), line)


class ModeTest(unittest.TestCase):
    def test_everything_in_place_means_a_window(self):
        self.assertEqual(shell.mode(GOOD), "window")

    def test_without_the_runtime_or_the_libraries_it_is_a_tray_icon_and_the_browser(self):
        for change in ({"runtime": None}, {"dlls": False}, {"marked": True}):
            self.assertEqual(shell.mode({**GOOD, **change}), "tray", change)
            self.assertTrue(shell.why({**GOOD, **change}), change)

    def test_without_powershell_it_is_the_console_as_before(self):
        self.assertEqual(shell.mode({**GOOD, "powershell": False}), "console")

    def test_a_policy_set_by_an_administrator_is_not_worked_around(self):
        self.assertEqual(shell.mode({**GOOD, "policy": True}), "console")

    def test_which_policy_values_mean_scripts_are_blocked(self):
        for values in ([{"EnableScripts": 0}], [{}, {"EnableScripts": 1, "ExecutionPolicy": "AllSigned"}], [{"ExecutionPolicy": "restricted"}]):
            self.assertTrue(shell.policy_blocks(values), values)
        for values in ([], [{}, {}], [{"EnableScripts": 1, "ExecutionPolicy": "RemoteSigned"}], [{"ExecutionPolicy": "Unrestricted"}]):
            self.assertFalse(shell.policy_blocks(values), values)

    def test_the_runtime_version_is_the_first_real_one(self):
        self.assertEqual(shell.runtime_version([None, "", "0.0.0.0", "159.0.4402.55", "150.0.1.1"]), "159.0.4402.55")
        self.assertIsNone(shell.runtime_version([None, "0.0.0.0"]))


class HandOverTest(unittest.TestCase):
    URL = "http://127.0.0.1:51234/?key=abc"

    def test_the_script_is_handed_over_as_text_with_the_address_first(self):
        text = shell.script_text(self.URL, "Say 'hi'\n")
        self.assertEqual(text.splitlines()[0], "$ScribeUrl = 'http://127.0.0.1:51234/?key=abc'")
        self.assertTrue(text.endswith("Say 'hi'\n"))
        text.encode("ascii")

    def test_a_bad_address_or_a_script_that_is_not_ascii_is_refused(self):
        with self.assertRaises(ValueError):
            shell.script_text("http://127.0.0.1:1/?key=a'b", "x")
        with self.assertRaises(ValueError):
            shell.script_text(self.URL, "# 한글")

    def test_powershell_is_started_without_a_script_file_or_a_policy_switch(self):
        argv = shell.powershell_command(Path("powershell.exe"))
        self.assertEqual(argv[1:], ["-NoProfile", "-NonInteractive", "-Command", "iex ([Console]::In.ReadToEnd())"])

    def test_lines_from_the_window_are_read_as_events(self):
        self.assertEqual(shell.event("@shell ready\n"), ("ready", ""))
        self.assertEqual(shell.event('@shell probe {"a": 1}\r\n'), ("probe", '{"a": 1}'))
        self.assertIsNone(shell.event("something else"))

    def test_the_words_for_the_window_are_all_there(self):
        words = shell.texts()
        for name in ("title", "open", "browser", "start", "stop", "quit", "hidden", "recording", "updateTitle", "updateChecking", "updateNewer", "updateNewerOnly",
                     "updateCurrent", "updateAgain", "updateUnknown", "updateHave", "updateIntro", "updateNote", "updateBusy", "updateStart", "updatePage", "reinstall",
                     "close", "cancel"):
            self.assertTrue(words[name], name)
        json.dumps(words)
        import re
        used = set(re.findall(r"\$T\.([A-Za-z]+)", (ROOT / "shell" / "win" / "shell.ps1").read_text(encoding="ascii")))
        self.assertEqual(used, set(words))   # 창이 쓰는 글과 주는 글이 같다

    def test_the_script_is_plain_text_that_changes_no_setting_and_compiles_nothing(self):
        source = (ROOT / "shell" / "win" / "shell.ps1").read_text(encoding="utf-8")
        source.encode("ascii")
        for banned in ("-TypeDefinition", "-MemberDefinition", "Set-ExecutionPolicy", "-ExecutionPolicy", "Invoke-WebRequest", "Invoke-RestMethod",
                       "Start-BitsTransfer", "Net.WebClient", "Unblock-File", "Zone.Identifier", "Set-ItemProperty", "New-ItemProperty"):
            self.assertNotIn(banned.lower(), source.lower(), banned)
        self.assertIn("messageHandlers", source)   # 화면이 Mac과 같은 통로로 말하게 끼워 넣는다

    def test_the_window_and_the_shortcut_carry_the_same_name(self):
        self.assertEqual(install.APP_ID, shell.APP_ID)   # 다르면 고정한 아이콘과 켜진 앱이 작업 표시줄에서 따로 논다
        self.assertRegex(shell.APP_ID, r"^[A-Za-z0-9.-]{1,128}$")

    def test_the_shell_itself_does_not_name_a_policy_switch_either(self):
        self.assertNotIn("-ExecutionPolicy", SHELL.read_text(encoding="utf-8"))


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_only_an_installed_program_updates_itself(self):
        self.assertFalse(shell.can_update(self.tmp))
        (self.tmp / "get.ps1").write_text("# get", encoding="ascii")
        self.assertTrue(shell.can_update(self.tmp))
        (self.tmp / ".git").mkdir()
        self.assertFalse(shell.can_update(self.tmp))   # 저장소에서는 git pull

    def test_the_installed_fetch_script_is_handed_over_as_text_in_a_console_the_user_can_read(self):
        folder = self.tmp / "it's here"
        command = shell.update_command("powershell.exe", folder)
        self.assertEqual(command[:3], ["powershell.exe", "-NoProfile", "-Command"])
        self.assertIn("iex (Get-Content -Raw -LiteralPath '" + str(folder / "get.ps1").replace("'", "''") + "')", command[3])
        self.assertIn("Read-Host", command[3])   # 결과를 읽을 수 있게 창이 남는다
        self.assertFalse([part for part in command if part.lower() in ("-file", "-executionpolicy", "-noninteractive", "-windowstyle")])

    def test_the_window_is_told_where_to_ask_for_the_latest_version_and_which_one_is_here(self):
        (self.tmp / "get.ps1").write_text("# get", encoding="ascii")
        (self.tmp / "VERSION").write_text("0.4.1\n", encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRIBE_RELEASES", None)
            facts = shell.update_facts(self.tmp)
        self.assertEqual(facts, {"SCRIBE_SHELL_UPDATE": str(self.tmp / "get.ps1"), "SCRIBE_SHELL_VERSION": "0.4.1", "SCRIBE_SHELL_PAGE": shell.RELEASES + "/latest"})
        (self.tmp / "VERSION").unlink()
        self.assertEqual(shell.update_facts(self.tmp)["SCRIBE_SHELL_VERSION"], "")   # 읽지 못하면 비운다: 새 판이 있는 것으로 본다
        (self.tmp / ".git").mkdir()
        self.assertEqual(shell.update_facts(self.tmp), {"SCRIBE_SHELL_UPDATE": "", "SCRIBE_SHELL_VERSION": "", "SCRIBE_SHELL_PAGE": ""})   # 저장소: 묻지 않는다

    def test_the_page_opened_by_hand_is_where_the_fetch_script_looks(self):
        self.assertIn("'" + shell.RELEASES + "'", (ROOT / "get.ps1").read_text(encoding="ascii"))
        (self.tmp / "get.ps1").write_text("# get", encoding="ascii")
        with mock.patch.dict(os.environ, {"SCRIBE_RELEASES": "http://127.0.0.1:9/none/"}):
            self.assertEqual(shell.update_facts(self.tmp)["SCRIBE_SHELL_PAGE"], "http://127.0.0.1:9/none/latest")

    def test_the_fetch_script_is_told_the_app_asked_where_to_install_and_to_open_it_again(self):
        env = shell.update_env(self.tmp, {"KEEP": "1"})
        self.assertEqual(env, {"KEEP": "1", "SCRIBE_FROM_APP": "1", "SCRIBE_DIR": str(self.tmp), "SCRIBE_ARGS": "--open --no-models"})

    def test_the_update_does_not_inherit_the_module_folders_of_powershell_7(self):
        # PowerShell 7에서 설치하면 그 창의 PSModulePath가 앱에 남는다. 그대로 넘기면 5.1이 Get-FileHash를 찾지 못해 업데이트가 멈춘다
        for name in ("PSModulePath", "PSMODULEPATH"):
            self.assertNotIn(name, shell.update_env(self.tmp, {name: "C:\\7\\Modules"}))


class IconTest(unittest.TestCase):
    def test_the_icon_in_the_repository_is_the_one_made_from_the_mac_icon(self):
        self.assertEqual(make_icon.TARGET.read_bytes(), make_icon.ico(make_icon.SOURCE.read_bytes()))

    def test_the_icon_holds_png_pictures_of_several_sizes(self):
        data = make_icon.TARGET.read_bytes()
        reserved, kind, count = (int.from_bytes(data[i:i + 2], "little") for i in (0, 2, 4))
        self.assertEqual((reserved, kind), (0, 1))
        self.assertGreaterEqual(count, 3)
        for n in range(count):
            size, at = (int.from_bytes(data[6 + 16 * n + i:6 + 16 * n + i + 4], "little") for i in (8, 12))
            self.assertEqual(data[at:at + 8], make_icon.PNG)
            self.assertLessEqual(at + size, len(data))

    def test_something_that_is_not_an_icon_file_is_refused(self):
        with self.assertRaises(ValueError):
            make_icon.ico(b"nope" + bytes(20))


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "webview2"
        pack = io.BytesIO()
        with zipfile.ZipFile(pack, "w") as z:
            for inside in (*fetch_webview2.DLLS.values(), *fetch_webview2.NOTES.values(), "lib/net462/Microsoft.Web.WebView2.Wpf.dll", "build/x.targets"):
                z.writestr(inside, "content of " + inside)
        self.data = pack.getvalue()
        self.sha = hashlib.sha256(self.data).hexdigest()

    def test_only_the_files_the_shell_uses_are_taken_out(self):
        got = fetch_webview2.unpack(self.data, self.sha, self.dir)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), got)
        self.assertEqual(set(got), {*fetch_webview2.DLLS, *fetch_webview2.NOTES})
        self.assertTrue(fetch_webview2.present(self.dir))

    def test_a_download_that_is_not_the_pinned_one_leaves_nothing(self):
        with self.assertRaises(ValueError):
            fetch_webview2.unpack(self.data + b"x", self.sha, self.dir)
        self.assertFalse(self.dir.exists())
        self.assertFalse(fetch_webview2.present(self.dir))

    def test_it_asks_nuget_for_the_pinned_version(self):
        asked = []
        with self.assertRaises(ValueError):   # 가짜 묶음의 해시는 고정해 둔 것과 다르다
            fetch_webview2.fetch(self.dir, read=lambda url: asked.append(url) or self.data)
        version = fetch_webview2.pin()["version"]
        self.assertEqual(asked, [f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{version}/microsoft.web.webview2.{version}.nupkg"])
        self.assertEqual(len(fetch_webview2.pin()["sha256"]), 64)


SIGNED = "CN=Microsoft Corporation, O=Microsoft Corporation"


class SignatureTest(unittest.TestCase):
    """서명 확인의 세 답: 맞다(True), 나쁘다(False), 확인하지 못했다(None). 못 한 것을 나쁘다고 하면 설치가 멀쩡한 파일을 지운다"""

    def ask(self, *answers, env=None):
        said = "".join(f"{name}|{answer}\r\n" for name, answer in zip(fetch_webview2.DLLS, answers))
        with mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(fetch_webview2.subprocess, "run", return_value=mock.Mock(stdout=said.encode("utf-8"))) as run:
            got = fetch_webview2.signed(Path("somewhere"))
        self.given = run.call_args.kwargs["env"]
        return got

    def test_all_three_from_microsoft_are_right(self):
        self.assertIs(self.ask(*["Valid|" + SIGNED] * 3), True)

    def test_a_changed_or_a_foreign_file_is_wrong(self):
        self.assertIs(self.ask("Valid|" + SIGNED, "HashMismatch|" + SIGNED, "Valid|" + SIGNED), False)
        self.assertIs(self.ask("Valid|" + SIGNED, "Valid|" + SIGNED, "Valid|CN=Somebody Else"), False)
        self.assertIs(self.ask("Valid|" + SIGNED, "NotSigned|", "|"), False)   # 하나라도 나쁘다고 했으면 나쁘다

    def test_no_answer_is_not_a_wrong_signature(self):
        self.assertIsNone(self.ask())
        self.assertIsNone(self.ask("|", "|", "|"))   # 명령을 불러오지 못하면 상태가 빈다
        self.assertIsNone(self.ask("Valid|" + SIGNED))

    def test_the_module_folders_of_powershell_7_are_not_handed_down(self):
        self.ask(env={"PSModulePath": "c:/program files/powershell/7/Modules", "SCRIBE_KEEP": "1"})
        self.assertFalse([name for name in self.given if name.upper() == "PSMODULEPATH"])
        self.assertEqual(self.given["SCRIBE_KEEP"], "1")

    @unittest.skipUnless(sys.platform == "win32" and fetch_webview2.present(fetch_webview2.default_dir()), "WebView2 DLL이 있는 Windows에서만")
    def test_real_files_are_right_when_started_from_powershell_7(self):
        with tempfile.TemporaryDirectory() as tmp:   # 7의 모듈처럼 5.1이 불러오지 못하는 것을 앞에 둔다
            module = Path(tmp) / "Microsoft.PowerShell.Security"
            module.mkdir()
            (module / "Microsoft.PowerShell.Security.psd1").write_text("@{ ModuleVersion='7.0.0.0'; PowerShellVersion='7.0'; CompatiblePSEditions=@('Core');"
                                                                       " CmdletsToExport=@('Get-AuthenticodeSignature') }", encoding="ascii")
            with mock.patch.dict(os.environ, {"PSModulePath": tmp + ";" + os.environ.get("PSModulePath", "")}):
                self.assertIs(fetch_webview2.signed(fetch_webview2.default_dir()), True)


class ServerStdinTest(unittest.TestCase):
    """서버는 띄운 쪽이 사라졌는지 표준 입력으로 안다(--stop-on-eof). 그 입력을 읽는 동안에도 서버가 부르는 프로그램은 곧바로 돌아야 한다."""

    CHILD = """
import os, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[1])
import cli
fd = cli._own_stdin()
threading.Thread(target=lambda: (os.read(fd, 10), print("eof", flush=True)), daemon=True).start()
time.sleep(0.3)   # 읽기가 걸린 뒤에
t = time.monotonic()
done = subprocess.run([sys.executable, "-c", "print('child ran')"], capture_output=True, text=True, timeout=15)
print(done.stdout.strip(), round(time.monotonic() - t) < 8, flush=True)
time.sleep(1.5)
"""

    def test_a_program_the_server_starts_is_not_held_up_by_the_input_it_is_watching(self):
        proc = subprocess.Popen([sys.executable, "-c", self.CHILD, str(ROOT / "scribe")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        self.assertEqual(proc.stdout.readline().strip(), "child ran True", proc.stderr.read() if proc.poll() is not None else "")
        proc.stdin.close()   # 띄운 쪽이 사라졌다
        self.assertEqual(proc.stdout.readline().strip(), "eof")

    def test_started_without_any_input_the_server_ends_at_once_as_with_a_closed_one(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        child = ("import sys; sys.stdin = None; sys.path.insert(0, sys.argv[1]); import cli; "
                 "sys.exit(cli.main(['app', '--no-browser', '--stop-on-eof']))")
        done = subprocess.run([sys.executable, "-c", child, str(ROOT / "scribe")], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              timeout=60, env=support.env(tmp, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("[앱] http://127.0.0.1:", done.stdout)
        self.assertEqual(done.stderr, "")


def can_show():
    if sys.platform != "win32":
        return "Windows에서만 돈다"
    found = shell.facts(fetch_webview2.default_dir())
    if shell.mode(found) != "window":
        return "창을 띄울 수 없다: " + (shell.why(found) or "PowerShell을 쓸 수 없다")
    return ""


def alive(pid):
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259   # STILL_ACTIVE


class BrokenTest(unittest.TestCase):
    """앱이 열리지 않으면 앱 안에서 업데이트할 수도 없다(설치가 끊겼다, 파일이 망가졌다). 그 자리에서 다시 설치할 길을 준다"""

    def opened(self, press, installed=True, selftest=False):
        """서버를 띄우지 못하는 앱을 연다 → (끝난 모양, 사람에게 한 말, 물었는가)"""
        told = []
        with mock.patch.object(shell, "start_server", side_effect=OSError("없다")), mock.patch.object(shell, "can_update", return_value=installed), \
                mock.patch.object(shell, "powershell_path", return_value=SHELL), \
                mock.patch.object(shell, "tell", side_effect=lambda text, selftest, ask=False: (told.append((text, ask)), ask and press)[1]):
            outcome = shell.run_once(None, selftest)
        self.assertEqual(len(told), 1)
        return outcome, *told[0]

    def test_it_offers_to_install_the_latest_version_again(self):
        outcome, text, asked = self.opened(press=True)
        self.assertEqual((outcome, asked), ("update", True))
        self.assertIn("프로그램을 시작하지 못했습니다: 없다", text)
        self.assertIn("인터넷에서 최신 버전을 다시 설치할까요?", text)
        self.assertIn("회의 자료와 설정은 유지됩니다", text)

    def test_saying_no_just_ends(self):
        self.assertEqual(self.opened(press=False)[0], "failed")

    def test_a_repository_and_a_self_test_are_only_told(self):
        for how in ({"installed": False}, {"selftest": True}):
            with self.subTest(how):
                outcome, text, asked = self.opened(press=True, **how)
                self.assertEqual((outcome, asked), ("failed", False))
                self.assertNotIn("다시 설치", text)


@unittest.skipIf(can_show(), can_show())
class RealShellTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        fake = support.executable(self.dir / "fake-record", FAKE.format(dir=str(self.dir)))
        self.env = support.env(self.dir, SCRIBE_RECORD_BIN=fake, SCRIBE_SHELL_NAME=f"scribe-test-{os.getpid()}-{self.id().rsplit('.', 1)[-1][:40]}",
                               PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1",
                               https_proxy="http://127.0.0.1:9")   # 밖으로 가는 길을 막는다: 끝내는 중에 설정 파일이 먼저 지워지면 서버는 기본값대로 새 버전을 묻는다
        self.config = self.dir / "cfg" / "local-meeting-scribe" / "machine.toml"
        self.config.parent.mkdir(parents=True)
        self.config.write_text("[app]\ncheck_updates = false\n", encoding="utf-8")   # 화면이 열리면 새 버전을 묻는다. 테스트는 밖으로 묻지 않는다
        self.started = []

    def start(self, js=None, *args):
        env = {**self.env, **({"SCRIBE_SELFTEST_JS": js} if js is not None else {})}
        proc = subprocess.Popen([sys.executable, str(SHELL), "--selftest", *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace")
        self.started.append(proc)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        return proc

    def said(self, proc, until, seconds=60, want=None):
        """그 말이 나올 때까지의 줄들 (@shell을 뗀 것). want: 그 말의 나머지까지 같을 때"""
        seen, late = [], threading.Timer(seconds, proc.kill)   # 줄이 더 나오지 않으면 읽는 쪽은 스스로 깨지 못한다
        late.start()
        try:
            for line in iter(proc.stdout.readline, ""):
                if line.startswith("@shell "):
                    seen.append(line[7:].strip())
                    if seen[-1].split(" ")[0] == until and want in (None, seen[-1][len(until) + 1:]):
                        return seen
        finally:
            late.cancel()
        self.fail(f"「{until}」이 나오지 않았다: {seen} / {proc.stderr.read() if proc.poll() is not None else ''}")

    def window(self, seen):
        """「pids」 줄을 본 뒤: 그 앱의 창"""
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowExW.argtypes, user32.FindWindowExW.restype = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR], wt.HWND
        owner = next(int(line.split()[2]) for line in seen if line.startswith("pids "))
        hwnd, pid = None, wt.DWORD()
        while pid.value != owner:
            hwnd = user32.FindWindowExW(None, hwnd, None, "Meeting Scribe")
            self.assertTrue(hwnd, "창을 찾지 못했다")
            user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        return hwnd

    def finished(self, proc, seconds=40):
        try:
            return proc.wait(seconds)
        except subprocess.TimeoutExpired:
            self.fail("끝나지 않았다")

    def test_the_screen_comes_up_inside_the_window_and_can_talk_to_the_shell(self):
        probe = """
            const options = await (await fetch('/api/options')).json();
            return { bridge: !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.scribe),
                     platform: options.platform, title: document.title, inside: location.origin.startsWith('http://127.0.0.1:') };
        """
        proc = self.start(probe)
        seen = self.said(proc, "probe")
        self.assertEqual(seen[0], "server started")
        self.assertIn("mode window", seen)
        self.assertIn("ready", seen)
        self.assertEqual(json.loads(seen[-1][len("probe "):]), {"bridge": True, "platform": "win", "title": "Meeting Scribe", "inside": True})
        self.assertEqual(self.finished(proc), 0)
        self.assertFalse(any("key=" in line for line in seen), seen)   # 주소를 찍지 않는다

    def test_the_tray_menu_starts_and_stops_a_recording_through_the_screen(self):
        probe = """
            const state = async () => (await (await fetch('/api/record', { cache: 'no-store' })).json()).state;
            const wait = async (want) => { for (let i = 0; i < 100 && await state() !== want; i++) await new Promise((r) => setTimeout(r, 100)); return state(); };
            shellCommand('start');
            const during = await wait('recording');
            shellCommand('stop');
            return { during, after: await wait('idle') };
        """
        proc = self.start(probe)
        seen = self.said(proc, "probe")
        self.assertEqual(json.loads(seen[-1][len("probe "):]), {"during": "recording", "after": "idle"})
        self.assertIn("state starting", seen)   # 화면이 알려 준 상태를 껍데기가 받았다
        self.assertEqual(self.finished(proc), 0)
        self.assertIn("record --out", (self.dir / "calls").read_text(encoding="utf-8"))

    def test_what_the_screen_asks_of_the_app_is_passed_on(self):
        probe = "window.webkit.messageHandlers.scribe.postMessage({ command: 'relaunch' }); await new Promise((r) => setTimeout(r, 500)); return 1;"
        proc = self.start(probe)
        seen = self.said(proc, "probe")
        self.assertIn("relaunch", seen)
        self.assertEqual(self.finished(proc), 0)

    # --- 「업데이트 확인」: 앱을 끄기 전에 새 판이 있는지 묻는다 (get.ps1의 SCRIBE_LATEST=1) ---

    ASK = """
        let link = null;   // 옆 칸 맨 아래, 지금 판 옆의 「업데이트 확인」을 누른다
        for (let i = 0; i < 100 && !(link = document.querySelector('.side-version button')); i++) await new Promise((r) => setTimeout(r, 100));
        if (link.textContent !== TEXT.setup.checkUpdate) return 'the link says ' + link.textContent;
        link.click();
        await new Promise(() => {});
    """

    def program(self, version, latest=None):
        """깔린 프로그램처럼 보이는 폴더와, 최신 판을 답할 묶음"""
        folder = self.dir / "it's 깔린 곳"
        folder.mkdir()
        shutil.copyfile(ROOT / "get.ps1", folder / "get.ps1")
        (folder / "VERSION").write_text(version + "\n", encoding="utf-8")
        self.env.update(SCRIBE_SELFTEST_PROGRAM=str(folder), SCRIBE_RELEASES="http://127.0.0.1:9/none")
        if latest:
            package = self.dir / "new.zip"
            with zipfile.ZipFile(package, "w") as z:
                z.writestr("VERSION", latest + "\n")
            self.env["SCRIBE_PACKAGE"] = str(package)

    def asked(self, press=None):
        """업데이트 창이 보인 것들(차례대로)과, 부모가 들은 말들. press: 답이 나온 뒤 누를 단추"""
        if press:
            self.env["SCRIBE_SELFTEST_UPDATE"] = press
        proc = self.start(self.ASK)
        seen = self.said(proc, "updateclosed" if press else "latest")
        if not press:
            seen += self.said(proc, "shown", seconds=10)
        proc.kill()
        return [json.loads(line[len("shown "):]) for line in seen if line.startswith("shown ")], seen

    def test_a_newer_version_is_named_before_the_app_closes(self):
        self.program("0.4.0", "0.10.0")   # 글자가 아니라 수로 견준다
        shown, seen = self.asked()
        self.assertIn("latest 0.10.0 have 0.4.0", seen)
        self.assertIn("확인하는 중입니다", shown[0]["text"])
        self.assertEqual(shown[0]["buttons"], ["취소"])
        self.assertIn("새 버전(0.10.0)", shown[-1]["text"])
        self.assertIn("현재 버전은 0.4.0", shown[-1]["text"])
        self.assertEqual(shown[-1]["buttons"], ["업데이트 시작", "취소"])
        self.assertNotIn("update", seen)   # 누르기 전에는 앱을 끄지 않는다

    CARD = """
        const settled = () => state.options && state.update && state.brain && document.querySelector('.side-version');   // 이 답들이 올 때마다 옆 칸을 다시 그린다
        for (let i = 0; i < 150 && !settled(); i++) await new Promise((r) => setTimeout(r, 100));
        state.update = { enabled: true, current: '0.4.0', latest: '0.4.1', newer: true, page: 'http://127.0.0.1:9/none/latest' };
        renderModel();
        const button = document.querySelector('.side-update button');   // 창 밖에서 연 화면이면 버튼이 아니라 릴리스 페이지의 링크다
        if (!button || button.textContent !== TEXT.setup.updateNow) return 'the card has ' + document.querySelector('.side-update').innerHTML;
        button.click();
        await new Promise(() => {});
    """

    def test_the_card_about_a_new_version_opens_the_update_window(self):
        self.program("0.4.0", "0.4.1")
        proc = self.start(self.CARD)
        seen = self.said(proc, "latest")
        seen += self.said(proc, "shown", seconds=10)
        proc.kill()
        shown = json.loads(seen[-1][len("shown "):])
        self.assertIn("새 버전(0.4.1)", shown["text"])
        self.assertEqual(shown["buttons"], ["업데이트 시작", "취소"])
        self.assertFalse([line for line in seen if line.startswith("outside")], seen)   # 브라우저로 나가지 않는다

    def test_the_button_stops_turning_once_the_update_window_is_there(self):
        """누르면 업데이트 화면이 열릴 때까지 테두리가 돈다. Windows에서는 창이 따로 뜨고 앱의 화면이 그대로 남아, 멈추지 않으면 창을 닫은 뒤에도 돈다"""
        self.program("0.4.0", "0.4.1")
        proc = self.start(self.CARD.replace("await new Promise(() => {});", """
            const pressed = button.classList.contains('busy');
            for (let i = 0; i < 50 && button.classList.contains('busy'); i++) await new Promise((r) => setTimeout(r, 100));
            return { pressed, after: button.classList.contains('busy'), same: button.isConnected };   // same: 다시 그려져서 멈춘 것이 아니다
        """))
        got = json.loads(self.said(proc, "probe")[-1][len("probe "):])
        self.assertEqual(got, {"pressed": True, "after": False, "same": True})

    def test_the_tests_do_not_ask_the_internet_for_a_new_version(self):
        proc = self.start("return await (await fetch('/api/update')).json();")
        self.assertFalse(json.loads(self.said(proc, "probe")[-1][len("probe "):])["enabled"])
        self.assertEqual(self.finished(proc), 0)

    def test_nothing_is_offered_when_this_is_already_the_latest(self):
        for latest in ("0.4.1", "0.4.0"):
            with self.subTest(latest=latest):
                shutil.rmtree(self.dir / "it's 깔린 곳", True)
                self.program("0.4.1", latest)
                shown, seen = self.asked()
                self.assertIn("최신 버전을 사용하고 있습니다(0.4.1)", shown[-1]["text"])
                self.assertEqual(shown[-1]["buttons"], ["닫기", "다시 설치"])
                self.assertNotIn("update", seen)

    def test_when_the_latest_version_cannot_be_read_it_points_to_the_page_and_installs_nothing(self):
        self.program("0.4.0")
        self.env["SCRIBE_SELFTEST_UPDATE"] = "page"
        proc = self.start(self.ASK)
        seen = self.said(proc, "outside")
        proc.kill()
        shown = [json.loads(line[len("shown "):]) for line in seen if line.startswith("shown ")]
        self.assertIn("latest unknown have 0.4.0", seen)
        self.assertIn("확인할 수 없습니다", shown[-1]["text"])
        self.assertIn("현재 버전은 0.4.0", shown[-1]["text"])   # 페이지에 적힌 버전과 견줄 수 있게
        self.assertEqual(shown[-1]["buttons"], ["GitHub에서 확인", "닫기"])
        self.assertEqual(seen[-1], "outside http://127.0.0.1:9/none/latest")
        self.assertLess(seen.index("updateclosed"), seen.index(seen[-1]))   # 창을 닫고 연다: 브라우저가 앱 뒤로 가지 않는다
        self.assertNotIn("update", seen)   # 새 버전이 있는지 모르면서 앱을 끄고 다시 설치하지 않는다

    def test_the_app_hears_of_the_update_only_when_it_is_started(self):
        self.program("0.4.0", "0.4.1")
        self.assertIn("update", self.asked("go")[1])
        shutil.rmtree(self.dir / "it's 깔린 곳")
        self.program("0.4.0", "0.4.1")
        seen = self.asked("cancel")[1]
        self.assertNotIn("update", seen)
        self.assertLess(seen.index("back"), seen.index("updateclosed"))   # 닫기 전에 앱 창으로 돌아간다. 안 그러면 뒤에 있던 다른 앱이 앞으로 나온다

    def test_the_window_has_its_own_name_on_the_taskbar(self):
        proc = self.start("return 1;")
        seen = self.said(proc, "probe")
        self.assertIn("appid " + shell.APP_ID, seen)   # 없으면 작업 표시줄이 PowerShell의 아이콘으로, 다른 PowerShell 창과 묶는다
        self.assertEqual(self.finished(proc), 0)

    def test_while_recording_it_neither_asks_nor_closes_the_app(self):
        self.program("0.4.0", "0.4.1")
        probe = """
            shellCommand('start');
            const state = async () => (await (await fetch('/api/record', { cache: 'no-store' })).json()).state;
            for (let i = 0; i < 100 && await state() !== 'recording'; i++) await new Promise((r) => setTimeout(r, 100));
            await new Promise((r) => setTimeout(r, 1500));
        """ + self.ASK
        proc = self.start(probe)
        seen = self.said(proc, "shown")
        proc.kill()
        shown = json.loads(seen[-1][len("shown "):])
        self.assertIn("녹화 중에는 업데이트할 수 없습니다", shown["text"])
        self.assertEqual(shown["buttons"], ["닫기"])
        self.assertFalse([line for line in seen if line.startswith("latest")], seen)

    def test_run_from_a_repository_it_does_not_ask_and_tells_the_app_as_before(self):
        proc = self.start(self.ASK)
        seen = self.said(proc, "update")
        proc.kill()
        self.assertFalse([line for line in seen if line.startswith(("shown", "latest"))], seen)

    def test_without_the_libraries_it_falls_back_to_the_tray_and_ends_cleanly(self):
        empty = self.dir / "no-webview2"
        empty.mkdir()
        self.env["SCRIBE_WEBVIEW2_DIR"] = str(empty)
        proc = self.start()
        seen = self.said(proc, "closed")
        self.assertIn("mode tray", seen)
        self.assertIn("ready", seen)
        self.assertEqual(self.finished(proc), 0)

    def test_a_second_start_brings_the_first_window_forward_and_ends(self):
        first = self.start("await new Promise(() => {})")
        self.said(first, "ready")
        second = self.start()
        self.assertEqual(self.finished(second), 0)
        self.assertIn("@shell already running", second.stdout.read())
        self.said(first, "show", seconds=15)

    def test_the_page_knows_that_the_window_was_closed_to_the_tray(self):
        """닫기 단추는 창을 숨기기만 한다. 화면이 숨은 줄 모르면 소리 확인이 계속 물어, 닫은 앱이 마이크를 붙잡고 있는다"""
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        proc = self.start("""
            const tell = (state) => window.webkit.messageHandlers.scribe.postMessage({ state });
            const change = () => new Promise((r) => document.addEventListener('visibilitychange', () => r(document.visibilityState), { once: true }));
            const seen = [document.visibilityState];
            for (const step of ['close', 'open']) { const next = change(); tell(step); seen.push(await next); }
            return seen;
        """)
        seen = self.said(proc, "state", want="close")
        hwnd = self.window(seen)
        user32.PostMessageW(hwnd, 0x0112, 0xF060, 0)   # WM_SYSCOMMAND, SC_CLOSE: 닫기 단추
        self.said(proc, "state", want="open", seconds=20)
        self.assertEqual(self.finished(self.start()), 0)   # 앱을 한 번 더 열면 숨긴 창이 다시 나온다
        self.assertEqual(json.loads(self.said(proc, "probe", seconds=20)[-1][len("probe "):]), ["visible", "hidden", "visible"])
        self.assertEqual(self.finished(proc), 0)

    def test_the_window_opens_as_large_as_on_an_unscaled_display(self):
        """1180×800과 640×480은 배율 100%일 때의 크기다. 곱하지 않으면 200%에서 590×400으로 열려 큰 화면에서도 좁은 배치가 되고, 320×240까지 줄어든다"""
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MonitorFromPoint.argtypes, user32.MonitorFromPoint.restype = [wt.POINT, wt.DWORD], wt.HANDLE
        user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.c_void_p]
        user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]
        at, info = wt.POINT(), (wt.DWORD * 10)(40)   # MONITORINFO: 크기, 모니터, 작업 영역, 깃발. 이 파이썬에는 배율을 나눈 값으로 답한다
        user32.GetCursorPos(ctypes.byref(at))
        self.assertTrue(user32.GetMonitorInfoW(user32.MonitorFromPoint(at, 2), info))   # 창은 마우스가 있는 모니터에 열린다
        left, top, right, bottom = (wt.LONG * 4).from_buffer(info, 20)
        proc = self.start("""
            const size = () => [innerWidth, innerHeight], opened = size();
            window.webkit.messageHandlers.scribe.postMessage({ state: 'opened' });
            for (let i = 0; i < 100 && String(size()) === String(opened); i++) await new Promise((r) => setTimeout(r, 100));
            await new Promise((r) => setTimeout(r, 300));
            return { opened, smallest: size() };
        """)
        user32.SetWindowPos(self.window(self.said(proc, "state", want="opened")), None, 0, 0, 100, 100, 0x0002 | 0x0004 | 0x0010)
        got = json.loads(self.said(proc, "probe", seconds=20)[-1][len("probe "):])
        self.assertEqual(self.finished(proc), 0)
        for size, page, there in zip((1180, 800), got["opened"], (right - left, bottom - top)):   # 화면이 작으면 작업 영역까지. 테두리와 제목 줄은 60px이 안 된다
            self.assertLessEqual(page, min(size, there) + 1, got)
            self.assertGreaterEqual(page, min(size, there - 60) - 1, got)
        for size, page, there in zip((640, 480), got["smallest"], (right - left, bottom - top)):   # 이것은 테두리까지의 크기다
            self.assertLessEqual(page, min(size, there), got)
            self.assertGreaterEqual(page, min(size, there) - 60, got)

    def test_the_window_sizes_grow_with_the_scaling_and_stay_on_the_screen(self):
        screens = {(1, 1920, 1032): (1180, 800, 640, 480),      # 배율, 작업 영역 → 화면이 쓰는 크기, 가장 작은 창
                   (1.25, 1920, 1020): (1475, None, 800, 600),  # None: 작업 영역에 걸린다
                   (1.5, 1920, 1008): (1770, None, 960, 720),
                   (2, 3840, 2064): (2360, 1600, 1280, 960),
                   (2, 1200, 900): (None, None, 1200, 900)}     # 가장 작은 창도 화면보다 크지 않다
        self.env["SCRIBE_SELFTEST_SCREENS"] = ";".join(" ".join(map(str, screen)) for screen in screens)
        proc = self.start()
        lines = [line for line in self.said(proc, "ready") if line.startswith("sizes ")]
        proc.kill()
        self.assertEqual(len(lines), len(screens), lines)
        for (screen, want), line in zip(screens.items(), lines):
            with self.subTest(screen=screen):
                width, height, inner_width, inner_height, least_width, least_height = map(int, line.split()[1:])
                self.assertEqual((least_width, least_height), want[2:])
                for whole, inner, size, there in ((width, inner_width, want[0], screen[1]), (height, inner_height, want[1], screen[2])):
                    self.assertLessEqual(whole, there)
                    self.assertEqual(*((inner, size) if size else (whole, there)))

    def test_a_narrow_window_gives_the_room_to_the_meeting(self):
        """좁히면 회의록이 창을 쓰고, 왼쪽 칸은 「메뉴」로 여는 서랍이 된다"""
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]
        base, lib = "2026-12-10 093000", self.dir / "lib"
        (lib / base).mkdir(parents=True)
        for tail, text in {".srt": "1\n00:00:01,000 --> 00:00:04,000\n안녕하세요\n\n", ".txt": "[00:00:01] 안녕하세요\n",
                           "_minutes.md": "# 회의록: 시험\n\n## 개요\n\n" + "일정을 다시 확인했다.\n\n" * 40}.items():
            (lib / base / (base + tail)).write_text(text, encoding="utf-8")
        with self.config.open("a", encoding="utf-8") as f:
            f.write(f"[library]\ndir = {support.toml_string(lib)}\n")
        proc = self.start("""
            const tell = (state) => window.webkit.messageHandlers.scribe.postMessage({ state });
            const wait = async (ok) => { for (let i = 0; i < 150; i++) { if (ok()) return; await new Promise((r) => setTimeout(r, 100)); } throw new Error('never: ' + ok); };
            const $id = (id) => document.getElementById(id), seen = (id) => $id(id).checkVisibility({ visibilityProperty: true });
            const inside = () => { const r = $id('side').getBoundingClientRect(); return seen('side') && r.left >= 0; };
            const escape = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
            const room = () => { const main = $id('main').getBoundingClientRect(), text = $id('panel').getBoundingClientRect();   // 본문에 쓰이는 높이의 몫
              return (main.bottom - $id('player').getBoundingClientRect().height - Math.max(main.top, text.top)) / innerHeight; };
            const got = {};
            await wait(() => document.querySelector('.minutes'));
            tell('widen first');   // 처음 창의 폭은 그 PC의 화면에 달렸다
            await wait(() => innerWidth > 860);
            got.wide = [seen('bar'), inside()];
            tell('shrink');
            await wait(() => innerWidth < 700);
            got.narrow = [seen('bar'), inside(), room() > 0.4, $id('main').scrollWidth <= $id('main').clientWidth];
            $id('main').scrollTop = 400;   // 제목은 올라가고 탭 줄은 남는다
            const tabs = document.querySelector('.tabs-row').getBoundingClientRect(), main = $id('main').getBoundingClientRect();
            got.scrolled = [Math.abs(tabs.top - main.top) < 2, document.querySelector('.title-row').getBoundingClientRect().bottom < main.top];
            $id('bar-menu').click();
            got.open = [$id('bar-menu').getAttribute('aria-expanded'), $id('main').inert, $id('side').contains(document.activeElement)];   // 미끄러져 나오는 동안에도 초점은 서랍 안
            await wait(inside);
            escape();
            await wait(() => !seen('side'));
            got.closed = [$id('bar-menu').getAttribute('aria-expanded'), $id('main').inert, document.activeElement.id];
            $id('bar-menu').click();
            await wait(inside);
            document.querySelector('.meeting').click();   // 보던 회의를 다시 골라도 닫힌다
            await wait(() => !seen('side'));
            offline(true);   // 왼쪽 칸에만 뜨던 알림
            got.offline = [seen('bar-note'), $id('bar-note').textContent === TEXT.offline];
            offline(false);
            got.online = seen('bar-note');
            shellCommand('start');
            await wait(() => $id('bar-rec').classList.contains('live') && $id('record').querySelector('.meters'));
            got.recording = $id('bar-rec').textContent === $id('record').querySelector('.rec-live strong').textContent;
            $id('bar-rec').click();
            await wait(inside);
            shellCommand('stop');
            await wait(() => !$id('bar-rec').classList.contains('live'));
            tell('widen');
            await wait(() => innerWidth > 800);
            got.again = [seen('bar'), inside(), $id('main').inert];
            return got;
        """)
        hwnd = self.window(self.said(proc, "state", want="widen first"))
        user32.SetWindowPos(hwnd, None, 0, 0, 1180, 800, 0x0002 | 0x0004 | 0x0010)   # 자리·앞뒤·초점은 그대로
        self.said(proc, "state", want="shrink", seconds=20)
        user32.SetWindowPos(hwnd, None, 0, 0, 640, 480, 0x0002 | 0x0004 | 0x0010)
        self.said(proc, "state", want="widen", seconds=60)
        user32.SetWindowPos(hwnd, None, 0, 0, 1180, 800, 0x0002 | 0x0004 | 0x0010)
        got = json.loads(self.said(proc, "probe", seconds=20)[-1][len("probe "):])
        self.assertEqual(got, {"wide": [False, True], "narrow": [True, False, True, True], "scrolled": [True, True], "open": ["true", True, True],
                               "closed": ["false", False, "bar-menu"], "offline": [True, True], "online": False, "recording": True, "again": [False, True, False]})
        self.assertEqual(self.finished(proc), 0)

    def test_signing_out_is_not_held_up_and_ends_everything(self):
        """Windows는 로그아웃 전에 창마다 끝내도 되는지 묻는다. 0으로 답하는 창이 하나라도 있으면 이 앱이 막는 것이 된다.
        첫 물음에 바로 정리를 시작하면, 다음 물음이 닿기 전에 사라지는 창(알림 영역 아이콘의 창)이 0으로 답한다"""
        from ctypes import wintypes as wt
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
        proc = self.start("await new Promise(() => {})")
        seen = self.said(proc, "ready")
        server, window = next([int(p) for p in line.split()[1:]] for line in seen if line.startswith("pids "))
        windows = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def each(hwnd, _):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
            if pid.value == window:
                windows.append(hwnd)
            return True

        user32.EnumWindows(each, 0)
        self.assertGreater(len(windows), 1)
        answers = []
        for hwnd in windows:
            said = ctypes.c_size_t()
            answered = user32.SendMessageTimeoutW(hwnd, 0x0011, 0, 0, 2, 5000, ctypes.byref(said))   # WM_QUERYENDSESSION
            answers.append(bool(answered and said.value))
            time.sleep(0.02)
        self.assertEqual(answers, [True] * len(windows))
        for hwnd in windows:
            user32.SendMessageTimeoutW(hwnd, 0x0016, 1, 0, 2, 5000, ctypes.byref(ctypes.c_size_t()))   # WM_ENDSESSION
        self.assertEqual(self.finished(proc), 0)
        self.assertFalse(alive(server) or alive(window))

    def test_when_the_shell_dies_neither_the_server_nor_the_window_stays(self):
        proc = self.start("await new Promise(() => {})")
        seen = self.said(proc, "ready")
        pids = [int(p) for line in seen if line.startswith("pids ") for p in line.split()[1:]]
        self.assertEqual(len(pids), 2, seen)
        self.assertTrue(all(alive(p) for p in pids))
        proc.kill()
        end = time.monotonic() + 30
        while time.monotonic() < end and any(alive(p) for p in pids):
            time.sleep(0.3)
        self.assertFalse([p for p in pids if alive(p)], "서버나 창이 남았다")


if __name__ == "__main__":
    unittest.main()
