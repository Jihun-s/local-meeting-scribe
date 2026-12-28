"""좁은 창의 배치: 어긋나면 화면이 반만 바뀌는 것들을 글로 견준다.

실제로 어떻게 놓이는지는 tests/test_shell_win.py가 진짜 창을 줄여서 본다.
"""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "scribe" / "app" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class NarrowTest(unittest.TestCase):
    def test_the_style_and_the_script_change_at_the_same_width(self):
        """CSS만 바뀌면 구르는 칸을 잘못 짚고, JS만 바뀌면 서랍이 열린 채 남는다"""
        script = re.search(r'const narrow = window\.matchMedia\("\(max-width: (\d+)px\)"\)', read("app.js"))
        self.assertIsNotNone(script)
        widths = {int(w) for w in re.findall(r"@media \(max-width: (\d+)px\)", read("app.css"))}
        self.assertEqual(max(widths), int(script[1]))   # 더 좁은 구간은 그 안에서 간격만 줄인다

    def test_the_page_has_the_bar_and_the_drawer(self):
        page = read("index.html")
        for part in ("bar", "bar-menu", "bar-rec", "bar-note", "shade", "side", "side-close", "main"):
            self.assertEqual(page.count(f'id="{part}"'), 1, part)
        self.assertIn('aria-controls="side"', page)

    def test_the_list_never_sits_on_top_of_the_meeting(self):
        """전에는 좁으면 왼쪽 칸이 본문 위로 올라와 높이의 반을 차지했다"""
        self.assertNotRegex(read("app.css"), r"#side \{[^}]*max-height")

    def test_no_text_says_that_the_list_is_on_the_left(self):
        """좁은 창에서는 왼쪽에 목록이 없다"""
        for code, words in {"ko": "왼쪽", "en": "on the left", "ja": "左の", "zh": "左侧"}.items():
            self.assertNotIn(words, read(f"text.{code}.js"), code)


if __name__ == "__main__":
    unittest.main()
