"""화면 언어를 고르는 법(scribe/app/lang.py)과, 서버가 그 언어로 화면을 내주고 고른 것을 적어 두는지."""
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
from app import lang  # noqa: E402
from test_app_recording import RecordingServerCase  # noqa: E402


class PickTest(unittest.TestCase):
    def test_the_names_are_written_in_their_own_language(self):
        self.assertEqual(lang.NAMES, {"ko": "한국어", "en": "English", "ja": "日本語", "zh": "中文"})

    def test_what_was_saved_comes_before_the_system_language(self):
        self.assertEqual(lang.pick("ja", "en-US,en;q=0.9"), "ja")

    def test_without_a_saved_choice_the_system_language_is_used(self):
        for header, want in (("ko-KR,ko;q=0.9,en-US;q=0.8", "ko"), ("ja", "ja"), ("en-GB,en;q=0.9", "en"),
                             ("zh-CN,zh;q=0.9", "zh"), ("zh-TW", "zh"), ("ZH-hans-cn", "zh")):
            with self.subTest(header=header):
                self.assertEqual(lang.pick("", header), want)

    def test_the_order_of_preference_is_followed_not_the_order_written(self):
        self.assertEqual(lang.pick("", "de;q=1.0, ko;q=0.4, ja;q=0.8"), "ja")
        self.assertEqual(lang.pick("", "fr-FR, ko;q=0.5"), "ko")   # 처음 것이 없는 언어면 다음 것
        self.assertEqual(lang.pick("", "ja;q=0, ko;q=0.1"), "ko")  # q=0은 받지 않겠다는 뜻이다

    def test_a_language_that_is_not_offered_gets_english(self):
        for header in ("de-DE,de;q=0.9", "*", "garbage;;q=x, ,"):
            with self.subTest(header=header):
                self.assertEqual(lang.pick("", header), "en")

    def test_a_request_that_names_no_language_gets_korean(self):
        # 브라우저와 앱 창은 언제나 언어를 말한다. 말하지 않는 것은 스크립트이고, 그쪽에는 코드에 적힌 글 그대로 준다
        for header in ("", None, "   "):
            with self.subTest(header=header):
                self.assertEqual(lang.pick("", header), "ko")
        self.assertEqual(lang.pick("ja", None), "ja")

    def test_a_saved_value_that_is_not_a_language_is_ignored(self):
        self.assertEqual(lang.pick("xx", "ja"), "ja")
        self.assertEqual(lang.pick(None, "ja"), "ja")

    def test_the_page_gets_the_tag_browsers_know(self):
        self.assertEqual([lang.tag(code) for code in lang.NAMES], ["ko", "en", "ja", "zh-Hans"])


class LanguageServerTest(RecordingServerCase):
    def page(self, accept=None):
        status, _, body = self.request("GET", "/", headers={"Accept-Language": accept} if accept else None)
        self.assertEqual(status, 200)
        return body.decode("utf-8")

    def machine(self):
        with open(home.machine_config_path(), "rb") as f:
            return tomllib.load(f)

    def test_the_page_opens_in_the_system_language(self):
        ja = self.page("ja-JP,ja;q=0.9,en;q=0.8")
        self.assertIn('<html lang="ja">', ja)
        self.assertLess(ja.index('src="/static/text.ko.js"'), ja.index('src="/static/text.ja.js"'))   # 바탕 위에 덮는다
        self.assertLess(ja.index('src="/static/text.ja.js"'), ja.index('src="/static/app.js"'))
        zh = self.page("zh-CN")
        self.assertIn('<html lang="zh-Hans">', zh)
        self.assertIn('src="/static/text.zh.js"', zh)

    def test_korean_needs_only_the_base_text(self):
        ko = self.page("ko-KR,ko;q=0.9")
        self.assertIn('<html lang="ko">', ko)
        self.assertEqual(ko.count('src="/static/text.'), 1)

    def test_the_choice_is_saved_for_this_pc_and_wins_from_then_on(self):
        self.assertEqual(self.json("GET", "/api/options", headers={"Accept-Language": "ja"})[1]["language"], "ja")
        status, got = self.post("/api/settings", {"language": "en"})
        self.assertEqual((status, got["language"]), (200, "en"))
        self.assertEqual(self.machine()["app"]["language"], "en")
        self.assertIn('<html lang="en">', self.page("ja"))
        self.assertEqual(self.json("GET", "/api/options", headers={"Accept-Language": "ja"})[1]["language"], "en")

    def test_the_options_list_the_languages_by_their_own_names(self):
        self.assertEqual(self.json("GET", "/api/options")[1]["languages"], [["ko", "한국어"], ["en", "English"], ["ja", "日本語"], ["zh", "中文"]])

    def test_the_options_tell_the_program_version_for_the_corner_of_the_screen(self):
        version = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(self.json("GET", "/api/options")[1]["version"], version)

    def test_the_options_tell_who_made_it_and_where_the_official_page_is(self):
        import about

        self.assertEqual(self.json("GET", "/api/options")[1]["about"],
                         {"copyright": "© 2026 Jihun-s", "home": about.HOME, "license": about.HOME + "/blob/main/LICENSE"})

    def test_a_language_that_is_not_offered_is_refused_and_nothing_is_written(self):
        self.assertEqual(self.post("/api/settings", {"language": "de"})[0], 409)
        self.assertFalse(home.machine_config_path().exists())

    def test_saving_the_language_leaves_the_other_settings_alone(self):
        self.post("/api/settings", {"stop_ollama": "no"})
        self.post("/api/settings", {"language": "zh"})
        self.assertEqual(self.machine()["app"], {"stop_ollama": "no", "language": "zh"})

    def test_the_language_files_are_served(self):
        for code in lang.NAMES:
            with self.subTest(lang=code):
                self.assertEqual(self.request("GET", f"/static/text.{code}.js")[0], 200)


if __name__ == "__main__":
    unittest.main()
