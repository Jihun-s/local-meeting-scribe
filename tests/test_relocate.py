"""저장 위치 바꾸기: 옮기기(회의만. 복사 → 확인 → 정리) 또는 새 위치만 쓰기. 도중에 끊겨도 잃지 않고, 남의 파일은 옮기지 않는다."""
import contextlib
import errno
import io
import os
import shutil
import stat
import sys
import tempfile
import tomllib
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import home  # noqa: E402
import record  # noqa: E402
import relocate  # noqa: E402
import support  # noqa: E402
from app import library  # noqa: E402


def tree(root):
    root = Path(root)
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()} if root.exists() else {}


def shape(root):
    """폴더의 모양 그대로: 빈 폴더와 링크까지"""
    root = Path(root)
    return {p.relative_to(root).as_posix(): f"-> {os.readlink(p)}" if p.is_symlink() else "/" if p.is_dir() else p.read_bytes()
            for p in sorted(root.rglob("*"))} if root.exists() else {}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.old, self.new = self.tmp / "old", self.tmp / "new"
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def put(self, root, name, text):
        f = Path(root) / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")

    def fill(self):
        """회의 하나의 폴더: 결과 둘과, 사람이 그 안에 둔 파일 하나"""
        self.put(self.old, "2026-12/회의/회의.txt", "하나")
        self.put(self.old, "2026-12/회의/회의_minutes.md", "둘")
        self.put(self.old, "2026-12/회의/깊은/곳.txt", "셋")
        return tree(self.old)

    def link(self, at, to, folder=False):
        at.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(to, at, target_is_directory=folder)
        except OSError:   # Windows: 링크를 만들 권한이 없는 PC
            self.skipTest("링크를 만들 수 없다")

    def bases(self, *roots):
        return sorted(m.base for m in library.scan(roots))

    def machine(self):
        with open(home.machine_config_path(), "rb") as f:
            return tomllib.load(f)


class MoveTest(Case):
    def test_everything_arrives_and_the_old_place_is_cleaned_up(self):
        before = self.fill()
        done = relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        self.assertEqual(tree(self.new), before)
        self.assertFalse(self.old.exists())
        self.assertEqual((done["moved"], done["already"]), (3, 0))

    def test_on_the_same_disk_files_are_renamed_not_copied(self):
        before = self.fill()
        with mock.patch.object(shutil, "copy2", side_effect=AssertionError("복사하면 안 된다")):
            relocate.move("library", self.old, self.new)
        self.assertEqual(tree(self.new), before)
        self.assertFalse(self.old.exists())

    def test_a_meeting_that_exists_on_both_sides_with_different_content_stops_the_move_before_anything_changes(self):
        before = self.fill()
        self.put(self.new, "2026-12/회의/회의.txt", "다른 내용")
        self.put(self.new, "따로/있던것.txt", "그대로")
        with self.assertRaises(relocate.Conflict) as c:
            relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        self.assertEqual(c.exception.names, ["2026-12/회의/회의.txt"])
        self.assertEqual(tree(self.old), before)
        self.assertEqual(tree(self.new), {"2026-12/회의/회의.txt": "다른 내용", "따로/있던것.txt": "그대로"})

    def test_same_size_but_different_content_is_still_a_conflict(self):
        self.put(self.old, "2026-12-10 093000.txt", "abc")
        self.put(self.new, "2026-12-10 093000.txt", "abd")
        with self.assertRaises(relocate.Conflict):
            relocate.move("library", self.old, self.new, transfer=shutil.copy2)

    def test_what_is_already_there_unchanged_is_not_copied_again_and_other_content_there_is_kept(self):
        before = self.fill()
        self.put(self.new, "2026-12/회의/회의.txt", "하나")          # 지난번에 여기까지 옮기다 끊겼다
        self.put(self.new, "다른 PC에서 온/것.txt", "그대로")
        copied = []
        done = relocate.move("library", self.old, self.new, transfer=lambda s, d: (copied.append(Path(s).name), shutil.copy2(s, d)))
        self.assertEqual(sorted(copied), ["곳.txt", "회의_minutes.md"])
        self.assertEqual((done["moved"], done["already"]), (2, 1))
        self.assertEqual(tree(self.new), {**before, "다른 PC에서 온/것.txt": "그대로"})
        self.assertFalse(self.old.exists())

    def test_cut_off_halfway_nothing_is_lost_and_doing_it_again_finishes(self):
        before = self.fill()
        count = []

        def fails_on_second(src, dst):
            count.append(src)
            if len(count) == 2:
                Path(dst).write_text("반쯤", encoding="utf-8")   # 쓰다 만 조각
                raise OSError("디스크가 빠졌다")
            shutil.copy2(src, dst)

        with self.assertRaises(OSError):
            relocate.move("library", self.old, self.new, transfer=fails_on_second)
        self.assertEqual(tree(self.old), before)                 # 원래 것은 하나도 지우지 않았다
        relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        self.assertEqual(tree(self.new), before)                 # 쓰다 만 조각도 남지 않는다
        self.assertFalse(self.old.exists())

    def test_a_copy_that_arrives_short_is_noticed_and_the_original_stays(self):
        before = self.fill()
        with self.assertRaises(relocate.Refused) as c:
            relocate.move("library", self.old, self.new, transfer=lambda s, d: Path(d).write_text("", encoding="utf-8"))
        self.assertIn("그대로", str(c.exception))
        self.assertEqual(tree(self.old), before)
        self.assertEqual(tree(self.new), {})   # 모자라게 온 것이 제 이름을 얻지 않는다 (다시 할 때 다른 파일로 보여 막지 않게)

    def test_progress_counts_bytes(self):
        self.fill()
        seen = []
        relocate.move("library", self.old, self.new, progress=lambda done, total: seen.append((done, total)), transfer=shutil.copy2)
        total = sum(len(t.encode("utf-8")) for t in ("하나", "둘", "셋"))
        self.assertEqual(seen[-1], (total, total))
        self.assertEqual(len(seen), 3)

    def test_folders_that_contain_each_other_or_are_the_same_are_refused(self):
        self.fill()
        for new in (self.old, self.old / "2026-12", self.old.parent):
            with self.subTest(new=new), self.assertRaises(relocate.Refused):
                relocate.move("library", self.old, new)

    def test_nothing_to_move_is_fine(self):
        self.assertEqual(relocate.move("library", self.old, self.new)["moved"], 0)
        self.assertTrue(self.new.is_dir())

    def test_a_folder_that_still_has_something_else_in_it_is_not_removed(self):
        self.fill()
        self.put(self.old, "2026-12/회의/받는 중.mov.part", "가져오는 중인 파일")
        relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        self.assertEqual(tree(self.old), {"2026-12/회의/받는 중.mov.part": "가져오는 중인 파일"})


class RenameTest(Case):
    """같은 디스크: 곧바로 마지막 이름으로 바꾼다. 도중의 이름(.part)으로 숨는 때가 없다"""

    def test_a_file_never_has_a_hidden_name_on_the_way(self):
        self.fill()
        real, to = os.rename, []
        with mock.patch.object(relocate.os, "rename", side_effect=lambda a, b: (to.append(Path(b).name), real(a, b))[1]):
            relocate.move("library", self.old, self.new)
        self.assertEqual(sorted(to), sorted(["곳.txt", "회의.txt", "회의_minutes.md"]))

    def test_a_failure_puts_everything_back(self):
        self.fill()
        before, real, count = shape(self.old), os.rename, []

        def busy(src, dst):
            count.append(src)
            if len(count) == 2:
                raise PermissionError(errno.EACCES, "다른 프로그램이 열어 두었다")
            real(src, dst)

        with mock.patch.object(relocate.os, "rename", side_effect=busy), self.assertRaises(PermissionError):
            relocate.move("library", self.old, self.new)
        self.assertEqual(shape(self.old), before)
        self.assertEqual(tree(self.new), {})
        self.assertEqual(relocate.move("library", self.old, self.new)["moved"], 3)

    def test_a_file_that_appears_at_the_new_place_meanwhile_is_not_overwritten(self):
        before = self.fill()

        def someone(done, total):   # 첫 파일을 옮긴 사이에 누가 새 위치에 나머지와 같은 이름의 파일을 만든다
            for rel in before:
                if not (self.new / rel).exists():
                    self.put(self.new, rel, "남의 것")

        for transfer in (None, shutil.copy2):
            with self.subTest(transfer=transfer), self.assertRaises(relocate.Conflict):
                relocate.move("library", self.old, self.new, progress=someone, transfer=transfer)
            self.assertEqual(tree(self.old), before)
            self.assertEqual(sum(text == "남의 것" for text in tree(self.new).values()), 2)
            shutil.rmtree(self.new)

    def test_what_a_person_saves_during_the_move_is_not_lost(self):
        """큰 녹화를 복사하는 몇 분 사이에 그 회의의 메모를 고쳤다. 이름만 바꾸는 때에는 편집기가 옛 자리에 새 파일을 만든다"""
        name = "2026-12/회의/회의_minutes.md"

        def edits(stop):
            def progress(done, total):
                if done == total:
                    self.put(self.old, name, "고친 회의록")
                    if stop:
                        raise KeyboardInterrupt
            return progress

        for transfer, stop in ((shutil.copy2, False), (None, False), (None, True)):
            with self.subTest(transfer=transfer, stop=stop):
                self.fill()
                try:
                    relocate.move("library", self.old, self.new, progress=edits(stop), transfer=transfer)
                except (relocate.Refused, KeyboardInterrupt):
                    pass
                self.assertEqual(tree(self.old)[name], "고친 회의록")
                shutil.rmtree(self.old)
                shutil.rmtree(self.new)

    def test_an_original_changed_during_the_copy_is_copied_again_the_next_time(self):
        before = self.fill()
        name = "2026-12/회의/회의_minutes.md"
        with self.assertRaises(relocate.Refused):
            relocate.move("library", self.old, self.new, transfer=shutil.copy2,
                          progress=lambda done, total: done == total and self.put(self.old, name, "고친 회의록"))
        self.assertEqual(tree(self.old), {**before, name: "고친 회의록"})
        relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        self.assertEqual(tree(self.new), {**before, name: "고친 회의록"})
        self.assertFalse(self.old.exists())

    def test_a_read_only_original_is_cleaned_up_too(self):
        """Windows는 읽기 전용 파일(.git에 든 것 등)을 지우지 않는다: 복사한 뒤 원래 것이 남아 다시 해도 끝나지 않는다"""
        def windows(path, *a, **k):
            if Path(path).exists() and not os.stat(path).st_mode & stat.S_IWRITE:
                raise PermissionError(errno.EACCES, "Access is denied", str(path))
            return real(path, *a, **k)

        before, real = self.fill(), os.unlink
        (self.old / "2026-12/회의/깊은/곳.txt").chmod(stat.S_IREAD)
        with mock.patch.object(os, "unlink", windows):
            relocate.move("library", self.old, self.new, transfer=shutil.copy2)
        (self.new / "2026-12/회의/깊은/곳.txt").chmod(stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual(tree(self.new), before)
        self.assertFalse(self.old.exists())

    def test_another_disk_is_copied_and_a_piece_left_from_before_is_not_trusted(self):
        before = self.fill()
        self.put(self.new, "2026-12/회의/회의.txt.part", "끊긴 복사가 남긴 조각")
        with mock.patch.object(relocate.os, "rename", side_effect=OSError(errno.EXDEV, "다른 디스크")):
            done = relocate.move("library", self.old, self.new)
        self.assertEqual(done["moved"], 3)
        self.assertEqual(tree(self.new), before)
        self.assertFalse(self.old.exists())

    def test_a_disk_that_cannot_find_the_name_it_just_listed_is_still_cleaned_up(self):
        """macOS의 exFAT(외장 디스크): 한글 이름을 분리형으로 보여 주고, 그 이름으로 지우라고 하면 없다고 한다. 이름 바꾸기는 된다"""
        def picky(real):
            def call(path, *a, **k):
                if not Path(path).name.isascii() and os.path.lexists(path):
                    raise FileNotFoundError(errno.ENOENT, "No such file or directory", str(path))
                return real(path, *a, **k)
            return call

        for transfer in (None, shutil.copy2):
            before = self.fill()
            with mock.patch.object(os, "unlink", picky(os.unlink)), mock.patch.object(os, "rmdir", picky(os.rmdir)), self.subTest(transfer=transfer):
                relocate.move("library", self.old, self.new, transfer=transfer)
            self.assertEqual(tree(self.new), before)
            self.assertEqual(shape(self.old), {})
            self.assertFalse(self.old.exists())
            shutil.rmtree(self.new)

    def test_the_new_disk_may_list_the_names_in_another_form(self):
        """APFS → exFAT으로 옮기다 끊겼다: 새 위치에서는 같은 이름이 분리형으로 보인다"""
        name = "2026-12-10 093000 주간 회의"
        parts = unicodedata.normalize("NFD", name)
        self.put(self.old, f"2026-12/{name}/{name}.mov", "녹화")
        self.put(self.old, f"2026-12/{name}/자료.pdf", "자료")
        self.put(self.new, f"2026-12/{parts}/{parts}.txt", "글")
        done = relocate.move("library", self.old, self.new)
        self.assertEqual(done["moved"], 2)
        self.assertEqual(sorted(tree(self.new).values()), ["글", "녹화", "자료"])
        self.assertFalse(self.old.exists())

    def test_the_same_folder_spelled_differently_is_refused_and_nothing_is_lost(self):
        self.old = self.tmp / "Old 각"
        before = self.fill()
        tried = 0
        for name in ("old 각", unicodedata.normalize("NFD", "Old 각")):
            there = self.tmp / name
            if not there.exists():   # 이 디스크에서는 다른 이름이다
                continue
            tried += 1
            for transfer in (None, shutil.copy2):
                with self.subTest(name=name), self.assertRaises(relocate.Refused):
                    relocate.move("library", self.old, there, transfer=transfer)
            self.assertEqual(tree(self.old), before)
        if not tried:
            self.skipTest("대소문자를 가리는 디스크")


class StrangersTest(Case):
    """바탕 화면이나 문서 폴더를 녹화 폴더로 쓰던 사람: 회의만 옮기고 나머지는 그 자리에 둔다"""

    NAME = "2026-12-10 093000 주간 회의"

    def desk(self):
        """사람의 것: 프로젝트(빈 폴더가 있는 .git), 앱 묶음, 문서, 숨김 파일, 가족 영상, 영화와 자막, 남의 _info.json"""
        for name in ("할 일.txt", "계약서.docx", ".zshrc", "프로젝트/.git/HEAD", "프로젝트/src/main.py", "프로젝트/video.mp4",
                     "가족 여행.mov", "영화/영화.mp4", "영화/영화.srt", "자료/자료_info.json", "자료/자료.txt", "2026-12/영수증.pdf"):
            self.put(self.old, name, f"사람의 것 {name}")
        for name in ("프로젝트/.git/refs/tags", "프로젝트/.git/objects", "빈 폴더"):
            (self.old / name).mkdir(parents=True)

    def meeting(self, base=NAME):
        self.put(self.old, f"2026-12/{base}/{base}.mov", "녹화")
        self.put(self.old, f"2026-12/{base}/{base}.txt", "글")
        self.put(self.old, f"2026-12/{base}/{base}.srt", "자막")
        self.put(self.old, f"2026-12/{base}/app-data/{base}_info.json", "{}")

    def switch(self, kind="recording", **more):
        home.write_table(kind, {"dir": str(self.old), **more})
        return relocate.change(kind, self.new, "move")

    def test_only_the_meetings_leave_a_folder_full_of_other_things(self):
        self.desk()
        desk = shape(self.old)
        self.meeting()
        self.put(self.old, "2026-12-11 140000.mov", "녹화만")   # 폴더 없이 놓인 것 (--out으로 녹화한 것)
        done = self.switch()
        self.assertEqual(shape(self.old), desk)
        self.assertEqual(sorted(tree(self.new)), sorted([
            "2026-12-11 140000.mov", *(f"2026-12/{self.NAME}/{self.NAME}{e}" for e in (".mov", ".txt", ".srt")),
            f"2026-12/{self.NAME}/app-data/{self.NAME}_info.json"]))
        self.assertEqual((done["moved"], done["left"]), (5, 12))

    def test_an_app_bundle_stays_whole(self):
        self.meeting()
        self.put(self.old, "내 앱.app/Contents/Versions/A/lib", "실행 파일")
        self.link(self.old / "내 앱.app/Contents/Versions/Current", "A", folder=True)
        bundle = shape(self.old / "내 앱.app")
        self.switch()
        self.assertEqual(shape(self.old / "내 앱.app"), bundle)
        self.assertEqual(self.bases(self.new), [self.NAME])

    def test_what_a_person_put_into_the_folder_of_a_meeting_goes_with_it(self):
        self.meeting()
        self.put(self.old, f"2026-12/{self.NAME}/발표 자료.pdf", "자료")
        self.put(self.old, f"2026-12/{self.NAME}/첨부/.숨김", "숨김")
        (self.old / "2026-12" / self.NAME / "첨부" / "빈 폴더").mkdir()
        before = shape(self.old)
        done = self.switch()
        self.assertEqual(shape(self.new), before)
        self.assertEqual(done["left"], 0)
        self.assertFalse(self.old.exists())

    def test_a_linked_thing_in_the_folder_of_a_meeting_stays_as_it_is(self):
        self.meeting()
        self.put(self.old, f"2026-12/{self.NAME}/예제/원본.txt", "원본")
        self.link(self.old / f"2026-12/{self.NAME}/예제/링크.txt", "원본.txt")
        done = self.switch()
        self.assertEqual(sorted(shape(self.old / "2026-12" / self.NAME)), ["예제", "예제/링크.txt", "예제/원본.txt"])
        self.assertEqual((self.bases(self.new), done["left"]), ([self.NAME], 2))

    def test_a_meeting_whose_recording_is_a_link_is_not_split(self):
        self.put(self.tmp, "외장/원본.mov", "녹화")
        self.meeting()
        self.meeting("2026-12-11 100000")
        media = self.old / f"2026-12/{self.NAME}/{self.NAME}.mov"
        media.unlink()
        self.link(media, self.tmp / "외장" / "원본.mov")
        before = shape(self.old / "2026-12" / self.NAME)
        self.switch()
        self.assertEqual(shape(self.old / "2026-12" / self.NAME), before)
        self.assertEqual(self.bases(self.new), ["2026-12-11 100000"])
        self.assertEqual(self.bases(*relocate.places()["roots"]), [self.NAME, "2026-12-11 100000"])

    def test_a_linked_folder_is_not_emptied(self):
        """바탕 화면에 둔 링크 너머의 회의: 그 폴더는 여기에 있는 것이 아니다"""
        self.meeting()
        for name in ("2026-11/2026-11-10 093000/2026-11-10 093000.mov", "2026-11/통화/통화.m4a", "2026-11-11 100000.mov"):
            self.put(self.tmp / "외장", name, "녹화")
        self.link(self.old / "외장", self.tmp / "외장", folder=True)
        self.link(self.old / "2026-11", self.tmp / "외장" / "2026-11", folder=True)
        before = shape(self.tmp / "외장")
        self.switch()
        self.assertEqual(shape(self.tmp / "외장"), before)
        self.assertEqual(sorted(shape(self.old)), ["2026-11", "외장"])
        self.assertEqual(self.bases(self.new), [self.NAME])

    def test_a_meeting_whose_app_data_is_a_link_is_not_split(self):
        self.meeting()
        kept = self.old / f"2026-12/{self.NAME}/app-data"
        shutil.copytree(kept, self.tmp / "동기화")
        shutil.rmtree(kept)
        self.link(kept, self.tmp / "동기화", folder=True)
        before = shape(self.old), shape(self.tmp / "동기화")
        self.switch()
        self.assertEqual((shape(self.old), shape(self.tmp / "동기화")), before)

    def test_a_meeting_whose_recording_is_on_a_disk_not_connected_now_is_not_split(self):
        self.meeting()
        media = self.old / f"2026-12/{self.NAME}/{self.NAME}.mov"
        media.unlink()
        self.link(media, self.tmp / "외장" / "원본.mov")
        before = shape(self.old)
        done = self.switch()
        self.assertEqual(shape(self.old), before)
        self.assertEqual((done["moved"], done["kept"]), (0, True))

    def test_every_file_of_a_meeting_goes_together(self):
        """폴더 없이 놓인 회의: 직전 회의록, 저장한 번역, 예전의 한국어 이름(분리형으로 저장된 것), 자막이 지워진 것까지"""
        names = [f"인터뷰{t}" for t in (".m4a", ".txt", ".srt", "_minutes.md", "_minutes.previous.md", "_minutes.ja.md", "_term-suggestions.txt")]
        names += ["app-data/인터뷰_info.json", "app-data/인터뷰_minutes.json", unicodedata.normalize("NFD", "인터뷰_화자.txt"), "인터뷰_회의록.이전.md"]
        names += ["상담.mp3", "상담.txt", "상담_minutes.md"]
        for name in names:
            self.put(self.old, name, name)
        self.put(self.old, "인터뷰 준비.docx", "사람의 것")
        self.switch()
        flat = lambda root: sorted(unicodedata.normalize("NFC", n) for n in tree(root))   # noqa: E731
        self.assertEqual(flat(self.new), sorted(unicodedata.normalize("NFC", n) for n in names))
        self.assertEqual(flat(self.old), [unicodedata.normalize("NFC", "인터뷰 준비.docx")])

    def test_an_imported_recording_not_transcribed_yet_goes_when_it_has_its_own_folder(self):
        self.put(self.old, "2026-12/통화/통화.m4a", "녹음")
        self.switch()
        self.assertEqual(tree(self.new), {"2026-12/통화/통화.m4a": "녹음"})

    def test_a_recording_that_may_be_someones_video_stays_and_is_still_found(self):
        self.put(self.old, "통화.m4a", "녹음")
        self.meeting()
        done = self.switch()
        self.assertEqual(tree(self.old), {"통화.m4a": "녹음"})
        self.assertEqual((done["left"], done["kept"]), (1, True))
        self.assertEqual(self.machine()["recording"]["search"], [str(self.old)])
        self.assertEqual(self.bases(*relocate.places()["roots"]), sorted([self.NAME, "통화"]))

    def test_in_the_folder_the_program_made_every_recording_is_a_meeting(self):
        self.old = record.DEFAULT_DIR.expanduser()
        self.put(self.old, "통화.m4a", "녹음")
        self.put(self.old, "메모.docx", "사람의 것")
        relocate.change("recording", self.new, "move")
        self.assertEqual((tree(self.new), tree(self.old)), ({"통화.m4a": "녹음"}, {"메모.docx": "사람의 것"}))
        self.assertNotIn("search", self.machine()["recording"])

    def test_a_folder_with_only_a_text_of_its_name_is_not_a_meeting(self):
        """달마다 폴더를 두는 사람의 서류. 앱도 .txt만 있는 것은 회의로 보지 않는다"""
        for name in ("견적.txt", "견적.xlsx", "사진/1.jpg"):
            self.put(self.old, f"2026-12/견적/{name}", "사람의 것")
        self.meeting()
        done = self.switch()
        self.assertEqual(sorted(tree(self.old)), sorted(f"2026-12/견적/{n}" for n in ("견적.txt", "견적.xlsx", "사진/1.jpg")))
        self.assertEqual((self.bases(self.new), done["left"]), ([self.NAME], 3))

    def test_results_in_the_library_tell_whose_recording_it_is(self):
        shelf = self.tmp / "보관함"
        home.write_table("library", {"dir": str(shelf)})
        self.put(self.old, "통화.m4a", "녹음")
        self.put(self.old, "가족 여행.mov", "사람의 것")
        self.put(shelf, "2026-12/통화/통화.txt", "글")
        self.put(shelf, "2026-12/통화/통화.srt", "자막")
        self.switch()
        self.assertEqual((tree(self.new), tree(self.old)), ({"통화.m4a": "녹음"}, {"가족 여행.mov": "사람의 것"}))
        self.assertEqual(len(tree(shelf)), 2)

    def test_the_original_of_an_imported_copy_is_someones_file(self):
        """바탕 화면의 파일을 창에 끌어다 놓으면 사본이 회의별 폴더에 생긴다. 원본은 사람의 것이다"""
        self.put(self.old, "통화.m4a", "녹음")
        for ext in (".m4a", ".txt", ".srt"):
            self.put(self.old, f"2026-12/통화/통화{ext}", ext)
        self.switch()
        self.assertEqual(tree(self.old), {"통화.m4a": "녹음"})

    def test_cut_off_in_the_middle_of_a_meeting_the_rest_follows_the_next_time(self):
        """이름 바꾸기 도중에 프로그램이 죽었다: 남은 조각만 보면 누구의 것인지 알 수 없다"""
        self.put(self.old, "인터뷰.m4a", "녹음")
        self.put(self.old, "인터뷰.txt", "글")
        self.put(self.new, "인터뷰.srt", "자막")
        self.switch()
        self.assertEqual(sorted(tree(self.new)), ["인터뷰.m4a", "인터뷰.srt", "인터뷰.txt"])

    def test_cut_off_with_only_a_persons_file_left_in_the_folder_of_a_meeting(self):
        self.meeting()
        self.put(self.old, "2026-12/다른 것/메모.docx", "사람의 것")
        shutil.copytree(self.old, self.new)
        shutil.rmtree(self.old / "2026-12" / self.NAME)
        self.put(self.old, f"2026-12/{self.NAME}/첨부/발표 자료.pdf", "자료")
        self.switch()
        self.assertEqual(tree(self.old), {"2026-12/다른 것/메모.docx": "사람의 것"})
        self.assertEqual(tree(self.new)[f"2026-12/{self.NAME}/첨부/발표 자료.pdf"], "자료")

    def test_cut_off_while_the_originals_were_removed_no_empty_folders_stay(self):
        self.meeting()
        self.put(self.old, "2026-12/2026-12-11 100000/2026-12-11 100000.mov", "녹화")
        (self.old / "빈 폴더").mkdir()
        shutil.copytree(self.old / "2026-12", self.new / "2026-12")
        for f in [p for p in self.old.rglob("*") if p.is_file()]:
            f.unlink()
        self.switch()
        self.assertEqual(shape(self.old), {"빈 폴더": "/"})

    def test_a_new_folder_that_only_links_to_the_old_files_does_not_cost_the_files(self):
        self.meeting()
        self.link(self.new / f"2026-12/{self.NAME}/{self.NAME}.mov", self.old / f"2026-12/{self.NAME}/{self.NAME}.mov")
        self.switch()
        self.assertEqual((self.new / f"2026-12/{self.NAME}/{self.NAME}.mov").read_text(encoding="utf-8"), "녹화")

    def test_meetings_left_in_an_old_library_are_still_found(self):
        self.meeting()
        self.put(self.old, "통화.srt", "자막만")
        self.switch("library")
        self.assertEqual(tree(self.old), {"통화.srt": "자막만"})
        self.assertEqual(self.bases(*relocate.places()["roots"]), sorted([self.NAME, "통화"]))

    def test_another_place_inside_the_folder_is_left_alone_and_not_counted(self):
        shelf = self.old / "보관함"
        home.write_table("library", {"dir": str(shelf)})
        self.put(shelf, "2026-12-01 100000.txt", "글")
        self.put(shelf, "2026-12-01 100000.srt", "자막")
        self.put(self.old, "2026-12-01 100000.mov", "녹화")
        done = self.switch()
        self.assertEqual(tree(self.new), {"2026-12-01 100000.mov": "녹화"})
        self.assertEqual((done["left"], done["kept"]), (0, False))
        self.assertEqual(self.machine()["library"]["dir"], str(shelf))
        self.assertEqual(self.bases(*relocate.places()["roots"]), ["2026-12-01 100000"])

    def test_a_place_inside_the_folder_may_be_written_in_other_letter_case(self):
        """화면에 경로를 직접 적는다. Mac은 대소문자가 달라도 같은 폴더를 연다"""
        if not Path(str(self.tmp).swapcase()).exists():
            self.skipTest("대소문자를 가리는 디스크")
        self.put(self.old, "Shelf/2026-12-01 100000.srt", "자막")
        self.put(self.old, "Older/2026-12-02 100000.mov", "녹화")
        home.write_table("library", {"dir": str(self.old / "shelf")})
        done = self.switch(search=[str(self.old / "older")])
        self.assertEqual(tree(self.old), {"Shelf/2026-12-01 100000.srt": "자막"})
        self.assertEqual((tree(self.new), done["left"]), ({"Older/2026-12-02 100000.mov": "녹화"}, 0))
        self.assertEqual(self.bases(*relocate.places()["roots"]), ["2026-12-01 100000", "2026-12-02 100000"])

    def test_one_folder_for_both_recordings_and_results_moves_as_one(self):
        self.meeting()
        home.write_table("library", {"dir": str(self.old)})
        self.switch()
        self.assertEqual((self.machine()["library"]["dir"], self.machine()["recording"]["dir"]), (str(self.new), str(self.new)))
        self.assertEqual(self.bases(*relocate.places()["roots"]), [self.NAME])

    def test_files_the_file_manager_makes_neither_block_nor_count(self):
        self.meeting()
        for root, text in ((self.old, "가"), (self.new, "나")):
            self.put(root, ".DS_Store", text)
            self.put(root, "2026-12/.DS_Store", text)
            self.put(root, f"2026-12/{self.NAME}/.DS_Store", text)
        done = self.switch()
        self.assertEqual(done["left"], 0)
        self.assertFalse(self.old.exists())
        self.assertEqual(tree(self.new)[".DS_Store"], "나")

    def test_the_home_folder_and_the_top_of_a_disk_cannot_be_moved_out_of(self):
        house = Path.home()
        self.put(house, "2026-12-10 093000.mov", "녹화")
        with mock.patch.object(relocate.os.path, "ismount", side_effect=lambda p: Path(p) == self.old):
            for old in (house, house.parent, self.old):
                old.mkdir(exist_ok=True)
                home.write_table("recording", {"dir": str(old)})
                new = self.tmp.parent / "없는 곳" if old == self.tmp else self.new
                with self.subTest(old=old):
                    with self.assertRaises(relocate.Refused):
                        relocate.target("recording", new, "move")
                    if old != self.tmp:
                        self.assertEqual(relocate.target("recording", new, "use")[0], old)
        self.assertEqual(tree(house), {"2026-12-10 093000.mov": "녹화"})


class DataTest(Case):
    """데이터 폴더: 프로그램의 폴더다. 안에 든 보관함과 녹화 폴더도 같이 가고, 설정이 따라간다"""

    NAME = "2026-12-10 093000"

    def masters(self, root):
        for name in ("terms/proj.txt", "terms/proj.rejected.txt", "terms/.previous/proj.txt", "speakers/voices.json", "projects.json",
                     "meeting_apps.toml"):
            self.put(root, name, name)
        self.put(root, "config.toml", "[minutes]\n")

    def nested(self):
        home.write_data_dir(self.old)
        self.masters(self.old)
        self.put(self.old, f"보관함/2026-12/{self.NAME}/{self.NAME}.txt", "글")
        self.put(self.old, f"보관함/2026-12/{self.NAME}/{self.NAME}.srt", "자막")
        self.put(self.old, f"녹화/{self.NAME}.mov", "녹화")
        self.put(self.old, "녹화/옛것/통화.m4a", "녹음")
        home.write_table("library", {"dir": str(self.old / "보관함")})
        home.write_table("recording", {"dir": str(self.old / "녹화"), "search": [str(self.old / "녹화" / "옛것"), str(self.tmp / "다른 곳")]})

    def settled(self):
        got = self.machine()
        return got["data_dir"], got["library"]["dir"], got["recording"]["dir"], got["recording"]["search"]

    def test_the_folders_inside_it_go_along_and_the_settings_follow(self):
        self.nested()
        before = tree(self.old)
        relocate.change("data", self.new, "move")
        self.assertEqual(tree(self.new), before)
        self.assertFalse(self.old.exists())
        self.assertEqual(self.settled(), (str(self.new), str(self.new / "보관함"), str(self.new / "녹화"),
                                          [str(self.new / "녹화" / "옛것"), str(self.tmp / "다른 곳")]))
        self.assertEqual(self.bases(*relocate.places()["roots"]), [self.NAME, "통화"])

    def test_just_using_a_new_folder_leaves_those_settings_alone(self):
        self.nested()
        before = self.settled()[1:]
        relocate.change("data", self.new, "use")
        self.assertEqual(self.settled(), (str(self.new), *before))

    def test_a_name_spelled_in_pieces_on_the_disk_is_the_same_folder(self):
        """Finder가 만든 폴더의 이름은 분리형일 수 있고, 설정에는 조합형으로 적혀 있다"""
        self.nested()
        made = self.old / unicodedata.normalize("NFD", "보관함")
        os.rename(self.old / "보관함", made)
        if not (self.old / "보관함").exists():
            self.skipTest("이름의 꼴을 가리는 디스크")
        relocate.change("data", self.new, "move")
        self.assertEqual(self.settled()[1], str(self.new / "보관함"))
        self.assertFalse(self.old.exists())

    def test_cut_off_before_the_settings_were_written_the_next_run_still_follows(self):
        self.nested()
        shutil.move(self.old, self.new)
        relocate.change("data", self.new, "move")
        self.assertEqual(self.settled()[:3], (str(self.new), str(self.new / "보관함"), str(self.new / "녹화")))

    def test_a_folder_inside_it_that_could_not_go_keeps_its_setting(self):
        """링크가 든 보관함은 통째로 그 자리에 있다. 설정이 없는 곳을 가리키면 회의가 모두 사라진다"""
        self.nested()
        self.link(self.old / "보관함" / "바로 가기", self.tmp, folder=True)
        shelf = shape(self.old / "보관함")
        relocate.change("data", self.new, "move")
        self.assertEqual(shape(self.old / "보관함"), shelf)
        self.assertEqual(self.settled(), (str(self.new), str(self.old / "보관함"), str(self.new / "녹화"),
                                          [str(self.new / "녹화" / "옛것"), str(self.tmp / "다른 곳")]))
        self.assertEqual(self.bases(*relocate.places()["roots"]), [self.NAME, "통화"])

    def test_an_empty_library_inside_goes_along_too(self):
        home.write_data_dir(self.old)
        self.masters(self.old)
        (self.old / "보관함").mkdir()
        home.write_table("library", {"dir": str(self.old / "보관함")})
        relocate.change("data", self.new, "move")
        self.assertEqual(self.machine()["library"]["dir"], str(self.new / "보관함"))
        self.assertFalse(self.old.exists())

    def test_from_a_folder_shared_with_other_things_only_the_programs_files_go(self):
        """문서 폴더를 데이터 폴더로 고른 사람. 안에 둔 보관함은 제자리에 있고 설정도 그대로다"""
        self.nested()
        self.put(self.old, "가계부.xlsx", "사람의 것")
        self.put(self.old, "프로젝트/terms/메모.txt", "사람의 것")
        done = relocate.change("data", self.new, "move")
        self.assertEqual(sorted(tree(self.new)), sorted(["terms/proj.txt", "terms/proj.rejected.txt", "terms/.previous/proj.txt", "speakers/voices.json",
                                                          "projects.json", "meeting_apps.toml", "config.toml"]))
        self.assertEqual((done["moved"], done["left"]), (7, 2))   # 보관함과 녹화 폴더의 것은 남은 파일로 세지 않는다
        self.assertEqual(self.settled()[:3], (str(self.new), str(self.old / "보관함"), str(self.old / "녹화")))
        self.assertEqual(self.bases(*relocate.places()["roots"]), [self.NAME, "통화"])

    def test_a_linked_term_list_does_not_hold_back_the_others(self):
        """용어 목록 하나를 동기화 폴더에 두고 링크로 쓰는 사람: 나머지 목록까지 옛 폴더에 남으면 앱에서 모두 사라진다"""
        home.write_data_dir(self.old)
        self.masters(self.old)
        self.put(self.tmp, "동기화/shared.txt", "용어")
        self.link(self.old / "terms" / "shared.txt", self.tmp / "동기화" / "shared.txt")
        done = relocate.change("data", self.new, "move")
        self.assertEqual(sorted(shape(self.old)), ["terms", "terms/shared.txt"])
        self.assertEqual((done["moved"], done["left"]), (7, 1))

    def test_the_twins_macos_makes_on_other_disks_are_not_term_lists(self):
        """외장 디스크(exFAT)의 ._이름: 본체의 이름을 바꾸면 같이 가므로, 따로 옮기려 하면 없어서 멈춘다"""
        home.write_data_dir(self.old)
        self.masters(self.old)
        self.put(self.old, "가계부.xlsx", "사람의 것")
        for name in ("terms/._proj.txt", "speakers/._voices.json"):
            self.put(self.old, name, "짝")
        self.assertEqual(relocate.change("data", self.new, "move")["moved"], 7)
        self.assertEqual([n for n in tree(self.new) if "._" in n], [])

    def test_the_folder_the_program_named_goes_with_everything_in_it(self):
        self.old = Path.home() / home.DEFAULT_NAME
        self.masters(self.old)
        self.put(self.old, "용어 원본.xlsx", "사람이 둔 것")
        self.put(self.old, ".git/HEAD", "x")
        (self.old / ".git" / "refs").mkdir()
        before = shape(self.old)
        relocate.change("data", self.new, "move")
        self.assertEqual(shape(self.new), before)
        self.assertFalse(self.old.exists())


class ChangeTest(Case):
    def test_moving_the_library_moves_the_files_and_points_this_pc_at_the_new_place(self):
        home.write_table("library", {"dir": str(self.old)})
        before = self.fill()
        relocate.change("library", self.new, "move")
        self.assertEqual(tree(self.new), before)
        self.assertEqual(self.machine()["library"]["dir"], str(self.new))

    def test_using_a_new_library_leaves_the_old_one_alone(self):
        home.write_table("library", {"dir": str(self.old)})
        before = self.fill()
        relocate.change("library", self.new, "use")
        self.assertEqual(tree(self.old), before)
        self.assertTrue(self.new.is_dir())
        self.assertEqual(self.machine()["library"]["dir"], str(self.new))

    def test_a_conflict_changes_neither_the_files_nor_the_setting(self):
        home.write_table("library", {"dir": str(self.old)})
        self.fill()
        self.put(self.new, "2026-12/회의/회의.txt", "다른 내용")
        with self.assertRaises(relocate.Conflict):
            relocate.change("library", self.new, "move")
        self.assertEqual(self.machine()["library"]["dir"], str(self.old))

    def test_using_a_new_recording_folder_keeps_looking_in_the_old_one(self):
        home.write_table("recording", {"dir": str(self.old)})
        self.old.mkdir()
        relocate.change("recording", self.new, "use")
        self.assertEqual((self.machine()["recording"]["dir"], self.machine()["recording"]["search"]), (str(self.new), [str(self.old)]))
        relocate.change("recording", self.old, "use")     # 되돌리면 옛 폴더가 다시 녹화 폴더가 되고, 찾아볼 곳에는 한 번만 남는다
        self.assertEqual(self.machine()["recording"]["dir"], str(self.old))
        self.assertEqual(self.machine()["recording"]["search"], [str(self.new)])

    def test_using_a_new_library_does_not_touch_the_folders_to_search(self):
        home.write_table("library", {"dir": str(self.old)})
        home.write_table("recording", {"dir": str(self.tmp / "녹화"), "search": [str(self.old), str(self.tmp / "녹화")]})
        before = self.machine()["recording"]
        relocate.change("library", self.new, "use")
        self.assertEqual(self.machine()["recording"], before)

    def test_moving_the_recording_folder_does_not_keep_the_old_one_around(self):
        home.write_table("recording", {"dir": str(self.old)})
        self.put(self.old, "2026-12-10 093000 회의.mov", "녹화")
        relocate.change("recording", self.new, "move")
        self.assertEqual(tree(self.new), {"2026-12-10 093000 회의.mov": "녹화"})
        self.assertNotIn("search", self.machine()["recording"])

    def test_a_folder_on_a_disk_that_is_not_connected_is_still_looked_at_later(self):
        """옮길 수는 없다. 디스크를 다시 꽂으면 거기 있는 회의가 보여야 한다"""
        for kind in ("recording", "library"):
            home.write_table(kind, {"dir": str(self.old)})
            home.write_table("recording", {"search": []})
            self.assertIsNone(relocate.change(kind, self.new / kind, "move"))
            self.assertEqual(self.machine()["recording"]["search"], [str(self.old)])

    def test_the_data_folder_moves_with_its_masters(self):
        home.write_data_dir(self.old)
        self.put(self.old, "terms/proj.txt", "용어\n")
        relocate.change("data", self.new, "move")
        self.assertEqual(home.data_dir(), self.new)
        self.assertEqual(tree(self.new), {"terms/proj.txt": "용어\n"})

    def test_a_new_empty_data_folder_gets_its_terms_folder(self):
        home.write_data_dir(self.old)
        relocate.change("data", self.new, "use")
        self.assertTrue((self.new / "terms").is_dir())

    def test_a_data_folder_fixed_by_the_environment_cannot_be_changed_here(self):
        with mock.patch.dict(os.environ, {home.ENV: str(self.old)}):
            with self.assertRaises(relocate.Refused) as c:
                relocate.change("data", self.new, "use")
        self.assertIn(home.ENV, str(c.exception))

    def test_only_a_full_path_to_a_folder_is_accepted(self):
        self.put(self.tmp, "파일.txt", "x")
        for bad in ("상대/경로", str(self.tmp / "파일.txt"), "", "   "):
            with self.subTest(bad=bad), self.assertRaises(relocate.Refused):
                relocate.change("library", bad, "use")
        with self.assertRaises(relocate.Refused):
            relocate.change("somewhere", self.new, "use")
        with self.assertRaises(relocate.Refused):
            relocate.change("library", self.new, "teleport")

    def test_the_same_folder_again_is_refused(self):
        home.write_table("library", {"dir": str(self.old)})
        self.old.mkdir()
        with self.assertRaises(relocate.Refused):
            relocate.change("library", self.old, "use")

    def test_places_lists_where_the_app_reads_and_writes(self):
        home.write_data_dir(self.tmp / "data")
        home.write_table("library", {"dir": str(self.new)})
        home.write_table("recording", {"dir": str(self.old), "search": [str(self.tmp / "옛")], "terms": "proj"})
        got = relocate.places(extra=[self.tmp / "더"])
        self.assertEqual(got["roots"], [self.new, self.old, self.tmp / "옛", self.tmp / "더"])
        self.assertEqual((got["library"], got["recording"], got["data_dir"]), (self.new, self.old, self.tmp / "data"))
        self.assertEqual(got["defaults"], {"terms": "proj"})

    def test_current_says_what_is_set(self):
        home.write_table("recording", {"dir": str(self.old)})
        got = relocate.current()
        self.assertEqual((got["recording"]["dir"], got["library"]["dir"], got["data"]["fixed"]), (str(self.old), "", False))
        self.assertEqual(got["data"]["dir"], str(self.tmp / "home" / "meeting-scribe-data"))


class CommandTest(Case):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_shows_the_three_places(self):
        home.write_table("library", {"dir": str(self.new)})
        code, out = self.run_cli("locations")
        self.assertEqual(code, 0)
        for word in ("데이터 폴더", "회의 보관함", "녹화 폴더", str(self.new)):
            self.assertIn(word, out)

    def test_moves_and_reports(self):
        home.write_table("library", {"dir": str(self.old)})
        before = self.fill()
        code, out = self.run_cli("locations", "move", "library", self.new)
        self.assertEqual(code, 0, out)
        self.assertEqual(tree(self.new), before)
        self.assertIn("3개", out)
        self.assertNotIn("그대로", out)

    def test_says_how_much_was_left_behind_and_that_the_old_folder_is_still_read(self):
        home.write_table("recording", {"dir": str(self.old)})
        self.fill()
        for name in ("할 일.txt", "가족 여행.mov"):
            self.put(self.old, name, "사람의 것")
        with mock.patch.dict(os.environ, {"SCRIBE_PROGRESS": "1"}):
            code, out = self.run_cli("locations", "move", "recording", self.new)
        self.assertEqual(code, 0, out)
        said = [line for line in out.splitlines() if not line.startswith("@progress")]
        self.assertIn("3개를 옮겼습니다", said[0])
        self.assertIn("2개", said[1])
        self.assertIn(str(self.old), said[1])
        self.assertIn("계속 찾아봅니다", said[2])
        self.assertIn('@progress {"stage": "moved", "done": 3, "total": 5}', out)   # 화면은 이 수를 제 언어로 말한다

    def test_nothing_that_belongs_to_a_meeting_is_said_so(self):
        home.write_table("recording", {"dir": str(self.old)})
        self.put(self.old, "할 일.txt", "사람의 것")
        code, out = self.run_cli("locations", "move", "recording", self.new)
        self.assertEqual(code, 0, out)
        self.assertIn("옮길 것이 없었습니다", out)
        self.assertEqual(tree(self.old), {"할 일.txt": "사람의 것"})

    def test_a_disk_that_fails_is_told_without_a_traceback(self):
        home.write_table("library", {"dir": str(self.old)})
        before = self.fill()
        with mock.patch.object(relocate.os, "rename", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            code, out = self.run_cli("locations", "move", "library", self.new)
        self.assertEqual(code, 1)
        self.assertIn("Permission denied", out)
        self.assertEqual(tree(self.old), before)
        self.assertEqual(self.machine()["library"]["dir"], str(self.old))

    def test_a_conflict_is_listed_and_fails(self):
        home.write_table("library", {"dir": str(self.old)})
        self.fill()
        self.put(self.new, "2026-12/회의/회의.txt", "다른 내용")
        code, out = self.run_cli("locations", "move", "library", self.new)
        self.assertEqual(code, 1)
        self.assertIn("2026-12/회의/회의.txt", out)

    def test_use_switches_without_moving(self):
        home.write_table("recording", {"dir": str(self.old)})
        self.put(self.old, "회의.mov", "녹화")
        code, out = self.run_cli("locations", "use", "recording", self.new)
        self.assertEqual(code, 0, out)
        self.assertEqual(tree(self.old), {"회의.mov": "녹화"})
        self.assertEqual(self.machine()["recording"]["dir"], str(self.new))


if __name__ == "__main__":
    unittest.main()
