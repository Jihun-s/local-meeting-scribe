"""새 버전이 나왔는지 알리는 것(scribe/app/update.py)과 환경 라벨. 밖으로 묻지 않는다: 묻는 함수를 바꿔 끼운다."""
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import about  # noqa: E402
import home  # noqa: E402
from app import update  # noqa: E402
from test_app_recording import RecordingServerCase  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "scribe" / "app" / "static"


class VersionTest(unittest.TestCase):
    def test_the_version_is_read_from_where_the_latest_address_leads(self):
        self.assertEqual(update.from_address("https://github.com/someone/thing/releases/tag/v0.4.9"), "0.4.9")
        self.assertEqual(update.from_address("https://github.com/someone/thing/releases/tag/v1.2"), "1.2")

    def test_an_address_that_is_not_a_release_gives_nothing(self):
        for url in (None, "", "https://github.com/someone/thing/releases", "https://github.com/login", "https://github.com/a/b/releases/tag/vnext"):
            with self.subTest(url=url):
                self.assertIsNone(update.from_address(url))

    def test_versions_are_compared_as_numbers(self):
        self.assertTrue(update.newer("0.4.10", "0.4.9"))
        self.assertTrue(update.newer("0.5", "0.4.9"))
        self.assertFalse(update.newer("0.4.8", "0.4.8"))
        self.assertFalse(update.newer("0.4.7", "0.4.8"))

    def test_a_value_that_cannot_be_read_is_not_a_new_version(self):
        for latest, current in ((None, "0.4.8"), ("", "0.4.8"), ("next", "0.4.8"), ("0.4.9", "?")):
            with self.subTest(latest=latest, current=current):
                self.assertFalse(update.newer(latest, current))


class CheckerTest(unittest.TestCase):
    def setUp(self):
        self.now, self.asked, self.answer = 1000.0, 0, "https://github.com/a/b/releases/tag/v9.9.9"
        self.checker = update.Checker(fetch=self.fetch, clock=lambda: self.now)

    def fetch(self):
        self.asked += 1
        return self.answer

    def test_an_answer_is_remembered_for_hours(self):
        self.assertEqual(self.checker.latest(), "9.9.9")
        self.now += update.FRESH - 1
        self.assertEqual(self.checker.latest(), "9.9.9")
        self.assertEqual(self.asked, 1)
        self.now += 2
        self.checker.latest()
        self.assertEqual(self.asked, 2)

    def test_a_failure_is_asked_again_sooner_but_not_at_once(self):
        self.answer = None
        self.assertIsNone(self.checker.latest())
        self.assertIsNone(self.checker.latest())
        self.assertEqual(self.asked, 1)
        self.now += update.RETRY + 1
        self.answer = "https://github.com/a/b/releases/tag/v9.9.9"
        self.assertEqual(self.checker.latest(), "9.9.9")
        self.assertEqual(self.asked, 2)

    def test_a_fetch_that_breaks_is_a_failure_not_a_crash(self):
        def broken():
            raise OSError("no network")
        self.assertIsNone(update.Checker(fetch=broken, clock=lambda: 0.0).latest())


class UpdateServerTest(RecordingServerCase):
    def setUp(self):
        super().setUp()
        self.asked = 0
        self.answer = "https://github.com/a/b/releases/tag/v99.0.0"

        def fetch():
            self.asked += 1
            return self.answer
        self.app.update = update.Checker(fetch=fetch)

    def machine(self):
        with open(home.machine_config_path(), "rb") as f:
            return tomllib.load(f)

    def test_the_page_is_told_when_a_newer_version_is_out(self):
        status, got = self.json("GET", "/api/update")
        self.assertEqual(status, 200)
        self.assertEqual(got, {"enabled": True, "current": about.version(), "latest": "99.0.0", "newer": True, "page": about.RELEASES + "/latest"})

    def test_the_same_or_an_older_version_is_not_news(self):
        self.answer = "https://github.com/a/b/releases/tag/v0.0.1"
        got = self.json("GET", "/api/update")[1]
        self.assertEqual((got["latest"], got["newer"]), ("0.0.1", False))

    def test_no_answer_is_not_an_error(self):
        self.answer = None
        status, got = self.json("GET", "/api/update")
        self.assertEqual((status, got["latest"], got["newer"]), (200, None, False))

    def test_it_is_on_until_turned_off_and_then_nothing_is_asked(self):
        self.assertTrue(self.json("GET", "/api/options")[1]["app"]["check_updates"])
        status, got = self.post("/api/settings", {"check_updates": False})
        self.assertEqual(status, 200)
        self.assertFalse(got["app"]["check_updates"])
        self.assertFalse(self.machine()["app"]["check_updates"])
        got = self.json("GET", "/api/update")[1]
        self.assertEqual((got["enabled"], got["newer"], got["latest"]), (False, False, None))
        self.assertEqual(self.asked, 0)

    def test_the_other_settings_are_kept_when_only_this_one_is_sent(self):
        self.post("/api/settings", {"stop_ollama": "no"})
        self.post("/api/settings", {"check_updates": False})
        self.assertEqual(self.machine()["app"]["stop_ollama"], "no")

    def test_the_switch_must_be_true_or_false(self):
        import json
        status = self.request("POST", "/api/settings", headers=self.origin(), body=json.dumps({"check_updates": "no"}).encode("utf-8"))[0]
        self.assertEqual(status, 400)


class LabelServerTest(RecordingServerCase):
    def label(self):
        return self.json("GET", "/api/options")[1]["label"]

    def test_there_is_no_label_unless_one_is_written(self):
        self.assertEqual(self.label(), "")

    def test_a_label_written_in_the_settings_file_is_shown(self):
        home.write_table("app", {"label": "TEST"})
        self.assertEqual(self.label(), "TEST")

    def test_a_long_label_is_cut_short(self):
        home.write_table("app", {"label": "  a very long label for a tiny badge  "})
        self.assertEqual(self.label(), "a very long ")


class PageTest(unittest.TestCase):
    def test_the_page_asks_and_draws_both(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for piece in ('api("/api/update")', "side-update", "update-dot", "bar-update", "env-badge", "T.setup.updateNew"):
            with self.subTest(piece=piece):
                self.assertIn(piece, js)

    def test_the_notice_is_one_small_button_not_a_card(self):
        """카드는 회의 목록의 자리를 가져갔다: 버전 줄 끝의 동그란 버튼 하나로 알린다"""
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.update-dot \{[^}]*border-radius: 50%")
        self.assertNotRegex(css, r"\.side-update \{[^}]*display: grid")
        for code in ("ko", "en", "ja", "zh"):
            self.assertNotIn("updateKeep", (STATIC / f"text.{code}.js").read_text(encoding="utf-8"), code)

    def test_a_wide_but_low_window_shows_the_button_at_the_top_too(self):
        """넓고 낮은 창은 옆 칸 전체가 굴러 버전 줄이 맨 아래로 간다(위 줄은 좁은 창에만 있다): 이름 옆에도 버튼을 둔다"""
        self.assertIn("brand-update", (STATIC / "app.js").read_text(encoding="utf-8"))
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"#brand-update \{[^}]*display: none")
        self.assertRegex(css, r"@media \(min-width: 860px\) and \(max-height: 640px\) \{ #brand-update \{[^}]*display: inline-flex")

    def test_the_settings_screen_has_the_switch(self):
        js = (STATIC / "record.js").read_text(encoding="utf-8")
        self.assertIn("pref-updates", js)
        self.assertIn("check_updates", js)


if __name__ == "__main__":
    unittest.main()
