import os
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
from app import library  # noqa: E402

SRT = "1\n00:00:01,000 --> 00:00:04,000\n안녕하세요\n\n2\n00:01:05,500 --> 00:01:09,250\n시작하겠습니다\n\n"
TXT = "[00:00:01] 안녕하세요\n[00:01:05] 시작하겠습니다\n"
SPEAKERS = (
    "# Speaker separation (estimated) — speakers: 2 / source: x.mov\n"
    "# Speaking time: Speaker A 00:00:03, Speaker B 00:00:04\n"
    "# Names: Speaker A=김하늘\n"
    "# Names (guessed): Speaker B=이바다 0.72\n\n"
    "[00:00:01] Speaker A: 안녕하세요\n\n"
    "[00:01:05] Speaker B: 시작하겠습니다 ※00:01:07 Speaker A?\n\n"
)
MINUTES = (
    "# 회의록: 주간 점검\n\n"
    "- 원본: x.mov  /  작성: 2026-12-11  /  애드온: test\n\n"
    "## 개요\n\n점검 일정을 정했다.\n\n"
    "## 안건\n\n### [00:00:01] 일정\n\n- 다음 주에 점검한다\n\n"
    "## 결정 사항\n\n- [00:01:05] 수요일에 한다\n\n"
    "## 할 일\n\n- (없음)\n"
)
PROPOSALS = (
    "# Term suggestions — source: x.mov\n# Keep the lines you accept…\n\n"
    "정식어 = 잘못어   # 3 times, first at [00:00:01] “잘못어를”\n"
    "새용어   # new term, 2 times, first at [00:01:05] “새용어가”\n"
    "- 거절어   # new term, 2 times, first at [00:01:05] “거절어”\n"
)


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, name, text="", folder=None):
        path = (folder or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def transcribed(self, base, folder=None):
        self.put(f"{base}.srt", SRT, folder)
        self.put(f"{base}.txt", TXT, folder)

    def one(self):
        found = library.scan([self.root])
        self.assertEqual(len(found), 1, [m.base for m in found])
        return found[0]


class ScanTest(LibraryCase):
    def test_empty_folder_has_no_meetings(self):
        self.assertEqual(library.scan([self.root]), [])
        self.assertEqual(library.scan([self.root / "없는 폴더"]), [])

    def test_recording_alone_is_a_meeting_not_yet_transcribed(self):
        self.put("회의.mov")
        m = self.one()
        self.assertEqual(library.summary(m)["stage"], "recorded")
        self.assertTrue(library.summary(m)["has_media"])

    def test_common_sound_and_video_files_count_as_recordings(self):
        for i, ext in enumerate((".mov", ".mp4", ".m4a", ".mp3", ".wav", ".mkv", ".webm", ".aiff", ".flac", ".ogg", ".opus", ".aac", ".MP4")):
            self.put(f"녹화{i}{ext}")
        self.put("문서.pdf")
        self.assertEqual(len(library.scan([self.root])), 13)

    def test_stage_follows_the_files_that_exist(self):
        self.transcribed("회의")
        self.assertEqual(library.summary(self.one())["stage"], "transcribed")
        self.put("회의_speakers.txt", SPEAKERS)
        self.assertEqual(library.summary(self.one())["stage"], "diarized")
        self.put("회의_minutes.md", MINUTES)
        self.assertEqual(library.summary(self.one())["stage"], "minutes")

    def test_length_comes_from_the_last_subtitle(self):
        self.transcribed("회의")
        self.assertEqual(library.summary(self.one())["duration"], 69)

    def test_recorder_file_name_gives_time_and_title(self):
        self.transcribed("2026-12-10 093000 주간 회의")
        s = library.summary(self.one())
        self.assertEqual(s["title"], "주간 회의")
        self.assertEqual(s["started"], "2026-12-10T09:30:00")

    def test_other_file_names_use_the_name_as_title(self):
        self.transcribed("화면 녹화 중")
        s = library.summary(self.one())
        self.assertEqual(s["title"], "화면 녹화 중")
        self.assertRegex(s["started"], r"^\d{4}-\d{2}-\d{2}T")  # 파일 시각

    def test_untitled_recording_shows_no_title(self):
        self.transcribed("2026-12-10 093000")
        self.assertEqual(library.summary(self.one())["title"], "")

    def test_meetings_in_subfolders_are_found(self):
        self.transcribed("회의", self.root / "2026-12-10 정례")
        self.assertEqual(self.one().base, "회의")

    def test_stray_text_files_and_hidden_folders_are_ignored(self):
        self.put("메모.txt", "할 일")
        self.put("README.md", "# 읽어 보기")
        self.transcribed("숨김", self.root / ".cache")
        self.assertEqual(library.scan([self.root]), [])

    def test_newest_meeting_comes_first(self):
        self.transcribed("2026-12-09 100000 어제")
        self.transcribed("2026-12-10 100000 오늘")
        self.assertEqual([m.base[-2:] for m in library.scan([self.root])], ["오늘", "어제"])

    def test_results_and_recording_in_different_folders_are_one_meeting(self):
        results, recordings = self.root / "보관함", self.root / "녹화"
        self.transcribed("2026-12-10 093000", results / "2026-12-10 093000")
        self.put("2026-12-10 093000.mov", folder=recordings)
        found = library.scan([results, recordings])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].media, recordings / "2026-12-10 093000.mov")
        self.assertEqual(found[0].folder, results / "2026-12-10 093000")

    def test_results_without_a_recording_on_this_machine(self):
        self.transcribed("회의")
        s = library.summary(self.one())
        self.assertFalse(s["has_media"])

    def test_same_root_given_twice_lists_each_meeting_once(self):
        self.transcribed("회의")
        self.assertEqual(len(library.scan([self.root, self.root])), 1)

    def test_ids_are_stable_and_find_the_meeting(self):
        self.transcribed("가")
        self.transcribed("나")
        a, b = library.scan([self.root])
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(library.find([self.root], a.id).base, a.base)
        self.assertIsNone(library.find([self.root], "0" * 16))

    def test_same_name_in_two_folders_stays_two_meetings(self):
        self.transcribed("회의", self.root / "가")
        self.transcribed("회의", self.root / "나")
        found = library.scan([self.root])
        self.assertEqual(len(found), 2)
        self.assertNotEqual(found[0].id, found[1].id)


class OtherEncodingTest(LibraryCase):
    def test_a_subtitle_in_another_encoding_does_not_hide_the_other_meetings(self):
        """찾는 폴더에 UTF-8이 아닌 자막이 하나 있어도 목록은 열린다"""
        (self.root / "영화.srt").write_bytes("1\n00:00:01,000 --> 00:00:09,000\n안녕하세요\n".encode("cp949"))
        (self.root / "영화.txt").write_bytes("[00:00:01] 안녕하세요\n".encode("cp949"))
        self.transcribed("회의")
        found = {m.base: m for m in library.scan([self.root])}
        self.assertEqual(set(found), {"영화", "회의"})
        for m in found.values():
            library.summary(m)
            library.detail(m)
        self.assertEqual(library.summary(found["영화"])["duration"], 9)


class UnicodeFormTest(LibraryCase):
    """macOS의 녹화 도구(AVAssetWriter)는 한글·가나 이름을 자모 분리형(NFD)으로 저장한다. 결과 파일은 조합형(NFC)으로 생긴다."""

    NAME = "2026-01-02 030405 주간 デザイン"

    def forms(self):
        import unicodedata
        nfd, nfc = unicodedata.normalize("NFD", self.NAME), unicodedata.normalize("NFC", self.NAME)
        self.assertNotEqual(nfd, nfc)
        return nfd, nfc

    def test_a_recording_and_its_results_in_different_forms_are_one_meeting(self):
        nfd, nfc = self.forms()
        (self.root / (nfd + ".mov")).write_bytes(b"mov")
        (self.root / (nfc + ".srt")).write_text(SRT, encoding="utf-8")
        (self.root / (nfc + ".txt")).write_text(TXT, encoding="utf-8")
        found = library.scan([self.root])
        self.assertEqual(len(found), 1, [m.base for m in found])
        self.assertIsNotNone(found[0].media)
        self.assertIn("srt", found[0].files)
        self.assertEqual(found[0].base, nfc)
        self.assertEqual(library.summary(found[0])["title"], "주간 デザイン")

    def test_the_meeting_keeps_its_id_whichever_form_the_name_is_stored_in(self):
        nfd, nfc = self.forms()
        one, two = self.root / "a", self.root / "b"
        one.mkdir()
        two.mkdir()
        (one / (nfd + ".mov")).write_bytes(b"mov")
        (two / (nfc + ".mov")).write_bytes(b"mov")
        self.assertEqual(library.scan([one])[0].id, library.scan([two])[0].id)

    def test_two_spellings_of_one_path_are_the_same_file(self):
        nfd, nfc = self.forms()
        self.assertTrue(library.same_path(self.root / (nfd + ".mov"), self.root / (nfc + ".mov")))
        self.assertFalse(library.same_path(self.root / (nfc + ".mov"), self.root / (nfc + ".mp4")))


class TodoTest(LibraryCase):
    def test_counts_what_still_needs_a_person(self):
        self.transcribed("회의")
        self.put("회의_speakers.txt", SPEAKERS)
        self.put("회의_term-suggestions.txt", PROPOSALS)
        todo = library.summary(self.one())["todo"]
        self.assertEqual(todo["proposals"], 2)  # - 로 시작하는 줄(거절)과 # 줄은 세지 않는다
        self.assertEqual(todo["speakers"], 1)   # 확정한 A는 빼고, 추정뿐인 B는 남는다

    def test_nothing_to_do_without_those_files(self):
        self.transcribed("회의")
        self.assertEqual(library.summary(self.one())["todo"], {"speakers": 0, "proposals": 0})


class DetailTest(LibraryCase):
    def test_transcript_has_speakers_names_and_flags(self):
        self.transcribed("회의")
        self.put("회의_speakers.txt", SPEAKERS)
        d = library.detail(self.one())
        self.assertEqual(d["transcript"], [
            {"t": 1, "speaker": "A", "text": "안녕하세요", "flag": None},
            {"t": 65, "speaker": "B", "text": "시작하겠습니다", "flag": {"t": 67, "speaker": "A"}},
        ])
        self.assertEqual(d["speakers"], [
            {"label": "A", "name": "김하늘", "guess": None, "seconds": 3, "samples": [{"t": 1, "end": 9, "text": "안녕하세요"}]},
            {"label": "B", "name": None, "guess": {"name": "이바다", "score": 0.72}, "seconds": 4,
             "samples": [{"t": 65, "end": 67, "text": "시작하겠습니다"}]},
        ])

    def test_transcript_without_speaker_file(self):
        self.transcribed("회의")
        d = library.detail(self.one())
        self.assertEqual(d["transcript"][1], {"t": 65, "speaker": None, "text": "시작하겠습니다", "flag": None})
        self.assertEqual(d["speakers"], [])

    def test_minutes_become_blocks_with_clickable_times(self):
        self.transcribed("회의")
        self.put("회의_minutes.md", MINUTES)
        blocks = library.detail(self.one())["minutes"]
        self.assertEqual(blocks[0], {"kind": "h1", "parts": [{"text": "회의록: 주간 점검"}]})
        self.assertIn({"kind": "h2", "parts": [{"text": "개요"}]}, blocks)
        self.assertIn({"kind": "p", "parts": [{"text": "점검 일정을 정했다."}]}, blocks)
        self.assertIn({"kind": "h3", "parts": [{"text": "00:00:01", "t": 1}, {"text": " 일정"}]}, blocks)
        self.assertIn({"kind": "li", "parts": [{"text": "00:01:05", "t": 65}, {"text": " 수요일에 한다"}]}, blocks)
        self.assertIn({"kind": "li", "parts": [{"text": "(없음)"}]}, blocks)

    def test_no_minutes_yet(self):
        self.transcribed("회의")
        self.assertIsNone(library.detail(self.one())["minutes"])
        self.assertIsNone(library.detail(self.one())["made"])

    def test_the_model_that_wrote_the_minutes_is_told(self):
        self.transcribed("회의")
        self.put("회의_minutes.md", MINUTES)   # 구조 파일이 없는 예전 회의록: 머리 줄에서 읽는다
        self.assertEqual(library.detail(self.one())["made"], {"model": "test", "date": "2026-12-11"})

    def test_the_saved_notes_are_trusted_over_the_heading(self):
        self.transcribed("회의")
        self.put("회의_minutes.md", MINUTES)
        self.put("회의_minutes.json", json.dumps({"version": 1, "lang": "ko", "notes": {},
                                               "meta": {"source": "x.mov", "date": "2026-12-18", "brain": "Codex"}}))
        self.assertEqual(library.detail(self.one())["made"], {"model": "Codex", "date": "2026-12-18"})
        self.put("회의_minutes.json", "{망가진 파일")
        self.assertEqual(library.detail(self.one())["made"], {"model": "test", "date": "2026-12-11"})

    def test_recording_only_has_empty_transcript(self):
        self.put("회의.mov")
        d = library.detail(self.one())
        self.assertEqual(d["transcript"], [])


class RememberedFilesTest(LibraryCase):
    def test_single_files_outside_the_folders_can_be_recordings_too(self):
        self.transcribed("회의", self.root / "보관함")
        away = self.put("회의.mp4", folder=self.root / "다른 곳")
        self.put("옆 파일.mp4", folder=self.root / "다른 곳")
        alone = self.put("혼자.wav", folder=self.root / "또 다른 곳")
        found = library.scan([self.root / "보관함"], files=[away, alone, self.root / "없는.wav"])
        self.assertEqual(sorted((m.base, m.media) for m in found), [("혼자", alone), ("회의", away)])
        self.assertEqual(library.find([self.root / "보관함"], found[0].id, files=[away, alone]).id, found[0].id)


class NotesAboutTheMeetingTest(LibraryCase):
    def test_detail_carries_what_was_chosen_last_time_and_whether_older_minutes_are_kept(self):
        self.transcribed("회의")
        m = library.scan([self.root])[0]
        d = library.detail(m)
        self.assertEqual((d["info"], d["previous"]), ({}, False))
        self.put("회의_info.json", '{"version": 1, "lang": "ja", "terms": "proj", "recording": {"name": "회의.mov", "bytes": 3}, "x": [1]}')
        self.put("회의_minutes.previous.md", "# 회의록: 예전")
        d = library.detail(library.scan([self.root])[0])
        self.assertEqual((d["info"], d["previous"]), ({"lang": "ja", "terms": "proj"}, True))
        self.assertEqual(len(library.scan([self.root])), 1)   # 이전 회의록은 회의로 세지 않는다

    def test_a_file_set_aside_is_not_a_meeting_nor_a_result(self):
        self.transcribed("회의")
        for name in ("회의_set-aside.txt", "회의_set-aside.srt", "회의_set-aside.2.srt", "면담_set-aside.srt"):
            self.put(name, SRT)
        m, = library.scan([self.root])
        self.assertEqual((m.base, m.files["srt"].name, library.extras(m)), ("회의", "회의.srt", []))   # 사용자의 것이라 회의를 지울 때 같이 지우지 않는다
        self.assertEqual([library.usable_name(n) for n in ("면담_set-aside", "면담_set-aside.2", "set-aside", "면담 set-aside")], [False, False, True, True])

    def test_a_broken_info_file_is_ignored(self):
        self.transcribed("회의")
        self.put("회의_info.json", "{깨진")
        self.assertEqual(library.detail(library.scan([self.root])[0])["info"], {})


if __name__ == "__main__":
    unittest.main()


class SamplesTest(LibraryCase):
    """화자 탭에서 들려줄 표본: 그 사람만 말하는 구간을 고른다"""

    TEXT = (
        "# Speaker separation (estimated) — speakers: 2 / source: x.mov\n# Speaking time: Speaker A 00:00:40, Speaker B 00:00:20\n\n"
        "[00:00:01] Speaker A: 짧게\n\n"                       # 다음 발언까지 1초: 너무 짧다
        "[00:00:02] Speaker B: 네 알겠습니다 그렇게 하겠습니다\n\n"
        "[00:00:20] Speaker A: 길게 말합니다 계속 말합니다\n\n"
        "[00:00:50] Speaker A: 바뀔 수도 있는 발언 ※00:00:53 Speaker B?\n\n"
        "[00:01:10] Speaker A: 마지막 발언입니다\n\n"
    )

    def test_samples_stop_before_the_next_speaker_or_a_doubtful_spot(self):
        self.transcribed("회의")
        self.put("회의_speakers.txt", self.TEXT)
        a, b = library.detail(self.one())["speakers"]
        self.assertEqual(a["samples"], [{"t": 20, "end": 28, "text": "길게 말합니다 계속 말합니다"},
                                        {"t": 50, "end": 53, "text": "바뀔 수도 있는 발언"},
                                        {"t": 70, "end": 78, "text": "마지막 발언입니다"}])
        self.assertEqual(b["samples"], [{"t": 2, "end": 10, "text": "네 알겠습니다 그렇게 하겠습니다"}])

    def test_at_most_three_samples_longest_first(self):
        body = "".join(f"[00:{i:02d}:00] Speaker A: 발언 {i}\n\n[00:{i:02d}:{3 + i:02d}] Speaker B: 끼어듦\n\n" for i in range(1, 6))
        self.transcribed("회의")
        self.put("회의_speakers.txt", "# Speaker separation (estimated) — speakers: 2 / source: x.mov\n# Speaking time: Speaker A 00:00:30, Speaker B 00:04:30\n\n" + body)
        a = library.detail(self.one())["speakers"][0]
        self.assertEqual([(s["t"], s["end"]) for s in a["samples"]], [(180, 186), (240, 247), (300, 308)])


class ProposalItemsTest(LibraryCase):
    def test_hand_marked_rejections_are_kept_as_marked(self):
        self.transcribed("회의")
        self.put("회의_term-suggestions.txt", PROPOSALS)
        p = library.detail(self.one())["proposals"]
        self.assertEqual(p["terms"], None)   # 머리줄에 마스터 이름이 없다
        self.assertEqual([(i["canonical"], i["alias"], i["rejected"]) for i in p["items"]],
                         [("정식어", "잘못어", False), ("새용어", None, False), ("거절어", None, True)])

    def test_no_file_no_proposals(self):
        self.transcribed("회의")
        self.assertIsNone(library.detail(self.one())["proposals"])
