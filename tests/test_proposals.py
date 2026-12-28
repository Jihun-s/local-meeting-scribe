import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import minutes  # noqa: E402
import proposals  # noqa: E402
import terms  # noqa: E402
import words  # noqa: E402
from minutes import Line  # noqa: E402

LINES = [
    Line(5, "A", "クバネティスの設定はステージングで確認します"),
    Line(65, "B", "ステージングは金曜まで クバネティスも同じ"),
    Line(130, "A", "本番はドッカーなしで"),
]


def notes(**kw):
    base = {"topics": [], "decisions": [], "actions": [], "open": [], "term_fixes": [], "new_terms": []}
    base.update(kw)
    return minutes.parse_notes(json.dumps(base, ensure_ascii=False), LINES)


FIX = {"t": "00:00:05", "seen": "クバネティス", "should_be": "Kubernetes", "why": ""}


class BuildTest(unittest.TestCase):
    def test_counts_and_first_time_come_from_the_transcript(self):
        (p,) = proposals.build(notes(term_fixes=[FIX]), LINES, [], set())
        self.assertEqual((p.canonical, p.alias, p.count, p.first), ("Kubernetes", "クバネティス", 2, "00:00:05"))
        self.assertIn("クバネティス", p.example)

    def test_new_term_needs_to_appear_twice(self):
        got = proposals.build(notes(new_terms=["ステージング", "本番"]), LINES, [], set())
        self.assertEqual([(p.canonical, p.alias, p.count) for p in got], [("ステージング", None, 2)])

    def test_what_the_master_already_has_is_not_proposed(self):
        master = terms.parse("Kubernetes = クバネティス\nステージング\n")
        self.assertEqual(proposals.build(notes(term_fixes=[FIX], new_terms=["ステージング"]), LINES, master, set()), [])

    def test_a_correct_term_of_the_master_is_never_proposed_as_a_wrong_spelling(self):
        master = terms.parse("クバネティス\n")
        self.assertEqual(proposals.build(notes(term_fixes=[FIX]), LINES, master, set()), [])

    def test_rejected_proposals_do_not_come_back(self):
        rejected = proposals.rejected_pairs("Kubernetes = クバネティス\nステージング\n")
        self.assertEqual(proposals.build(notes(term_fixes=[FIX], new_terms=["ステージング"]), LINES, [], rejected), [])

    def test_a_wrong_spelling_is_not_also_proposed_as_a_new_term(self):
        got = proposals.build(notes(term_fixes=[FIX], new_terms=["クバネティス"]), LINES, [], set())
        self.assertEqual([p.alias for p in got], ["クバネティス"])


class FileTest(unittest.TestCase):
    def setUp(self):
        self.props = proposals.build(notes(term_fixes=[FIX], new_terms=["ステージング"]), LINES, [], set())
        self.text = proposals.render(self.props, "회의.mp4", "proj")

    def test_rendered_file_is_in_the_master_format_with_evidence(self):
        self.assertIn("Kubernetes = クバネティス", self.text)
        self.assertIn("2 times", self.text)
        self.assertIn("[00:00:05]", self.text)
        self.assertIn(f"{words.tool('scribe')} terms accept --terms proj", self.text)   # Mac은 scribe.sh, Windows는 scribe.cmd
        parsed = terms.parse(self.text)
        self.assertEqual([(t.canonical, t.aliases) for t in parsed], [("Kubernetes", ["クバネティス"]), ("ステージング", [])])

    def test_lines_marked_with_a_dash_are_rejected(self):
        edited = self.text.replace("ステージング ", "- ステージング ", 1)
        accepted, rejected = proposals.parse(edited)
        self.assertEqual([(t.canonical, t.aliases, t.note) for t in accepted], [("Kubernetes", ["クバネティス"], "")])
        self.assertEqual([t.canonical for t in rejected], ["ステージング"])

    def test_no_proposals_still_gives_a_readable_file(self):
        self.assertIn("(no suggestions)", proposals.render([], "회의.mp4", "proj"))


class MergeTest(unittest.TestCase):
    MASTER = "# 프로젝트 용어\nKubernetes = クーベ   # 컨테이너\nC#\n"

    def merge(self, accepted_text):
        return proposals.merge_into_master(self.MASTER, terms.parse(accepted_text))

    def test_alias_is_added_to_the_existing_line_and_the_rest_is_kept(self):
        text, new_terms, new_aliases = self.merge("Kubernetes = クバネティス\n")
        self.assertEqual(text, "# 프로젝트 용어\nKubernetes = クーベ, クバネティス   # 컨테이너\nC#\n")
        self.assertEqual((new_terms, new_aliases), (0, 1))

    def test_new_term_goes_to_the_end(self):
        text, new_terms, new_aliases = self.merge("ステージング\nDocker = ドッカー\n")
        self.assertTrue(text.endswith("C#\nステージング\nDocker = ドッカー\n"))
        self.assertEqual((new_terms, new_aliases), (2, 1))

    def test_nothing_changes_when_everything_is_already_there(self):
        text, new_terms, new_aliases = self.merge("Kubernetes = クーベ\nC#\n")
        self.assertEqual((text, new_terms, new_aliases), (self.MASTER, 0, 0))

    def test_master_without_final_newline(self):
        text, _, _ = proposals.merge_into_master("A", terms.parse("B\n"))
        self.assertEqual(text, "A\nB\n")

    def test_rejected_list_grows_without_duplicates(self):
        once = proposals.append_rejected("", terms.parse("Kubernetes = クバネティス\nステージング\n"))
        twice = proposals.append_rejected(once, terms.parse("ステージング\nDocker = ドッカー\n"))
        self.assertEqual(proposals.rejected_pairs(twice),
                         {("Kubernetes", "クバネティス"), ("ステージング", None), ("Docker", "ドッカー")})
        self.assertEqual(twice.count("ステージング"), 1)


if __name__ == "__main__":
    unittest.main()
