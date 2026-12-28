"""앱만 읽는 json은 결과 폴더 안의 app-data/에 둔다. 전의 판이 결과 옆에 둔 것도 읽는다."""
import json
import os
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
import record  # noqa: E402
import speakers  # noqa: E402
from app import actions, library, tidy  # noqa: E402
from test_app_library import MINUTES, SPEAKERS, SRT, TXT  # noqa: E402

BODY = {".srt": SRT, ".txt": TXT, "_speakers.txt": SPEAKERS, "_minutes.md": MINUTES, "_info.json": '{"version": 1, "title": "주간"}'}
JSONS = ("_info.json", "_speakers.json", "_minutes.json")
VECTOR = np.eye(256)[0]


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()

    def put(self, folder, base, *tails):
        folder.mkdir(parents=True, exist_ok=True)
        for tail in tails:
            (folder / (base + tail)).write_text(BODY.get(tail, "{}"), encoding="utf-8")

    def names(self):
        return sorted(library.nfc(p.relative_to(self.root).as_posix()) for p in self.root.rglob("*") if p.is_file())


class PlaceTest(Case):
    def test_new_ones_go_to_app_data_and_old_ones_stay_where_they_are(self):
        self.assertEqual(appdata.path(self.root, "회의", "_info.json"), self.root / "app-data" / "회의_info.json")
        self.put(self.root, "회의", "_info.json")
        self.assertEqual(appdata.path(self.root, "회의", "_info.json"), self.root / "회의_info.json")     # 한 회의의 것이 두 곳으로 갈라지지 않는다
        self.put(self.root / "app-data", "회의", "_info.json")
        self.assertEqual(appdata.path(self.root, "회의", "_info.json"), self.root / "app-data" / "회의_info.json")

    def test_the_folder_of_the_results(self):
        self.assertEqual(appdata.home(self.root / "app-data" / "회의_info.json"), self.root)
        self.assertEqual(appdata.home(self.root / "회의.srt"), self.root)

    def test_only_what_the_app_alone_reads(self):
        """자막(.srt)은 영상 옆에 있어야 재생기가 찾고, 용어 제안은 사람이 고치는 파일이다"""
        inside = [t for t in (*JSONS, ".srt", ".txt", ".mov", "_speakers.txt", "_minutes.md", "_minutes.ko.md", "_term-suggestions.txt", ".json") if appdata.is_ours("회의" + t)]
        self.assertEqual(inside, list(JSONS))


class WritersTest(Case):
    def test_the_information_file(self):
        m = library.Meeting("회의", self.root, {}, None, "x")
        self.assertEqual(actions.write_info(self.root, m, title="주간"), self.root / "app-data" / "회의_info.json")

    def test_the_voices(self):
        spk = self.root / "회의_speakers.txt"
        spk.write_text(SPEAKERS, encoding="utf-8")
        side = speakers.clusters_path(spk)
        speakers.save_clusters(side, {"A": VECTOR}, {"A": 3.0}, "회의.mov")
        self.assertEqual(self.names(), ["app-data/회의_speakers.json", "회의_speakers.txt"])
        self.assertEqual(speakers.load_clusters(speakers.clusters_path(spk))[2], "회의.mov")

    def test_the_minutes_are_drawn_again_from_either_place(self):
        md = self.root / "회의_minutes.md"
        notes = minutes.Notes(topics=[{"t": "00:00:01", "title": "일정", "points": []}])
        meta = {"source": "회의.mov", "date": "2026-12-10", "brain": "x", "title": "주간", "summary": "요약", "skipped": []}
        for folder in (self.root, self.root / "app-data"):
            with self.subTest(folder=folder.name):
                minutes.save_notes(folder / "회의_minutes.json", notes, meta, "ko")
                md.write_text("", encoding="utf-8")
                self.assertEqual(minutes.redraw(md)["minutes"], md)
                self.assertIn("일정", md.read_text(encoding="utf-8"))
                (folder / "회의_minutes.json").unlink()


class ScanTest(Case):
    def test_app_data_belongs_to_the_folder_around_it(self):
        own = self.root / "2026-12" / "2026-12-10 093000"          # 훑는 깊이의 맨 끝
        self.put(own, own.name, ".mov", ".srt", ".txt", "_speakers.txt", "_minutes.md")
        self.put(own / "app-data", own.name, *JSONS)
        m, = library.scan([self.root])
        self.assertEqual((m.folder, library.summary(m)["title"]), (own, "주간"))
        self.assertEqual({k: m.files[k].parent.name for k in ("info", "voices", "notes")}, dict.fromkeys(("info", "voices", "notes"), "app-data"))
        self.assertEqual(actions.output_folder(m, None, self.root, [self.root]), own)

    def test_only_the_jsons_are_read_there(self):
        self.put(self.root / "app-data", "메모", ".srt", ".txt", ".mov")
        self.assertEqual(library.scan([self.root]), [])

    def test_the_newer_place_wins(self):
        self.put(self.root, "회의", ".mov", ".srt", "_info.json")
        self.put(self.root / "app-data", "회의", "_info.json")
        self.assertEqual(library.scan([self.root])[0].files["info"].parent.name, "app-data")

    def test_a_title_given_before_transcribing_keeps_its_folder(self):
        """녹화만 있는 회의의 정보 파일이 app-data 안에 있어도 결과는 그 바깥의 폴더로 간다"""
        shelf, rec = self.root / "보관함", self.root / "녹화"
        self.put(rec, "옛 녹화", ".mov")
        self.put(shelf / "2026-01" / "옛 녹화" / "app-data", "옛 녹화", "_info.json")
        m, = library.scan([shelf, rec])
        self.assertEqual((library.summary(m)["title"], actions.output_folder(m, shelf, rec, [shelf, rec])), ("주간", shelf / "2026-01" / "옛 녹화"))


class HiddenTest(Case):
    """한 종류가 두 곳에 있으면 화면은 하나만 쓴다. 지울 때는 다 지운다: 화자 이름과 목소리가 남지 않게"""

    def extras(self, name="회의"):
        self.put(self.root, name, ".srt", ".txt", "_info.json", "_화자.json")
        self.put(self.root / "app-data", name, "_info.json", "_speakers.json", "_정보.json")
        m = library.scan([self.root])[0]
        return m, sorted(library.nfc(p.relative_to(self.root).as_posix()) for p in library.extras(m))

    def test_the_ones_outside_app_data_are_known(self):
        self.assertEqual(self.extras()[1], ["app-data/회의_정보.json", "회의_info.json", "회의_화자.json"])

    def test_none_is_counted_twice_when_the_disk_spells_the_name_apart(self):
        """Mac의 디스크에는 분리형 이름이 있을 수 있고, 조합형으로 물어도 같은 파일이 나온다"""
        m, extra = self.extras(unicodedata.normalize("NFD", "회의"))
        used = {library.nfc(str(p.relative_to(self.root))) for p in m.files.values()}
        self.assertEqual(used & set(extra), set())
        self.assertEqual(len(extra), len(set(extra)))

    def test_nothing_beside_a_file_used_in_place_is_taken(self):
        """있는 자리에서 쓰는 녹화의 폴더는 사람의 것이다"""
        mine = self.root / "내 폴더"
        self.put(mine, "회의", ".mov", "_info.json")
        self.put(self.root / "결과" / "app-data", "회의", "_info.json")
        m = library.scan([self.root / "결과"], [mine / "회의.mov"])[0]
        self.assertEqual((m.folder, library.extras(m)), (mine, []))


class TidyTest(Case):
    BASE = "2026-12-10 093000"
    ALL = (".mov", ".srt", ".txt", "_speakers.txt", "_minutes.md", *JSONS)

    def tidy(self):
        done = [tidy.gather(m, moves, self.root) for m, moves in tidy.mixed(library.scan([self.root]), self.root)]
        self.assertEqual(tidy.mixed(library.scan([self.root]), self.root), [] if all(done) else mock.ANY)
        return done

    def expected(self, *more):
        own = f"2026-12/{self.BASE}"
        return sorted([f"{own}/app-data/{self.BASE}{t}" if t in JSONS else f"{own}/{self.BASE}{t}" for t in self.ALL] + list(more))

    def test_from_every_place_an_earlier_version_used(self):
        own = self.root / "2026-12" / self.BASE
        for where, data in ((self.root, self.root), (self.root / self.BASE, self.root / self.BASE), (own, own),
                            (self.root, self.root / "app-data"), (self.root / self.BASE, self.root / self.BASE / "app-data")):
            with self.subTest(where=where.relative_to(self.root).as_posix(), data=data.name):
                self.put(where, self.BASE, *(t for t in self.ALL if t not in JSONS))
                self.put(data, self.BASE, *JSONS)
                self.assertEqual([bool(d) for d in self.tidy()], [True])
                self.assertEqual(self.names(), self.expected())
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["2026-12"])      # 빈 폴더를 남기지 않는다
                for p in sorted(self.root.rglob("*"), reverse=True):
                    p.unlink() if p.is_file() else p.rmdir()

    def test_what_a_person_put_in_the_folder_goes_along(self):
        old = self.root / self.BASE
        self.put(old, self.BASE, *self.ALL)
        (old / "자료").mkdir()
        (old / "자료" / "그림.png").write_bytes(b"x")
        self.tidy()
        self.assertEqual(self.names(), self.expected(f"2026-12/{self.BASE}/자료/그림.png"))

    def test_a_file_of_a_person_that_only_ends_the_same_stays_beside(self):
        """app-data에는 앱이 쓴 것만 넣는다. 이름의 끝이 같을 뿐인 사람의 파일은 보이던 자리에 둔다"""
        self.put(self.root / self.BASE, self.BASE, *self.ALL)
        self.put(self.root / self.BASE, "고객 목록", "_info.json")
        self.tidy()
        self.assertEqual(self.names(), self.expected(f"2026-12/{self.BASE}/고객 목록_info.json"))

    def test_another_meetings_app_data_stays(self):
        self.put(self.root, self.BASE, ".mov", "_info.json")
        self.put(self.root / "app-data", "메모", "_info.json")
        self.tidy()
        self.assertIn("app-data/메모_info.json", self.names())

    def test_two_of_the_same_kind_are_left_alone(self):
        own = self.root / "2026-12" / self.BASE
        self.put(self.root / self.BASE, self.BASE, ".mov", ".srt", "_info.json")
        self.put(self.root / self.BASE / "app-data", self.BASE, "_info.json")
        before = self.names()
        self.assertEqual((self.tidy(), self.names(), own.exists()), ([None], before, False))

    def test_what_an_earlier_version_wrote_beside_goes_in_too(self):
        """보관함을 같이 쓰는 PC에 전의 판이 남아 있으면 json이 결과 옆에도 생긴다"""
        own = self.root / "2026-12" / self.BASE
        self.put(own, self.BASE, *self.ALL[:-3], "_정보.json", "_화자.json")
        self.put(own / "app-data", self.BASE, *JSONS)
        self.assertEqual([bool(d) for d in self.tidy()], [True])
        self.assertEqual(self.names(), self.expected(*(f"2026-12/{self.BASE}/app-data/{self.BASE}{t}" for t in ("_정보.json", "_화자.json"))))
        self.assertEqual(library.scan([self.root])[0].files["info"].name, self.BASE + "_info.json")

    def test_the_same_name_in_both_places_is_not_asked_about_again_and_again(self):
        own = self.root / "2026-12" / self.BASE
        self.put(own, self.BASE, *self.ALL)
        self.put(own / "app-data", self.BASE, *JSONS)
        self.assertEqual(self.tidy(), [])

    def test_put_back_when_a_file_cannot_move(self):
        self.put(self.root, self.BASE, *self.ALL)
        before, real = self.names(), os.rename

        def stuck(a, b):
            if str(b).endswith("_minutes.json") and Path(b).parent.name == "app-data":
                raise PermissionError("열려 있다")
            real(a, b)

        with mock.patch.object(tidy.os, "rename", stuck):
            self.assertEqual(self.tidy(), [None])
        self.assertEqual((self.names(), [p.name for p in self.root.iterdir() if p.is_dir()]), (before, []))


class LengthTest(unittest.TestCase):
    def test_app_data_fits_where_the_folder_of_a_meeting_does(self):
        """회의별 폴더를 만들기로 한 이름이면, 그 안의 app-data/까지 OS의 경로 한도에 든다"""
        home, spelled = Path("/Users/me/Movies/meeting-scribe"), lambda p: unicodedata.normalize("NFD", str(p)).encode()
        for limit, size in (({"MAX_PATH": 259, "MAC_PATH": None}, lambda p: len(str(p))), ({"MAX_PATH": None, "MAC_PATH": 1023}, lambda p: len(spelled(p)))):
            with mock.patch.multiple(record, **limit):
                for n in range(1, 201):
                    stem = f"2026-12-10 093000 {'각' * n}"
                    own = record.own_folder(home, stem, datetime(2026, 12, 10))
                    if own != home:
                        self.assertLessEqual(size(own / "app-data" / f"{stem}_minutes.json"), 259 if limit["MAX_PATH"] else 1023, n)


class DropEmptyTest(Case):
    def test_an_empty_app_data_does_not_keep_the_folder(self):
        own = record.own_folder(self.root, "회의", datetime(2026, 12, 10))
        (own / "app-data").mkdir(parents=True)
        record.drop_empty(own, self.root)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
