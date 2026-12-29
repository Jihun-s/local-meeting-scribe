"""준비 화면: 권한 세 단계(화면·소리 녹음, 마이크, 시험 녹음)를 화면에서 밟는다 (가짜 실행 파일로 시험한다).

Windows는 두 단계(마이크, 시험 녹음)다. 어느 OS에서 돌려도 두 흐름을 다 본다(words.SYSTEM을 바꿔 끼운다).
"""
import json
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import permissions  # noqa: E402
import words  # noqa: E402
from app import setup  # noqa: E402
from test_app_recording import RecordingServerCase, until  # noqa: E402


class SetupCase(RecordingServerCase):
    SYSTEM = "mac"

    def setUp(self):
        super().setUp()
        self.opened = []
        self.revealed = []
        self.host_path = "/Applications/iTerm.app"
        self.forgotten = []     # 권한 기록을 지운 종류 (진짜 tccutil은 돌리지 않는다)
        self.forget_works = True
        for target, name, value in ((permissions, "open_settings", self.opened.append), (permissions, "host_app", lambda *a, **k: "iTerm"),
                                    (permissions, "bundle_id", lambda path=None: "io.example.iterm" if path else None),
                                    (permissions, "forget", lambda kind, app=None: self.forget_works and not self.forgotten.append(kind)),
                                    (permissions, "host_app_path", lambda *a, **k: self.host_path),
                                    (permissions, "reveal_host", lambda *a, **k: bool(self.host_path) and not self.revealed.append(self.host_path)),
                                    (setup, "transcribe_model", lambda: {"name": "whisper", "present": True}),
                                    (words, "SYSTEM", self.SYSTEM)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def get(self):
        return self.json("GET", "/api/setup")[1]

    def settled(self):
        return until(lambda: self.get()["asking"] is None and self.get())

    def tried(self, result):
        """시험 녹음을 한 번 한다 (녹음은 가짜 결과로)"""
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: result):
            self.post("/api/setup/trial")
            return until(lambda: (self.get()["trial"] or {}).get("state") == "done" and self.get())


class SetupTest(SetupCase):

    def test_the_input_devices_come_with_the_state(self):
        listing = {"inputs": [{"id": "usb-1", "name": "USB 마이크", "virtual": False}], "default": "usb-1"}
        self.fake.put("inputs.json", json.dumps(listing))
        self.assertEqual(self.get()["inputs"], listing)

    def test_without_a_recording_device_the_mac_sound_settings_are_opened(self):
        self.fake.put("state", "screen=granted mic=nodevice")
        self.assertEqual(self.get()["permissions"], {"screen": "granted", "mic": "nodevice"})
        self.post("/api/setup/ask", {"kind": "mic"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), ([], ["sound"]))

    def test_shows_where_things_stand(self):
        self.fake.put("state", "screen=missing mic=unasked")
        got = self.get()
        self.assertEqual((got["recorder"], got["host"], got["permissions"]), (True, "iTerm", {"screen": "missing", "mic": "unasked"}))
        self.assertEqual((got["asking"], got["trial"]), (None, None))
        self.assertEqual(got["models"]["transcribe"], {"name": "whisper", "present": True})
        self.assertEqual(self.fake.calls(), [])   # 보기만 해서는 macOS에 아무것도 묻지 않는다

    def test_says_which_version_this_is_and_whether_the_app_can_be_shown(self):
        got = self.get()
        self.assertRegex(got["version"], r"^\d+\.\d+\.\d+$")
        self.assertIs(got["reveal"], True)
        self.host_path = None
        self.assertIs(self.get()["reveal"], False)

    def test_the_app_to_allow_can_be_shown_in_finder(self):
        """권한 목록에 앱이 없을 때: 사용자가 + 로 고르거나 끌어다 놓을 수 있게 그 앱을 Finder에 띄운다."""
        code, got = self.post("/api/setup/reveal", {})
        self.assertEqual(code, 200)
        self.assertEqual(self.revealed, ["/Applications/iTerm.app"])
        self.assertIn("permissions", got)
        self.assertEqual(self.fake.calls(), [])   # macOS에 아무것도 묻지 않는다

    def test_when_no_app_runs_this_there_is_nothing_to_show(self):
        self.host_path = None
        code, got = self.post("/api/setup/reveal", {})
        self.assertEqual(code, 409)
        self.assertIn("error", got)

    def test_the_first_press_only_asks_macos_and_the_next_one_only_opens_the_settings(self):
        """macOS의 묻는 창에도 「시스템 설정 열기」가 있다. 둘을 같이 띄우지 않는다: 처음은 묻기만, 다음부터는 설정만 연다."""
        self.fake.put("state", "screen=missing mic=unasked")
        self.assertEqual(self.get()["asked"], [])
        self.assertEqual(self.post("/api/setup/ask", {"kind": "screen"})[0], 202)
        got = self.settled()
        self.assertEqual((self.fake.calls(), self.opened), (["ask screen"], []))
        self.assertEqual(got["asked"], ["screen"])                  # 화면은 단추를 「시스템 설정 열기」로 바꾼다
        self.post("/api/setup/ask", {"kind": "screen"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), (["ask screen"], ["screen"]))

    def test_an_old_record_can_be_cleared_and_asked_for_again(self):
        """앱을 업데이트한 뒤 목록에는 켜져 있는데 「안 됨」일 때: 그 앱의 기록만 지우고, 처음 누른 것처럼 macOS에 다시 묻는다."""
        self.fake.put("state", "screen=missing mic=unasked")
        self.assertEqual((self.get()["forget"], self.get()["forgot"]), (True, []))
        self.post("/api/setup/ask", {"kind": "screen"})
        self.assertEqual(self.settled()["asked"], ["screen"])          # 한 번 물었다: 다음부터는 설정만 여는 상태
        code, _ = self.post("/api/setup/forget", {"kind": "screen"})
        self.assertEqual(code, 202)
        got = self.settled()
        self.assertEqual(self.forgotten, ["screen"])
        self.assertEqual(self.fake.calls(), ["ask screen", "ask screen"])   # 지운 뒤 다시 물었다
        self.assertEqual((got["asked"], got["forgot"], self.opened), (["screen"], ["screen"], []))

    def test_a_permission_that_works_is_never_cleared(self):
        self.fake.put("state", "screen=granted mic=granted")
        code, got = self.post("/api/setup/forget", {"kind": "screen"})
        self.assertEqual((code, self.forgotten), (409, []))
        self.assertIn("error", got)

    def test_only_the_screen_recording_record_can_be_cleared(self):
        self.fake.put("state", "screen=missing mic=denied")
        self.assertEqual(self.post("/api/setup/forget", {"kind": "mic"})[0], 409)
        self.assertEqual(self.post("/api/setup/forget", {})[0], 409)
        self.assertEqual(self.forgotten, [])

    def test_when_the_record_cannot_be_cleared_the_screen_says_so_and_asks_nothing(self):
        self.fake.put("state", "screen=missing mic=unasked")
        self.forget_works = False
        code, got = self.post("/api/setup/forget", {"kind": "screen"})
        self.assertEqual(code, 409)
        self.assertIn("error", got)
        self.assertEqual((self.fake.calls(), self.get()["forgot"]), ([], []))

    def test_without_an_app_to_name_there_is_no_record_to_clear(self):
        self.fake.put("state", "screen=missing mic=unasked")
        self.host_path = None
        self.assertIs(self.get()["forget"], False)
        self.assertEqual(self.post("/api/setup/forget", {"kind": "screen"})[0], 409)
        self.assertEqual(self.forgotten, [])

    def test_allowing_in_the_macos_prompt_is_enough(self):
        self.fake.put("state", "screen=missing mic=unasked")
        self.fake.put("ask-screen", "screen=granted mic=unasked")
        self.post("/api/setup/ask", {"kind": "screen"})
        self.assertEqual(self.settled()["permissions"]["screen"], "granted")
        self.assertEqual(self.opened, [])

    def test_a_microphone_that_was_never_asked_about_is_asked(self):
        self.fake.put("state", "screen=granted mic=unasked")
        self.fake.put("ask-mic", "screen=granted mic=granted")
        self.post("/api/setup/ask", {"kind": "mic"})
        self.assertEqual(self.settled()["permissions"]["mic"], "granted")
        self.assertEqual((self.fake.calls(), self.opened), (["ask mic"], []))

    def test_a_microphone_that_was_refused_can_only_be_turned_on_in_the_settings(self):
        self.fake.put("state", "screen=granted mic=denied")
        self.post("/api/setup/ask", {"kind": "mic"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), ([], ["mic"]))

    def test_what_is_already_allowed_is_left_alone(self):
        self.post("/api/setup/ask", {"kind": "screen"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), ([], []))

    def test_only_the_two_permissions_can_be_asked_for(self):
        self.assertEqual(self.post("/api/setup/ask", {"kind": "camera"})[0], 409)
        self.assertEqual(self.post("/api/setup/ask", {})[0], 409)

    def test_the_trial_recording_reports_each_track(self):
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: {"ok": True, "error": None, "system": -12.0, "mic": None}):
            self.assertEqual(self.post("/api/setup/trial")[0], 202)
            got = until(lambda: (self.get()["trial"] or {}).get("state") == "done" and self.get())
        self.assertEqual(got["trial"], {"state": "done", "ok": True, "error": None, "system": -12.0, "mic": None})

    def test_no_trial_without_the_permission_or_while_recording(self):
        ran = []
        with mock.patch.object(permissions, "trial_result", lambda seconds=5: ran.append(1) or {"ok": True}):
            self.fake.put("state", "screen=missing mic=unasked")
            self.assertEqual(self.post("/api/setup/trial")[0], 409)
            self.fake.put("state", "screen=granted mic=granted")
            self.post("/api/record/start")
            self.state("recording")
            self.assertEqual(self.post("/api/setup/trial")[0], 409)
        self.assertEqual(ran, [])

    def test_a_trial_that_blows_up_is_a_failed_trial_not_a_stuck_screen(self):
        def boom(seconds=5):
            raise RuntimeError("장치 없음")
        with mock.patch.object(permissions, "trial_result", boom):
            self.post("/api/setup/trial")
            got = until(lambda: (self.get()["trial"] or {}).get("state") == "done" and self.get())
        self.assertFalse(got["trial"]["ok"])
        self.assertIn("장치 없음", got["trial"]["error"])

    def test_the_screen_is_told_it_runs_on_a_mac_and_no_mark_of_the_trial_is_kept(self):
        self.assertEqual(self.json("GET", "/api/options")[1]["platform"], "mac")
        self.assertIsNone(self.get()["tried"])
        got = self.tried({"ok": True, "error": None, "system": -12.0, "mic": -20.0})
        self.assertIsNone(got["tried"])


class WindowsSetupTest(SetupCase):
    SYSTEM = "win"

    def test_there_is_no_record_to_clear_on_windows(self):
        self.assertIs(self.get()["forget"], False)
        self.assertEqual(self.post("/api/setup/forget", {"kind": "screen"})[0], 409)
        self.assertEqual(self.forgotten, [])

    def test_the_screen_is_told_it_runs_on_windows(self):
        self.assertEqual(self.json("GET", "/api/options")[1]["platform"], "win")

    def test_a_blocked_microphone_opens_the_settings_without_asking_anything(self):
        self.fake.put("state", "screen=granted mic=denied")
        self.post("/api/setup/ask", {"kind": "mic"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), ([], ["mic"]))

    def test_without_a_recording_device_the_sound_settings_are_opened(self):
        self.fake.put("state", "screen=granted mic=nodevice")
        self.assertEqual(self.get()["permissions"], {"screen": "granted", "mic": "nodevice"})
        self.post("/api/setup/ask", {"kind": "mic"})
        self.settled()
        self.assertEqual((self.fake.calls(), self.opened), ([], ["sound"]))

    def test_the_first_trial_is_remembered_so_the_setup_screen_stops_being_the_first_screen(self):
        self.assertIs(self.get()["tried"], False)
        got = self.tried({"ok": False, "error": None, "system": -90.0, "mic": None})   # 소리가 안 담겼어도 결과는 봤다
        self.assertIs(got["tried"], True)

    def test_a_trial_that_could_not_run_is_not_remembered(self):
        got = self.tried({"ok": False, "error": "장치를 열지 못했습니다", "system": None, "mic": None})
        self.assertIs(got["tried"], False)


if __name__ == "__main__":
    import unittest
    unittest.main()
