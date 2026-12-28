"""회의마다 폴더 하나: 새 녹화·가져온 파일의 자리, 이미 섞인 것의 정리, 번역한 회의록을 파일로, 폴더 열기."""
import json
import os
import sys
import tempfile
import unicodedata
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import record  # noqa: E402
from app import actions, library, reveal, tidy  # noqa: E402
from test_app_import import ImportCase, this_month  # noqa: E402
from test_app_library import MINUTES, SPEAKERS, SRT, TXT, LibraryCase  # noqa: E402
from test_app_recording import RecordingServerCase, until  # noqa: E402
from test_app_server import ServerCase  # noqa: E402

NOW = datetime(2026, 12, 10, 9, 30, 0)
RESULTS = {".srt": SRT, ".txt": TXT, "_speakers.txt": SPEAKERS, "_minutes.md": MINUTES}
MONTH = "2026-12"


def names(folder):
    return sorted(library.nfc(p.relative_to(folder).as_posix()) for p in Path(folder).rglob("*") if p.is_file())


class OwnFolderTest(unittest.TestCase):
    def test_a_recording_gets_a_folder_of_its_own_name(self):
        """<녹화 폴더>/<연-월>/<이름>/<이름>.mov: 탐색기에서 이름순이 곧 날짜순이고, 한 폴더에 회의가 끝없이 쌓이지 않는다"""
        self.assertEqual(record.path(NOW, configured="/conf", own=True), Path("/conf/2026-12/2026-12-10 093000/2026-12-10 093000.mov"))
        self.assertEqual(record.path(NOW, name="주간", configured="/conf", own=True).parent.name, "2026-12-10 093000 주간")

    def test_a_folder_the_person_named_is_used_as_it_is(self):
        self.assertEqual(record.path(NOW, out="/x", configured="/conf", own=True).parent, Path("/x"))

    def test_folder_names_do_not_end_with_what_windows_drops(self):
        """Windows는 폴더 이름 끝의 빈칸과 점을 떼고 만든다: 만든 이름과 찾는 이름이 달라진다"""
        self.assertEqual([record.folder_name(n) for n in ("회의 ", "회의.", "회의. .", "v1.2")], ["회의", "회의", "회의", "v1.2"])

    def test_a_path_too_long_for_windows_stays_in_the_folder_itself(self):
        name = "가" * 200
        with mock.patch.object(record, "MAX_PATH", 259):
            self.assertEqual(record.own_folder(Path("/conf"), name, NOW), Path("/conf"))
        with mock.patch.object(record, "MAX_PATH", None), mock.patch.object(record, "MAC_PATH", None):
            self.assertEqual(record.own_folder(Path("/conf"), name, NOW), Path("/conf") / MONTH / ("가" * 200))

    def test_a_path_too_long_for_the_mac_stays_in_the_folder_itself(self):
        """이름이 폴더와 파일에 두 번 들어간다. macOS는 경로를 자모로 푼 바이트로 세어 1023까지 받는다: 「각」은 9바이트다"""
        spelled = lambda p: len(unicodedata.normalize("NFD", str(p)).encode())   # noqa: E731
        with mock.patch.object(record, "MAX_PATH", None), mock.patch.object(record, "MAC_PATH", 1023):
            for title, own in (("각" * 40, True), ("각" * 60, False), ("会" * 80, True), ("a" * 80, True)):
                stem = f"2026-12-10 093000 {title}"
                got = record.own_folder(Path("/Users/me/Movies/meeting-scribe"), stem, NOW)
                self.assertEqual(got.name == stem, own, title[:1])
                self.assertLessEqual(spelled(got / f"{stem}_minutes.previous.md.part"), 1023, title[:1])

    def test_a_title_cannot_look_like_a_result_or_be_endless(self):
        """제목이 「_화자」로 끝나면 그 받아쓰기(<이름>_speakers.txt)가 다른 회의의 화자 파일로 읽힌다"""
        stem = lambda name: record.path(NOW, name=name, configured="/conf").stem[len("2026-12-10 093000 "):]   # noqa: E731
        self.assertEqual([stem(n) for n in ("발표_화자", "발표_용어제안", "화자_발표", "_화자")], ["발표 화자", "발표 용어제안", "화자_발표", "화자"])
        self.assertEqual(stem("가" * 300), "가" * record.TITLE_MAX)

    def test_a_title_the_mac_cannot_write_is_cut_shorter(self):
        """Mac의 녹화 도구는 한글을 자모로 푼 이름으로 파일을 만들고, 그 이름은 255까지다: 받침 있는 글자는 하나가 셋이 된다"""
        spelled = lambda s: len(unicodedata.normalize("NFD", s).encode("utf-16-le")) // 2   # noqa: E731
        with mock.patch.object(record, "NAME_MAX", 255):
            for title in ("각" * 80, "が" * 80, "가" * 80, "a" * 80, "😀" * 80, "회의록 " * 16):
                stem = record.path(NOW, name=title, configured="/conf", own=True).stem
                self.assertLessEqual(spelled(stem) + record.TAIL, 255, title[:3])
                self.assertTrue(title.startswith(stem[len("2026-12-10 093000 "):]))
            self.assertEqual(record.path(NOW, name="각" * 80, configured="/conf").stem, "2026-12-10 093000 " + "각" * 71)
            self.assertEqual(record.path(NOW, name="가" * 80, configured="/conf").stem, "2026-12-10 093000 " + "가" * 80)
        with mock.patch.object(record, "NAME_MAX", None):   # Windows는 적은 그대로 만든다
            self.assertEqual(record.path(NOW, name="각" * 80, configured="/conf").stem, "2026-12-10 093000 " + "각" * 80)

    def test_only_empty_folders_the_app_made_are_taken_away(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            own = record.own_folder(root, "회의", NOW)
            own.mkdir(parents=True)
            record.drop_empty(own, root)
            self.assertEqual(list(root.iterdir()), [])                       # 비게 된 달 폴더까지
            (root / "팀" / "회의").mkdir(parents=True)
            record.drop_empty(root / "팀" / "회의", root)
            self.assertEqual([p.name for p in root.iterdir()], ["팀"])        # 사람이 만든 폴더는 비어도 둔다
            record.drop_empty(root, root)
            self.assertTrue(root.is_dir())


class RecordingsTest(RecordingServerCase):
    def record_once(self, **data):
        status, first = self.post("/api/record/start", data)
        self.assertEqual(status, 200, first)
        self.state("recording")
        self.post("/api/record/stop")
        return self.state("idle")["last"]

    def test_a_new_recording_and_its_results_share_one_folder(self):
        last = self.record_once(name="주간")
        stem = Path(last["file"]).stem
        self.assertEqual(names(self.rec), [f"{stem[:7]}/{stem}/{last['file']}"])
        m = self.app.meeting(last["meeting"])
        self.assertEqual(self.app.results(m), self.rec / stem[:7] / m.base)
        self.assertEqual(self.app.results_kind(m), "beside")

    def test_with_a_library_the_recording_folder_holds_recordings_only(self):
        self.app.library = self.library
        last = self.record_once()
        self.assertEqual(names(self.rec), [last["file"]])

    def test_a_recording_that_made_no_file_leaves_no_folder(self):
        self.fake.put("nofile")
        self.assertFalse(self.record_once()["ok"])
        self.assertEqual(list(self.rec.iterdir()), [])

    @unittest.skipUnless(sys.platform == "darwin", "이름의 꼴이 달라도 같은 파일로 보는 파일 시스템이어야 한다")
    def test_a_file_name_kept_in_the_other_form_is_still_the_same_meeting(self):
        """Mac의 녹화 도구는 한글 이름을 분리형으로 저장한다: 폴더는 조합형, 파일은 분리형일 수 있다"""
        self.fake.put("nfd")
        last = self.record_once(name="주간 회의")
        self.assertIsNotNone(last["meeting"])

    def test_deleting_the_recording_takes_its_empty_folder_away(self):
        last = self.record_once()
        self.app.trash = lambda paths: [Path(p).unlink() for p in paths]
        self.app.delete(self.app.meeting(last["meeting"]), media=True)
        self.assertEqual((self.rec.is_dir(), list(self.rec.iterdir())), (True, []))


class ImportsTest(ImportCase):
    def test_a_dropped_file_gets_its_own_folder_when_there_is_no_library(self):
        status, answer = self.upload("주간 회의.m4a", b"a" * 100)
        month = this_month()
        self.assertEqual((status, names(self.rec)), (201, [f"{month}/주간 회의/주간 회의.m4a"]))
        self.assertEqual(self.upload("주간 회의.m4a", b"a" * 100)[1], {**answer, "kept": True})   # 같은 파일은 다시 복사하지 않는다
        self.assertEqual(self.upload("주간 회의.m4a", b"b" * 50)[1]["name"], "주간 회의 (2).m4a")
        self.assertEqual(names(self.rec), [f"{month}/주간 회의 (2)/주간 회의 (2).m4a", f"{month}/주간 회의/주간 회의.m4a"])

    def test_a_file_already_lying_in_the_recording_folder_is_not_copied_again(self):
        self.rec.mkdir()
        (self.rec / "회의녹음.wav").write_bytes(b"a" * 100)
        self.assertEqual(self.upload("회의녹음.wav", b"a" * 100)[0], 201)
        self.assertEqual(names(self.rec), ["회의녹음.wav"])

    def test_with_a_library_a_dropped_file_lies_in_the_recording_folder(self):
        self.app.library = self.library
        self.upload("주간 회의.m4a", b"a")
        self.assertEqual(names(self.rec), ["주간 회의.m4a"])

    def test_results_of_an_old_recording_do_not_spill_into_the_recording_folder(self):
        self.rec.mkdir()
        (self.rec / "옛 녹화.mov").write_bytes(b"0")
        m = next(m for m in self.app.meetings() if m.base == "옛 녹화")
        own = self.rec / this_month() / "옛 녹화"
        self.assertEqual((self.app.results(m), self.app.results_kind(m)), (own, "folder"))
        self.app.rename(m, "주간 점검")
        again = self.app.meeting(m.id)
        self.assertEqual((library.summary(again)["title"], self.app.results(again)), ("주간 점검", own))

    def test_a_title_written_beside_an_old_recording_is_not_lost(self):
        """전의 판이 녹화 옆에 적은 정보 파일이 있으면 결과도 그 옆에 둔다(제목과 프로젝트가 결과를 따라간다)"""
        self.rec.mkdir()
        (self.rec / "옛 녹화.mov").write_bytes(b"0")
        (self.rec / "옛 녹화_info.json").write_text('{"version": 1, "title": "주간"}', encoding="utf-8")
        m = next(m for m in self.app.meetings() if m.base == "옛 녹화")
        self.assertEqual(self.app.results(m), self.rec)


class OneNameOneMeetingTest(ImportCase):
    """이름이 곧 회의다. 이름이 같은 다른 녹화는 번호를 붙이거나 받지 않는다: 결과가 같은 자리에 쓰여 먼저 것을 덮어쓴다"""

    def setUp(self):
        super().setUp()
        self.rec.mkdir()
        self.away = self.root / "다른 곳"
        self.away.mkdir()
        self.app.library = None
        self.app.roots = [self.rec]

    def add(self, name, data, folder=None):   # 복사하지 않고 있는 자리에서
        path = (folder or self.away) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return self.json("POST", "/api/import/path", headers=self.origin(), body=json.dumps({"path": str(path)}).encode("utf-8"))

    def transcribed(self, ident, text="먼저 것"):
        """받아쓴 것처럼 결과를 둔다 → 그 폴더"""
        m = self.app.meeting(ident)
        folder = self.app.results(m)
        actions.write_info(folder, m)
        for tail, body in RESULTS.items():
            (folder / (m.base + tail)).write_text(body, encoding="utf-8")
        (folder / f"{m.base}.txt").write_text(text, encoding="utf-8")
        return folder

    def test_two_files_that_differ_only_in_their_ending(self):
        self.upload("회의녹음.mp4", b"a" * 5)
        self.assertEqual(self.upload("회의녹음.wav", b"b" * 7)[1]["name"], "회의녹음 (2).wav")
        self.assertEqual(self.bases(), ["회의녹음", "회의녹음 (2)"])

    def test_capital_letters_do_not_make_another_name(self):
        """Windows와 Mac의 폴더는 대소문자를 가리지 않는다"""
        self.upload("Weekly.mp4", b"a" * 5)
        self.assertEqual(self.upload("WEEKLY.mp4", b"b" * 7)[1]["name"], "WEEKLY (2).mp4")

    def test_a_file_used_in_place_is_refused_when_the_name_is_taken(self):
        folder = self.transcribed(self.upload("회의녹음.mp4", b"a" * 5)[1]["id"])
        status, answer = self.add("회의녹음.mp4", b"b" * 9)
        self.assertEqual((status, answer["error"]), (409, actions.SAME_NAME))
        self.assertEqual((self.bases(), (folder / "회의녹음.txt").read_text(encoding="utf-8")), (["회의녹음"], "먼저 것"))
        self.assertEqual(self.upload("회의녹음.mp4", b"b" * 9)[1]["name"], "회의녹음 (2).mp4")   # 끌어다 놓으면 번호가 붙는다

    def test_a_dropped_file_does_not_join_the_results_of_another(self):
        self.transcribed(self.add("회의녹음.mp4", b"a" * 5)[1]["id"])
        name = self.upload("회의녹음.mp4", b"b" * 9)[1]["name"]
        self.assertEqual((name, self.bases()), ("회의녹음 (2).mp4", ["회의녹음", "회의녹음 (2)"]))

    def test_the_same_recording_again_is_the_same_meeting(self):
        ident = self.add("회의녹음.mp4", b"a" * 5)[1]["id"]
        self.assertEqual(self.add("회의녹음.mp4", b"a" * 5)[1]["id"], ident)
        self.assertEqual(self.upload("회의녹음.mp4", b"a" * 5)[1]["id"], ident)            # 이미 있는 것을 다시 복사하지 않는다
        self.assertEqual(self.add("회의녹음.mp4", b"a" * 5, folder=self.away / "사본")[1]["id"], ident)
        self.assertEqual((self.bases(), names(self.rec)), (["회의녹음"], []))

    def test_a_recording_comes_back_to_its_results(self):
        """결과만 있는 회의(다른 PC에서 만든 것 등)에 그 녹화를 가져오면 이어진다. 크기가 다르면 다른 녹화다"""
        path = self.away / "회의녹음.mp4"
        ident = self.add("회의녹음.mp4", b"a" * 5)[1]["id"]
        folder = self.transcribed(ident)
        path.unlink()
        self.assertEqual(self.upload("회의녹음.mp4", b"b" * 9)[1]["name"], "회의녹음 (2).mp4")
        self.assertEqual(self.upload("회의녹음.mp4", b"a" * 5)[1], {"id": ident, "name": "회의녹음.mp4", "kept": False})
        self.assertEqual(self.app.meeting(ident).media, folder / "회의녹음.mp4")                # 결과가 있는 폴더로

    def test_a_name_that_reads_as_a_result_gets_a_number(self):
        self.assertEqual(self.upload("발표_화자.mp4", b"a")[1]["name"], "발표_화자 (2).mp4")
        status, answer = self.add("발표_화자.mp4", b"a")                       # 있는 자리에서 쓰는 파일은 이름을 바꿀 수 없다
        self.assertEqual((status, answer["error"]), (409, actions.LIKE_RESULT))

    def test_a_date_in_the_name_decides_the_month(self):
        self.upload("2026-11-05 100000 주간.m4a", b"a")
        self.assertEqual(names(self.rec), ["2026-11/2026-11-05 100000 주간/2026-11-05 100000 주간.m4a"])

    def test_meetings_that_already_share_a_name_do_not_overwrite_each_other(self):
        """전의 판에서 이미 같은 이름으로 둘을 추가해 둔 경우: 하나를 받아쓴 뒤 나머지는 시작하지 않는다"""
        a, b = self.away / "가" / "회의녹음.mp4", self.away / "나" / "회의녹음.mp4"
        for path, data in ((a, b"a" * 5), (b, b"b" * 9)):
            path.parent.mkdir()
            path.write_bytes(data)
            actions.remember(self.memo, path)
        by_media = lambda: {m.media: m for m in self.app.meetings()}   # noqa: E731
        busy = by_media()[b].id
        with mock.patch.object(self.app.jobs, "active", lambda key: {"id": 1} if key == busy else None):   # 아직 결과는 없고 받아쓰는 중
            with self.assertRaises(actions.Refused):
                self.app.run(by_media()[a], "transcribe")
        folder = self.transcribed(by_media()[b].id, "둘째 것")
        self.assertEqual(set(by_media()), {a, b})                                                  # 둘 다 목록에 남고, 결과는 제 녹화와 이어진다
        self.assertIn("srt", by_media()[b].files)
        self.assertNotIn("srt", by_media()[a].files)
        with self.assertRaises(actions.Refused) as refused:
            self.app.run(by_media()[a], "transcribe")
        self.assertEqual(str(refused.exception), actions.SAME_NAME)
        self.assertEqual((folder / "회의녹음.txt").read_text(encoding="utf-8"), "둘째 것")


class TidyTest(RecordingServerCase):
    def setUp(self):
        super().setUp()
        self.rec.mkdir()

    def put(self, base, *tails, folder=None):
        folder = folder or self.rec
        folder.mkdir(parents=True, exist_ok=True)
        for tail in tails:
            (folder / (base + tail)).write_text(RESULTS.get(tail, "x"), encoding="utf-8")

    def tidy(self):
        return self.post("/api/locations/tidy")

    def mixed(self):
        return self.json("GET", "/api/locations")[1]["mixed"]

    def test_scattered_meetings_each_go_into_a_folder(self):
        self.put("2026-12-10 093000", ".mov", *RESULTS, "_info.json", "_minutes.previous.md", "_minutes.ko.md")
        self.put("녹화만", ".mov")
        self.put("메모", ".txt")            # 회의가 아니다
        self.put("정리", ".pdf")
        before = {m.base: m.id for m in self.app.meetings()}
        self.assertEqual(self.mixed(), 2)
        status, got = self.tidy()
        self.assertEqual((status, got["moved"], got["left"], got["mixed"]), (200, 2, [], 0))
        self.assertEqual({p.name for p in self.rec.iterdir() if p.is_file()}, {"메모.txt", "정리.pdf"})
        self.assertEqual(len(names(self.rec / MONTH / "2026-12-10 093000")), 8)
        self.assertEqual({m.base: m.id for m in self.app.meetings()}, before)      # 같은 회의로 이어진다

    def test_a_recording_joins_the_results_that_already_have_a_folder(self):
        self.put("회의A", ".mov")
        self.put("회의A", *RESULTS, folder=self.rec / this_month() / "회의A")
        self.assertEqual(self.tidy()[1]["moved"], 1)
        self.assertIn("회의A.mov", names(self.rec / this_month() / "회의A"))

    def test_a_meeting_folder_outside_its_month_moves_as_a_whole(self):
        """달 폴더가 없던 판이 만든 <이름>/: 사람이 그 안에 둔 것도 같이 간다"""
        old = self.rec / "2026-11-05 100000 주간"
        self.put("2026-11-05 100000 주간", ".mov", *RESULTS, folder=old)
        self.put("내 메모", ".docx", folder=old)
        self.put("그림", ".png", folder=old / "자료")
        ident = next(m.id for m in self.app.meetings() if m.base == old.name)
        self.assertEqual(self.mixed(), 1)
        self.assertEqual((self.tidy()[1]["moved"], self.mixed()), (1, 0))
        self.assertFalse(old.exists())
        moved = names(self.rec / "2026-11" / old.name)
        self.assertEqual(len(moved), 7)
        self.assertTrue({"내 메모.docx", "자료/그림.png"} <= set(moved))
        self.assertEqual([m.id for m in self.app.meetings() if m.base == old.name], [ident])

    def test_nothing_is_overwritten_and_the_rest_goes_on(self):
        self.put("회의A", ".mov", ".srt")
        self.put("회의A", ".mov", folder=self.rec / this_month() / "회의A")
        self.put("회의B", ".mov")
        status, got = self.tidy()
        self.assertEqual((status, got["moved"], got["left"]), (200, 1, ["회의A"]))
        self.assertTrue((self.rec / "회의A.srt").is_file())

    def test_a_meeting_that_cannot_move_completely_is_put_back(self):
        self.put("회의A", ".mov", ".srt", ".txt")
        real, moved = os.rename, []

        def stuck(a, b):
            if len(moved) == 2 and Path(b).parent.name == "회의A":
                raise PermissionError("열려 있다")
            moved.append(a)
            real(a, b)

        with mock.patch.object(tidy.os, "rename", stuck):
            status, got = self.tidy()
        self.assertEqual((status, got["moved"], got["left"]), (200, 0, ["회의A"]))
        self.assertEqual(names(self.rec), ["회의A.mov", "회의A.srt", "회의A.txt"])
        self.assertEqual([p.name for p in self.rec.iterdir() if p.is_dir()], [])

    def test_translations_and_the_listening_file_stay_with_the_meeting(self):
        self.put("회의A", ".mov", *RESULTS)
        self.app.translator = lambda lang, items: ({i: "번역" for i in items}, "모델")
        self.app.translate_budget, self.app.translate_width = lambda: 5000, lambda: 1
        m = next(m for m in self.app.meetings() if m.base == "회의A")
        self.app.translation(m, "minutes", "en", 0)
        done = self.app.translation_status(m)["minutes"]["langs"]["en"]
        self.assertEqual(done["done"], done["need"])
        listen = self.app._listen_path(m)
        listen.parent.mkdir(parents=True, exist_ok=True)
        listen.write_bytes(b"m4a")
        self.tidy()
        self.app._translated.clear()        # 앱을 다시 켠 것처럼
        kept = next(self.app.translations.glob("*.json"))
        old = json.loads(kept.read_text(encoding="utf-8"))
        old["sign"][0] = str(self.rec / old["sign"][0])          # 전의 판은 원문의 경로 전체를 적었다
        kept.write_text(json.dumps(old), encoding="utf-8")
        after = self.app.meeting(m.id)
        self.assertEqual(self.app.translation_status(after)["minutes"]["langs"]["en"], done)
        self.assertEqual(self.app._listen_path(after).read_bytes(), b"m4a")

    def test_with_a_library_only_the_library_is_put_in_order(self):
        """보관함을 정했으면 회의의 폴더는 보관함에 있다. 녹화 폴더에는 녹화만 있으므로 건드리지 않는다"""
        shelf = self.root / "보관함2"
        self.put("2026-11-05 100000", ".mov")
        self.put("2026-11-05 100000", *RESULTS, folder=shelf / "2026-11-05 100000")
        self.app.library, self.app.roots = shelf, [shelf, self.rec]
        self.assertEqual((self.mixed(), self.tidy()[1]["moved"], self.mixed()), (1, 1, 0))
        self.assertEqual(names(self.rec), ["2026-11-05 100000.mov"])
        self.assertEqual({n.rsplit("/", 1)[0] for n in names(shelf)}, {"2026-11/2026-11-05 100000"})
        self.assertIsNotNone(self.app.meetings()[0].media)

    def test_a_recording_left_behind_by_deleting_is_not_touched(self):
        self.put("회의A", ".mov", *RESULTS)
        self.app.memo = self.root / "cfg" / "recordings.json"
        self.app.trash = lambda paths: [Path(p).unlink() for p in paths]
        self.app.delete(next(m for m in self.app.meetings() if m.base == "회의A"), media=False)
        self.assertEqual((self.mixed(), self.tidy()[1]["moved"], names(self.rec)), (0, 0, ["회의A.mov"]))

    def test_not_while_recording_or_while_something_is_running(self):
        self.put("회의A", ".mov")
        self.post("/api/record/start")
        self.state("recording")
        self.assertEqual(self.tidy()[0], 409)
        self.post("/api/record/stop")
        self.state("idle")
        self.app.jobs.add("m1", "transcribe", "회의", [sys.executable, "-c", "import time; time.sleep(30)"])
        self.assertEqual(self.tidy()[0], 409)
        self.assertTrue((self.rec / "회의A.mov").is_file())


class SavedTranslationTest(ServerCase):
    def setUp(self):
        super().setUp()
        self.login()
        self.app.translator = lambda lang, items: ({i: f"<{t}>" for i, t in items.items()}, "가짜 모델")
        self.app.translate_budget, self.app.translate_width = lambda: 5000, lambda: 1
        self.id = self.meeting_id()
        self.file = self.library / "회의_minutes.en.md"

    def post(self, path, **data):
        return self.json("POST", f"/api/meetings/{self.id}/{path}", headers=self.origin(), body=json.dumps(data).encode("utf-8"))

    def translate(self):
        self.assertIsNone(self.post("translate", what="minutes", lang="en", start=0)[1]["next"])

    def test_the_translated_minutes_become_a_file_beside_the_minutes(self):
        self.translate()
        self.assertEqual(self.post("translate/save", lang="en"), (200, {"name": self.file.name}))
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("# <회의록: 주간 점검>\n", text)
        self.assertIn("### <[00:00:01] 일정>\n\n- <다음 주에 점검한다>\n", text)
        self.assertIn("가짜 모델", text.splitlines()[-1])
        self.assertIn("회의_minutes.md", text.splitlines()[-1])
        self.assertEqual((self.library / "회의_minutes.md").read_text(encoding="utf-8"), MINUTES)   # 원문은 그대로
        self.assertEqual(len(self.app.meetings()), 1)                                             # 새 회의로 보이지 않는다

    def test_only_a_finished_translation_is_saved(self):
        status, got = self.post("translate/save", lang="en")
        self.assertEqual((status, "error" in got, self.file.exists()), (409, True, False))
        for bad in ({"lang": "xx"}, {"lang": "../x"}, {}):
            self.assertEqual(self.request("POST", f"/api/meetings/{self.id}/translate/save", headers=self.origin(),
                                          body=json.dumps(bad).encode())[0], 400)

    def test_a_file_the_person_changed_is_replaced_only_after_asking(self):
        self.translate()
        self.post("translate/save", lang="en")
        self.assertEqual(self.post("translate/save", lang="en")[0], 200)              # 같은 내용이면 묻지 않는다
        self.file.write_text("내가 고친 글", encoding="utf-8")
        status, got = self.post("translate/save", lang="en")
        self.assertEqual((status, got["exists"], self.file.read_text(encoding="utf-8")), (409, True, "내가 고친 글"))
        self.assertEqual(self.post("translate/save", lang="en", overwrite=True)[0], 200)
        self.assertIn("<", self.file.read_text(encoding="utf-8"))

    def test_deleting_the_meeting_takes_the_saved_translation_too(self):
        self.translate()
        self.post("translate/save", lang="en")
        gone = []
        self.app.trash = gone.extend
        self.app.delete(self.app.meeting(self.id))
        self.assertIn(self.file.name, [Path(p).name for p in gone])


class TranslatedMarkdownTest(unittest.TestCase):
    def test_marks_blank_lines_and_untranslated_lines_stay(self):
        text = "# 제목\n\n- 하나\n  - 둘\n\n그대로\n"
        self.assertEqual(library.translated_markdown(text, {0: "Title", 1: "one", 2: "two\nlines"}, "note"),
                         "# Title\n\n- one\n  - two lines\n\n그대로\n\n---\n\nnote\n")


class RevealTest(ServerCase):
    def setUp(self):
        super().setUp()
        self.login()
        self.shown = []
        self.app.reveal = self.shown.append

    def open(self, ident):
        return self.json("POST", f"/api/meetings/{ident}/reveal", headers=self.origin(), body=b"{}")

    def test_the_folder_opens_at_the_minutes(self):
        self.assertEqual(self.open(self.meeting_id()), (200, {"ok": True}))
        self.assertEqual(self.shown, [self.library / "회의_minutes.md"])

    def test_without_minutes_the_transcript_and_then_the_recording(self):
        (self.library / "회의_minutes.md").unlink()
        self.open(self.meeting_id())
        self.assertEqual(self.shown.pop(), self.library / "회의_speakers.txt")
        (self.library / "녹화만.m4a").write_bytes(b"0")
        only = next(m for m in self.app.meetings() if m.base == "녹화만")
        self.open(only.id)
        self.assertEqual(self.shown, [self.library / "녹화만.m4a"])

    def test_a_folder_that_cannot_open_says_why(self):
        def no(path):
            raise reveal.Unavailable("폴더를 열지 못했습니다.")

        self.app.reveal = no
        status, got = self.open(self.meeting_id())
        self.assertEqual((status, "error" in got), (409, True))

    def test_each_system_has_its_own_way(self):
        path = Path("/x/2026-12-10 093000/가, 나.md")
        with mock.patch.object(reveal, "system", lambda: "win"), mock.patch.object(reveal.subprocess, "Popen") as run:
            reveal.show(path)
        self.assertEqual(run.call_args[0][0].split(" ", 1)[1], f'/select,"{path}"')     # 이름에 빈칸과 쉼표가 있어도 하나로
        with mock.patch.object(reveal, "system", lambda: "mac"), mock.patch.object(reveal.subprocess, "run") as run:
            run.return_value.returncode = 0
            reveal.show(path)
        self.assertEqual(run.call_args[0][0], ["open", "-R", str(path)])
        with mock.patch.object(reveal, "system", lambda: ""), self.assertRaises(reveal.Unavailable):
            reveal.show(path)


class ExtrasTest(LibraryCase):
    def test_files_that_belong_to_a_meeting_but_are_not_shown(self):
        for name in ("a.srt", "a_minutes.md", "a_minutes.previous.md", "a_minutes.ko.md", "a_minutes.xx.md", "ab_minutes.ko.md"):
            self.put(name, "x")
        m = library.scan([self.root])[0]
        self.assertEqual([p.name for p in library.extras(m)], ["a_minutes.previous.md", "a_minutes.ko.md"])

    def test_every_kept_correction_belongs_to_the_meeting(self):
        """번호가 이어지지 않아도(앞의 것을 사람이 지웠어도), 이름의 꼴이 달라도 찾는다"""
        for name in ("가.srt", "가_minutes.edited.2.md", "가_minutes.edited.13.md", "가_minutes.edited.md.bak", "가_minutes.edited.x.md", "가나_minutes.edited.md"):
            self.put(name, "x")
        self.put(unicodedata.normalize("NFD", "가_minutes.edited.md"), "x")
        m = next(m for m in library.scan([self.root]) if m.base == "가")
        self.assertEqual({library.nfc(p.name) for p in library.extras(m)}, {"가_minutes.edited.md", "가_minutes.edited.2.md", "가_minutes.edited.13.md"})
        self.assertEqual(len(library.scan([self.root])), 1)   # 회의로 세지 않는다


del ServerCase, RecordingServerCase, ImportCase, LibraryCase, until   # 불러온 바탕을 이 파일에서 또 돌리지 않는다


if __name__ == "__main__":
    unittest.main()
