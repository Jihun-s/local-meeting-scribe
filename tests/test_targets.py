"""녹화 대상: 실행 파일이 내는 목록을 읽고, 회의로 보이는 창을 앞에 올린다 (가짜 목록으로 시험한다)"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402
import targets  # noqa: E402

BIN = ROOT / "recorder" / "mac" / "scribe-record"

LISTING = {
    "displays": [{"id": 1, "width": 1920, "height": 1080, "main": True}, {"id": 2, "width": 2560, "height": 1440, "main": False}],
    "apps": [
        {"bundle": "com.example.notes", "name": "Notes"},
        {"bundle": "com.google.Chrome", "name": "Google Chrome"},
        {"bundle": "com.microsoft.teams2", "name": "Microsoft Teams"},
    ],
    "windows": [
        {"id": 11, "title": "장보기 목록", "bundle": "com.example.notes", "app": "Notes", "width": 800, "height": 600, "on_screen": True},
        {"id": 12, "title": "받은편지함 - Google Chrome", "bundle": "com.google.Chrome", "app": "Google Chrome", "width": 1400, "height": 900, "on_screen": True},
        {"id": 13, "title": "Meet - abc-defg-hij - Google Chrome", "bundle": "com.google.Chrome", "app": "Google Chrome", "width": 1400, "height": 900, "on_screen": True},
        {"id": 14, "title": "주간 회의 | Microsoft Teams", "bundle": "com.microsoft.teams2", "app": "Microsoft Teams", "width": 1280, "height": 720, "on_screen": False},
    ],
}


class RecommendTest(unittest.TestCase):
    def setUp(self):
        self.rules = targets.rules(None)

    def test_meeting_apps_come_first_then_meeting_looking_browser_windows_then_the_rest(self):
        got = targets.recommend(LISTING, self.rules)
        self.assertEqual([w["id"] for w in got["windows"]], [14, 13, 12, 11])   # 나머지는 앱 이름 순
        by = {w["id"]: w for w in got["windows"]}
        self.assertEqual((by[14]["meeting"], by[14]["why"]), (True, "app"))
        self.assertEqual((by[13]["meeting"], by[13]["why"]), (True, "title"))
        self.assertEqual((by[12]["meeting"], by[12]["why"]), (False, None))
        self.assertEqual((by[11]["meeting"], by[11]["why"]), (False, None))

    def test_among_the_rest_windows_on_screen_come_before_hidden_ones(self):
        hidden = {**LISTING["windows"][1], "id": 16, "title": "가려진 창", "bundle": "com.example.a", "app": "A", "on_screen": False}
        got = targets.recommend({**LISTING, "windows": [hidden] + LISTING["windows"]}, self.rules)
        self.assertEqual([w["id"] for w in got["windows"]], [14, 13, 12, 11, 16])

    def test_a_meeting_looking_title_in_an_app_that_is_not_a_browser_does_not_count(self):
        listing = {**LISTING, "windows": [{**LISTING["windows"][0], "title": "Meet - 메모"}]}
        self.assertFalse(targets.recommend(listing, self.rules)["windows"][0]["meeting"])

    def test_apps_are_marked_too_and_meeting_apps_come_first(self):
        got = targets.recommend(LISTING, self.rules)
        self.assertEqual([(a["bundle"], a["meeting"]) for a in got["apps"]],
                         [("com.microsoft.teams2", True), ("com.google.Chrome", False), ("com.example.notes", False)])

    def test_displays_are_passed_on_main_first(self):
        listing = {**LISTING, "displays": list(reversed(LISTING["displays"]))}
        self.assertEqual([d["id"] for d in targets.recommend(listing, self.rules)["displays"]], [1, 2])

    def test_nothing_is_chosen_automatically_unless_the_app_was_trusted(self):
        self.assertIsNone(targets.recommend(LISTING, self.rules)["auto"])
        self.assertEqual(targets.recommend(LISTING, self.rules, trusted=["com.microsoft.teams2"])["auto"], 14)

    def test_a_trusted_app_with_two_windows_is_still_asked(self):
        listing = {**LISTING, "windows": LISTING["windows"] + [{**LISTING["windows"][3], "id": 15, "title": "채팅 | Microsoft Teams"}]}
        self.assertIsNone(targets.recommend(listing, self.rules, trusted=["com.microsoft.teams2"])["auto"])

    def test_trusting_a_browser_only_counts_for_its_meeting_looking_window(self):
        got = targets.recommend(LISTING, self.rules, trusted=["com.google.Chrome"])
        self.assertEqual(got["auto"], 13)

    def test_a_listing_with_missing_parts_is_read_as_empty(self):
        got = targets.recommend({}, self.rules)
        self.assertEqual((got["windows"], got["apps"], got["displays"], got["auto"]), ([], [], [], None))


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_built_in_rules_know_common_meeting_apps_and_browsers(self):
        rules = targets.rules(None)
        self.assertIn("com.microsoft.teams2", rules["apps"])
        self.assertIn("us.zoom.xos", rules["apps"])
        self.assertIn("com.google.Chrome", rules["browsers"])
        self.assertTrue(rules["titles"])

    def test_the_users_file_in_the_data_folder_adds_to_them(self):
        (self.tmp / "meeting_apps.toml").write_text(
            '[[app]]\nbundle = "com.example.calls"\n\n[[browser]]\nbundle = "com.example.browser"\n\n[[title]]\npattern = "사내 회의실"\n', encoding="utf-8")
        rules = targets.rules(self.tmp)
        self.assertIn("com.example.calls", rules["apps"])
        self.assertIn("com.microsoft.teams2", rules["apps"])
        self.assertIn("com.example.browser", rules["browsers"])
        listing = {"windows": [{"id": 1, "title": "사내 회의실 3", "bundle": "com.example.browser", "app": "B", "on_screen": True}]}
        self.assertEqual(targets.recommend(listing, rules)["windows"][0]["why"], "title")

    def test_a_pattern_that_cannot_be_read_is_left_out_and_reported(self):
        (self.tmp / "meeting_apps.toml").write_text('[[title]]\npattern = "("\n\n[[title]]\npattern = "회의"\n', encoding="utf-8")
        rules = targets.rules(self.tmp)
        self.assertEqual(len(rules["problems"]), 1)
        self.assertIn("(", rules["problems"][0])
        self.assertTrue(any(p.pattern == "회의" for p in rules["titles"]))

    def test_a_users_file_that_is_not_toml_is_reported_and_the_built_in_rules_still_work(self):
        (self.tmp / "meeting_apps.toml").write_text("[[app\n", encoding="utf-8")
        rules = targets.rules(self.tmp)
        self.assertEqual(len(rules["problems"]), 1)
        self.assertIn("com.microsoft.teams2", rules["apps"])


class ListingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def fake(self, body):
        f = support.executable(self.tmp / "fake-record", "import sys\n" + body)
        p = mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(f)})
        p.start()
        self.addCleanup(p.stop)

    def test_reads_what_the_recorder_lists(self):
        self.fake("print(%r)\n" % json.dumps(LISTING))
        self.assertEqual(targets.listing()["windows"][3]["id"], 14)

    def test_a_recorder_that_cannot_list_says_why(self):
        self.fake("sys.stderr.write('화면 및 시스템 오디오 녹음 권한이 없습니다.\\n')\nsys.exit(2)\n")
        with self.assertRaises(targets.Unavailable) as c:
            targets.listing()
        self.assertIn("권한이 없습니다", str(c.exception))

    def test_an_answer_that_is_not_a_listing_is_not_trusted(self):
        self.fake("print('hello')\n")
        with self.assertRaises(targets.Unavailable):
            targets.listing()

    def test_arguments_for_the_recorder(self):
        self.assertEqual(targets.arguments({"video": "none"}), [])
        self.assertEqual(targets.arguments({"video": "window", "window": 14}), ["--video", "--window", "14"])
        self.assertEqual(targets.arguments({"video": "app", "app": "com.microsoft.teams2"}), ["--video", "--app", "com.microsoft.teams2"])
        self.assertEqual(targets.arguments({"video": "display", "display": 2}), ["--video", "--display", "2"])
        self.assertEqual(targets.arguments({"video": "display"}), ["--video"])   # 모니터를 안 고르면 주 화면
        self.assertEqual(targets.arguments({"video": "none", "audio": "app", "audio_app": "us.zoom.xos"}), ["--audio-app", "us.zoom.xos"])

    def test_arguments_that_do_not_make_sense_are_refused(self):
        for bad in ({"video": "window"}, {"video": "app"}, {"video": "tv"}, {"video": "none", "audio": "app"},
                    {"video": "app", "app": "--out"}, {"video": "none", "audio": "app", "audio_app": "a b"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                targets.arguments(bad)


@unittest.skipUnless(sys.platform == "darwin" and BIN.is_file(), "녹화 실행 파일이 없다 (./install.sh)")
class RecorderListingTest(unittest.TestCase):
    def test_the_sample_listing_has_the_agreed_shape(self):
        done = subprocess.run([str(BIN), "--targets-sample"], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(sorted(data), ["apps", "displays", "flash", "windows"])
        self.assertIs(data["flash"], True)   # 고르는 화면에서 고른 것을 깜빡여 보일 수 있다 (--flash)
        self.assertEqual(sorted(data["windows"][0]), ["app", "bundle", "height", "id", "on_screen", "title", "width"])
        self.assertEqual(sorted(data["apps"][0]), ["bundle", "name"])
        self.assertEqual(sorted(data["displays"][0]), ["height", "id", "main", "width"])
        self.assertIn('"', data["windows"][0]["title"])   # 따옴표가 든 제목도 깨지지 않는다
        targets.recommend(data, targets.rules(None))

    def test_the_real_listing_is_a_listing_or_says_the_permission_is_missing(self):
        done = subprocess.run([str(BIN), "--targets"], capture_output=True, text=True, timeout=30)
        if done.returncode == 0:
            self.assertEqual(sorted(json.loads(done.stdout)), ["apps", "displays", "flash", "windows"])
        else:
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("권한", done.stderr)

    def test_a_target_that_makes_no_sense_is_refused_before_anything_is_recorded(self):
        out = Path(tempfile.mkdtemp()) / "x.mov"
        self.addCleanup(shutil.rmtree, out.parent, True)
        for extra in (["--window", "abc"], ["--window", "1", "--app", "com.example.a"], ["--display", "x"]):
            with self.subTest(extra=extra):
                done = subprocess.run([str(BIN), "--out", str(out), "--video", *extra], capture_output=True, text=True, timeout=20)
                self.assertEqual(done.returncode, 64, done.stdout + done.stderr)
                self.assertFalse(out.exists())


class WindowsTargetsTest(unittest.TestCase):
    """Windows의 녹화 도구: 앱의 자리에 실행 파일 이름을 쓰고, 앱 하나만 담는 길이 없다고 알린다."""

    def test_windows_programs_are_known_by_their_file_name(self):
        rule = targets.rules(None)
        self.assertIn("ms-teams.exe", rule["apps"])
        self.assertIn("zoom.exe", rule["apps"])
        for browser in ("chrome.exe", "msedge.exe", "firefox.exe"):
            self.assertIn(browser, rule["browsers"])

    def test_a_meeting_in_a_windows_browser_is_put_first(self):
        listing = {"displays": [], "apps": [], "per_app": False, "windows": [
            {"id": 1, "title": "메모장", "bundle": "notepad.exe", "app": "메모장", "width": 800, "height": 600, "on_screen": True},
            {"id": 2, "title": "Meet - abc-defg-hij - Chrome", "bundle": "chrome.exe", "app": "Google Chrome", "width": 1280, "height": 720, "on_screen": True}]}
        got = targets.recommend(listing, targets.rules(None))
        self.assertEqual([(w["id"], w["meeting"]) for w in got["windows"]], [(2, True), (1, False)])
        self.assertIs(got["per_app"], False)

    def test_recorders_that_do_not_say_can_record_one_app(self):
        self.assertIs(targets.recommend({"displays": [], "apps": [], "windows": []}, targets.rules(None))["per_app"], True)


class FlashTest(unittest.TestCase):
    """고르는 화면에서 고른 창·앱·모니터를 실제 화면에 잠깐 표시한다. 할 수 있다고 말한 녹화 도구만."""

    def test_only_a_recorder_that_says_so_is_asked_to_flash(self):
        rule = targets.rules(None)
        self.assertIs(targets.recommend({**LISTING, "flash": True}, rule)["flash"], True)
        self.assertIs(targets.recommend(LISTING, rule)["flash"], False)
        self.assertIs(targets.recommend({**LISTING, "flash": "yes"}, rule)["flash"], False)

    def test_what_was_chosen_becomes_what_to_flash(self):
        self.assertEqual(targets.flash_arguments({"video": "window", "window": 14}), ["window", "14"])
        self.assertEqual(targets.flash_arguments({"video": "app", "app": "com.microsoft.teams2"}), ["app", "com.microsoft.teams2"])
        self.assertEqual(targets.flash_arguments({"video": "display", "display": 2}), ["display", "2"])
        self.assertEqual(targets.flash_arguments({"video": "display"}), ["display"])

    def test_a_flash_that_makes_no_sense_is_refused(self):
        for bad in ({}, {"video": "none"}, {"video": "window"}, {"video": "window", "window": -1}, {"video": "window", "window": True},
                    {"video": "app", "app": "--out"}, {"video": "display", "display": "1"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                targets.flash_arguments(bad)


if __name__ == "__main__":
    unittest.main()
