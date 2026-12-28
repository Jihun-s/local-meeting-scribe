import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
from app import jobs  # noqa: E402

SCRIPT = r'''
import os, sys, time
name, wait, code = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
log = os.environ.get("JOB_LOG")
def note(text):
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(text + "\n")
note(f"start {name}")
print("[모델 로드] 시험", flush=True)
print('@progress {"stage": "transcribe", "done": 5.0, "total": 10.0}', flush=True)
print("progress env", os.environ.get("SCRIBE_PROGRESS"), flush=True)
time.sleep(wait)
print('@progress {"stage": "diarize"}', flush=True)
for told in sys.argv[4:]:
    print('@progress {"message": "%s"}' % told, flush=True)
if code:
    print("문제가 생겼습니다: 시험용 오류", flush=True)
note(f"end {name}")
sys.exit(code)
'''


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.script = self.tmp / "job.py"
        self.script.write_text(SCRIPT, encoding="utf-8")
        self.log = self.tmp / "log.txt"
        self.jobs = jobs.Jobs()
        self.addCleanup(self.jobs.close)

    def add(self, key, wait=0.0, code=0):
        return self.jobs.add(key, "transcribe", key, [sys.executable, str(self.script), key, str(wait), str(code)],
                             env={"JOB_LOG": str(self.log)})

    def wait_for(self, job_id, *states, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.jobs.get(job_id)
            if job["state"] in states:
                return job
            time.sleep(0.02)
        self.fail(f"{states}가 되지 않았다: {self.jobs.get(job_id)}")

    def logged(self):
        return self.log.read_text(encoding="utf-8").split("\n")[:-1] if self.log.exists() else []

    def test_runs_and_reports_how_far_it_is(self):
        job = self.wait_for(self.add("가")["id"], "done")
        self.assertEqual((job["stage"], job["code"]), ("diarize", 0))
        self.assertIn("progress env 1", job["tail"])          # 진행 줄을 켜고 돌린다
        self.assertNotIn("@progress", "\n".join(job["tail"]))  # 진행 줄은 사람이 읽는 줄에 섞지 않는다

    def test_what_the_command_wants_to_say_stays_with_the_job(self):
        self.assertNotIn("message", self.wait_for(self.add("가")["id"], "done"))
        for code, state in ((0, "done"), (3, "failed")):   # 실패해도 그때까지 한 일은 알린다
            job = self.jobs.add("나", "transcribe", "나", [sys.executable, str(self.script), "나", "0", str(code), "하나", "둘"])
            job = self.wait_for(job["id"], state)
            self.assertEqual((job["message"], job["stage"]), ("하나\n둘", "diarize"))
            self.assertNotIn("하나", "\n".join(job["tail"]))

    def test_a_job_says_when_it_started_and_ended(self):
        before = time.time()
        first = self.add("가")
        self.assertEqual((first["started"], first["ended"]), (None, None))   # 줄에 선 일은 아직 시작하지 않았다
        job = self.wait_for(first["id"], "done")
        self.assertTrue(before <= job["started"] <= job["ended"] <= time.time(), job)

    def test_progress_is_visible_while_running(self):
        job = self.add("가", wait=1.0)
        deadline = time.time() + 10
        while time.time() < deadline and self.jobs.get(job["id"])["stage"] != "transcribe":
            time.sleep(0.02)
        seen = self.jobs.get(job["id"])
        self.assertEqual((seen["state"], seen["stage"], seen["done"], seen["total"]), ("running", "transcribe", 5.0, 10.0))

    def test_failure_keeps_the_last_lines(self):
        job = self.wait_for(self.add("가", code=3)["id"], "failed")
        self.assertEqual(job["code"], 3)
        self.assertEqual(job["tail"][-1], "문제가 생겼습니다: 시험용 오류")

    def test_command_that_cannot_start_is_a_failure(self):
        job = self.jobs.add("가", "transcribe", "가", [str(self.tmp / "없는 프로그램")])
        self.assertEqual(self.wait_for(job["id"], "failed")["code"], None)

    def test_one_at_a_time_in_order(self):
        first, second = self.add("가", wait=0.4), self.add("나")
        self.assertEqual(self.jobs.get(second["id"])["state"], "queued")
        self.wait_for(second["id"], "done")
        self.assertEqual(self.logged(), ["start 가", "end 가", "start 나", "end 나"])
        self.assertEqual([j["key"] for j in self.jobs.snapshot()], ["가", "나"])

    def test_same_meeting_is_not_queued_twice(self):
        first = self.add("가", wait=0.3)
        self.assertEqual(self.add("가")["id"], first["id"])
        self.wait_for(first["id"], "done")
        self.assertEqual(self.logged().count("start 가"), 1)
        self.assertNotEqual(self.add("가")["id"], first["id"])  # 끝난 뒤에는 다시 돌릴 수 있다

    def test_running_job_can_be_cancelled(self):
        job = self.add("가", wait=60)
        self.wait_for(job["id"], "running")
        self.assertTrue(self.jobs.cancel(job["id"]))
        self.assertEqual(self.wait_for(job["id"], "cancelled", timeout=10)["state"], "cancelled")
        self.assertNotIn("end 가", self.logged())

    def test_quitting_does_not_wait_for_the_timer_that_guards_the_stop(self):
        job = self.add("가", wait=60)
        self.wait_for(job["id"], "running")
        self.jobs.cancel(job["id"])
        waiting = [t for t in threading.enumerate() if isinstance(t, threading.Timer)]
        self.assertTrue(waiting)
        self.assertTrue(all(t.daemon for t in waiting))

    def test_waiting_job_can_be_cancelled_and_never_runs(self):
        first, second = self.add("가", wait=0.4), self.add("나")
        self.assertTrue(self.jobs.cancel(second["id"]))
        self.wait_for(first["id"], "done")
        time.sleep(0.2)
        self.assertEqual(self.jobs.get(second["id"])["state"], "cancelled")
        self.assertNotIn("start 나", self.logged())

    def test_finished_job_cannot_be_cancelled(self):
        job = self.wait_for(self.add("가")["id"], "done")
        self.assertFalse(self.jobs.cancel(job["id"]))
        self.assertFalse(self.jobs.cancel("없는 작업"))

    def test_closing_stops_what_is_running(self):
        job = self.add("가", wait=60)
        self.wait_for(job["id"], "running")
        started = time.time()
        self.jobs.close()
        self.assertLess(time.time() - started, 10)
        self.assertEqual(self.jobs.get(job["id"])["state"], "cancelled")

    def test_latest_is_the_last_job_of_a_meeting_whatever_became_of_it(self):
        self.assertIsNone(self.jobs.latest("가"))
        first = self.wait_for(self.add("가", code=2)["id"], "failed")
        self.assertEqual(self.jobs.latest("가")["id"], first["id"])
        second = self.add("가")
        self.assertEqual(self.jobs.latest("가")["id"], second["id"])
        self.wait_for(second["id"], "done")

    def test_active_tells_whether_a_meeting_is_being_worked_on(self):
        job = self.add("가", wait=0.3)
        self.assertEqual(self.jobs.active("가")["id"], job["id"])
        self.assertIsNone(self.jobs.active("나"))
        self.wait_for(job["id"], "done")
        self.assertIsNone(self.jobs.active("가"))


if __name__ == "__main__":
    unittest.main()
