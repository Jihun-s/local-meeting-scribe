"""회의 묶기: 프로젝트(가상 폴더)와 고정. 파일은 옮기지 않고 <이름>_info.json의 project · pinned에만 적는다."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import appdata  # noqa: E402
from app import actions, projects  # noqa: E402
from test_app_server import SRT, ServerCase  # noqa: E402


class CleanTest(unittest.TestCase):
    def test_parts_are_trimmed_and_empty_parts_dropped(self):
        self.assertEqual(projects.clean("  고객사A / 주간 회의 "), "고객사A/주간 회의")
        self.assertEqual(projects.clean("A//B/"), "A/B")
        self.assertEqual(projects.clean("  "), "")

    def test_names_that_cannot_be_a_project_are_refused(self):
        for bad in ("가" * 41, "A/B/C/D/E", "줄\n바꿈", "탭\t이름", "역\\빗금", "\x7f"):
            with self.assertRaises(actions.Refused, msg=repr(bad)):
                projects.clean(bad)

    def test_the_listing_adds_the_parents_and_sorts(self):
        self.assertEqual(projects.listing(["B/x"], ["A/y/z", "B"]), ["A", "A/y", "A/y/z", "B", "B/x"])

    def test_inside(self):
        self.assertTrue(projects.inside("A/B", "A"))
        self.assertTrue(projects.inside("A", "A"))
        self.assertFalse(projects.inside("AB", "A"))
        self.assertFalse(projects.inside(None, "A"))


class ProjectsCase(ServerCase):
    def setUp(self):
        super().setUp()
        (self.library / "다른.srt").write_text(SRT, encoding="utf-8")
        self.data = self.root / "data"
        self.data.mkdir()
        self.app.data_dir = self.data
        self.login()

    def post(self, path, data):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data).encode("utf-8"))

    def ids(self):
        return {m["base"]: m["id"] for m in self.json("GET", "/api/meetings")[1]}

    def info(self, base):
        path = appdata.path(self.library, base, "_info.json")
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def listed(self):
        status, answer = self.json("GET", "/api/projects")
        self.assertEqual(status, 200)
        return answer["projects"]

    def summary(self, base):
        return next(m for m in self.json("GET", "/api/meetings")[1] if m["base"] == base)


class PlaceTest(ProjectsCase):
    def test_a_meeting_starts_unsorted_and_unpinned(self):
        m = self.summary("회의")
        self.assertEqual((m["project"], m["pinned"]), (None, False))
        self.assertEqual(self.listed(), [])

    def test_placing_writes_only_the_note_and_shows_in_the_summary(self):
        ident = self.ids()["회의"]
        status, answer = self.post(f"/api/meetings/{ident}/place", {"project": " 고객사A / 주간 "})
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["id"], answer["project"], answer["pinned"]), (ident, "고객사A/주간", False))
        self.assertEqual(self.info("회의")["project"], "고객사A/주간")
        self.assertTrue((self.library / "회의.srt").is_file())   # 파일은 옮기지 않는다
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["project"], "고객사A/주간")
        self.assertEqual(self.listed(), ["고객사A", "고객사A/주간"])
        self.assertEqual(json.loads((self.data / "projects.json").read_text(encoding="utf-8"))["projects"], ["고객사A/주간"])

    def test_pinning_and_unpinning(self):
        ident = self.ids()["회의"]
        self.assertTrue(self.post(f"/api/meetings/{ident}/place", {"pinned": True})[1]["pinned"])
        self.assertIs(self.info("회의")["pinned"], True)
        self.assertFalse(self.post(f"/api/meetings/{ident}/place", {"pinned": False})[1]["pinned"])
        self.assertNotIn("pinned", self.info("회의"))

    def test_back_to_unsorted_and_other_notes_stay(self):
        (self.library / "회의_info.json").write_text(json.dumps({"version": 1, "title": "제목", "lang": "ja"}), encoding="utf-8")
        ident = self.ids()["회의"]
        self.post(f"/api/meetings/{ident}/place", {"project": "A", "pinned": True})
        status, answer = self.post(f"/api/meetings/{ident}/place", {"project": ""})
        self.assertEqual((status, answer["project"], answer["pinned"]), (200, None, True))
        info = self.info("회의")
        self.assertNotIn("project", info)
        self.assertEqual((info["title"], info["lang"]), ("제목", "ja"))

    def test_bad_requests(self):
        ident = self.ids()["회의"]
        status, answer = self.post(f"/api/meetings/{ident}/place", {"project": "가" * 41})
        self.assertEqual(status, 409)
        self.assertIn("error", answer)
        self.assertEqual(self.request("POST", f"/api/meetings/{ident}/place", headers=self.origin(), body=b'{"pinned": "yes"}')[0], 400)
        self.assertEqual(self.request("POST", "/api/meetings/0000000000000000/place", headers=self.origin(), body=b'{"pinned": true}')[0], 404)
        self.assertEqual(self.info("회의"), {})

    def test_nothing_is_written_while_the_storage_moves(self):
        ident = self.ids()["회의"]
        with mock.patch.object(self.app, "moving", return_value=True):
            self.assertEqual(self.post(f"/api/meetings/{ident}/place", {"pinned": True})[0], 409)
            self.assertEqual(self.post("/api/projects", {"add": "A"})[0], 409)
        self.assertEqual(self.info("회의"), {})

    def test_a_project_written_on_another_pc_is_listed(self):
        (self.library / "다른_info.json").write_text(json.dumps({"version": 1, "project": "가져온/곳"}), encoding="utf-8")
        self.assertEqual(self.listed(), ["가져온", "가져온/곳"])
        self.assertEqual(self.summary("다른")["project"], "가져온/곳")

    def test_a_note_with_a_bad_project_counts_as_unsorted(self):
        (self.library / "다른_info.json").write_text(json.dumps({"version": 1, "project": 3, "pinned": "yes"}), encoding="utf-8")
        m = self.summary("다른")
        self.assertEqual((m["project"], m["pinned"]), (None, False))


class ProjectListTest(ProjectsCase):
    def test_an_empty_project_is_kept(self):
        status, answer = self.post("/api/projects", {"add": "새 프로젝트/하위"})
        self.assertEqual((status, answer["projects"]), (200, ["새 프로젝트", "새 프로젝트/하위"]))
        self.assertEqual(self.listed(), ["새 프로젝트", "새 프로젝트/하위"])

    def test_a_list_written_by_a_newer_version_is_left_alone(self):
        file = self.data / projects.FILE
        text = json.dumps({"version": 2, "tree": {"고객A": {}}})
        file.write_text(text, encoding="utf-8")
        code, got = self.post("/api/projects", {"add": "고객B"})
        self.assertEqual(code, 409, got)
        self.assertIn("더 최신 버전", got["error"])
        self.assertEqual(file.read_text(encoding="utf-8"), text)

    def test_a_damaged_list_does_not_keep_the_app_from_opening(self):
        for text in ("", '{"projects": ["A', "[]", '{"projects": null}', '{"projects": 3}', '{"projects": {"A": 1}}', '{"projects": [null, 3]}'):
            with self.subTest(text):
                (self.data / projects.FILE).write_text(text, encoding="utf-8")
                self.assertEqual(self.listed(), [])

    def test_renaming_moves_the_children_and_the_meetings(self):
        ids = self.ids()
        self.post(f"/api/meetings/{ids['회의']}/place", {"project": "A/B"})
        self.post(f"/api/meetings/{ids['다른']}/place", {"project": "A"})
        self.post("/api/projects", {"add": "AB"})   # 이름의 앞이 같을 뿐 아래가 아니다
        status, answer = self.post("/api/projects", {"rename": "A", "to": "C/A"})
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["projects"], ["AB", "C", "C/A", "C/A/B"])
        self.assertEqual((self.info("회의")["project"], self.info("다른")["project"]), ("C/A/B", "C/A"))

    def test_renaming_onto_an_existing_one_merges(self):
        ids = self.ids()
        self.post(f"/api/meetings/{ids['회의']}/place", {"project": "A"})
        self.post(f"/api/meetings/{ids['다른']}/place", {"project": "B"})
        self.assertEqual(self.post("/api/projects", {"rename": "A", "to": "B"})[1]["projects"], ["B"])
        self.assertEqual(self.info("회의")["project"], "B")

    def test_renaming_into_itself_or_a_missing_one_is_refused(self):
        self.post("/api/projects", {"add": "A"})
        for data in ({"rename": "A", "to": "A/B"}, {"rename": "없음", "to": "B"}, {"rename": "A", "to": ""}):
            status, answer = self.post("/api/projects", data)
            self.assertEqual(status, 409, data)
            self.assertIn("error", answer)
        self.assertEqual(self.listed(), ["A"])

    def test_removing_sends_the_meetings_one_level_up(self):
        ids = self.ids()
        self.post(f"/api/meetings/{ids['회의']}/place", {"project": "A/B/C"})
        self.post(f"/api/meetings/{ids['다른']}/place", {"project": "A"})
        self.assertEqual(self.post("/api/projects", {"remove": "A/B"})[1]["projects"], ["A"])
        self.assertEqual(self.info("회의")["project"], "A")
        self.assertEqual(self.post("/api/projects", {"remove": "A"})[1]["projects"], [])
        self.assertNotIn("project", self.info("회의"))
        self.assertNotIn("project", self.info("다른"))
        self.assertTrue((self.library / "회의.srt").is_file())

    def test_requests_that_say_nothing_are_refused(self):
        self.assertEqual(self.post("/api/projects", {})[0], 409)
        self.assertEqual(self.post("/api/projects", {"remove": "없음"})[0], 409)
        self.assertEqual(self.request("POST", "/api/projects", headers=self.origin(), body=b'{"add": 3}')[0], 400)


if __name__ == "__main__":
    unittest.main()


class ScreenMemoryTest(ProjectsCase):
    """보관할 곳(녹화·가져오기에서 지난번에 고른 것)과 접어 둔 프로젝트는 서버가 이 PC의 설정 폴더에 기억한다.
    화면의 브라우저 저장소는 주소(포트)마다 따로라, 앱을 켤 때마다 포트가 바뀌면 잊어버린다."""

    def setUp(self):
        super().setUp()
        self.app.memo = self.root / "config" / "recordings.json"
        self.post("/api/projects", {"add": "고객사A/주간"})

    def test_nothing_is_remembered_at_first(self):
        _, answer = self.json("GET", "/api/projects")
        self.assertEqual((answer["place"], answer["closed"]), ("", []))

    def test_the_place_and_closed_projects_are_kept_in_this_pcs_settings(self):
        status, answer = self.post("/api/ui", {"place": "고객사A/주간", "closed": ["고객사A"]})
        self.assertEqual(status, 200, answer)
        _, listed = self.json("GET", "/api/projects")
        self.assertEqual((listed["place"], listed["closed"]), ("고객사A/주간", ["고객사A"]))
        saved = json.loads(self.app.memo.with_name("ui.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"place": "고객사A/주간", "closed": ["고객사A"]})

    def test_one_field_can_change_without_the_other(self):
        self.post("/api/ui", {"place": "고객사A", "closed": ["고객사A"]})
        self.post("/api/ui", {"place": ""})
        _, listed = self.json("GET", "/api/projects")
        self.assertEqual((listed["place"], listed["closed"]), ("", ["고객사A"]))

    def test_a_place_that_is_no_longer_a_project_reads_as_unsorted(self):
        self.post("/api/ui", {"place": "고객사A/주간"})
        self.post("/api/projects", {"remove": "고객사A/주간"})
        _, listed = self.json("GET", "/api/projects")
        self.assertEqual(listed["place"], "")

    def test_bad_values_are_refused(self):
        for bad in ({"place": 3}, {"closed": "고객사A"}, {"closed": [1]}, {"other": "x"}, {"closed": ["x"] * 501}):
            status = self.request("POST", "/api/ui", headers=self.origin(), body=json.dumps(bad).encode("utf-8"))[0]
            self.assertEqual(status, 400, bad)

    def test_without_a_settings_folder_it_is_remembered_while_the_server_runs(self):
        self.app.memo = None
        self.post("/api/ui", {"place": "고객사A"})
        self.assertEqual(self.json("GET", "/api/projects")[1]["place"], "고객사A")

    def test_it_needs_the_same_door_as_everything_else(self):
        self.cookie = None
        self.assertEqual(self.request("POST", "/api/ui", headers=self.origin(), body=b'{"place": ""}')[0], 403)
