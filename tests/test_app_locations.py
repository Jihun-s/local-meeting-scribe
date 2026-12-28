"""화면에서 저장 위치를 보고 바꾼다: 새 위치만 쓰기는 바로, 옮기기는 작업 줄에서"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import relocate  # noqa: E402
from test_app_recording import RecordingServerCase, until  # noqa: E402


class LocationsTest(RecordingServerCase):
    def setUp(self):
        super().setUp()
        home.write_data_dir(self.root / "data")
        home.write_table("library", {"dir": str(self.library)})
        home.write_table("recording", {"dir": str(self.rec)})
        import os
        os.environ.pop(home.ENV, None)   # 데이터 폴더를 환경 변수가 아니라 설정으로 정한 PC
        self.app.places = relocate.places
        self.app.reload()
        self.new = self.root / "새 보관함"

    def change(self, **data):
        return self.post("/api/locations", data)

    def moved(self):
        return until(lambda: (self.json("GET", "/api/locations")[1]["job"] or {}).get("state") in ("done", "failed")
                     and self.json("GET", "/api/locations")[1])

    def test_shows_the_three_places(self):
        got = self.json("GET", "/api/locations")[1]
        self.assertEqual((got["library"]["dir"], got["recording"]["dir"], got["data"]["dir"]),
                         (str(self.library), str(self.rec), str(self.root / "data")))
        self.assertFalse(got["data"]["fixed"])
        self.assertIsNone(got["job"])

    def test_using_a_new_library_takes_effect_at_once(self):
        status, got = self.change(kind="library", path=str(self.new), mode="use")
        self.assertEqual((status, got["library"]["dir"]), (200, str(self.new)))
        self.assertEqual(self.app.library, self.new)
        self.assertEqual(self.json("GET", "/api/meetings")[1], [])           # 옛 보관함의 회의는 더 보이지 않는다
        self.assertTrue((self.library / "회의.txt").exists())                 # 파일은 그대로 있다

    def test_moving_runs_in_the_queue_and_the_meetings_follow(self):
        before = self.meeting_id()
        status, got = self.change(kind="library", path=str(self.new), mode="move")
        self.assertEqual((status, got["job"]["kind"]), (202, "locations"))
        self.assertEqual(self.moved()["job"]["state"], "done")
        self.assertTrue((self.new / "회의.txt").exists())
        self.assertFalse(self.library.exists())
        self.assertEqual(self.app.library, self.new)
        meetings = self.json("GET", "/api/meetings")[1]
        self.assertEqual(len(meetings), 1)
        self.assertNotEqual(meetings[0]["id"], "")
        self.assertEqual(self.json("GET", f"/api/meetings/{meetings[0]['id']}")[0], 200)
        del before

    def test_what_was_left_behind_is_told_in_numbers(self):
        """화면은 옮긴 수와 남긴 수를 제 언어로 말한다 (text.*.js의 places.moved)"""
        (self.library / "할 일.docx").write_text("사람의 것", encoding="utf-8")
        self.change(kind="library", path=str(self.new), mode="move")
        job = self.moved()["job"]
        self.assertEqual((job["state"], job["stage"], job["done"], job["total"]), ("done", "moved", 4, 5))
        self.assertEqual([p.name for p in self.library.iterdir()], ["할 일.docx"])

    def test_moving_out_of_the_home_folder_is_refused_but_it_can_be_left_behind(self):
        house = self.root / "home"
        house.mkdir(parents=True, exist_ok=True)
        home.write_table("recording", {"dir": str(house)})
        status, got = self.change(kind="recording", path=str(self.new), mode="move")
        self.assertEqual((status, "홈 폴더" in got["error"]), (409, True))
        self.assertEqual(self.change(kind="recording", path=str(self.new), mode="use")[0], 200)

    def test_a_move_cut_off_before_the_settings_were_written_is_finished_from_the_screen(self):
        """옛 데이터 폴더는 이미 없다. 안에 있던 보관함의 설정도 새 위치를 따라가야 회의가 보인다"""
        data = self.root / "data"
        home.write_table("library", {"dir": str(data / "보관함")})
        self.new.mkdir()
        self.library.rename(self.new / "보관함")
        self.assertEqual(self.change(kind="data", path=str(self.new), mode="move")[0], 200)
        self.assertEqual(self.app.library, self.new / "보관함")
        self.assertEqual(len(self.json("GET", "/api/meetings")[1]), 1)

    def test_a_conflict_is_told_before_anything_is_queued(self):
        self.new.mkdir()
        (self.new / "회의.txt").write_text("다른 내용", encoding="utf-8")
        status, got = self.change(kind="library", path=str(self.new), mode="move")
        self.assertEqual(status, 409)
        self.assertEqual(got["conflicts"], ["회의.txt"])
        self.assertIsNone(self.json("GET", "/api/locations")[1]["job"])
        self.assertEqual(self.app.library, self.library)

    def test_requests_that_make_no_sense_are_refused(self):
        for bad in ({"kind": "library", "path": "상대/경로", "mode": "use"}, {"kind": "cache", "path": str(self.new), "mode": "use"},
                    {"kind": "library", "path": str(self.new), "mode": "copy"}, {"kind": "library", "path": str(self.library), "mode": "use"}):
            with self.subTest(bad=bad):
                self.assertEqual(self.change(**bad)[0], 409)
        self.assertEqual(self.request("POST", "/api/locations", headers=self.origin(), body=b'{"kind": 3}')[0], 400)

    def test_a_path_the_settings_file_cannot_hold_is_refused_and_nothing_is_written(self):
        import settings

        for bad in ("\n", "\t", "\x7f", "\u2028"):   # Mac에서는 줄바꿈이 든 이름도 폴더가 될 수 있다: 그대로 적으면 설정 파일을 다시 읽지 못한다
            with self.subTest(bad=bad):
                status, got = self.change(kind="library", path=str(self.root / f"새{bad}보관함"), mode="use")
                self.assertEqual((status, got["error"]), (409, "폴더가 아닙니다."))
        self.assertEqual(settings.load()["library"]["dir"], str(self.library))

    def test_a_folder_that_cannot_be_made_is_told_and_nothing_changes(self):
        (self.root / "파일").write_text("", encoding="utf-8")
        for mode in ("use", "move"):
            with self.subTest(mode=mode):
                status, got = self.change(kind="library", path=str(self.root / "파일" / "아래"), mode=mode)
                if status == 202:   # 옮기기는 작업 줄에서 돈다
                    self.assertEqual(self.moved()["job"]["state"], "failed")
                else:
                    self.assertEqual((status, got["error"]), (409, "폴더를 만들지 못했습니다. 경로를 확인해 주세요."))
                self.assertEqual(self.json("GET", "/api/locations")[1]["library"]["dir"], str(self.library))
        self.assertTrue((self.library / "회의.txt").exists())

    def test_not_while_recording_or_while_something_is_running(self):
        self.post("/api/record/start")
        self.state("recording")
        status, got = self.change(kind="recording", path=str(self.root / "새 녹화"), mode="use")
        self.assertEqual(status, 409)
        self.assertIn("녹화", got["error"])
        self.post("/api/record/stop")
        self.state("idle")
        self.app.jobs.add("m1", "transcribe", "회의", [sys.executable, "-c", "import time; time.sleep(30)"])
        status, got = self.change(kind="library", path=str(self.new), mode="move")
        self.assertEqual(status, 409)
        self.assertIn("끝난 뒤", got["error"])

    def test_while_moving_nothing_else_starts(self):
        self.app.jobs.add("locations", "locations", "옮기는 중", [sys.executable, "-c", "import time; time.sleep(30)"])
        until(lambda: self.app.jobs.active("locations")["state"] == "running")
        status, got = self.post(f"/api/meetings/{self.meeting_id()}/run", {"steps": "minutes"})
        self.assertEqual(status, 409)
        self.assertIn("옮기는 중", got["error"])
        status, got = self.post("/api/record/start")
        self.assertEqual(status, 409)
        self.assertEqual(self.fake.calls(), [])
        self.assertEqual(self.change(kind="library", path=str(self.new), mode="use")[0], 409)


class PreferencesTest(RecordingServerCase):
    def machine(self):
        import tomllib
        with open(home.machine_config_path(), "rb") as f:
            return tomllib.load(f)

    def test_what_to_do_after_a_recording_is_saved_for_this_pc(self):
        (self.root / "data" / "terms").mkdir(parents=True)
        (self.root / "data" / "terms" / "proj.txt").write_text("용어\n", encoding="utf-8")
        status, got = self.post("/api/settings", {"then": "minutes", "terms": "proj"})
        self.assertEqual((status, got["recording"]["then"], got["recording"]["terms"]), (200, "minutes", "proj"))
        self.assertEqual((self.machine()["recording"]["then"], self.machine()["recording"]["terms"]), ("minutes", "proj"))
        self.assertEqual(self.json("GET", "/api/options")[1]["recording"]["then"], "minutes")

    def test_whether_to_stop_ollama_on_quit_is_saved_too(self):
        self.assertEqual(self.json("GET", "/api/options")[1]["app"]["stop_ollama"], "ask")
        status, got = self.post("/api/settings", {"stop_ollama": "no"})
        self.assertEqual((status, got["app"]["stop_ollama"]), (200, "no"))
        self.assertEqual(self.machine()["app"]["stop_ollama"], "no")
        self.assertNotIn("recording", self.machine())   # 말하지 않은 것은 건드리지 않는다

    def test_values_that_mean_nothing_are_refused_and_nothing_is_written(self):
        for bad in ({"then": "everything"}, {"terms": "없는마스터"}, {"stop_ollama": "maybe"}):
            with self.subTest(bad=bad):
                self.assertEqual(self.post("/api/settings", bad)[0], 409)
        self.assertFalse(home.machine_config_path().exists())
        self.assertEqual(self.request("POST", "/api/settings", headers=self.origin(), body=b'{"dir": "/tmp"}')[0], 400)

    def test_the_default_terms_can_be_cleared(self):
        home.write_table("recording", {"terms": "proj"})
        self.assertEqual(self.post("/api/settings", {"terms": ""})[1]["recording"]["terms"], "")


if __name__ == "__main__":
    import unittest
    unittest.main()
