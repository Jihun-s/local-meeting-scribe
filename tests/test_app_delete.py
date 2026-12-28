"""회의 지우기: 결과(그리고 고르면 원본 녹화)를 휴지통으로 보낸다. 영구 삭제하지 않는다."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import actions, trash  # noqa: E402
from test_app_server import SRT, ServerCase  # noqa: E402

RESULTS = {"회의.srt", "회의.txt", "회의_speakers.txt", "회의_minutes.md"}


class DeleteCase(ServerCase):
    def setUp(self):
        super().setUp()
        (self.library / "회의.m4a").write_bytes(b"\0" * 64)
        (self.library / "다른.srt").write_text(SRT, encoding="utf-8")
        self.app.memo = self.root / "config" / "recordings.json"
        self.trashed = []
        self.app.trash = self.fake_trash
        self.login()

    def fake_trash(self, paths):
        """휴지통 대신: 받은 것을 적고 지운다"""
        for p in paths:
            self.trashed.append(Path(p).name)
            Path(p).unlink()

    def post(self, path, data):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data).encode("utf-8"))

    def ids(self):
        return {m["base"]: m["id"] for m in self.json("GET", "/api/meetings")[1]}

    def delete(self, base, **data):
        return self.post(f"/api/meetings/{self.ids()[base]}/delete", data)


class DeleteTest(DeleteCase):
    def test_the_results_go_to_the_trash_and_the_recording_stays_but_leaves_the_list(self):
        (self.library / "회의_minutes.previous.md").write_text("이전", encoding="utf-8")
        (self.library / "회의_minutes.edited.2.md").write_text("고친 것", encoding="utf-8")
        actions.write_info(self.library, self.app.meeting(self.ids()["회의"]), title="주간")
        status, answer = self.delete("회의", media=False)
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(self.trashed), RESULTS | {"회의_minutes.previous.md", "회의_minutes.edited.2.md", "회의_info.json"})
        self.assertEqual((answer["trashed"], answer["kept"]), (7, "회의.m4a"))
        self.assertTrue((self.library / "회의.m4a").is_file())
        self.assertEqual(set(self.ids()), {"다른"})   # 녹화만 남은 회의로 다시 나타나지 않는다

    def test_the_recording_can_go_to_the_trash_too(self):
        status, answer = self.delete("회의", media=True)
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(self.trashed), RESULTS | {"회의.m4a"})
        self.assertIsNone(answer["kept"])
        self.assertEqual(set(self.ids()), {"다른"})
        self.assertFalse(self.app.memo.with_name("hidden.json").exists())

    def test_bringing_the_kept_recording_again_puts_it_back_in_the_list(self):
        self.delete("회의", media=False)
        status, _ = self.post("/api/import/path", {"path": str(self.library / "회의.m4a")})
        self.assertEqual(status, 201)
        self.assertIn("회의", self.ids())

    def test_a_meeting_with_only_a_recording_can_be_deleted(self):
        (self.library / "녹화만.m4a").write_bytes(b"\0" * 8)
        status, answer = self.delete("녹화만", media=True)
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.trashed, ["녹화만.m4a"])
        self.assertNotIn("녹화만", self.ids())

    def test_a_file_used_in_place_is_forgotten_and_its_results_folder_removed_when_empty(self):
        outside = self.root / "밖"
        outside.mkdir()
        media = outside / "외부.m4a"
        media.write_bytes(b"\0" * 8)
        self.app.recording = self.root / "녹화"
        self.app.roots.append(self.app.recording)   # 앱은 녹화 폴더도 훑는다
        self.assertEqual(self.post("/api/import/path", {"path": str(media)})[0], 201)
        m = self.app.meeting(self.ids()["외부"])
        folder = self.app.results(m)
        folder.mkdir(parents=True)
        (folder / "외부.srt").write_text(SRT, encoding="utf-8")
        status, answer = self.delete("외부", media=False)
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.trashed, ["외부.srt"])
        self.assertTrue(media.is_file())                     # 원래 폴더에 그대로
        self.assertEqual(actions.remembered(self.app.memo), [])
        self.assertFalse(folder.exists())
        self.assertTrue(self.app.recording.is_dir())         # 녹화 폴더 자체는 두고

    def test_a_file_used_in_place_is_forgotten_when_it_goes_to_the_trash_too(self):
        """지운 것만 메모에서 빠진다. 뽑아 둔 디스크의 녹화는 남는다"""
        media, far = self.root / "밖" / "외부.m4a", self.root / "뽑은 디스크" / "먼 회의.m4a"
        media.parent.mkdir()
        media.write_bytes(b"\0" * 8)
        for path in (far, media):
            actions.remember(self.app.memo, path)
        status, answer = self.delete("외부", media=True)
        self.assertEqual((status, self.trashed), (200, ["외부.m4a"]), answer)
        self.assertEqual(json.loads(self.app.memo.read_text(encoding="utf-8")), {"files": [str(far)]})

    def test_the_translations_kept_for_it_are_removed(self):
        ident = self.ids()["회의"]
        kept = self.app.translations / f"{ident}.minutes.en.json"
        other = self.app.translations / f"{self.ids()['다른']}.minutes.en.json"
        kept.parent.mkdir(parents=True)
        kept.write_text("{}", encoding="utf-8")
        other.write_text("{}", encoding="utf-8")
        self.app._translated[(ident, "minutes", "en")] = {"sign": "x", "texts": {}}
        self.assertEqual(self.delete("회의", media=True)[0], 200)
        self.assertFalse(kept.exists())
        self.assertTrue(other.exists())
        self.assertNotIn((ident, "minutes", "en"), self.app._translated)


class RefuseTest(DeleteCase):
    def assert_untouched(self, status, answer):
        self.assertEqual(status, 409, answer)
        self.assertTrue(answer["error"])
        self.assertEqual(self.trashed, [])
        self.assertEqual(set(self.ids()), {"회의", "다른"})
        self.assertTrue(all((self.library / name).is_file() for name in RESULTS | {"회의.m4a"}))

    def test_not_while_its_job_runs(self):
        with mock.patch.object(self.app.jobs, "active", return_value={"id": "1"}):
            self.assert_untouched(*self.delete("회의", media=True))

    def test_not_while_the_storage_moves(self):
        with mock.patch.object(self.app, "moving", return_value=True):
            self.assert_untouched(*self.delete("회의", media=True))

    def test_not_while_that_file_is_being_recorded(self):
        with mock.patch.object(self.app.recorder, "status", return_value={"state": "recording", "file": "회의.m4a"}):
            self.assert_untouched(*self.delete("회의", media=False))

    def test_nothing_changes_when_the_trash_cannot_take_it(self):
        def refuse(paths):
            raise trash.Unavailable("이 드라이브에는 휴지통이 없습니다.")
        self.app.trash = refuse
        self.assert_untouched(*self.delete("회의", media=False))
        self.assertFalse(self.app.memo.with_name("hidden.json").exists())

    def test_unknown_meeting_and_bad_body(self):
        body = lambda data: json.dumps(data).encode("utf-8")   # noqa: E731
        status, _, _ = self.request("POST", "/api/meetings/0123456789abcdef/delete", headers=self.origin(), body=body({"media": False}))
        self.assertEqual(status, 404)
        status, _, _ = self.request("POST", f"/api/meetings/{self.ids()['회의']}/delete", headers=self.origin(), body=body({"media": "yes"}))
        self.assertEqual(status, 400)
        self.assertEqual(self.trashed, [])


class MacTrashTest(unittest.TestCase):
    """Mac의 휴지통(~/.Trash)으로 옮기기. 임시 홈에서 두 OS 다 돈다."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.home = self.root / "home"
        (self.home / ".Trash").mkdir(parents=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, True)

    def test_files_move_into_the_trash_and_same_names_do_not_overwrite(self):
        a, b = self.home / "a" / "회의.srt", self.home / "b" / "회의.srt"
        for p, text in ((a, "1"), (b, "2")):
            p.parent.mkdir()
            p.write_text(text, encoding="utf-8")
        trash.to_mac_trash([a, b], home=self.home)
        self.assertFalse(a.exists() or b.exists())
        self.assertEqual(sorted(p.read_text(encoding="utf-8") for p in (self.home / ".Trash").iterdir()), ["1", "2"])

    def test_without_a_trash_folder_nothing_moves(self):
        (self.home / ".Trash").rmdir()
        f = self.home / "x.srt"
        f.write_text("1", encoding="utf-8")
        with self.assertRaises(trash.Unavailable):
            trash.to_mac_trash([f], home=self.home)
        self.assertTrue(f.exists())


@unittest.skipUnless(os.name == "nt", "Windows의 휴지통")
class WindowsTrashTest(unittest.TestCase):
    def test_a_drive_without_a_recycle_bin_is_refused_before_anything_is_touched(self):
        f = Path(tempfile.mkdtemp()) / "x.srt"
        f.write_text("1", encoding="utf-8")
        self.addCleanup(f.unlink, True)
        with mock.patch.object(trash, "_drive_type", return_value=4):   # 네트워크 드라이브
            with self.assertRaises(trash.Unavailable):
                trash.to_recycle_bin([f])
        self.assertTrue(f.exists())


if __name__ == "__main__":
    unittest.main()
