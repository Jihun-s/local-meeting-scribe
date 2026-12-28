import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import actions, library  # noqa: E402
from test_app_library import SRT, TXT  # noqa: E402


def this_month():   # 이름에 날짜가 없는 파일의 회의별 폴더는 그 파일의 때의 달에 든다
    return f"{datetime.now():%Y-%m}"


class ActionsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.rec, self.lib = self.tmp / "녹화", self.tmp / "보관함"
        self.rec.mkdir()
        self.lib.mkdir()

    def recording(self, base="회의"):
        (self.rec / f"{base}.mov").write_bytes(b"0123456789")
        return library.find([self.lib, self.rec], library.scan([self.lib, self.rec])[0].id)

    def transcribed(self, base="회의", folder=None):
        folder = folder or self.lib / base
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{base}.srt").write_text(SRT, encoding="utf-8")
        (folder / f"{base}.txt").write_text(TXT, encoding="utf-8")
        return library.scan([self.lib, self.rec])[0]


class FolderTest(ActionsCase):
    def test_new_results_go_to_a_folder_of_their_own_in_the_library(self):
        self.assertEqual(actions.output_folder(self.recording(), self.lib), self.lib / this_month() / "회의")

    def test_without_a_library_results_stay_next_to_the_recording(self):
        self.assertEqual(actions.output_folder(self.recording(), None), self.rec)

    def test_a_recording_outside_the_scanned_folders_gets_nothing_written_beside_it(self):
        away = self.tmp / "다른 곳"
        away.mkdir()
        (away / "밖 회의.mp4").write_bytes(b"0")
        m = library.scan([self.lib, self.rec], [away / "밖 회의.mp4"])[0]
        self.assertEqual(m.folder, away)
        self.assertEqual(actions.output_folder(m, None, self.rec, [self.lib, self.rec]), self.rec / this_month() / "밖 회의")
        self.assertEqual(actions.output_folder(m, self.lib, self.rec, [self.lib, self.rec]), self.lib / this_month() / "밖 회의")
        inside = self.recording()   # 녹화 폴더의 맨 위에 있는 녹화: 결과가 섞이지 않게 그 회의의 폴더에
        self.assertEqual(actions.output_folder(inside, None, self.rec, [self.lib, self.rec]), self.rec / this_month() / "회의")

    def test_existing_results_stay_where_they_are(self):
        m = self.transcribed(folder=self.rec)
        self.assertEqual(actions.output_folder(m, self.lib), self.rec)


class CommandTest(ActionsCase):
    def test_transcribe_with_speakers(self):
        m = self.recording()
        kind, argv = actions.command(m, "transcribe", self.lib / "회의")
        self.assertEqual(kind, "transcribe")
        self.assertEqual(argv, [sys.executable, str(ROOT / "scribe" / "transcribe.py"), str(self.rec / "회의.mov"),
                                "--diarize", "--out", str(self.lib / "회의")])

    def test_all_the_way_to_minutes_with_options(self):
        argv = actions.command(self.recording(), "all", self.lib / "회의", terms="proj", lang="ja", speakers=3)[1]
        self.assertIn("--minutes", argv)
        for flag, value in (("--terms", "proj"), ("--lang", "ja"), ("--speakers", "3")):
            self.assertEqual(argv[argv.index(flag) + 1], value)

    def test_minutes_only_from_an_existing_transcript(self):
        m = self.transcribed()
        kind, argv = actions.command(m, "minutes", m.folder, terms="proj")
        self.assertEqual(kind, "minutes")
        self.assertEqual(argv, [sys.executable, str(ROOT / "scribe" / "cli.py"), "minutes", str(m.files["txt"]), "--terms", "proj"])

    def test_minutes_can_be_written_by_another_model_just_this_once(self):
        m = self.transcribed()
        argv = actions.command(m, "minutes", m.folder, model="small:1b")[1]
        self.assertEqual(argv[-2:], ["--model", "small:1b"])
        for steps, model in (("minutes", "-x"), ("minutes", "a\nb"), ("minutes", "x" * 300), ("minutes", "")):
            with self.assertRaises(actions.Refused, msg=model):
                actions.command(m, steps, m.folder, model=model)

    def test_older_minutes_are_kept_once_before_new_ones_are_made(self):
        m = self.transcribed()
        self.assertIsNone(actions.keep_previous(m))
        (m.folder / "회의_minutes.md").write_text("# 회의록: 첫째", encoding="utf-8")
        m = library.scan([self.lib, self.rec])[0]
        kept = actions.keep_previous(m)
        self.assertEqual((kept.name, kept.read_text(encoding="utf-8")), ("회의_minutes.previous.md", "# 회의록: 첫째"))
        (m.folder / "회의_minutes.md").write_text("# 회의록: 둘째", encoding="utf-8")
        self.assertEqual(actions.keep_previous(m).read_text(encoding="utf-8"), "# 회의록: 둘째")   # 하나만 남긴다

    def test_what_cannot_be_done_is_refused_with_a_reason(self):
        with self.assertRaises(actions.Refused):
            actions.command(self.transcribed(), "transcribe", self.lib)      # 이 PC에 녹화가 없다
        shutil.rmtree(self.lib / "회의")
        m = self.recording()
        for steps, opts in (("minutes", {}), ("없는 일", {}), ("all", {"model": "small:1b"}), ("all", {"lang": "../x"}), ("all", {"speakers": 0}),
                            ("all", {"speakers": 99}), ("all", {"speakers": "셋"}), ("all", {"terms": "../../etc"})):
            with self.assertRaises(actions.Refused, msg=(steps, opts)):
                actions.command(m, steps, self.lib, **opts)


class InfoTest(ActionsCase):
    def test_info_names_the_recording_without_any_path(self):
        m = self.recording()
        folder = self.lib / "회의"
        actions.write_info(folder, m, lang="ja", terms="proj")
        text = (folder / "app-data" / "회의_info.json").read_text(encoding="utf-8")
        info = json.loads(text)
        self.assertEqual(info["recording"], {"name": "회의.mov", "bytes": 10})
        self.assertEqual((info["lang"], info["terms"]), ("ja", "proj"))
        self.assertNotIn(str(self.tmp), text)   # 동기화되는 폴더에 이 PC의 경로를 적지 않는다

    def test_writing_again_keeps_what_was_there(self):
        m = self.recording()
        folder = self.lib / "회의"
        folder.mkdir()
        (folder / "회의_info.json").write_text('{"title": "주간 점검", "lang": "ko"}', encoding="utf-8")
        actions.write_info(folder, m, lang=None, terms="proj")
        info = json.loads((folder / "회의_info.json").read_text(encoding="utf-8"))
        self.assertEqual((info["title"], info["lang"], info["terms"]), ("주간 점검", "ko", "proj"))


class MastersTest(ActionsCase):
    def test_a_master_stored_in_another_unicode_form_is_listed_in_the_usual_one(self):
        import unicodedata
        folder = self.tmp / "data" / "terms"
        folder.mkdir(parents=True)
        (folder / (unicodedata.normalize("NFD", "프로젝트") + ".txt")).write_text("용어\n", encoding="utf-8")
        self.assertEqual(actions.masters(self.tmp / "data"), [unicodedata.normalize("NFC", "프로젝트")])

    def test_lists_term_masters_by_name(self):
        terms = self.tmp / "data" / "terms"
        terms.mkdir(parents=True)
        for name in ("proj.txt", "b.txt", "proj.rejected.txt", "메모.md"):
            (terms / name).write_text("", encoding="utf-8")
        self.assertEqual(actions.masters(self.tmp / "data"), ["b", "proj"])
        self.assertEqual(actions.masters(self.tmp / "없는 폴더"), [])


if __name__ == "__main__":
    unittest.main()
