"""Mac 셸 앱(shell/mac/Meeting Scribe.app)을 창을 띄우지 않고 시험한다. macOS 권한이 필요 없다.

`--selftest`는 실제 앱과 같은 길을 탄다: 서버를 자식으로 띄우고, 서버가 알려 준 주소를 웹뷰에 열고,
메뉴 막대가 쓰는 것과 같은 명령으로 녹화를 시작·정지하고, 끝내기까지 한 뒤 한 일을 한 줄씩 알린다.
녹화 실행 파일은 가짜를 쓴다(화면·소리를 잡지 않는다).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_app_recording import FakeRecorder  # noqa: E402
import support  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "shell" / "mac"
APP = MAC / "Meeting Scribe.app"
BIN = APP / "Contents" / "MacOS" / "MeetingScribe"


def said(out):
    return [line[len("@shell "):] for line in out.splitlines() if line.startswith("@shell ")]


@unittest.skipUnless(sys.platform == "darwin" and BIN.is_file(), "셸 앱이 없다 (./install.sh)")
class ShellAppTest(unittest.TestCase):
    def setUp(self):
        for src in (MAC / "main.swift", MAC / "Info.plist", MAC / "AppIcon.icns", ROOT / "get.sh"):
            self.assertGreaterEqual(BIN.stat().st_mtime, src.stat().st_mtime, "앱이 소스보다 오래됐다: shell/mac/build.sh 를 실행한다")
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = FakeRecorder()
        self.rec = self.tmp / "rec"
        conf = self.tmp / "cfg" / "local-meeting-scribe"
        conf.mkdir(parents=True)
        (self.tmp / "home").mkdir()
        (conf / "machine.toml").write_text(f'[recording]\ndir = "{self.rec}"\n\n[app]\ncheck_updates = false\n', encoding="utf-8")   # 화면이 열리면 새 버전을 묻는다. 테스트는 인터넷에 묻지 않는다
        # HOME: 서버(Python)가 듣기용 파일을 두는 캐시 폴더가 사용자의 것이 아니게 한다
        self.env = {**os.environ, "SCRIBE_REPO": str(ROOT), "HOME": str(self.tmp / "home"), "XDG_CONFIG_HOME": str(self.tmp / "cfg"),
                    "MEETING_SCRIBE_HOME": str(self.tmp / "data"), "SCRIBE_RECORD_BIN": str(self.fake.install(self, self.tmp / "fake")),
                    "https_proxy": "http://127.0.0.1:9"}   # 끝내는 중에 설정 파일이 먼저 지워져도 묻지 못하게 길을 막는다(Windows의 창 테스트와 같다)

    def run_shell(self, env=None, timeout=90):
        return subprocess.run([str(BIN), "--selftest"], env=env or self.env, capture_output=True, text=True, timeout=timeout)

    def test_opens_the_page_records_from_the_menu_command_and_quits_cleanly(self):
        got = self.run_shell()
        lines = said(got.stdout)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(lines[0], "server started")
        self.assertEqual(set(lines[1:3]), {"page loaded", "page ready"})
        self.assertEqual(lines[3:], ["recording", "stopped ok", "server exited 0"])
        calls = self.fake.calls()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("--levels --stop-on-eof"), calls)
        made = list(self.rec.rglob("*.mov"))
        self.assertEqual([p.relative_to(self.rec).parts for p in made], [(p.stem[:7], p.stem, p.name) for p in made[:1]])   # <연-월>/<이름>/<이름>.mov

    def test_logging_out_while_idle_is_not_cancelled(self):
        """로그아웃·재시동이 묻는 끝내기: 서버가 끝날 때까지 기다리게 했다가 허락한다. 취소라고 답하면 macOS가 로그아웃을 그만둔다."""
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_QUIT": "logout"})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[-2:], ["server exited 0", "logout allowed"])

    def test_logging_out_while_the_page_has_something_to_ask_is_cancelled(self):
        """처리 중인 작업이 있으면 화면이 묻는다. 그동안 로그아웃을 붙잡지 않고 바로 취소한다(지금까지와 같다)."""
        ask = """let now = state.brain;   // 화면이 다시 읽어도 「앱이 띄운 Ollama가 있다」로 남게 한다
            Object.defineProperty(state, "brain", { get: () => ({ ...(now || {}), started: true }), set: (v) => { now = v; } }); return 1"""
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_QUIT": "logout", "SCRIBE_SELFTEST_JS": ask})
        self.assertIn("logout refused", said(got.stdout), got.stdout + got.stderr)
        self.assertNotIn("logout allowed", said(got.stdout))

    def test_logging_out_ends_the_server_even_when_the_page_cannot_answer(self):
        """화면이 멎었으면 화면에 묻지 않고 서버를 직접 끝낸다. 거절만 하면 앱이 켜진 채 남아 몇 번을 해도 로그아웃하지 못한다"""
        broken = "const old = shellCommand; shellCommand = (n) => { if (n === 'quit') throw new Error('gone'); return old(n); }; return 1"
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_QUIT": "logout", "SCRIBE_SELFTEST_JS": broken})
        self.assertEqual(said(got.stdout)[-1], "logout allowed", got.stdout + got.stderr)

    def test_the_page_keeps_running_while_the_window_is_not_shown(self):
        """창을 닫고 녹화해도 화면이 계속 돌아야 메뉴 막대의 시계가 가고 녹화가 끝난 것을 안다. macOS는 보이지 않는 웹뷰의 화면을 몇 초 뒤 통째로 멈춘다
        (재 보니 창을 닫고 4~5초, 한 번도 보이지 않은 창은 7초). 멈추라는 말을 9초 늦춰, 그 뒤에도 화면이 듣고 끝난 것을 알리는지 본다."""
        late = "const stop = window.stopRecording; window.stopRecording = () => { setTimeout(stop, 9000); }; return 1"
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": late})
        self.assertEqual(said(got.stdout)[-3:], ["recording", "stopped ok", "server exited 0"], got.stdout + got.stderr)

    def test_the_sound_check_lets_go_of_the_microphone_while_the_window_is_not_shown(self):
        """소리 확인은 화면이 보이는 동안만 한다. 창을 닫아도 화면은 도므로, 숨은 화면이 스스로 묻기를 멈춰야 서버가 듣기를 끝내 마이크를 놓는다. 다시 보이면 잇는다."""
        self.fake.put("outputs.json", json.dumps({"outputs": [], "default": None, "listen": True}))
        look = """const wait = (ms) => new Promise((done) => setTimeout(done, ms));
            const listening = async () => (await api("/api/record/listen")).state;
            location.hash = "#/record"; await wait(2500);
            const hidden = [document.hidden, await listening()];
            Object.defineProperty(document, "hidden", { get: () => false }); document.dispatchEvent(new Event("visibilitychange"));
            await wait(2500);
            return [...hidden, await listening()]"""
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": look})
        self.assertIn('probe [true,"idle","on"]', said(got.stdout), got.stdout + got.stderr)

    def test_webkit_seeks_into_the_listening_file(self):
        """가정 3: 웹뷰가 이 서버의 소리 파일을 구간 요청으로 받아, 가운데부터 들을 수 있다."""
        import json
        import math
        import struct
        import wave
        self.rec.mkdir(parents=True)
        with wave.open(str(self.rec / "2026-01-02 030405 시험.wav"), "wb") as w:   # 40초짜리 만든 소리
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 12))) for i in range(16000 * 40)))
        probe = """
            const m = (await (await fetch('/api/meetings')).json())[0];
            await fetch(`/api/meetings/${m.id}/audio/prepare`, { method: 'POST' });
            for (let i = 0; i < 100; i++) {
              const s = await (await fetch(`/api/meetings/${m.id}/audio/status`)).json();
              if (s.state === 'ready') break;
              await new Promise((r) => setTimeout(r, 200));
            }
            const a = new Audio(`/api/meetings/${m.id}/audio`);
            a.preload = 'auto';
            await new Promise((ok, no) => { a.onloadedmetadata = ok; a.onerror = () => no(new Error('load')); });
            a.currentTime = 30;
            await new Promise((ok, no) => { a.onseeked = ok; a.onerror = () => no(new Error('seek')); });
            const part = await fetch(`/api/meetings/${m.id}/audio`, { headers: { Range: 'bytes=100-199' } });
            return { duration: Math.round(a.duration), at: Math.round(a.currentTime), ready: a.readyState, part: part.status };
        """
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        found = [line for line in said(got.stdout) if line.startswith("probe ")]
        self.assertEqual(len(found), 1, got.stdout)
        result = json.loads(found[0][len("probe "):])
        self.assertEqual((result["duration"], result["at"], result["part"]), (40, 30, 206), result)
        self.assertGreaterEqual(result["ready"], 1)
        self.assertTrue(list((self.tmp / "home" / "Library" / "Caches").rglob("*.m4a")))   # 듣기용 파일은 시험 폴더에 생겼다

    def test_the_stop_button_stays_the_same_button_while_recording(self):
        """녹화 중 표시는 1초마다 바뀐다. 그때마다 버튼을 새로 만들면 누르는 도중에 사라져 눌리지 않고, 키보드 초점도 잃는다."""
        import json
        probe = """
            const wait = (ms) => new Promise((r) => setTimeout(r, ms));
            const until = async (test) => { for (let i = 0; i < 100 && !test(); i++) await wait(100); return test(); };
            await startRecording({ video: "none" });
            await until(() => rec.status && rec.status.state === "recording");
            const button = document.querySelector("#record button");
            button.focus();
            const first = document.querySelector("#record strong").innerText;
            await wait(2600);
            const out = { same: document.querySelector("#record button") === button && button.isConnected,
                          focused: document.activeElement === button, moved: document.querySelector("#record strong").innerText !== first };
            await stopRecording();
            await until(() => rec.status && rec.status.state === "idle");
            return out;
        """
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        found = [line for line in said(got.stdout) if line.startswith("probe ")]
        self.assertEqual(len(found), 1, got.stdout)
        self.assertEqual(json.loads(found[0][len("probe "):]), {"same": True, "focused": True, "moved": True}, got.stdout)

    BAR = """
            const wait = (ms) => new Promise((r) => setTimeout(r, ms));
            const until = async (test) => { for (let i = 0; i < 100 && !test(); i++) await wait(100); return test(); };
            const line = () => ($("bar-note").hidden ? "" : $("bar-note").textContent);
            let moves = 0;   // 화면을 옮긴 횟수. 앱의 것보다 늦게 달았으니, 이것이 늘었으면 앱은 그 옮김을 이미 다뤘다
            window.addEventListener("hashchange", () => { moves += 1; });
    """

    SOUND = """
            const sound = new DataView(new ArrayBuffer(44 + 1600)), word = (at, text) => [...text].forEach((c, i) => sound.setUint8(at + i, c.charCodeAt(0)));
            word(0, "RIFF"); sound.setUint32(4, 36 + 1600, true); word(8, "WAVEfmt "); sound.setUint32(16, 16, true); sound.setUint16(20, 1, true); sound.setUint16(22, 1, true);
            sound.setUint32(24, 8000, true); sound.setUint32(28, 16000, true); sound.setUint16(32, 2, true); sound.setUint16(34, 16, true); word(36, "data"); sound.setUint32(40, 1600, true);
    """   # 0.1초짜리 소리 파일

    def test_the_line_under_the_bar_shows_the_most_urgent_recording_alert(self):
        """좁은 창에서는 녹화 카드가 서랍 안에 있어, 막대 아래 한 줄이 알림의 전부다. 한 번에 하나만 보이므로
        「찍던 창이 닫혀 곧 끝낸다」가 맨 먼저, 그다음이 잘못된 것(마이크가 뽑혔다), 끈 소리의 안내 같은 것은 맨 뒤다."""
        probe = self.BAR + """
            await startRecording({ video: "none" });
            await until(() => rec.status && rec.status.state === "recording");
            const plain = rec.status, show = (more) => { rec.status = { ...plain, video: true, ...more }; renderRecord(); return line(); };
            const off = { system: true, mic: false }, unplugged = { state: "gone", name: "USB" };
            const out = {
              hint: show({ muted: off }) === T.rec.mutedNote,
              ending: show({ muted: off, screen: { state: "gone", keep: false, left: 20 } }) === T.rec.screenGone(20),
              endingFirst: show({ muted: off, input: unplugged, screen: { state: "gone", keep: false, left: 20 } }) === T.rec.screenGone(20),
              wrong: show({ muted: off, input: unplugged, screen: { state: "gone", keep: true, left: null } }) === T.rec.micGone("USB"),
              wrongAfterHint: show({ muted: off, screen: { state: "hidden" } }) === T.rec.screenHidden,   // 카드에서는 안내보다 아래에 적힌다
              kept: show({ muted: off, screen: { state: "gone", keep: true, left: null } }) === T.rec.screenKept,
            };
            await stopRecording();
            await until(() => rec.status && rec.status.state === "idle");
            return out;
        """
        self.assertEqual(self.probe(probe), {"hint": True, "ending": True, "endingFirst": True, "wrong": True, "wrongAfterHint": True, "kept": True})

    def test_the_line_under_the_bar_for_a_recording_cut_short_is_the_sentence_without_the_link(self):
        """중간에 끊긴 녹화의 알림 끝에는 「회의 열기」 링크가 붙는다. 막대 아래 한 줄은 누르면 서랍이 열리는 버튼이라, 링크의 글자까지 옮기면 눌러도 회의가 열리지 않는 글이 된다."""
        self.fake.put("cut", "디스플레이가 꺼졌습니다")
        probe = self.BAR + """
            await startRecording({ video: "none" });
            await until(() => rec.status && rec.status.state === "recording");
            await stopRecording();
            await until(() => rec.status && rec.status.state === "idle" && line());
            const last = rec.status.last, link = document.querySelector("#record .model-note a");
            return { cut: last.ended, same: line() === T.rec.cutShort(last.message), link: !!link && link.textContent === T.rec.open };
        """
        self.assertEqual(self.probe(probe), {"cut": "cut", "same": True, "link": True})

    def test_a_recording_that_starts_takes_down_the_note_of_the_one_that_failed(self):
        """녹화하지 못했다는 알림이 떠 있는 채로 메뉴 막대에서 다시 시작해 잘 되면, 그 알림이 녹화 중 표시 아래에 남아 있으면 안 된다. 다른 알림(가져오기)은 건드리지 않는다."""
        probe = self.BAR + """
            const start = async (text, at) => {
              tellBar(text, at);
              shellCommand("start");
              await until(() => rec.status && rec.status.state === "recording");
              const left = line(), before = moves;
              shellCommand("stop");
              await until(() => rec.status && rec.status.state === "idle" && moves > before);   // 끝난 녹화의 회의로 옮겨 간 뒤에 다음 것을 한다: 그 옮김이 다음 알림을 내리지 않게
              return left;
            };
            return { record: await start("녹화하지 못했습니다.", "record"), other: await start("가져오지 못했습니다.", "import") };
        """
        self.assertEqual(self.probe(probe), {"record": "", "other": "가져오지 못했습니다."})

    def test_a_file_that_could_not_be_imported_is_still_told_after_the_app_goes_to_the_one_that_was(self):
        """여러 파일을 놓았는데 하나만 가져왔으면 앱은 그 회의로 간다. 화면을 옮기면 막대 아래의 알림을 내리지만,
        이것은 앱이 스스로 옮긴 것이다. 실패한 파일의 알림까지 내리면 좁은 창에서는 모두 가져온 것으로 보인다. 사용자가 화면을 옮기면 내린다."""
        probe = self.BAR + self.SOUND + """
            await bring([new File([sound.buffer], "talk.wav"), new File(["x"], "notes.xyz")]);
            await until(() => moves === 1);
            const out = { moved: location.hash.startsWith("#/m/"), told: line(), side: $("import-note").textContent };
            location.hash = "#/settings";
            await until(() => moves === 2);
            return { ...out, after: line() };
        """
        got = self.probe(probe)
        self.assertTrue(got["moved"], got)
        self.assertTrue(got["side"], got)
        self.assertEqual((got["told"], got["after"]), (got["side"], ""), got)

    def test_the_same_holds_for_files_chosen_in_the_file_window(self):
        """파일 창에서 여러 개를 골랐을 때도 같다. 서랍을 연 채 골랐어도, 가져온 회의로 가며 서랍이 닫힌 뒤에 실패한 파일이 막대 아래에 보인다."""
        probe = self.BAR + self.SOUND + """
            const got = await upload(new File([sound.buffer], "talk.wav"));
            await refresh();
            state.options.picker = true;
            bringHere = async () => ({ picked: [{ id: got.id, name: "talk.wav" }, { name: "notes.xyz", error: "녹화나 녹음 파일이 아닙니다." }] });
            openSide("import");
            await openImport();
            await until(() => moves === 1);
            return { moved: location.hash === "#/m/" + got.id, open: document.body.classList.contains("side-open"), told: line() };
        """
        self.assertEqual(self.probe(probe), {"moved": True, "open": False, "told": "notes.xyz: 녹화나 녹음 파일이 아닙니다."})

    def test_a_link_that_opens_a_new_window_goes_to_the_browser_once(self):
        """「OpenAI API 키 만들기」처럼 새 창으로 여는 링크: 웹뷰에는 새 창이 없다. 브라우저로 넘기고 앱의 화면은 그대로 둔다."""
        import json
        probe = """
            const until = async (test) => { for (let i = 0; i < 100 && !test(); i++) await new Promise((r) => setTimeout(r, 100)); return test(); };
            location.hash = "#/settings";
            (await until(() => document.querySelector("input[name=provider][value=api]"))).click();
            const link = await until(() => document.querySelector("#panel a[target=_blank]"));
            link.click();
            await new Promise((r) => setTimeout(r, 500));
            return { href: link.href, still: location.hash };
        """
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = said(got.stdout)
        found = json.loads(next(line for line in lines if line.startswith("probe "))[len("probe "):])
        self.assertEqual(found["still"], "#/settings")
        self.assertTrue(found["href"].startswith("https://"), found)
        self.assertEqual([line for line in lines if line.startswith("outside ")], ["outside " + found["href"]])

    def test_the_official_page_and_the_license_open_in_the_browser(self):
        """옆 칸 맨 아래의 두 링크: 앱 안에서 GitHub를 열지 않고 브라우저로 넘긴다"""
        import json
        probe = """
            const until = async (test) => { for (let i = 0; i < 100 && !test(); i++) await new Promise((r) => setTimeout(r, 100)); return test(); };
            await until(() => document.querySelectorAll(".side-about a").length === 2);
            const links = [...document.querySelectorAll(".side-about a")];
            for (const link of links) { link.click(); await new Promise((r) => setTimeout(r, 300)); }
            return { links: links.map((a) => a.href), here: location.host.startsWith("127.0.0.1") };
        """
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = said(got.stdout)
        found = json.loads(next(line for line in lines if line.startswith("probe "))[len("probe "):])
        home = "https://github.com/Jihun-s/local-meeting-scribe"
        self.assertEqual(found, {"links": [home, home + "/blob/main/LICENSE"], "here": True})
        self.assertEqual([line for line in lines if line.startswith("outside ")], ["outside " + link for link in found["links"]])

    def test_the_setup_screen_names_this_app_as_the_one_to_allow(self):
        """macOS는 권한을 이 앱에 준다. 준비 화면이 켜라고 알려 주는 이름도 이 앱이어야 한다."""
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": "return (await (await fetch('/api/setup')).json()).host"})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn('probe "Meeting Scribe"', said(got.stdout))

    def probe(self, js, env=None, seconds=60):
        """화면에서 조각을 돌린 답만 받고 앱을 끝낸다 (그 뒤의 녹화 시험은 보지 않는다)"""
        import json
        import time
        proc = subprocess.Popen([str(BIN), "--selftest"], env={**(env or self.env), "SCRIBE_SELFTEST_JS": js}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        end = time.monotonic() + seconds
        seen = []
        while time.monotonic() < end:
            line = proc.stdout.readline()
            if not line:
                break
            seen.append(line)
            if line.startswith("@shell probe "):
                return json.loads(line[len("@shell probe "):])
        self.fail("화면의 답을 받지 못했다:\n" + "".join(seen))

    SETUP_PROBE = """
        const wait = (ms) => new Promise((r) => setTimeout(r, ms));
        for (let i = 0; i < 60 && !(location.hash === "#/setup" && document.querySelector(".step button")); i++) await wait(100);
        const panel = document.querySelector("#panel");
        return { hash: location.hash, buttons: [...panel.querySelectorAll("button")].map((b) => b.innerText), text: panel.innerText };
    """

    def test_a_first_launch_without_the_permission_starts_at_the_setup_screen(self):
        """처음 연 사람에게는 무엇부터 해야 하는지 보여 준다: 녹화 권한이 없고 회의도 없으면 준비 화면이 첫 화면이다."""
        self.fake.put("state", "screen=missing mic=unasked")
        got = self.probe(self.SETUP_PROBE)
        self.assertEqual(got["hash"], "#/setup")
        self.assertIn("켜러 가기", got["buttons"])

    def test_the_setup_screen_helps_when_the_app_is_not_in_the_list_or_was_replaced(self):
        self.fake.put("state", "screen=missing mic=unasked")
        got = self.probe(self.SETUP_PROBE)
        self.assertIn("Finder에서 앱 보기", got["buttons"])
        self.assertNotIn("지우고", got["text"])       # 처음 켜는 사람에게는 이전 권한 기록 이야기를 하지 않는다
        self.assertIn((ROOT / "VERSION").read_text(encoding="utf-8").strip(), got["text"])

    def test_after_one_try_that_did_not_help_the_setup_screen_offers_to_clear_the_old_record(self):
        """켜져 있는데도 안 될 때(업데이트로 앱이 바뀐 뒤): 한 번 켜러 갔다 온 뒤에 이전 권한 기록을 지우는 방법을 보여 준다."""
        self.fake.put("state", "screen=missing mic=unasked")
        asked = """
        rec.setup = { ...rec.setup, asked: ["screen"] };
        renderSetup();
        const panel"""
        got = self.probe(self.SETUP_PROBE.replace("const panel", asked))
        self.assertIn("지우고", got["text"])
        self.assertIn("이전 권한 기록 지우고 다시 요청", got["buttons"])

    STEP_PROBE = """
        const wait = (ms) => new Promise((r) => setTimeout(r, ms));
        for (let i = 0; i < 60 && !(location.hash === "#/setup" && document.querySelector(".step button")); i++) await wait(100);
        const steps = [...document.querySelectorAll("#panel .step")].map((s) => (
          { title: s.querySelector("strong").innerText, now: s.classList.contains("now"), later: s.classList.contains("later") }));
        return { hash: location.hash, steps };
    """

    def test_the_step_to_do_now_stands_out_and_the_later_ones_wait(self):
        self.fake.put("state", "screen=missing mic=unasked")
        got = self.probe(self.STEP_PROBE)
        self.assertEqual([(s["title"][:2], s["now"], s["later"]) for s in got["steps"][:3]], [("1.", True, False), ("2.", False, True), ("3.", False, True)])

    def test_a_first_launch_goes_on_to_the_microphone_once_the_screen_permission_is_on(self):
        """권한을 켠 뒤 macOS가 앱을 다시 열게 해도 다음 단계에서 잇는다: 단계는 적어 둔 위치가 아니라 지금의 권한 상태에서 정한다."""
        self.fake.put("state", "screen=granted mic=unasked")
        got = self.probe(self.STEP_PROBE)
        self.assertEqual(got["hash"], "#/setup")
        self.assertEqual([s["title"] for s in got["steps"] if s["now"]], ["2. 마이크"])

    def test_inside_the_app_the_setup_screen_offers_to_reopen_and_to_update_the_app(self):
        self.fake.put("state", "screen=missing mic=unasked")
        buttons = self.probe(self.SETUP_PROBE)["buttons"]
        self.assertIn("앱 다시 열기", buttons)      # 권한 목록을 고친 뒤 손으로 끄고 켜지 않게
        self.assertIn("업데이트…", buttons)

    def test_when_the_three_steps_are_done_the_screen_says_so_and_offers_to_start(self):
        self.fake.put("state", "screen=missing mic=unasked")
        done = """
        rec.setup = { ...rec.setup, permissions: { screen: "granted", mic: "granted" }, trial: { state: "done", ok: true, system: -20, mic: -30 } };
        renderSetup();
        const panel"""
        got = self.probe(self.SETUP_PROBE.replace("const panel", done))
        self.assertIn("준비가 끝났습니다", got["text"])
        self.assertIn("시작하기", got["buttons"])
        self.assertNotIn("켜러 가기", got["buttons"])

    def test_with_the_permission_in_place_the_first_screen_is_not_the_setup(self):
        got = self.probe("await new Promise((r) => setTimeout(r, 1500)); return { hash: location.hash };")
        self.assertEqual(got["hash"], "")

    def test_someone_who_already_has_meetings_is_not_sent_to_the_setup_screen(self):
        """받아쓰기만 쓰는 사람도 있다(녹화 권한 없이 파일을 넣는다). 회의가 있으면 늘 하던 대로 회의를 연다."""
        import wave
        self.rec.mkdir(parents=True)
        with wave.open(str(self.rec / "2026-01-02 030405 시험.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\0\0" * 16000)
        self.fake.put("state", "screen=missing mic=unasked")
        got = self.probe("await new Promise((r) => setTimeout(r, 1500)); return { hash: location.hash };")
        self.assertRegex(got["hash"], r"^#/m/[0-9a-f]{16}")

    def test_the_address_with_its_key_is_never_printed(self):
        got = self.run_shell()
        self.assertNotIn("key=", got.stdout + got.stderr)

    def test_a_missing_program_folder_is_reported_instead_of_hanging(self):
        got = self.run_shell(env={**self.env, "SCRIBE_REPO": str(self.tmp / "nowhere")}, timeout=20)
        self.assertNotEqual(got.returncode, 0)
        self.assertTrue(any(line.startswith("failed") for line in said(got.stdout)), got.stdout)

    def test_a_server_that_dies_at_start_is_reported_with_what_it_said(self):
        broken = self.tmp / "repo"
        (broken / ".venv" / "bin").mkdir(parents=True)
        (broken / "scribe").mkdir()
        (broken / "scribe" / "cli.py").write_text("import sys\nprint('설정을 읽지 못했습니다', file=sys.stderr)\nsys.exit(3)\n", encoding="utf-8")
        os.symlink(sys.executable, broken / ".venv" / "bin" / "python")
        got = self.run_shell(env={**self.env, "SCRIBE_REPO": str(broken)}, timeout=20)
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("server exited 3", said(got.stdout))
        self.assertIn("설정을 읽지 못했습니다", got.stdout)

    def test_killing_the_app_does_not_leave_the_server_behind(self):
        import signal
        import time
        proc = subprocess.Popen([str(BIN), "--selftest"], env={**self.env, "SCRIBE_SELFTEST_JS": "await new Promise(() => {})"},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
        self.assertEqual(proc.stdout.readline().strip(), "@shell server started")

        def servers():
            out = subprocess.run(["pgrep", "-P", str(proc.pid), "-f", "cli.py app"], capture_output=True, text=True).stdout.split()
            return [int(pid) for pid in out]
        child = servers()
        self.assertEqual(len(child), 1)
        proc.send_signal(signal.SIGKILL)   # 강제 종료: 앱은 아무것도 정리하지 못한다
        proc.wait()
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if subprocess.run(["ps", "-p", str(child[0])], capture_output=True).returncode != 0:
                return
            time.sleep(0.1)
        os.kill(child[0], signal.SIGTERM)
        self.fail("앱이 죽은 뒤에도 서버가 남아 있었다")

    def test_building_again_without_changes_keeps_the_same_app(self):
        """임시 서명은 만들 때마다 달라진다. 소스가 그대로면 다시 만들지 않아야 macOS 권한이 남는다."""
        first = subprocess.run([str(MAC / "build.sh")], capture_output=True, text=True, timeout=600)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = BIN.stat().st_mtime_ns
        again = subprocess.run([str(MAC / "build.sh")], capture_output=True, text=True, timeout=600)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("이미 최신", again.stdout)
        self.assertEqual(BIN.stat().st_mtime_ns, before)

    def test_building_from_the_repo_folder_by_a_relative_path_is_the_same_app(self):
        """문서가 알려 주는 대로 저장소 폴더에서 `shell/mac/build.sh`로 불러도 프로그램 폴더가 틀어지지 않고, 다시 만들지도 않는다."""
        first = subprocess.run([str(MAC / "build.sh")], capture_output=True, text=True, timeout=600)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = BIN.stat().st_mtime_ns
        again = subprocess.run(["shell/mac/build.sh"], cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("이미 최신", again.stdout)
        self.assertEqual(BIN.stat().st_mtime_ns, before)

    def test_opened_as_the_user_opens_it_the_app_finds_its_program_folder(self):
        """사용자는 Finder에서 연다: SCRIBE_REPO도, 터미널의 PATH·언어 설정도 없다. 프로그램 폴더 안에 있는 앱은 그 폴더로 서버를 띄워야 한다."""
        keep = ("HOME", "XDG_CONFIG_HOME", "MEETING_SCRIBE_HOME", "SCRIBE_RECORD_BIN")
        env = {**{k: self.env[k] for k in keep}, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        got = self.run_shell(env=env)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[-3:], ["recording", "stopped ok", "server exited 0"])

    def test_the_bundle_says_why_it_wants_the_microphone_and_which_folder_it_runs(self):
        import plistlib
        with open(APP / "Contents" / "Info.plist", "rb") as f:
            info = plistlib.load(f)
        self.assertEqual(info["CFBundleExecutable"], "MeetingScribe")
        for key in ("NSMicrophoneUsageDescription", "NSAudioCaptureUsageDescription"):
            self.assertIn("saved on this Mac", info[key])
        self.assertEqual(info["LSMinimumSystemVersion"], "15.0")

    # --- 어디에 놓여도 같은 앱: 만든 PC의 경로를 품지 않고, 프로그램 폴더는 실행할 때 찾는다 ---

    def finder_env(self):
        keep = ("HOME", "XDG_CONFIG_HOME", "MEETING_SCRIBE_HOME", "SCRIBE_RECORD_BIN")
        return {**{k: self.env[k] for k in keep}, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "SCRIBE_RELEASES": "http://127.0.0.1:9/none"}   # 업데이트 화면이 새 판을 물어도 밖으로 나가지 않는다

    def placed(self):
        """~/Applications에 둔 것처럼, 프로그램 폴더 밖으로 복사한 앱의 실행 파일"""
        app = self.tmp / "Applications" / APP.name
        shutil.copytree(APP, app, symlinks=True)
        return app / "Contents" / "MacOS" / "MeetingScribe"

    def test_the_bundle_holds_no_path_of_the_mac_that_built_it(self):
        self.assertFalse((APP / "Contents" / "Resources" / "repo-path").exists())
        for f in APP.rglob("*"):
            if f.is_file():
                self.assertNotIn(str(ROOT.parent).encode(), f.read_bytes(), f)

    def test_the_binaries_run_on_macos_15(self):
        """배포 묶음의 실행 파일은 만든 PC보다 오래된 macOS에서도 돌아야 한다 (녹화 도구의 마이크 캡처가 15부터)."""
        if not shutil.which("otool"):
            self.skipTest("otool이 없다")
        for binary in (BIN, ROOT / "recorder" / "mac" / "scribe-record"):
            out = subprocess.run(["otool", "-l", str(binary)], capture_output=True, text=True).stdout
            self.assertRegex(out, r"minos 15\.0\b", binary)

    def test_an_app_placed_outside_finds_the_program_by_the_note(self):
        note = self.tmp / "cfg" / "local-meeting-scribe" / "program-path"
        note.write_text(f"{ROOT}\n", encoding="utf-8")
        got = subprocess.run([str(self.placed()), "--selftest"], env=self.finder_env(), capture_output=True, text=True, timeout=90)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[-3:], ["recording", "stopped ok", "server exited 0"])

    def test_an_app_placed_outside_falls_back_to_the_usual_program_folder(self):
        usual = self.tmp / "home" / ".local" / "share" / "local-meeting-scribe"
        usual.parent.mkdir(parents=True)
        os.symlink(ROOT, usual)
        got = subprocess.run([str(self.placed()), "--selftest"], env=self.finder_env(), capture_output=True, text=True, timeout=90)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[-1], "server exited 0")

    def test_a_note_that_points_nowhere_does_not_hide_the_usual_folder(self):
        (self.tmp / "cfg" / "local-meeting-scribe" / "program-path").write_text(str(self.tmp / "moved-away") + "\n", encoding="utf-8")
        usual = self.tmp / "home" / ".local" / "share" / "local-meeting-scribe"
        usual.parent.mkdir(parents=True)
        os.symlink(ROOT, usual)
        got = subprocess.run([str(self.placed()), "--selftest"], env=self.finder_env(), capture_output=True, text=True, timeout=90)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    # --- 처음 켰을 때: 프로그램이 없으면 앱이 스스로 설치한다 (DMG로 받은 사람의 길) ---

    def setup_text(self, out, last=False):
        import json
        found = [line for line in said(out) if line.startswith("setup text ")]
        self.assertTrue(found, out)
        return json.loads(found[-1 if last else 0][len("setup text "):])

    def fake_package(self, body, version=None):
        """앱이 품은 get.sh가 받는 묶음의 가짜: 안의 tools/setup.sh가 body를 돌린다. version을 주면 VERSION도 넣는다"""
        src = self.tmp / "pkg"
        shutil.rmtree(src, ignore_errors=True)
        (src / "tools").mkdir(parents=True)
        (src / "tools" / "setup.sh").write_text("#!/bin/zsh\n" + body, encoding="utf-8")
        if version:
            (src / "VERSION").write_text(version + "\n", encoding="utf-8")
        out = self.tmp / "pkg.tar.gz"
        subprocess.run(["tar", "-czf", str(out), "-C", str(src), "."], check=True)
        return out

    def first_launch(self, binary, timeout=120, args=(), **env):
        return subprocess.run([str(binary), "--selftest", *args], env={**self.finder_env(), "TMPDIR": str(self.tmp), **env}, capture_output=True, text=True, timeout=timeout)

    def away(self):
        """받은 디스크 이미지에서 바로 연 것처럼: macOS가 임시 자리(AppTranslocation)에서 돌리는 앱"""
        app = self.tmp / "AppTranslocation" / "0A1B2C" / "d" / APP.name
        shutil.copytree(APP, app, symlinks=True)
        return app / "Contents" / "MacOS" / "MeetingScribe"

    def note(self, name, value):
        folder = self.tmp / "cfg" / "local-meeting-scribe"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"{value}\n", encoding="utf-8")

    def test_the_bundle_carries_the_installer_and_an_icon(self):
        import plistlib
        res = APP / "Contents" / "Resources"
        self.assertEqual((res / "get.sh").read_bytes(), (ROOT / "get.sh").read_bytes())
        self.assertTrue((res / "AppIcon.icns").is_file())
        with open(APP / "Contents" / "Info.plist", "rb") as f:
            self.assertEqual(plistlib.load(f)["CFBundleIconFile"], "AppIcon")

    def test_an_app_with_no_program_anywhere_offers_to_install_it(self):
        got = self.first_launch(self.placed(), timeout=30)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[0], "setup shown install")
        text = self.setup_text(got.stdout)
        self.assertIn("설치 시작", text)
        self.assertIn("3.5GB", text)                                   # 얼마나 받는지 먼저 말한다
        self.assertIn(".local/share/local-meeting-scribe", text)       # 어디에 두는지
        self.assertIn("이 Mac 안에서 처리합니다", text)
        self.assertIn("외부 AI를 사용하면 회의 내용이 해당 서버를 거칩니다", text)
        self.assertFalse((self.tmp / "home" / ".local").exists())      # 누르기 전에는 아무것도 받지 않는다

    def test_the_first_launch_installs_with_progress_and_then_opens_the_screen(self):
        log = self.tmp / "setup.log"
        pkg = self.fake_package(f"""
print -r -- "from_app=$SCRIBE_FROM_APP app_dir=$SCRIBE_APP_DIR args=$*" > "{log}"
print -- "[설치] 1/5 Python 환경"
print -- "[설치] 2/5 패키지 (고정된 버전. 처음에는 몇 분 걸립니다)"
print -- "[설치] 3/5 녹화 도구와 앱"
print -- "[설치] 4/5 모델"
print -- "[모델] 받아쓰기 받는 중: 1.2GB / 3.1GB (38%)"
print -- "[설치] 5/5 앱 설치"
mkdir -p "$XDG_CONFIG_HOME/local-meeting-scribe"
print -r -- "{ROOT}" > "$XDG_CONFIG_HOME/local-meeting-scribe/program-path"
print -- "[설치 완료] Meeting Scribe 9.9.9"
""")
        binary = self.placed()
        got = self.first_launch(binary, SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = said(got.stdout)
        self.assertEqual(lines[0], "setup shown install")
        self.assertEqual([line for line in lines if line.startswith("setup step ")], [f"setup step {i}" for i in range(6)])
        self.assertIn("setup percent 38", lines)
        self.assertIn("setup done", lines)
        self.assertEqual(lines[-3:], ["recording", "stopped ok", "server exited 0"])   # 설치 뒤에는 평소와 같은 길
        # 앱이 있는 폴더를 알려 주고(다른 곳에 하나 더 두지 않게), 앱이 부른 설치라고 알리고, 끝에 앱을 열지 말라고 한다
        self.assertEqual(log.read_text(encoding="utf-8").strip(), f"from_app=1 app_dir={binary.parents[3]} args=--no-open")
        self.assertNotIn("key=", got.stdout + got.stderr)

    def test_an_install_that_fails_says_why_and_offers_to_try_again(self):
        pkg = self.fake_package('print -- "[설치] 1/5 Python 환경"\nprint -u2 -- "uv를 받지 못했습니다. 네트워크를 확인하세요."\nexit 1\n')
        got = self.first_launch(self.placed(), SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertNotEqual(got.returncode, 0)
        failed = [line for line in said(got.stdout) if line.startswith("setup failed")]
        self.assertTrue(failed, got.stdout)
        text = self.setup_text(got.stdout, last=True)
        self.assertIn("uv를 받지 못했습니다", text)
        self.assertIn("다시 시도", text)

    def test_an_install_that_ends_without_a_program_is_a_failure_not_a_blank_screen(self):
        pkg = self.fake_package('print -- "[설치 완료] 그런데 아무것도 두지 않았다"\n')
        got = self.first_launch(self.placed(), SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertNotEqual(got.returncode, 0)
        self.assertTrue([line for line in said(got.stdout) if line.startswith("setup failed")], got.stdout)

    def test_an_app_opened_from_the_disk_image_installs_a_copy_and_reopens_that_one(self):
        """DMG 안에서 바로 연 앱: 옮기라고 하지 않는다. 설치가 ~/Applications 에 놓은 앱으로 넘어간다(권한이 앱의 자리에 묶이므로)."""
        log, apps = self.tmp / "setup.log", self.tmp / "home" / "Applications"
        pkg = self.fake_package(f"""
print -r -- "app_dir=${{SCRIBE_APP_DIR:-}}" > "{log}"
mkdir -p "{apps}"
cp -R "{APP}" "{apps}/"
mkdir -p "$XDG_CONFIG_HOME/local-meeting-scribe"
print -r -- "{ROOT}" > "$XDG_CONFIG_HOME/local-meeting-scribe/program-path"
print -r -- "{apps}" > "$XDG_CONFIG_HOME/local-meeting-scribe/app-dir"
print -- "[설치 완료] Meeting Scribe"
""")
        got = self.first_launch(self.away(), SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = said(got.stdout)
        self.assertEqual(lines[0], "setup shown install")
        self.assertIn("~/Applications", self.setup_text(got.stdout))                # 앱이 어디로 가는지 먼저 말한다
        self.assertEqual(log.read_text(encoding="utf-8").strip(), "app_dir=")       # 임시 자리를 앱 폴더라고 알리지 않는다
        self.assertEqual(lines[-1], f"relaunch {apps / APP.name}")
        self.assertNotIn("recording", lines)                                        # 임시 자리에서는 서버를 띄우지 않는다

    def test_an_installed_app_opened_again_from_the_disk_image_hands_over_at_once(self):
        apps = self.tmp / "elsewhere"
        shutil.copytree(APP, apps / APP.name, symlinks=True)
        self.note("program-path", ROOT)
        self.note("app-dir", apps)
        got = self.first_launch(self.away(), timeout=30)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout), [f"relaunch {apps / APP.name}"])

    def test_a_different_build_on_the_disk_image_offers_to_update_before_handing_over(self):
        apps = self.tmp / "elsewhere"
        shutil.copytree(APP, apps / APP.name, symlinks=True)
        (apps / APP.name / "Contents" / "Resources" / "build-stamp").write_text("an-older-build\n", encoding="utf-8")
        self.note("program-path", ROOT)
        self.note("app-dir", apps)
        got = self.first_launch(self.away(), timeout=30)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[0], "setup shown update")

    def test_an_app_kept_outside_the_applications_folder_stays_where_the_user_put_it(self):
        log = self.tmp / "setup.log"
        pkg = self.fake_package(f'print -r -- "app_dir=$SCRIBE_APP_DIR" > "{log}"\nexit 1\n')
        app = self.tmp / "Desktop" / APP.name
        shutil.copytree(APP, app, symlinks=True)
        self.first_launch(app / "Contents" / "MacOS" / "MeetingScribe", SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(log.read_text(encoding="utf-8").strip(), f"app_dir={self.tmp / 'Desktop'}")

    # --- 받은 디스크 이미지가 깔린 프로그램보다 새 판이면: 앱이 같아도 업데이트 화면부터 ---

    def program(self, version):
        """판 번호와 Python이 있는 가짜 프로그램 폴더 (실행하지는 않는다)"""
        prog = self.tmp / "prog"
        (prog / ".venv" / "bin").mkdir(parents=True)
        support.executable(prog / ".venv" / "bin" / "python", "raise SystemExit(1)\n")
        (prog / "VERSION").write_text(version + "\n", encoding="utf-8")
        (prog / "scribe").mkdir()
        (prog / "scribe" / "cli.py").write_text("", encoding="utf-8")
        self.note("program-path", prog)
        return prog

    def disk(self, version, name="Meeting Scribe"):
        """붙은 디스크 이미지: <볼륨>/Meeting Scribe.app 과 판 번호 쪽지 .version"""
        vol = self.tmp / "Volumes" / name
        (vol / APP.name).mkdir(parents=True, exist_ok=True)
        (vol / ".version").unlink(missing_ok=True)
        if version is not None:
            (vol / ".version").write_text(version + "\n", encoding="utf-8")
        return {"SCRIBE_VOLUMES": str(self.tmp / "Volumes")}

    def test_a_newer_disk_image_offers_to_update_even_when_the_app_is_the_same(self):
        apps = self.tmp / "elsewhere"
        shutil.copytree(APP, apps / APP.name, symlinks=True)   # 놓아 둔 앱이 디스크 이미지의 앱과 같다(앱은 판마다 바뀌지 않는다)
        self.program("0.3.1")
        self.note("app-dir", apps)
        got = self.first_launch(self.away(), timeout=30, **self.disk("0.4.0"))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[0], "setup shown update")

    def test_the_app_dragged_out_of_a_newer_disk_image_offers_to_update_too(self):
        self.program("0.3.1")
        got = self.first_launch(self.placed(), timeout=30, **self.disk("0.10.0", name="Meeting Scribe 1"))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[0], "setup shown update")

    def test_a_disk_image_no_newer_than_the_program_changes_nothing(self):
        apps = self.tmp / "elsewhere"
        shutil.copytree(APP, apps / APP.name, symlinks=True)
        self.program("0.4.0")
        self.note("app-dir", apps)
        for version in ("0.4.0", "0.3.9", None, "not a version"):
            with self.subTest(version=version):
                shutil.rmtree(self.tmp / "AppTranslocation", ignore_errors=True)
                got = self.first_launch(self.away(), timeout=30, **self.disk(version))
                self.assertEqual(said(got.stdout), [f"relaunch {apps / APP.name}"])

    # --- 업데이트: 메뉴의 「업데이트…」가 앱을 --update로 다시 연다 ---

    def test_an_update_asks_first_then_brings_the_program_in_place_up_to_date(self):
        prog, log = self.tmp / "prog", self.tmp / "setup.log"
        prog.mkdir()
        for name in ("scribe", ".venv"):
            os.symlink(ROOT / name, prog / name)
        self.note("program-path", prog)
        pkg = self.fake_package(f'print -r -- "dir=$SCRIBE_DIR from_app=$SCRIBE_FROM_APP args=$*" > "{log}"\nprint -- "[설치] 1/5 Python 환경"\nprint -- "[설치 완료] Meeting Scribe"\n', version="0.4.1")
        binary = self.placed()
        asked = self.first_launch(binary, timeout=30, args=["--update"], SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(said(asked.stdout)[0], "setup shown update")
        text = self.setup_text(asked.stdout)
        self.assertIn("업데이트 시작", text)
        self.assertIn("취소", text)
        self.assertIn("회의 자료와 설정은 유지됩니다", text)               # 내 자료는 건드리지 않는다고 말한다
        self.assertFalse(log.exists())                           # 누르기 전에는 아무것도 하지 않는다
        got = self.first_launch(binary, args=["--update"], SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(log.read_text(encoding="utf-8").strip(), f"dir={prog} from_app=1 args=--no-open")
        self.assertEqual(said(got.stdout)[-1], "server exited 0")   # 끝나면 평소대로 화면을 연다

    # --- 업데이트 화면은 받기 전에 새 판이 있는지 묻는다 (get.sh --latest) ---

    def test_the_update_screen_names_the_newer_version_before_anything_is_downloaded(self):
        log = self.tmp / "setup.log"
        self.program("0.4.0")
        pkg = self.fake_package(f'print -- ran > "{log}"\n', version="0.4.1")
        got = self.first_launch(self.placed(), timeout=30, args=["--update"], SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(said(got.stdout)[:2], ["setup shown update", "update latest 0.4.1 have 0.4.0"])
        text = self.setup_text(got.stdout)
        self.assertIn("새 버전(0.4.1)이 있습니다. 현재 버전은 0.4.0입니다.", text)   # Windows의 업데이트 창과 같은 말
        self.assertIn("업데이트 시작", text)
        self.assertFalse(log.exists())

    def test_an_up_to_date_program_is_left_alone_unless_asked_to_reinstall(self):
        log = self.tmp / "setup.log"
        self.program("0.4.1")
        pkg = self.fake_package(f'print -- ran > "{log}"\nprint -- "[설치 완료] Meeting Scribe"\n', version="0.4.1")
        binary = self.placed()
        got = self.first_launch(binary, timeout=30, args=["--update"], SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(said(got.stdout)[:2], ["setup shown update", "update latest 0.4.1 have 0.4.1"])
        text = self.setup_text(got.stdout)
        self.assertIn("최신 버전을 사용하고 있습니다(0.4.1)", text)
        self.assertIn("닫기", text)
        self.assertIn("다시 설치", text)
        self.assertNotIn("업데이트 시작", text)
        got = self.first_launch(binary, args=["--update"], SCRIBE_SELFTEST_SETUP="cancel", SCRIBE_PACKAGE=str(pkg))
        self.assertTrue(said(got.stdout)[-1].startswith("server exited"), got.stdout + got.stderr)   # 닫기: 받지 않고 평소대로 연다(가짜 Python이라 서버는 곧 끝난다)
        self.assertFalse(log.exists())
        got = self.first_launch(binary, args=["--update"], SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertIn("setup done", said(got.stdout), got.stdout + got.stderr)
        self.assertTrue(log.exists())                                # 다시 설치: 같은 판을 받아 다시 설치한다

    def test_an_app_opened_from_the_disk_image_still_offers_to_install_when_only_the_app_is_missing(self):
        """앱만 지우고 디스크 이미지를 다시 연 사람: 프로그램이 최신이어도 앱을 놓아야 하므로 「최신 버전을 사용하고 있습니다」로 끝내지 않는다."""
        self.program("0.4.1")
        pkg = self.fake_package("exit 0\n", version="0.4.1")
        got = self.first_launch(self.away(), timeout=30, SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(said(got.stdout)[:2], ["setup shown update", "update latest 0.4.1 have 0.4.1"])
        text = self.setup_text(got.stdout)
        self.assertIn("업데이트 시작", text)
        self.assertIn("최신 버전을 내려받아 설치합니다", text)
        self.assertNotIn("최신 버전을 사용하고", text)
        self.assertNotIn("새 버전", text)                          # 새 판이 나온 것도 아니다

    def test_when_the_releases_cannot_be_read_it_points_to_the_release_page_instead_of_installing(self):
        """Windows의 업데이트 창과 같다: 최신 판을 모르면 바로 설치하지 않고 GitHub에서 보게 한다"""
        self.program("0.4.0")
        pkg = self.fake_package("exit 0\n")                          # VERSION이 없다: 판을 모른다
        for binary, close in ((self.placed(), "닫기"), (self.away(), "끝내기")):   # 디스크 이미지에서 연 앱은 닫고 갈 화면이 없다
            with self.subTest(close=close):
                got = self.first_launch(binary, timeout=30, args=["--update"], SCRIBE_SELFTEST_SETUP="page", SCRIBE_PACKAGE=str(pkg))
                lines = said(got.stdout)
                self.assertEqual(lines[:2], ["setup shown update", "update latest unknown have 0.4.0"])
                text = self.setup_text(got.stdout)
                self.assertIn("업데이트를 확인할 수 없습니다", text)
                self.assertIn("현재 버전은 0.4.0입니다", text)               # GitHub에서 본 것과 견줄 수 있게
                self.assertIn("GitHub에서 확인", text)
                self.assertIn(close, text)
                self.assertNotIn("업데이트 시작", text)
                self.assertEqual(lines[-1], "outside https://github.com/Jihun-s/local-meeting-scribe/releases/latest")
                self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    def test_the_release_page_is_where_the_installer_looks(self):
        import re
        there = re.search(r"SCRIBE_RELEASES:-(https://[^}]+)", (ROOT / "get.sh").read_text(encoding="utf-8")).group(1)
        self.assertIn(f'"{there}/latest"', (ROOT / "shell" / "mac" / "main.swift").read_text(encoding="utf-8"))

    def test_a_program_that_is_a_git_checkout_is_reinstalled_from_its_own_source_not_overwritten(self):
        prog, log = self.tmp / "prog", self.tmp / "install.log"
        (prog / ".git").mkdir(parents=True)
        for name in ("scribe", ".venv"):
            os.symlink(ROOT / name, prog / name)
        (prog / "install.sh").write_text(f'#!/bin/zsh\nprint -r -- "args=$*" > "{log}"\nprint -- "[설치 완료] Meeting Scribe"\n', encoding="utf-8")
        self.note("program-path", prog)
        pkg = self.fake_package(f'print -- "받아서 덮어썼다" > "{log}"\n')
        got = self.first_launch(self.placed(), args=["--update"], SCRIBE_SELFTEST_SETUP="go", SCRIBE_PACKAGE=str(pkg))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("git pull", self.setup_text(got.stdout))
        self.assertEqual(log.read_text(encoding="utf-8").strip(), "args=--no-open")

    def test_a_program_left_half_installed_is_finished_from_the_same_screen(self):
        """프로그램 폴더는 있는데 Python 환경이 없다(설치가 끊겼다): 받지 않고 그 폴더의 install.sh로 마저 한다."""
        prog, log = self.tmp / "prog", self.tmp / "install.log"
        prog.mkdir()
        os.symlink(ROOT / "scribe", prog / "scribe")
        (prog / "install.sh").write_text(f"""#!/bin/zsh
print -r -- "from_app=$SCRIBE_FROM_APP args=$*" > "{log}"
print -- "[설치] 1/5 Python 환경"
ln -s "{ROOT}/.venv" "${{0:A:h}}/.venv"
print -- "[설치 완료] Meeting Scribe"
""", encoding="utf-8")
        (prog / "install.sh").chmod(0o755)
        (self.tmp / "cfg" / "local-meeting-scribe" / "program-path").write_text(f"{prog}\n", encoding="utf-8")
        got = self.first_launch(self.placed(), SCRIBE_SELFTEST_SETUP="go")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        lines = said(got.stdout)
        self.assertEqual(lines[0], "setup shown repair")
        self.assertEqual(lines[-1], "server exited 0")
        self.assertEqual(log.read_text(encoding="utf-8").strip(), "from_app=1 args=--no-open")

    def test_trying_again_after_a_failed_repair_downloads_the_latest_release(self):
        """설치가 끊긴 폴더의 install.sh가 이 Mac에서 안 되면, 그것만 되풀이해서는 고친 새 릴리스가 닿지 못한다. 「다시 시도」는 받아서 같은 폴더에 설치한다"""
        for git in (False, True):   # git 저장소는 덮어쓰지 않는다
            with self.subTest(git=git):
                prog, log = self.tmp / f"prog-{git}", self.tmp / f"install-{git}.log"
                prog.mkdir()
                if git:
                    (prog / ".git").mkdir()
                os.symlink(ROOT / "scribe", prog / "scribe")
                (prog / "install.sh").write_text(f'#!/bin/zsh\nprint -- "옛 판" >> "{log}"\nprint -- "이 Mac에서는 되지 않습니다"\nexit 1\n', encoding="utf-8")
                self.note("program-path", prog)
                pkg = self.fake_package(f'print -r -- "새 판 $SCRIBE_DIR" >> "{log}"\nexit 1\n')
                shutil.rmtree(self.tmp / "Applications", ignore_errors=True)
                got = self.first_launch(self.placed(), SCRIBE_SELFTEST_SETUP="go go", SCRIBE_PACKAGE=str(pkg))
                self.assertEqual(said(got.stdout)[0], "setup shown repair", got.stdout + got.stderr)
                self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["옛 판", "옛 판"] if git else ["옛 판", f"새 판 {prog}"])

    def dead_program(self, name="prog"):
        """서버가 뜨자마자 끝나는 프로그램 (업데이트가 끊겨 새 코드와 옛 패키지가 섞였을 때처럼)"""
        prog = self.tmp / name
        (prog / "scribe").mkdir(parents=True)
        (prog / "scribe" / "cli.py").write_text("import sys\nprint('패키지가 없습니다')\nsys.exit(3)\n", encoding="utf-8")
        os.symlink(ROOT / ".venv", prog / ".venv")
        self.note("program-path", prog)
        return prog

    def test_when_the_server_cannot_start_the_update_screen_is_one_click_away(self):
        """그 화면은 켜져 있는 앱의 메뉴에서만 열렸다: 켜지지 않는 앱은 스스로 다시 설치할 길이 없었다"""
        self.dead_program()
        got = self.first_launch(self.placed(), timeout=60, SCRIBE_SELFTEST_STOPPED="update")
        self.assertEqual(said(got.stdout), ["server exited 3", "relaunch update"], got.stdout + got.stderr)

    def test_an_app_kept_on_another_disk_is_not_taken_for_a_disk_image(self):
        """홈 폴더가 외장 디스크에 있으면 설치한 앱도 /Volumes 아래에 있다. 받은 디스크 이미지는 읽기 전용이다"""
        here = next((v for v in Path("/Volumes").iterdir() if v.is_symlink() and v.resolve() == Path("/")), None)
        if here is None:
            self.skipTest("시동 디스크를 가리키는 이름이 /Volumes에 없다")
        self.dead_program()
        got = self.first_launch(Path(str(here) + str(self.placed())), timeout=60)
        self.assertEqual(said(got.stdout), ["server exited 3"], got.stdout + got.stderr)   # 업데이트 화면이 아니라 서버를 띄운다

    def test_the_screen_can_ask_the_app_to_reopen_itself(self):
        """권한 목록을 고친 뒤 macOS가 앱을 다시 열라고 할 때: 준비 화면의 「앱 다시 열기」. 시험에서는 다시 열지 않고 그 말만 한다."""
        probe = "window.webkit.messageHandlers.scribe.postMessage({ command: 'relaunch' }); await new Promise((r) => setTimeout(r, 300)); return 1;"
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("relaunch", said(got.stdout))

    def test_the_screen_can_ask_for_an_update_like_the_menu_does(self):
        probe = "window.webkit.messageHandlers.scribe.postMessage({ command: 'update' }); await new Promise((r) => setTimeout(r, 300)); return 1;"
        got = self.run_shell(env={**self.env, "SCRIBE_SELFTEST_JS": probe})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("relaunch update", said(got.stdout))

if __name__ == "__main__":
    unittest.main()
