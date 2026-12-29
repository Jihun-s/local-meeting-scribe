"""화면의 글(scribe/app/static/text.*.js): 언어 파일이 바탕(text.ko.js)과 같은 모양인지, 덮어쓰는 틀이 되는지.

글을 읽어 견주는 일은 tests/text_check.js가 node로 한다(node가 없는 PC에서는 건너뛴다).
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "scribe" / "app" / "static"
sys.path.insert(0, str(ROOT / "scribe"))
from app import lang  # noqa: E402

NODE = shutil.which("node")
OTHERS = [code for code in lang.NAMES if code != lang.BASE]


def node(*args):
    got = subprocess.run([NODE, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)   # Windows의 기본 글자표(cp949)로 읽지 않게
    if got.returncode != 0:
        raise AssertionError(got.stderr)
    return got.stdout


class FilesTest(unittest.TestCase):
    def test_every_language_has_its_file(self):
        self.assertEqual(sorted(p.name for p in STATIC.glob("text.*.js")), sorted(f"text.{code}.js" for code in lang.NAMES))


class SameNameTest(unittest.TestCase):
    """한 묶음에 같은 이름이 두 번 있으면 뒤의 것이 말없이 앞의 것을 덮는다: 함수여야 할 글이 글자가 되어 화면이 멈춘다"""

    def test_no_name_is_written_twice_in_one_group(self):
        for file in sorted(STATIC.glob("text.*.js")):
            groups, twice = [], []   # 열려 있는 묶음: (들여쓰기, 나온 이름)
            for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
                hit = re.match(r"( *)([A-Za-z_$][\w$]*|\"[^\"]+\"):", line)
                if not line.strip() or not hit:
                    if re.match(r" *[\])}]", line):   # 묶음이 닫혔다
                        depth = len(line) - len(line.lstrip())
                        groups = [g for g in groups if g[0] <= depth]
                    continue
                depth = len(hit[1])
                groups = [g for g in groups if g[0] <= depth]
                if not groups or groups[-1][0] < depth:
                    groups.append((depth, set()))
                if hit[2] in groups[-1][1]:
                    twice.append(f"{number}줄 {hit[2]}")
                groups[-1][1].add(hit[2])
            self.assertEqual(twice, [], file.name)


class WordingTest(unittest.TestCase):
    def test_external_ai_is_described_plainly(self):
        """「PC 밖으로 나간다」고 적지 않는다: 「회의 내용이 해당 서버를 거칩니다」"""
        import re
        files = [*STATIC.glob("*.js"), *(ROOT / "scribe").glob("*.py"), *(ROOT / "scribe" / "app").glob("*.py"), *ROOT.glob("README*.md"),
                 *(p for ko in (ROOT / "docs").glob("*.ko.md") for p in (ko, ko.with_name(ko.name.replace(".ko.md", ".md"))))]
        for path in files:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(re.search(r"(밖|바깥|외부)으?로 (나가|나갑|나간|보내도)", line), f"{path.name}:{n}")

    def test_the_mac_app_and_disk_image_say_it_the_same_way(self):
        import re
        for name in ("shell/mac/main.swift", "shell/mac/Info.plist", "recorder/mac/Info.plist", "tools/dmg-first-open.txt"):
            with self.subTest(name):
                self.assertIsNone(re.search(r"(밖|바깥|외부)으?로 (나가|나갑|나간)|[Nn]othing leaves", (ROOT / name).read_text(encoding="utf-8")))


class WindowsSettingsNameTest(unittest.TestCase):
    """마이크가 막혔을 때 켜라고 하는 두 스위치. Windows 11의 설정에 적힌 이름과 다르면 그 화면에서 찾지 못한다"""
    NAMES = {"ko": ("마이크 액세스", "데스크톱 앱이 마이크에 액세스하도록 허용"),
             "en": ("Microphone access", "Let desktop apps access your microphone"),
             "ja": ("マイクへのアクセス", "デスクトップ アプリにマイクへのアクセスを許可する"),
             "zh": ("麦克风访问", "允许桌面应用访问麦克风")}   # 「麦克风访问权限」은 Windows 10의 이름

    def test_the_switches_are_called_what_windows_calls_them(self):
        for code, names in self.NAMES.items():
            with self.subTest(code):
                text = (STATIC / f"text.{code}.js").read_text(encoding="utf-8")
                how = re.findall(r"^ {6}micHow: .*$", text, re.M)   # Windows에서 덮어쓰는 글
                self.assertEqual(len(how), 1)
                self.assertEqual(re.findall("[「“]([^」”]+)[」”]", how[0])[1:], list(names))   # 맨 앞은 「설정 열기」 버튼


@unittest.skipUnless(NODE, "node가 있어야 글자 파일을 읽어 볼 수 있다")
class TextTest(unittest.TestCase):
    def test_each_language_matches_the_base_text(self):
        for code in OTHERS:
            with self.subTest(lang=code):
                problems = json.loads(node(str(ROOT / "tests" / "text_check.js"), str(STATIC), code))
                self.assertEqual(problems, [], f"{len(problems)}곳: " + json.dumps(problems[:12], ensure_ascii=False, indent=1))

    def test_a_missing_line_falls_back_to_the_base_and_a_given_one_wins(self):
        script = """
          const fs = require("fs"), vm = require("vm");
          const window = {}; const context = vm.createContext({ window });
          vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);
          const before = window.TEXT.untitled, win = window.TEXT_FOR.win.rec.soundAll;
          window.addText("xx", { meetings: "M", tr: { ready: (name, need) => `${need} to ${name}` } }, { win: { rec: { unavailable: "U" } }, other: { meetings: "O" } });
          const mac = [window.TEXT.meetings, window.TEXT.untitled === before, window.TEXT.tr.ready("ja", 3), typeof window.TEXT.tr.busy];
          window.useTextFor("win");
          console.log(JSON.stringify({ mac, win: [window.TEXT.rec.unavailable, window.TEXT.rec.soundAll === win, window.TEXT.meetings], other: window.TEXT_FOR.other.meetings }));
        """
        got = json.loads(node("-e", script, str(STATIC / "text.ko.js")))
        self.assertEqual(got["mac"], ["M", True, "3 to ja", "function"])
        self.assertEqual(got["win"], ["U", True, "M"])
        self.assertEqual(got["other"], "O")

    def test_the_folder_example_looks_like_a_path_of_that_system(self):
        script = """
          const fs = require("fs"), vm = require("vm");
          const window = {}; const context = vm.createContext({ window });
          for (const f of process.argv.slice(1)) vm.runInContext(fs.readFileSync(f, "utf8"), context);
          const mac = window.TEXT.places.pathExample;
          window.useTextFor("win");
          console.log(JSON.stringify([mac, window.TEXT.places.pathExample]));
        """
        for code in ("ko", *OTHERS):
            with self.subTest(lang=code):
                files = [str(STATIC / "text.ko.js")] + ([] if code == "ko" else [str(STATIC / f"text.{code}.js")])
                mac, win = json.loads(node("-e", script, *files))
                self.assertTrue(mac.startswith("/Users/"), mac)
                self.assertTrue(win.startswith("C:\\Users\\"), win)

    def test_choosing_a_window_tells_what_happens_when_it_closes(self):
        """창을 닫으면 녹화가 끝난다: 소리가 이어진다고 적으면 그 뒤의 회의를 잃는다"""
        from app import recording

        script = """
          const fs = require("fs"), vm = require("vm");
          const window = {}; const context = vm.createContext({ window });
          for (const f of process.argv.slice(1)) vm.runInContext(fs.readFileSync(f, "utf8"), context);
          console.log(JSON.stringify([window.TEXT.rec.chooseIntro, window.TEXT.rec.keepGoing]));
        """
        for code in ("ko", *OTHERS):
            with self.subTest(lang=code):
                files = [str(STATIC / "text.ko.js")] + ([] if code == "ko" else [str(STATIC / f"text.{code}.js")])
                intro, button = json.loads(node("-e", script, *files))
                self.assertIn(button, intro)
                self.assertIn(str(int(recording.SCREEN_GRACE)), intro)

    def test_the_checker_notices_what_can_go_wrong(self):
        """검사기 자신: 빠진 글, 남는 글, 인자 수, 빠진 변수, 섞인 한글을 알아본다."""
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "text.ko.js").write_text("""
          window.TEXT = { locale: "ko-KR", a: "가", b: (name, n) => `${name} ${n}줄`, c: { d: "라", e: ["마", "바"] }, f: (x) => `${x}개`, g: "「…_minutes.previous.md」로 둔다" };
          window.TEXT_FOR = { win: { a: "윈" } };
          window.TEXT_IN = {};
          window.addText = (lang, text, textFor) => { window.TEXT_IN[lang] = { text, textFor }; };
          window.useTextFor = () => {};
        """, encoding="utf-8")
        (tmp / "text.xx.js").write_text("""
          window.addText("xx", { locale: "ko-KR", a: "A 가", b: (name) => `lines`, c: { e: ["M"], z: "extra" }, f: (x) => `items`, g: "kept as “…_minutes.previous.md”" }, {});
        """, encoding="utf-8")
        problems = json.loads(node(str(ROOT / "tests" / "text_check.js"), str(tmp), "xx"))
        found = {(p["where"], p["problem"].split(":")[0]) for p in problems}
        for want in (("a", "한글이 섞여 있다"), ("b", "인자 수가 다르다"), ("c.d", "빠졌다"), ("c.e.1", "빠졌다"), ("c.z", "바탕에 없는 글이다"),
                     ("TEXT_FOR.win", "빠졌다"), ("locale", "바탕과 같은 날짜 형식이다")):
            self.assertIn(want, found, json.dumps(problems, ensure_ascii=False, indent=1))
        self.assertTrue(any(p["where"] == "f" and "번역에 없다" in p["problem"] for p in problems), problems)
        self.assertTrue(any(p["where"] == "b" and "번역에 없다" in p["problem"] for p in problems), problems)
        self.assertFalse(any(p["where"] == "g" for p in problems), problems)   # 파일 이름은 진짜 이름 그대로 적어도 된다


@unittest.skipUnless(NODE, "node가 있어야 화면의 함수를 돌려 볼 수 있다")
class RunFormTest(unittest.TestCase):
    def setUp(self):
        self.form = json.loads(node(str(ROOT / "tests" / "form_check.js"), str(STATIC)))

    def test_nothing_but_elements_reaches_the_page(self):
        """목록에 false가 섞이면 화면에 「false」라는 글자로 찍힌다(replaceChildren)"""
        for state, got in self.form.items():
            self.assertEqual(set(got["parts"]) - {"el"}, set(), state)

    def test_without_a_model_the_step_that_works_comes_first(self):
        for stage in ("recorded", "transcribed"):
            got = self.form[f"없음/{stage}/녹화 있음"]
            self.assertEqual((got["primary"], got["hint"]), (["run.transcribe"], True), stage)
        for state in ("모름/recorded/녹화 있음", "있음/recorded/녹화 있음"):   # 아직 모를 때는 전과 같다
            self.assertEqual((self.form[state]["primary"], self.form[state]["hint"]), (["run.all"], False), state)

    def test_a_meeting_stopped_at_the_speakers_can_be_done_again(self):
        got = self.form["있음/transcribed/녹화 있음"]
        self.assertEqual((sorted(got["buttons"]), got["primary"]), (["run.all", "run.minutes", "run.transcribe"], ["run.minutes"]))
        self.assertEqual(self.form["있음/transcribed/녹화 없음"]["buttons"], ["run.minutes"])


@unittest.skipUnless(NODE, "node가 있어야 화면의 함수를 돌려 볼 수 있다")
class OldPermissionRecordTest(unittest.TestCase):
    """「녹화 준비」의 이전 권한 기록 지우기(Mac): 언제 보이고, 누르면 먼저 묻는가. 일반 앱에는 없는 버튼이라 필요한 때에만 보인다."""

    def setUp(self):
        self.got = json.loads(node(str(ROOT / "tests" / "setup_check.js"), str(STATIC)))

    def test_nothing_but_elements_reaches_the_page(self):
        for state, got in self.got["show"].items():
            self.assertEqual(set(got["parts"]) - {"el"}, set(), state)

    def test_someone_turning_it_on_for_the_first_time_sees_nothing_about_old_records(self):
        got = self.got["show"]["처음"]
        self.assertEqual((got["texts"], got["buttons"]), ([], []))

    def test_after_a_trip_to_settings_that_did_not_help_the_button_appears(self):
        got = self.got["show"]["다녀옴"]
        self.assertEqual((got["texts"], got["buttons"], got["disabled"]), (["setup.staleFix(앱)"], ["setup.forget"], [False]))
        self.assertEqual(self.got["show"]["다녀옴/요청 중"]["disabled"], [True])   # macOS에 묻는 동안에는 누를 수 없다

    def test_without_an_app_to_name_only_the_way_by_hand_is_told(self):
        got = self.got["show"]["다녀옴/앱 모름"]
        self.assertEqual((got["texts"], got["buttons"]), (["setup.stale(앱)"], []))

    def test_after_clearing_it_says_what_to_do_next_and_the_button_is_gone(self):
        for state in ("지움", "지움/다시 묻는 중"):
            got = self.got["show"][state]
            self.assertEqual((got["texts"], got["buttons"]), (["setup.forgot(앱)"], []), state)

    def test_the_button_asks_first_and_cancel_sends_nothing(self):
        got = self.got["cancel"]
        self.assertEqual(got["asked"], [["setup.forgetTitle", "setup.forgetText(앱)", "setup.forgetYes"]])
        self.assertEqual(got["sent"], [])

    def test_saying_yes_clears_the_screen_recording_record_only(self):
        got = self.got["yes"]
        self.assertEqual(len(got["asked"]), 1)
        self.assertEqual(got["sent"], [["/api/setup/forget", {"kind": "screen"}]])

    def test_the_question_names_the_app_and_what_stays_untouched(self):
        script = """
          const fs = require("fs"), vm = require("vm");
          const window = {}; const context = vm.createContext({ window });
          for (const f of process.argv.slice(1)) vm.runInContext(fs.readFileSync(f, "utf8"), context);
          const t = window.TEXT.setup;
          console.log(JSON.stringify([t.forgetTitle, t.forgetText("APP-NAME"), t.forgetYes, t.forget]));
        """
        untouched = {"ko": "마이크", "en": "microphone", "ja": "マイク", "zh": "麦克风"}
        for code in ("ko", *OTHERS):
            with self.subTest(lang=code):
                files = [str(STATIC / "text.ko.js")] + ([] if code == "ko" else [str(STATIC / f"text.{code}.js")])
                title, text, yes, button = json.loads(node("-e", script, *files))
                self.assertTrue(title and yes and yes != button, (title, yes))
                self.assertEqual(text.count("APP-NAME"), 2, text)      # 누구의 기록인지, 지운 뒤 무엇을 다시 켜는지
                self.assertIn(untouched[code], text)                   # 마이크 권한은 그대로라고 말한다


if __name__ == "__main__":
    unittest.main()
