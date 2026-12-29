"""서버가 만든 글(거절 사유, 안내)을 화면 언어로 옮기기: scribe/app/said.py 와 언어별 표 said_<언어>.py.
"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import said_lines  # noqa: E402
from app import lang, said  # noqa: E402
from test_app_recording import RecordingServerCase  # noqa: E402

HANGUL = re.compile(r"[가-힣]")
FAKE = {
    "없는 주소입니다.": "No such address.",
    "알 수 없는 작업입니다: {}": "Unknown job: {0}",
    "{} 값을 읽지 못했습니다.": "Could not read the value of {0}.",
    "{}에 {}가 없습니다.": "There is no {1} in {0}.",
    "옮기지 않았습니다: {}": "Not moved: {0}",
    "옮기지 않았습니다: {} 외 {}개": "Not moved: {0} and {1} more",
    "{} 이어서 하지 못했습니다: {}": "{0} Could not go on: {1}",
    "녹화가 멈췄습니다 (신호 {}).": "The recording stopped (signal {0}).",
    "그때까지의 녹화는 남아 있습니다.": "What was recorded until then is kept.",
    "서버: 다른 창에서 띄웁니다": "Server: start it in another window",
    "({})": "({0})",
}


class TellTest(unittest.TestCase):
    def setUp(self):
        said.forget()
        patch = mock.patch.object(said, "table", side_effect=lambda code: FAKE if code == "xx" else {})
        patch.start()
        self.addCleanup(said.forget)
        self.addCleanup(patch.stop)

    def test_a_line_that_is_in_the_table_is_told_in_that_language(self):
        self.assertEqual(said.tell("없는 주소입니다.", "xx"), "No such address.")

    def test_values_are_carried_over_and_may_change_places(self):
        self.assertEqual(said.tell("알 수 없는 작업입니다: 춤", "xx"), "Unknown job: 춤")
        self.assertEqual(said.tell("model 값을 읽지 못했습니다.", "xx"), "Could not read the value of model.")
        self.assertEqual(said.tell("설정에 model가 없습니다.", "xx"), "There is no model in 설정.")

    def test_an_empty_value_still_fits(self):
        self.assertEqual(said.tell("알 수 없는 작업입니다: ", "xx"), "Unknown job: ")

    def test_the_line_with_more_fixed_words_wins(self):
        self.assertEqual(said.tell("옮기지 않았습니다: a.txt, b.txt 외 3개", "xx"), "Not moved: a.txt, b.txt and 3 more")
        self.assertEqual(said.tell("옮기지 않았습니다: a.txt", "xx"), "Not moved: a.txt")

    def test_a_value_that_is_itself_a_message_is_told_too(self):
        self.assertEqual(said.tell("없는 주소입니다. 이어서 하지 못했습니다: 알 수 없는 작업입니다: 춤", "xx"),
                         "No such address. Could not go on: Unknown job: 춤")

    def test_each_line_is_told_on_its_own_and_keeps_its_indent(self):
        self.assertEqual(said.tell("exit 1: boom\n  서버: 다른 창에서 띄웁니다\n없는 주소입니다.", "xx"),
                         "exit 1: boom\n  Server: start it in another window\nNo such address.")

    def test_sentences_glued_together_are_told_one_by_one(self):
        self.assertEqual(said.tell("녹화가 멈췄습니다 (신호 9). 그때까지의 녹화는 남아 있습니다.", "xx"),
                         "The recording stopped (signal 9). What was recorded until then is kept.")

    def test_what_is_not_in_the_table_stays_as_it_was(self):
        self.assertEqual(said.tell("처음 보는 글입니다.", "xx"), "처음 보는 글입니다.")
        self.assertEqual(said.tell("처음 보는 글입니다. 없는 주소입니다.", "xx"), "처음 보는 글입니다. No such address.")

    def test_korean_and_text_without_korean_are_left_alone(self):
        self.assertEqual(said.tell("없는 주소입니다.", lang.BASE), "없는 주소입니다.")
        self.assertEqual(said.tell("Not logged in · Please run /login", "xx"), "Not logged in · Please run /login")
        self.assertEqual(said.tell("", "xx"), "")
        self.assertEqual(said.tell("없는 주소입니다.", "nolang"), "없는 주소입니다.")   # 표가 없는 언어


class ThroughTest(unittest.TestCase):
    def setUp(self):
        said.forget()
        patch = mock.patch.object(said, "table", side_effect=lambda code: FAKE if code == "xx" else {})
        patch.start()
        self.addCleanup(said.forget)
        self.addCleanup(patch.stop)

    def test_only_the_places_for_server_text_are_told(self):
        data = {"error": "없는 주소입니다.", "name": "없는 주소입니다.", "lines": ["없는 주소입니다."],
                "last": {"ok": False, "message": "알 수 없는 작업입니다: 춤", "file": "없는 주소입니다."},
                "problems": ["없는 주소입니다.", "그대로"], "items": [{"error": None}, {"error": "없는 주소입니다."}]}
        self.assertEqual(said.through(data, "xx"),
                         {"error": "No such address.", "name": "없는 주소입니다.", "lines": ["없는 주소입니다."],
                          "last": {"ok": False, "message": "Unknown job: 춤", "file": "없는 주소입니다."},
                          "problems": ["No such address.", "그대로"], "items": [{"error": None}, {"error": "No such address."}]})

    def test_what_was_given_is_not_changed(self):
        data = {"error": "없는 주소입니다.", "last": {"message": "없는 주소입니다."}}
        said.through(data, "xx")
        self.assertEqual(data, {"error": "없는 주소입니다.", "last": {"message": "없는 주소입니다."}})

    def test_a_reply_is_looked_into_only_when_it_may_hold_server_text(self):
        self.assertTrue(said.might('{"error": "없는 주소입니다."}'))
        self.assertTrue(said.might('{"last": {"message": "끝"}}'))
        self.assertFalse(said.might('{"error": "not found"}'))
        self.assertFalse(said.might('{"name": "회의", "lines": ["안녕하세요"]}'))


class TableTest(unittest.TestCase):
    """코드가 화면에 보내는 한국어 글이 언어마다 표에 있다 (새 글을 더하면 여기서 걸린다)"""

    def test_the_text_is_collected_from_the_code(self):
        found = said_lines.found()
        self.assertIn("없는 주소입니다.", found)
        self.assertIn("없는 용어 마스터입니다: {}", found)
        self.assertIn("서버: ollama serve   (다른 터미널에서 계속 실행해 둡니다)", found)   # 여러 줄짜리 글은 줄마다
        self.assertIn("이 회의에 화자{}는 없습니다. 있는 화자: {}", found)             # 명령줄과 같이 쓰는 모듈의 글
        self.assertNotIn("[녹화 중]", found)                                          # 화면에 보내는 글이 아닌 것
        self.assertGreater(len(found), 120)

    def test_every_language_has_every_line(self):
        for code in lang.NAMES:
            if code != lang.BASE:
                with self.subTest(lang=code):
                    self.assertEqual(said_lines.problems(code), [])

    def test_korean_has_no_table(self):
        self.assertEqual(said.table(lang.BASE), {})


class SaidServerTest(RecordingServerCase):
    def post(self, path, data, **headers):
        import json
        status, _, body = self.request("POST", path, headers={**self.origin(), **headers}, body=json.dumps(data).encode("utf-8"))
        return status, json.loads(body)

    def test_a_refusal_is_told_in_the_screen_language(self):
        self.assertEqual(self.post("/api/settings", {"language": "de"}), (409, {"error": "선택할 수 없는 언어입니다: de"}))
        for code in ("en", "ja", "zh"):
            with self.subTest(lang=code):
                status, got = self.post("/api/settings", {"language": "de"}, **{"Accept-Language": code})
                self.assertEqual(status, 409)
                self.assertEqual(got["error"], said.tell("선택할 수 없는 언어입니다: de", code))
                self.assertFalse(HANGUL.search(got["error"]), got["error"])
                self.assertIn("de", got["error"])

    def test_the_saved_language_wins_for_messages_too(self):
        self.assertEqual(self.post("/api/settings", {"language": "en"})[0], 200)
        status, got = self.post("/api/settings", {"language": "de"}, **{"Accept-Language": "ja"})
        self.assertEqual((status, got["error"]), (409, said.tell("선택할 수 없는 언어입니다: de", "en")))

    def test_plain_refusals_are_told_too(self):
        status, _, body = self.request("GET", "/api/no-such-thing", headers={"Accept-Language": "en"})
        self.assertEqual((status, body.decode("utf-8")), (404, said.tell("없는 주소입니다.", "en")))
        self.assertFalse(HANGUL.search(body.decode("utf-8")))
        status, _, body = self.request("GET", "/api/no-such-thing", headers={"Accept-Language": "ko"})
        self.assertEqual((status, body.decode("utf-8")), (404, "없는 주소입니다."))

    def test_what_the_user_wrote_is_never_touched(self):
        # 회의 이름이 서버의 글과 글자까지 같아도, 이름은 이름이다
        self.assertEqual(said.through({"meetings": [{"name": "없는 주소입니다."}]}, "en"), {"meetings": [{"name": "없는 주소입니다."}]})


if __name__ == "__main__":
    unittest.main()
