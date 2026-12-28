import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # test_brain의 가짜 서버를 어디서 돌려도 찾게
import cli  # noqa: E402
import home  # noqa: E402
import progress  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_llm.py"

TXT = """[00:00:05] おはようございます 今日はリリースの件です
[00:00:20] クバネティスの設定はステージングで確認します
[00:01:10] ステージングは金曜まで クバネティスも同じです
[00:02:00] では金曜にリリースで
[00:02:30] 本番はドッカーなしで行きます
"""

SPEAKERS = """# Speaker separation (estimated) — speakers: 2 / source: 회의.mp4
# Speaking time: Speaker A 00:01:05, Speaker B 00:01:20

[00:00:05] Speaker A: おはようございます 今日はリリースの件です クバネティスの設定はステージングで確認します

[00:01:10] Speaker B: ステージングは金曜まで クバネティスも同じです では金曜にリリースで 本番はドッカーなしで行きます

"""


class MinutesCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = self.tmp / "prompts.log"
        env = support.env(self.tmp, drop=("FAKE_LLM_BAD",), FAKE_LLM_LOG=self.log)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data = self.tmp / "data"
        self.run_cli("init", self.data)
        self.master = self.data / "terms" / "proj.txt"
        self.master.write_text("# 프로젝트\nDocker = ドッカー   # 컨테이너 실행기\n", encoding="utf-8")
        self.set_brain(f'provider = "command"\ncommand = [{support.toml_string(sys.executable)}, {support.toml_string(FAKE)}]')
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "회의.txt").write_text(TXT, encoding="utf-8")
        (self.work / "회의_speakers.txt").write_text(SPEAKERS, encoding="utf-8")
        self.minutes = self.work / "회의_minutes.md"
        self.proposal = self.work / "회의_term-suggestions.txt"

    def set_brain(self, body, minutes="chunk_chars = 35"):
        path = home.machine_config_path()
        keep = path.read_text(encoding="utf-8").split("[brain]")[0]
        path.write_text(f"{keep}\n[brain]\n{body}\n\n[minutes]\n{minutes}\n", encoding="utf-8")

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_makes_minutes_and_term_proposals_next_to_the_transcript(self):
        code, out = self.run_cli("minutes", self.work / "회의.mp4", "--terms", "proj")
        self.assertEqual(code, 0, out)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertTrue(md.startswith("# 議事録: リリース打合せ"))
        self.assertIn("金曜にリリースすることを決めた。", md)
        self.assertIn("金曜にリリースする", md)
        self.assertIn("話者A 00:01:05", md)
        self.assertEqual(md.count("### ["), 1)  # 이어지는 같은 주제는 하나로
        prop = self.proposal.read_text(encoding="utf-8")
        self.assertIn("Kubernetes = クバネティス   # 2 times, first at [00:00:20]", prop)
        self.assertIn("ステージング   # new term, 2 times", prop)
        self.assertNotIn("言っていない言葉", prop)
        self.assertIn(str(self.minutes), out)
        self.assertEqual((self.work / "회의.txt").read_text(encoding="utf-8"), TXT)

    def test_tells_the_app_how_far_it_is_when_asked(self):
        code, quiet = self.run_cli("minutes", self.work / "회의.mp4")
        self.assertEqual(code, 0, quiet)
        self.assertNotIn("@progress", quiet)
        with mock.patch.dict(os.environ, {"SCRIBE_PROGRESS": "1"}):
            code, out = self.run_cli("minutes", self.work / "회의.mp4")
        marks = [line for line in out.splitlines() if line.startswith("@progress")]
        total = len(marks) - 1
        self.assertGreater(total, 1)
        self.assertEqual(marks[0], f'@progress {{"stage": "minutes", "done": 0, "total": {total}}}')
        self.assertEqual(marks[-1], f'@progress {{"stage": "minutes", "done": {total}, "total": {total}}}')

    def test_prompt_carries_the_glossary_the_speaker_and_the_language(self):
        self.run_cli("minutes", self.work / "회의.txt", "--terms", "proj")
        log = self.log.read_text(encoding="utf-8")
        first = log.split("=====")[0]
        self.assertIn("Docker (컨테이너 실행기)", first)
        self.assertIn("[00:00:20] A: クバネティスの設定は", log)
        self.assertIn("Japanese", first)
        self.assertIn("Transcript part 1 of 4", first)

    def test_named_speakers_appear_by_name(self):
        named = SPEAKERS.replace("\n\n[00:00:05]", "\n# Names: Speaker A=渡辺\n# Names (guessed): Speaker B=田中 0.72\n\n[00:00:05]", 1)
        (self.work / "회의_speakers.txt").write_text(named, encoding="utf-8")
        self.run_cli("minutes", self.work / "회의.txt")
        log = self.log.read_text(encoding="utf-8")
        # LLM에는 글자로 주고(이름을 바꿔 적지 못하게), 누구인지는 따로 알려 준다. 이름은 프로그램이 붙인다
        self.assertIn("Speakers: A = 渡辺, B = 田中 (guessed from the voice)\n", log)
        self.assertIn("[00:00:20] A: クバネティスの設定は", log)
        self.assertIn("[00:01:10] B: ステージングは", log)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("渡辺(話者A) 00:01:05, 田中?(話者B) 00:01:20", md)

    def test_minutes_follow_the_names_without_asking_the_addon_again(self):
        named = SPEAKERS.replace("\n\n[00:00:05]", "\n# Names (guessed): Speaker B=田中 0.72\n\n[00:00:05]", 1)
        spk = self.work / "회의_speakers.txt"
        spk.write_text(named, encoding="utf-8")
        self.run_cli("minutes", self.work / "회의.txt")
        first = self.minutes.read_text(encoding="utf-8")
        self.assertIn("話者A 00:01:05, 田中?(話者B) 00:01:20", first)
        self.assertTrue((self.work / "app-data" / "회의_minutes.json").is_file())
        asked = self.log.read_text(encoding="utf-8")

        # 추정이 틀렸다: B는 佐藤였다. A에도 이름을 붙인다
        code, out = self.run_cli("speakers", "name", self.work / "회의.txt", "A=渡辺", "B=佐藤", "--no-learn")
        self.assertEqual(code, 0, out)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("渡辺(話者A) 00:01:05, 佐藤(話者B) 00:01:20", md)
        self.assertNotIn("田中", md)
        self.assertIn("회의록", out)   # 회의록을 다시 그렸다고 알린다
        self.assertEqual(self.log.read_text(encoding="utf-8"), asked, "애드온에 다시 묻지 않는다")
        # 이름 말고는 그대로다
        strip = lambda text: [l for l in text.splitlines() if "話者" not in l]
        self.assertEqual(strip(md), strip(first))

    def test_a_name_given_while_the_minutes_are_being_written_is_in_them(self):
        """회의록을 쓰는 몇 분 사이에 화자 탭에서 이름을 저장하는 일이 흔하다. 그 이름이 회의록에 들어가지 않고, 다시 저장해도 바뀐 것이 없어 그대로였다"""
        import minutes
        import brain

        real = brain.CommandBrain.ask

        def ask(made, *a, **kw):
            text = (self.work / "회의_speakers.txt").read_text(encoding="utf-8")
            if "渡辺" not in text:
                import speakers
                (self.work / "회의_speakers.txt").write_text(speakers.write_names(text, {"A": "渡辺"}, {}), encoding="utf-8")
            return real(made, *a, **kw)

        with mock.patch.object(brain.CommandBrain, "ask", ask):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 0, out)
        self.assertIn("渡辺", self.minutes.read_text(encoding="utf-8"))
        self.assertFalse(list(self.work.glob("*edited*")), "사람이 고친 것이 아니다")
        self.assertEqual(minutes.redraw(self.minutes), {"minutes": self.minutes, "kept": None})

    def test_who_does_what_follows_a_corrected_name(self):
        import minutes
        notes = minutes.Notes(actions=[{"t": "00:01:10", "who": "B", "what": "設定を確認", "due": ""},
                                       {"t": "00:02:00", "who": "田中", "what": "リリース", "due": ""},
                                       {"t": "00:02:30", "who": "外部の人", "what": "連絡", "due": ""}])
        meta = {"source": "회의.txt", "date": "2026-01-01", "brain": "fake", "speakers": [("A", "00:01:05"), ("B", "00:01:20")],
                "names": {"B": "佐藤"}, "names_then": {"B": "田中?"}}
        md = minutes.render(notes, meta, "ja")
        self.assertIn("- [00:01:10] 佐藤 — 設定を確認", md)
        self.assertIn("- [00:02:00] 佐藤 — リリース", md)    # 애드온이 그때의 추정 이름으로 적은 것도 따라간다
        self.assertIn("- [00:02:30] 外部の人 — 連絡", md)

    def test_minutes_made_before_this_cannot_be_redrawn(self):
        import minutes
        self.minutes.write_text("# 議事録: 옛 회의록\n", encoding="utf-8")
        self.assertIsNone(minutes.redraw(self.minutes))
        self.assertEqual(self.minutes.read_text(encoding="utf-8"), "# 議事録: 옛 회의록\n")
        code, out = self.run_cli("speakers", "name", self.work / "회의.txt", "A=渡辺", "--no-learn")
        self.assertEqual(code, 0, out)
        self.assertIn("회의록을 다시 만듭니다", out)   # 회의록을 다시 만들어야 이름이 바뀐다고 알린다

    # --- 손으로 고친 회의록: 이름을 붙이거나 다시 만들어도 잃지 않는다 ---

    def name(self, *pairs):
        code, out = self.run_cli("speakers", "name", self.work / "회의.txt", *pairs, "--no-learn")
        self.assertEqual(code, 0, out)
        return out

    def kept(self):
        return sorted(p.name for p in self.work.iterdir() if ".edited" in p.name)

    def test_corrections_by_hand_are_kept_when_a_name_is_given(self):
        self.run_cli("minutes", self.work / "회의.txt")
        mine = self.minutes.read_text(encoding="utf-8").replace("金曜にリリースする", "木曜にリリースする") + "\n내가 적은 줄\n"
        self.minutes.write_text(mine, encoding="utf-8")
        out = self.name("A=渡辺")
        self.assertEqual(self.kept(), ["회의_minutes.edited.md"])
        self.assertEqual((self.work / "회의_minutes.edited.md").read_text(encoding="utf-8"), mine)
        self.assertIn(str(self.work / "회의_minutes.edited.md"), out)   # 어디에 두었는지 말한다
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("渡辺(話者A)", md)
        self.assertNotIn("내가 적은 줄", md)
        # 그 뒤로 고치지 않았으면 더 남기지 않는다
        self.assertNotIn("edited", self.name("B=佐藤"))
        self.assertEqual(self.kept(), ["회의_minutes.edited.md"])
        # 또 고치면 앞의 것을 덮어쓰지 않고 따로 남긴다
        self.minutes.write_text("두 번째로 고친 것\n", encoding="utf-8")
        self.name("B=田中")
        self.assertEqual(self.kept(), ["회의_minutes.edited.2.md", "회의_minutes.edited.md"])
        self.assertEqual((self.work / "회의_minutes.edited.md").read_text(encoding="utf-8"), mine)
        # 이미 남겨 둔 글과 같으면 한 벌 더 만들지 않는다
        self.minutes.write_text(mine, encoding="utf-8")
        self.name("B=佐藤")
        self.assertEqual(self.kept(), ["회의_minutes.edited.2.md", "회의_minutes.edited.md"])

    def test_corrections_stay_in_place_when_nothing_would_change(self):
        """같은 이름을 다시 적는 등, 새로 쓸 글이 지난번에 쓴 것과 같으면 고친 회의록을 건드리지 않는다"""
        self.run_cli("minutes", self.work / "회의.txt")
        self.name("A=渡辺")
        mine = self.minutes.read_text(encoding="utf-8") + "내가 적은 줄\n"
        self.minutes.write_text(mine, encoding="utf-8")
        self.assertNotIn("edited", self.name("A=渡辺"))
        self.assertEqual((self.kept(), self.minutes.read_text(encoding="utf-8")), ([], mine))
        self.name("A=佐藤")   # 달라지는 것이 있으면 남기고 새로 쓴다
        self.assertEqual((self.work / "회의_minutes.edited.md").read_text(encoding="utf-8"), mine)
        self.assertIn("佐藤(話者A)", self.minutes.read_text(encoding="utf-8"))

    def test_minutes_that_could_not_be_written_are_written_the_next_time(self):
        """다른 프로그램이 회의록을 잠가 둔 때: 쓰지 못한 글을 쓴 것으로 적어 두면, 다시 해도 「달라질 것이 없다」가 된다"""
        import minutes
        self.run_cli("minutes", self.work / "회의.txt")
        for again, want in ((lambda: self.name("A=渡辺"), "渡辺(話者A)"),
                            (lambda: minutes.redraw(self.minutes, change=lambda s: s.replace("金曜", "木曜")), "木曜にリリースする")):
            with self.subTest(want):
                self.minutes.chmod(0o444)
                self.assertRaises(PermissionError, again)
                self.minutes.chmod(0o644)
                self.assertNotIn(want, self.minutes.read_text(encoding="utf-8"))
                self.name("A=渡辺")
                self.assertIn(want, self.minutes.read_text(encoding="utf-8"))

    def test_minutes_nobody_corrected_leave_no_copy(self):
        self.run_cli("minutes", self.work / "회의.txt")
        for who, ends, mark in (("佐藤", "\n", b""), ("渡辺", "\r\n", b""), ("田中", "\n", b"\xef\xbb\xbf"), ("鈴木", "\r\n", b"\xef\xbb\xbf")):   # 줄 끝과 BOM만 바뀐 것은 고친 것이 아니다
            with self.subTest(ends=ends, bom=bool(mark)):
                text = self.minutes.read_text(encoding="utf-8-sig")
                self.minutes.write_bytes(mark + text.replace("\n", ends).encode("utf-8"))
                self.assertNotIn("edited", self.name(f"A={who}"))
                self.assertEqual(self.kept(), [])
                self.assertIn(f"{who}(話者A)", self.minutes.read_text(encoding="utf-8"))   # 이름마다 정말로 새로 쓴다

    def test_minutes_saved_in_another_encoding_are_kept_byte_for_byte(self):
        self.run_cli("minutes", self.work / "회의.txt")
        mine = "손으로 고친 회의록".encode("cp949")
        self.minutes.write_bytes(mine)
        self.name("A=渡辺")
        self.assertEqual((self.work / "회의_minutes.edited.md").read_bytes(), mine)

    def forget_what_was_written(self):
        """지문을 적지 않던 판이 만든 구조 파일로 되돌린다"""
        side = self.work / "app-data" / "회의_minutes.json"
        data = json.loads(side.read_text(encoding="utf-8"))
        self.assertTrue(data.pop("written"))
        side.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_minutes_from_before_this_are_compared_with_what_would_have_been_written(self):
        named = SPEAKERS.replace("\n\n[00:00:05]", "\n# Names (guessed): Speaker B=田中 0.72\n\n[00:00:05]", 1)
        (self.work / "회의_speakers.txt").write_text(named, encoding="utf-8")
        self.run_cli("minutes", self.work / "회의.txt")
        self.forget_what_was_written()
        self.name("A=渡辺")                       # 만든 뒤 처음 이름을 붙인다: 만들 때의 이름으로 견준다
        self.assertEqual(self.kept(), [])
        self.forget_what_was_written()
        self.run_cli("minutes", self.work / "회의.txt")   # 이름을 붙인 뒤에 다시 만든다: 지금의 이름으로 견준다
        self.assertEqual(self.kept(), [])
        self.forget_what_was_written()
        mine = self.minutes.read_text(encoding="utf-8") + "내가 적은 줄\n"
        self.minutes.write_text(mine, encoding="utf-8")
        self.name("B=佐藤")
        self.assertEqual((self.work / "회의_minutes.edited.md").read_text(encoding="utf-8"), mine)

    def test_making_minutes_again_keeps_corrections_by_hand(self):
        self.run_cli("minutes", self.work / "회의.txt")
        _, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual((self.kept(), "edited" in out), ([], False))
        self.minutes.write_text("손으로 고친 것\n", encoding="utf-8")
        code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.work / "회의_minutes.edited.md").read_text(encoding="utf-8"), "손으로 고친 것\n")
        self.assertIn(str(self.work / "회의_minutes.edited.md"), out)
        self.assertTrue(self.minutes.read_text(encoding="utf-8").startswith("# 議事録: "))

    def test_minutes_without_a_readable_structure_are_kept_too_when_made_again(self):
        side = self.work / "app-data" / "회의_minutes.json"
        side.parent.mkdir()
        for n, broken in enumerate((None, "{깨진", "[]", '{"notes": {}}', '{"lang": "ja", "meta": {}, "notes": {"topics": [1], "decisions": [], "actions": [], "open": [], "term_fixes": []}}')):
            with self.subTest(broken):
                side.unlink(missing_ok=True)
                if broken:
                    side.write_text(broken, encoding="utf-8")
                self.minutes.write_text(f"알 수 없는 회의록 {n}\n", encoding="utf-8")
                code, out = self.run_cli("minutes", self.work / "회의.txt")
                self.assertEqual((code, len(self.kept())), (0, n + 1), out)

    def test_missing_minutes_are_drawn_and_nothing_is_kept(self):
        import minutes
        self.run_cli("minutes", self.work / "회의.txt")
        was = self.minutes.read_text(encoding="utf-8")
        self.minutes.unlink()
        self.assertEqual(minutes.redraw(self.minutes), {"minutes": self.minutes, "kept": None})
        self.assertEqual((self.minutes.read_text(encoding="utf-8"), self.kept()), (was, []))

    def test_a_name_spelled_apart_is_kept_under_the_composed_name(self):
        import minutes
        apart = self.work / (unicodedata.normalize("NFD", "주간 회의") + "_minutes.md")
        apart.write_text("고친 것\n", encoding="utf-8")
        meta = {"source": "x", "date": "2026-01-01", "brain": "fake"}
        minutes.save_notes(self.work / "app-data" / apart.with_suffix(".json").name, minutes.Notes(), meta, "ko", "쓴 것\n")
        self.assertEqual(minutes.redraw(apart)["kept"].name, unicodedata.normalize("NFC", "주간 회의_minutes.edited.md"))
        self.assertEqual(minutes.redraw(apart)["kept"], None)

    def test_language_can_be_forced(self):
        self.run_cli("minutes", self.work / "회의_speakers.txt", "--lang", "ko")
        self.assertTrue(self.minutes.read_text(encoding="utf-8").startswith("# 회의록: "))
        self.assertIn("Korean", self.log.read_text(encoding="utf-8"))

    def test_a_part_that_fails_twice_is_listed_and_the_rest_goes_on(self):
        with mock.patch.dict(os.environ, {"FAKE_LLM_BAD": "ドッカー"}):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 0, out)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("## 処理できなかった区間\n\n- 00:02:30–00:02:30", md)
        self.assertIn("金曜にリリースする", md)
        self.assertEqual(self.log.read_text(encoding="utf-8").count("Transcript part 4 of 4"), 2)

    def test_a_part_the_addon_cannot_answer_is_skipped_like_an_unreadable_one(self):
        with mock.patch.dict(os.environ, {"FAKE_LLM_CRASH": "ドッカー"}):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 0, out)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("## 処理できなかった区間\n\n- 00:02:30–00:02:30", md)
        self.assertIn("金曜にリリースする", md)
        self.assertIn("timed out", out)  # 왜 건너뛰었는지 보인다
        self.assertEqual(self.log.read_text(encoding="utf-8").count("Transcript part 4 of 4"), 2)

    def test_when_no_part_can_be_answered_nothing_is_written(self):
        with mock.patch.dict(os.environ, {"FAKE_LLM_CRASH": "["}):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 1)
        self.assertIn("timed out", out)
        self.assertFalse(self.minutes.exists())

    def test_when_no_part_can_be_read_nothing_is_written(self):
        with mock.patch.dict(os.environ, {"FAKE_LLM_BAD": "["}):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 1)
        self.assertIn("--model", out)
        self.assertFalse(self.minutes.exists())

    def test_minutes_are_still_written_when_only_the_summary_fails(self):
        with mock.patch.dict(os.environ, {"FAKE_LLM_NO_SUMMARY": "1"}):
            code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 0, out)
        md = self.minutes.read_text(encoding="utf-8")
        self.assertIn("金曜にリリースする", md)
        self.assertIn("## 概要\n\n- (なし)", md)
        self.assertIn("요약", out)

    def test_without_an_addon_it_explains_and_writes_nothing(self):
        self.set_brain('provider = "none"')
        code, out = self.run_cli("minutes", self.work / "회의.txt")
        self.assertEqual(code, 1)
        self.assertIn("[brain]", out)
        self.assertFalse(self.minutes.exists())

    def test_the_screen_is_told_in_one_sentence_why_there_are_no_minutes(self):
        """화면은 명령의 마지막 말(한국어, 명령줄 사용법)만 보여 줬다. 따로 보낸 말은 화면의 언어로 옮겨 보인다"""
        with mock.patch.dict(os.environ, {"SCRIBE_PROGRESS": "1"}):
            self.set_brain('provider = "none"')
            code, out = self.run_cli("minutes", self.work / "회의.txt")
            self.assertEqual(code, 1)
            self.assertIn(cli.NO_MODEL, [d.get("message") for d in map(progress.parse, out.splitlines()) if d])
            self.set_brain('provider = "command"\ncommand = ["/없는/명령"]')
            code, out = self.run_cli("minutes", self.work / "회의.txt")
            self.assertEqual(code, 1)
            told = [d["message"] for d in map(progress.parse, out.splitlines()) if d and "message" in d]
            self.assertTrue(told and "애드온" in told[0], out)

    def test_missing_transcript_is_explained(self):
        code, out = self.run_cli("minutes", self.work / "없는회의.mp4")
        self.assertEqual(code, 1)
        self.assertIn(words.tool("transcribe"), out)   # Mac은 transcribe.sh, Windows는 transcribe.cmd

    def test_accept_merges_kept_lines_and_remembers_rejected_ones(self):
        self.run_cli("minutes", self.work / "회의.txt", "--terms", "proj")
        text = self.proposal.read_text(encoding="utf-8").replace("ステージング ", "- ステージング ", 1)
        self.proposal.write_text(text, encoding="utf-8")
        code, out = self.run_cli("terms", "accept", "--terms", "proj", self.proposal)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.master.read_text(encoding="utf-8"),
                         "# 프로젝트\nDocker = ドッカー   # 컨테이너 실행기\nKubernetes = クバネティス\n")
        self.assertEqual((self.data / "terms" / "proj.rejected.txt").read_text(encoding="utf-8"), "ステージング\n")
        self.assertIn("새 용어 1개", out)
        self.assertIn("거절 1개", out)
        # 다음 회의록에서는 받아들인 것도 거절한 것도 다시 제안하지 않는다
        self.run_cli("minutes", self.work / "회의.txt", "--terms", "proj")
        self.assertIn("(no suggestions)", self.proposal.read_text(encoding="utf-8"))

    def test_accept_can_start_a_new_master(self):
        self.run_cli("minutes", self.work / "회의.txt")
        code, out = self.run_cli("terms", "accept", "--terms", "newproj", self.proposal)
        self.assertEqual(code, 0, out)
        self.assertIn("Kubernetes = クバネティス", (self.data / "terms" / "newproj.txt").read_text(encoding="utf-8"))

    def test_where_lists_masters_without_rejected_files_and_shows_the_addon(self):
        (self.data / "terms" / "proj.rejected.txt").write_text("x\n", encoding="utf-8")
        _, out = self.run_cli("where")
        self.assertIn("proj", out)
        self.assertNotIn("proj.rejected", out)
        self.assertIn("command", out)

    def test_model_can_be_chosen_for_one_run(self):
        from test_brain import FakeServer
        server = FakeServer(content="{}")
        self.addCleanup(server.close)
        self.set_brain(f'provider = "ollama"\nbase_url = "{server.url.removesuffix("/v1")}"\nmodel = "m1"')
        code, out = self.run_cli("minutes", self.work / "회의.txt", "--model", "m2")
        self.assertEqual(code, 0, out)
        self.assertEqual({r["body"]["model"] for r in server.requests}, {"m2"})
        self.assertIn("m2", self.minutes.read_text(encoding="utf-8"))

    def test_brain_check_asks_the_addon(self):
        code, out = self.run_cli("brain", "check")
        self.assertEqual(code, 0, out)
        self.assertIn("リリース打合せ", out)  # 가짜 LLM의 답이 보인다


if __name__ == "__main__":
    unittest.main()
