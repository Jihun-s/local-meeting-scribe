"""결과 파일의 이름과 그 안의 정해진 글은 화면 언어와 상관없이 영어다. 예전의 한국어 이름과 글도 계속 읽는다."""
import json
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import appdata  # noqa: E402
import minutes  # noqa: E402
import filenames as names  # noqa: E402
import proposals  # noqa: E402
import record  # noqa: E402
import speakers  # noqa: E402
import terms  # noqa: E402
import translate  # noqa: E402
from app import actions, library, tidy  # noqa: E402
from app import server as app_server  # noqa: E402

SRT = "1\n00:00:01,000 --> 00:00:03,500\n안녕하세요\n\n2\n00:01:05,000 --> 00:01:09,000\n시작하겠습니다\n"
TXT = "[00:00:01] 안녕하세요\n[00:01:05] 시작하겠습니다\n"
OLD_SPEAKERS = ("# 화자 구분(추정) — 2명 / 원본: x.mov\n# 발언 시간: 화자A 00:00:03, 화자B 00:00:04\n# 이름: 화자A=김하늘\n# 이름(추정): 화자B=이바다 0.72\n\n"
                "[00:00:01] 화자A: 안녕하세요\n\n[00:01:05] 화자B: 시작하겠습니다 ※00:01:07부근 화자A일 가능성\n\n")
NEW_SPEAKERS = ("# Speaker separation (estimated) — speakers: 2 / source: x.mov\n# Speaking time: Speaker A 00:00:03, Speaker B 00:00:04\n"
                "# Names: Speaker A=김하늘\n# Names (guessed): Speaker B=이바다 0.72\n\n"
                "[00:00:01] Speaker A: 안녕하세요\n\n[00:01:05] Speaker B: 시작하겠습니다 ※00:01:07 Speaker A?\n\n")
OLD_TERMS = "# 용어 제안 — 원본: x.mov\n# 그다음: scribe.sh terms accept --terms proj <이 파일>\n\n정식어 = 잘못어   # 3곳, 처음 [00:00:01] 「잘못어를」\n새용어   # 새 용어, 2곳, 처음 [00:01:05] 「새용어가」\n"
MINUTES = "# 회의록: 주간\n\n- 원본: x.mov  /  작성: 2026-12-10  /  모델: test\n\n## 개요\n\n요약입니다.\n"
OLD = {".srt": SRT, ".txt": TXT, "_화자.txt": OLD_SPEAKERS, "_회의록.md": MINUTES, "_용어제안.txt": OLD_TERMS, "_회의록.이전.md": "이전",
       "_회의록.ko.md": "번역", "app-data/_정보.json": '{"version": 1, "title": "주간", "project": "가"}', "app-data/_화자.json": "{}", "app-data/_회의록.json": "{}"}
KINDS = {"_화자.txt": names.SPEAKERS, "_화자.json": names.VOICES, "_회의록.md": names.MINUTES, "_회의록.json": names.NOTES,
         "_용어제안.txt": names.TERMS, "_정보.json": names.INFO, "_회의록.이전.md": names.PREVIOUS, "_회의록.ko.md": names.saved("ko")}
BASE = "2026-12-10 093000 주간"
ROOT = Path(__file__).resolve().parents[1]


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        self.own = self.root / "2026-12" / BASE

    def put(self, folder, base=BASE, tails=OLD):
        for tail, text in ((t, OLD.get(t, "새것")) for t in tails):
            path = folder / tail.replace("app-data/", "app-data/" + base) if tail.startswith("app-data/") else folder / (base + tail)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def files(self):
        return sorted(library.nfc(p.relative_to(self.root).as_posix()) for p in self.root.rglob("*") if p.is_file())

    def meeting(self):
        found = library.scan([self.root])
        self.assertEqual(len(found), 1)
        return found[0]


class SuffixTest(Case):
    def test_every_name_is_english(self):
        self.assertEqual(list(KINDS.values()), ["_speakers.txt", "_speakers.json", "_minutes.md", "_minutes.json", "_term-suggestions.txt", "_info.json",
                                                "_minutes.previous.md", "_minutes.ko.md"])

    def test_the_old_names(self):
        for old, new in KINDS.items():
            self.assertEqual(names.old(new), old)
            self.assertEqual(names.current("회의", "회의" + old), "회의" + new)
            self.assertEqual(names.current("회의", "회의" + new), "회의" + new)
        for lang in translate.LANGS:
            self.assertEqual(names.current("회의", f"회의_회의록.{lang}.md"), f"회의_minutes.{lang}.md")
        for other in ("회의.srt", "회의_메모.md", "회의_회의록.md.bak", "다른_회의록.md", "회의록.md"):   # 이 회의의 것이 아니면 그대로
            self.assertEqual(names.current("회의", other), other)

    def test_an_old_file_alone_keeps_being_used(self):
        self.assertEqual(names.find(self.root, "회의", names.MINUTES).name, "회의_minutes.md")
        self.put(self.root, "회의", ["_회의록.md"])
        self.assertEqual(names.find(self.root, "회의", names.MINUTES).name, "회의_회의록.md")
        self.put(self.root, "회의", ["_minutes.md"])
        self.assertEqual(names.find(self.root, "회의", names.MINUTES).name, "회의_minutes.md")

    def test_the_four_places_of_the_apps_own_files(self):
        spots = ["회의_정보.json", "회의_info.json", "app-data/회의_정보.json", "app-data/회의_info.json"]   # 뒤의 것이 이긴다
        self.assertEqual(appdata.path(self.root, "회의", names.INFO), self.root / spots[-1])
        (self.root / "app-data").mkdir()
        for spot in spots:
            (self.root / spot).write_text("{}", encoding="utf-8")
            self.assertEqual(appdata.path(self.root, "회의", names.INFO), self.root / spot)
        self.put(self.root, "회의", [".srt"])
        self.assertEqual(self.meeting().files["info"], self.root / spots[-1])

    def test_a_name_spelled_apart_is_still_that_kind_of_file(self):
        """Mac의 디스크에는 분리형 이름이 있을 수 있다. 회의의 이름은 적힌 글자 그대로 돌려준다(Windows에서는 다른 파일이다)"""
        for tail in ("_화자.txt", "_speakers.txt"):
            for base in ("회의", unicodedata.normalize("NFD", "회의")):
                with self.subTest(tail=tail, apart=base != "회의"):
                    self.assertEqual(names.split(base + unicodedata.normalize("NFD", tail), names.SPEAKERS), base)

    def test_a_title_that_looks_like_a_result(self):
        """「발표_speakers」의 받아쓰기(발표_speakers.txt)는 「발표」의 화자 파일로 읽힌다"""
        stem = lambda title: record.path(datetime(2026, 12, 10, 9, 30), name=title, configured="/x").stem.split(" ", 2)[2]   # noqa: E731
        self.assertEqual([stem(t) for t in ("발표_speakers", "발표_term-suggestions", "발표_set-aside", "발표_화자", "발표_minutes")],
                         ["발표 speakers", "발표 term-suggestions", "발표 set-aside", "발표 화자", "발표_minutes"])
        self.assertEqual([library.usable_name(n) for n in ("발표_speakers", "발표_화자", "발표_minutes")], [False, False, True])


@unittest.skipUnless(shutil.which("git"), "git이 있어야 본다")
class GitignoreTest(Case):
    """회의 폴더를 저장소에 떨어뜨려도 커밋에 섞이지 않는다. 프로그램의 파일은 섞인다"""

    def ignored(self, *paths):
        """git이 무시하는 것만. .gitignore만 둔 임시 저장소에 이름을 묻는다(파일은 만들지 않는다)"""
        repo = self.root / "repo"
        if not repo.is_dir():
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
            shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
        got = subprocess.run(["git", "-c", f"core.excludesFile={self.root / 'none'}", "check-ignore", "-z", "--stdin"], cwd=str(repo),
                             input="\0".join(paths).encode("utf-8"), capture_output=True)
        self.assertLess(got.returncode, 2, got.stderr)
        return got.stdout.decode("utf-8").split("\0")[:-1]

    def test_everything_a_meeting_makes_is_ignored(self):
        tails = [*library.MEDIA, ".txt", ".srt", *KINDS, *KINDS.values(), *(names.saved(lang) for lang in translate.LANGS)]
        made = [f"{folder}{base}{tail}" for folder, base in (("", "회의"), (f"2026-12/{BASE}/", BASE), ("examples/data/", "회의"), ("examples/data/terms/", "회의")) for tail in tails]
        made += [f"회의{tail}" for tail in (names.EDITED, "_minutes.edited.2.md", names.ASIDE + ".txt", names.ASIDE + ".2.srt")]
        made += [f"2026-12/{BASE}/{appdata.FOLDER}/{name}" for name in (f"{BASE}_info.json", "그밖의 것.json")]
        self.assertEqual(self.ignored(*made), made)

    def test_the_programs_own_files_are_not(self):
        ours = ["requirements-mac.txt", "requirements-win.txt", "examples/data/terms/example.txt", "examples/data/config.toml", "docs/minutes.md", "docs/minutes.ko.md",
                "docs/speakers.md", "scribe/minutes.py", "scribe/speakers.py", "scribe/appdata.py", "scribe/prompts/summary.md", "scribe/app/static/app.js",
                "tests/test_minutes.py", "tools/dmg-first-open.txt", "tools/win/pins.json"]
        if (ROOT / ".git").exists():
            ours += subprocess.run(["git", "ls-files", "-z"], cwd=str(ROOT), check=True, capture_output=True).stdout.decode("utf-8").split("\0")[:-1]
        self.assertEqual(self.ignored(*dict.fromkeys(ours)), [])


class TextTest(Case):
    def test_both_texts_read_the_same(self):
        for text in (OLD_SPEAKERS, NEW_SPEAKERS):
            self.assertEqual(speakers.read_names(text), ({"A": "김하늘"}, {"B": ("이바다", 0.72)}))
            self.assertEqual(minutes.speaker_times(text), [("A", "00:00:03"), ("B", "00:00:04")])
            self.assertEqual([(line.sec, line.speaker, line.text) for line in minutes.read_lines(text)], [(1, "A", "안녕하세요"), (65, "B", "시작하겠습니다")])

    def test_the_screen_shows_both_the_same(self):
        shown = []
        for tail, text in (("_화자.txt", OLD_SPEAKERS), ("_speakers.txt", NEW_SPEAKERS)):
            folder = self.root / tail[1:-4] / "회의"
            self.put(folder, "회의", [".srt", ".txt"])
            (folder / ("회의" + tail)).write_text(text, encoding="utf-8")
            d = library.detail(library.scan([folder])[0])
            shown.append((d["speakers"], d["transcript"], d["stage"]))
        self.assertEqual(shown[0], shown[1])
        self.assertEqual(shown[1][1][1], {"t": 65, "speaker": "B", "text": "시작하겠습니다", "flag": {"t": 67, "speaker": "A"}})

    def test_naming_in_an_old_file(self):
        self.put(self.root, "회의", ["_화자.txt"])
        path = self.root / "회의_화자.txt"
        speakers.rename(path, {"B": "박나무"}, learn=False)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(speakers.read_names(text), ({"A": "김하늘", "B": "박나무"}, {}))
        self.assertEqual(text.count("김하늘"), 1)   # 옛 이름 줄은 남지 않는다
        self.assertIn("[00:00:01] 화자A: 안녕하세요", text)     # 본문은 그대로

    def test_terms_do_not_touch_the_speaker(self):
        fix = terms.Replacer(terms.parse("스피커 = Speaker"))
        self.assertEqual(terms.apply_to_lines("[00:00:01] Speaker A: Speaker 연결\n", fix), "[00:00:01] Speaker A: 스피커 연결\n")

    def test_term_suggestions(self):
        props = [proposals.Proposal("정식어", "잘못어", 3, "00:00:01", "잘못어를"), proposals.Proposal("새용어", None, 1, "00:01:05", "새용어가")]
        text = proposals.render(props, "x.mov", "proj")
        self.assertNotRegex(text.replace("정식어", "").replace("잘못어를", "").replace("잘못어", "").replace("새용어가", "").replace("새용어", ""), "[가-힣]")
        self.assertIn("정식어 = 잘못어   # 3 times, first at [00:00:01] “잘못어를”\n새용어   # new term, 1 time, first at [00:01:05] “새용어가”\n", text)
        self.assertEqual([t.canonical for t in proposals.parse(text)[0]], ["정식어", "새용어"])
        for tail, body in (("_용어제안.txt", OLD_TERMS), ("_term-suggestions.txt", text.replace("1 time,", "2 times,"))):
            folder = self.root / tail[1:-4] / "회의"
            self.put(folder, "회의", [".srt"])
            (folder / ("회의" + tail)).write_text(body, encoding="utf-8")
            found = library.detail(library.scan([folder])[0])["proposals"]
            self.assertEqual((found["terms"], [i["seen"] for i in found["items"]]),
                             ("proj", [{"count": 3, "t": 1, "example": "잘못어를"}, {"count": 2, "t": 65, "example": "새용어가"}]))

    def test_a_note_someone_wrote_is_shown_as_it_is(self):
        self.put(self.root, "회의", [".srt"])
        (self.root / "회의_term-suggestions.txt").write_text("정식어 = 잘못어   # 손으로 적음\n", encoding="utf-8")
        item = library.detail(self.meeting())["proposals"]["items"][0]
        self.assertEqual((item["seen"], item["note"]), (None, [{"text": "손으로 적음"}]))


class MeetingTest(Case):
    def test_an_old_meeting_is_whole(self):
        self.put(self.own)
        m = self.meeting()
        self.assertEqual(sorted(m.files), ["info", "minutes", "notes", "proposals", "speakers", "srt", "txt", "voices"])
        d = library.detail(m)
        self.assertEqual((d["title"], d["project"], d["stage"], d["previous"], len(d["proposals"]["items"])), ("주간", "가", "minutes", True, 2))
        self.assertEqual([p.name for p in library.extras(m)], [BASE + "_회의록.이전.md", BASE + "_회의록.ko.md"])

    def test_writing_again_goes_into_the_old_files(self):
        """이름이 두 벌이 되지 않는다"""
        self.put(self.own)
        before, m = self.files(), self.meeting()
        actions.write_info(m.folder, m, title="다른")
        actions.keep_previous(m)
        self.assertEqual(self.files(), before)
        self.assertEqual(library.summary(self.meeting())["title"], "다른")
        self.assertEqual((self.own / (BASE + "_회의록.이전.md")).read_text(encoding="utf-8"), MINUTES)

    def test_the_new_name_wins_and_deleting_takes_both(self):
        self.put(self.own)
        self.put(self.own, tails=["_minutes.md", "_speakers.txt"])
        m = self.meeting()
        self.assertEqual((m.files["minutes"].name, m.files["speakers"].name), (BASE + "_minutes.md", BASE + "_speakers.txt"))
        self.assertLessEqual({BASE + "_회의록.md", BASE + "_화자.txt"}, {p.name for p in library.extras(m)})

    def test_find_transcript_takes_either_name(self):
        self.put(self.own)
        for tail in ("_화자.txt", ".txt", ".srt"):
            base, txt, spk = minutes.find_transcript(self.own / (BASE + tail))
            self.assertEqual((base, txt.name, spk.name), (BASE, BASE + ".txt", BASE + "_화자.txt"))
        (self.own / (BASE + "_화자.txt")).rename(self.own / (BASE + "_speakers.txt"))
        self.assertEqual(minutes.find_transcript(self.own / (BASE + "_speakers.txt"))[2].name, BASE + "_speakers.txt")

    @unittest.skipUnless(sys.platform == "darwin", "Windows의 디스크에서는 분리형과 조합형이 다른 파일이다")
    def test_the_minutes_follow_a_name_when_the_files_are_spelled_apart(self):
        self.put(self.own, base=unicodedata.normalize("NFD", BASE), tails=[unicodedata.normalize("NFD", t) for t in OLD])
        m = self.meeting()
        notes = next(p for p in (self.own / "app-data").iterdir() if library.nfc(p.name) == BASE + "_회의록.json")
        self.assertTrue(speakers.clusters_path(m.files["speakers"]).samefile(m.files["voices"]))
        self.assertTrue(appdata.path(self.own, names.split(m.files["minutes"].name, names.MINUTES), names.NOTES).samefile(notes))

    def test_voices_beside_an_old_speaker_file(self):
        self.put(self.own, tails=["_화자.txt", "app-data/_화자.json"])
        self.assertEqual(speakers.clusters_path(self.own / (BASE + "_화자.txt")), self.own / "app-data" / (BASE + "_화자.json"))
        self.assertEqual(speakers.clusters_path(self.own / "새_speakers.txt"), self.own / "app-data" / "새_speakers.json")
        self.assertEqual(speakers.clusters_path(self.own / "마음대로.txt"), self.own / "app-data" / "마음대로.json")   # diarize --out


class TidyTest(Case):
    def tidy(self):
        found = tidy.mixed([self.meeting()], self.root)
        return [tidy.gather(m, moves, self.root) for m, moves in found]

    def test_a_meeting_in_its_place_gets_the_new_names(self):
        self.put(self.own)
        (self.own / "메모.md").write_text("내 것", encoding="utf-8")
        was = library.detail(self.meeting())
        self.assertTrue(all(self.tidy()))
        self.assertEqual(self.files(), sorted(f"2026-12/{BASE}/{n}" for n in (
            "메모.md", f"{BASE}.srt", f"{BASE}.txt", f"{BASE}_speakers.txt", f"{BASE}_minutes.md", f"{BASE}_minutes.previous.md", f"{BASE}_minutes.ko.md",
            f"{BASE}_term-suggestions.txt", f"app-data/{BASE}_info.json", f"app-data/{BASE}_speakers.json", f"app-data/{BASE}_minutes.json")))
        self.assertEqual(library.detail(self.meeting()), was)
        self.assertEqual(self.tidy(), [])   # 한 번이면 된다

    def test_scattered_files_move_and_get_the_new_names_at_once(self):
        self.put(self.root)
        self.assertTrue(all(self.tidy()))
        self.assertFalse([n for n in self.files() if names.is_old(n)])
        self.assertEqual({n.split("/")[0] for n in self.files()}, {"2026-12"})

    def test_a_file_set_aside_stays_unless_the_whole_folder_moves(self):
        self.put(self.root, tails=[*OLD, "_set-aside.txt", "_set-aside.srt"])
        self.assertTrue(all(self.tidy()))
        self.assertLessEqual({BASE + "_set-aside.txt", BASE + "_set-aside.srt"}, set(self.files()))
        for p in [*self.root.glob("*_set-aside.*")]:
            p.unlink()
        shutil.move(self.own, self.root / BASE)   # 달 폴더가 없던 판의 자리
        self.put(self.root / BASE, tails=["_set-aside.srt"])
        self.assertTrue(all(self.tidy()))
        self.assertIn(f"2026-12/{BASE}/{BASE}_set-aside.srt", self.files())

    def test_kept_corrections_move_with_the_meeting(self):
        self.put(self.root, tails=[*OLD, "_minutes.edited.md", "_minutes.edited.2.md"])
        self.assertTrue(all(self.tidy()))
        self.assertLessEqual({f"2026-12/{BASE}/{BASE}_minutes.edited.md", f"2026-12/{BASE}/{BASE}_minutes.edited.2.md"}, set(self.files()))
        self.assertEqual({n.split("/")[0] for n in self.files()}, {"2026-12"})

    def test_a_name_already_taken_is_left(self):
        self.put(self.own)
        self.put(self.own, tails=["_minutes.md"])
        self.assertTrue(all(self.tidy()))
        self.assertIn(f"2026-12/{BASE}/{BASE}_회의록.md", self.files())
        self.assertEqual((self.own / (BASE + "_minutes.md")).read_text(encoding="utf-8"), "새것")
        self.assertIn(f"2026-12/{BASE}/{BASE}_speakers.txt", self.files())   # 나머지는 바뀐다
        self.assertEqual(self.tidy(), [])

    def test_results_outside_the_folder_are_not_touched(self):
        self.put(self.own)
        m = self.meeting()
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(tidy.mixed([m], Path(t).resolve()), [])


class TranslationTest(Case):
    def test_a_translation_made_before_the_new_names_is_kept(self):
        """번역은 원문의 이름, 크기, 고친 때로 알아본다. 이름만 바뀐 것은 같은 원문이다"""
        self.put(self.own)
        m = self.meeting()
        source = m.files["minutes"]
        stat = source.stat()
        cache = self.root / "cache"
        cache.mkdir()
        (cache / f"{m.id}.minutes.ko.json").write_text(json.dumps(
            {"sign": [source.name, stat.st_size, stat.st_mtime_ns], "model": "m", "texts": {"0": "번역"}}), encoding="utf-8")
        for renamed in (False, True):
            if renamed:
                for found, moves in tidy.mixed([m], self.root):
                    tidy.gather(found, moves, self.root)
                m = self.meeting()
                self.assertEqual(m.files["minutes"].name, BASE + "_minutes.md")
            app = mock.Mock(spec=[], translations=cache, _translated={}, _lock=mock.MagicMock())
            app._translation_file = lambda key: app_server.App._translation_file(app, key)
            self.assertEqual(app_server.App._kept(app, m, "minutes", "ko", m.files["minutes"])["texts"], {0: "번역"})


if __name__ == "__main__":
    unittest.main()
