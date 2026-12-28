"""화면에서 일을 시키는 길: 받아쓰기·회의록을 작업 줄에 세우고, 진행과 실패를 보여 준다."""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
from app import actions, server  # noqa: E402
from test_app_library import SRT, TXT  # noqa: E402
from test_app_server import ServerCase  # noqa: E402
import support  # noqa: E402

FAKE_LLM = Path(__file__).resolve().parent / "fake_llm.py"

WORK = r'''
import sys, time
from pathlib import Path
folder, base, wait, code = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
print('@progress {"stage": "transcribe", "done": 1.0, "total": 4.0}', flush=True)
time.sleep(wait)
if code:
    print("받아쓰지 못했습니다: 시험용 오류", flush=True)
    sys.exit(code)
folder.mkdir(parents=True, exist_ok=True)
(folder / f"{base}.srt").write_text(sys.argv[5], encoding="utf-8")
(folder / f"{base}.txt").write_text(sys.argv[6], encoding="utf-8")
'''


class RunCase(ServerCase):
    wait, code = 0.0, 0

    def setUp(self):
        super().setUp()
        self.rec, self.shelf, self.data = self.root / "녹화", self.root / "보관함", self.root / "data"
        for folder in (self.rec, self.shelf, self.data / "terms"):
            folder.mkdir(parents=True)
        (self.rec / "새 회의.mov").write_bytes(b"0123456789")
        self.script = self.root / "work.py"
        self.script.write_text(WORK, encoding="utf-8")
        self.asked = []
        self.app.roots = [self.shelf, self.rec, self.library]
        self.app.library, self.app.data_dir, self.app.command = self.shelf, self.data, self.fake_command
        self.addCleanup(self.app.close)
        self.login()

    def fake_command(self, m, steps, folder, **options):
        self.asked.append((m.base, steps, Path(folder), options))
        return "transcribe", [sys.executable, str(self.script), str(folder), m.base, str(self.wait), str(self.code), SRT, TXT]

    def new_id(self):
        return next(m["id"] for m in self.json("GET", "/api/meetings")[1] if m["base"] == "새 회의")

    def post(self, path, data=None):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data or {}).encode("utf-8"))

    def until(self, ident, *states, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.json("GET", f"/api/meetings/{ident}")[1]["job"]
            if job and job["state"] in states:
                return job
            time.sleep(0.03)
        self.fail(f"{states}가 되지 않았다")


class RunTest(RunCase):
    def test_options_tell_the_screen_what_can_be_chosen(self):
        for name in ("proj.txt", "proj.rejected.txt"):
            (self.data / "terms" / name).write_text("", encoding="utf-8")
        self.app.defaults = {"terms": "proj"}
        status, options = self.json("GET", "/api/options")
        self.assertEqual((status, options["masters"], options["library"]), (200, ["proj"], True))
        self.assertEqual(options["defaults"], {"terms": "proj"})

    def test_results_go_to_the_library_and_the_meeting_moves_on(self):
        ident = self.new_id()
        status, job = self.post(f"/api/meetings/{ident}/run", {"steps": "transcribe", "terms": "proj", "lang": "ja", "speakers": 2})
        self.assertEqual((status, job["state"] in ("queued", "running"), job["kind"]), (202, True, "transcribe"))
        self.until(ident, "done")
        folder = self.shelf / f"{datetime.now():%Y-%m}" / "새 회의"
        self.assertEqual(self.asked, [("새 회의", "transcribe", folder,
                                       {"terms": "proj", "lang": "ja", "speakers": 2, "model": None})])
        after = self.json("GET", f"/api/meetings/{ident}")[1]          # 결과가 다른 폴더에 생겨도 같은 회의다
        self.assertEqual((after["stage"], after["has_media"], len(after["transcript"])), ("transcribed", True, len(TXT.strip().splitlines())))
        info = json.loads((folder / "app-data" / "새 회의_info.json").read_text(encoding="utf-8"))
        self.assertEqual((info["recording"]["name"], info["lang"], info["terms"]), ("새 회의.mov", "ja", "proj"))

    def test_the_list_shows_what_is_being_worked_on(self):
        self.wait = 2.0
        ident = self.new_id()
        self.post(f"/api/meetings/{ident}/run", {"steps": "transcribe"})
        job = self.until(ident, "running")
        listed = next(m for m in self.json("GET", "/api/meetings")[1] if m["id"] == ident)
        self.assertEqual(listed["job"]["id"], job["id"])
        self.assertEqual([j["id"] for j in self.json("GET", "/api/jobs")[1]], [job["id"]])

    def test_a_running_job_can_be_stopped_from_the_screen(self):
        self.wait = 60.0
        ident = self.new_id()
        job = self.post(f"/api/meetings/{ident}/run", {"steps": "transcribe"})[1]
        self.until(ident, "running")
        self.assertEqual(self.post(f"/api/jobs/{job['id']}/cancel"), (200, {"cancelled": True}))
        self.until(ident, "cancelled")
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["stage"], "recorded")
        self.assertEqual(self.post("/api/jobs/j999/cancel"), (200, {"cancelled": False}))

    def test_a_failure_is_shown_with_what_the_command_said(self):
        self.code = 1
        ident = self.new_id()
        self.post(f"/api/meetings/{ident}/run", {"steps": "transcribe"})
        self.assertEqual(self.until(ident, "failed")["tail"][-1], "받아쓰지 못했습니다: 시험용 오류")

    def test_what_cannot_be_done_is_refused_with_the_reason(self):
        self.app.command = actions.command
        old = self.meeting_id() if len(self.json("GET", "/api/meetings")[1]) == 1 else next(
            m["id"] for m in self.json("GET", "/api/meetings")[1] if m["base"] == "회의")
        status, answer = self.post(f"/api/meetings/{old}/run", {"steps": "transcribe"})   # 녹화가 없는 회의
        self.assertEqual((status, answer), (409, {"error": "이 PC에 녹화 파일이 없어 받아쓸 수 없습니다."}))
        self.assertEqual(self.post(f"/api/meetings/{old}/run", {"steps": "all", "speakers": 0})[0], 409)
        self.assertEqual(self.json("GET", "/api/jobs")[1], [])

    def test_a_request_that_cannot_be_read_is_refused(self):
        ident = self.new_id()
        for body in (b"{", b"[]", b'{"steps": 3}', b'{"steps": "transcribe", "extra": 1}'):
            status, _, _ = self.request("POST", f"/api/meetings/{ident}/run", headers=self.origin(), body=body)
            self.assertEqual(status, 400, body)
        self.assertEqual(self.request("POST", "/api/meetings/0000000000000000/run", headers=self.origin(), body=b"{}")[0], 404)


class AgainTest(RunCase):
    def test_making_minutes_again_keeps_the_older_ones(self):
        old = next(m["id"] for m in self.json("GET", "/api/meetings")[1] if m["base"] == "회의")
        before = (self.library / "회의_minutes.md").read_text(encoding="utf-8")
        self.assertEqual(self.post(f"/api/meetings/{old}/run", {"steps": "minutes", "model": "small:1b"})[0], 202)
        self.until(old, "done")
        self.assertEqual(self.asked[-1][3]["model"], "small:1b")
        self.assertEqual((self.library / "회의_minutes.previous.md").read_text(encoding="utf-8"), before)
        self.assertEqual(self.json("GET", f"/api/meetings/{old}")[1]["previous"], True)


class MinutesFromTheScreenTest(RunCase):
    """가짜가 아닌 실제 명령으로: 받아쓴 회의에서 회의록 만들기"""

    def use_the_real_command(self):
        env = support.env(self.root, drop=("FAKE_LLM_BAD",), MEETING_SCRIBE_HOME=self.data)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        home.machine_config_path().parent.mkdir(parents=True)
        home.machine_config_path().write_text(
            f'[brain]\nprovider = "command"\ncommand = [{support.toml_string(sys.executable)}, {support.toml_string(FAKE_LLM)}]\n', encoding="utf-8")
        self.app.command = actions.command

    def test_corrections_by_hand_outlive_making_minutes_again_twice(self):
        """직전 것(previous)은 하나뿐이라 두 번째에 덮어쓴다. 손으로 고친 것은 따로 남아 있어야 한다"""
        self.use_the_real_command()
        old = next(m["id"] for m in self.json("GET", "/api/meetings")[1] if m["base"] == "회의")
        (self.library / "회의_minutes.md").write_text("손으로 고친 것\n", encoding="utf-8")
        said = []
        for _ in range(2):
            self.assertEqual(self.post(f"/api/meetings/{old}/run", {"steps": "minutes"})[0], 202)
            job = self.until(old, "done", "failed", timeout=60)
            self.assertEqual(job["state"], "done", job["tail"])
            said.append(job.get("message"))
        self.assertIn("「…_minutes.edited.md」", said[0])
        self.assertIsNone(said[1])
        self.assertEqual((self.library / "회의_minutes.edited.md").read_text(encoding="utf-8"), "손으로 고친 것\n")
        self.assertNotIn("손으로 고친 것", (self.library / "회의_minutes.previous.md").read_text(encoding="utf-8"))

    def test_minutes_are_made_by_the_real_command(self):
        self.use_the_real_command()
        old = next(m["id"] for m in self.json("GET", "/api/meetings")[1] if m["base"] == "회의")
        (self.library / "회의_minutes.md").unlink()
        self.assertEqual(self.json("GET", f"/api/meetings/{old}")[1]["stage"], "diarized")
        self.assertEqual(self.post(f"/api/meetings/{old}/run", {"steps": "minutes"})[0], 202)
        job = self.until(old, "done", "failed", timeout=60)
        self.assertEqual(job["state"], "done", job["tail"])
        self.assertEqual(job["stage"], "minutes")
        self.assertEqual(self.json("GET", f"/api/meetings/{old}")[1]["stage"], "minutes")
