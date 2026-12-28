import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import terms  # noqa: E402
from terms import Term  # noqa: E402


def chars(s):
    """글자 하나를 토큰 하나로 세는 가짜 토크나이저"""
    return list(s)


class ParseTest(unittest.TestCase):
    def test_old_format_one_term_per_line(self):
        got = terms.parse("# 머리 주석\n\nPostgreSQL\nステージング  \n")
        self.assertEqual([t.canonical for t in got], ["PostgreSQL", "ステージング"])
        self.assertEqual(got[0].aliases, [])

    def test_bom_is_ignored(self):
        self.assertEqual(terms.parse("﻿PostgreSQL\n")[0].canonical, "PostgreSQL")

    def test_aliases_after_equals_with_both_commas(self):
        got = terms.parse("Kubernetes = クバネティス, クーベネティス、k8s\n")
        self.assertEqual(got[0].canonical, "Kubernetes")
        self.assertEqual(got[0].aliases, ["クバネティス", "クーベネティス", "k8s"])

    def test_trailing_comment_becomes_the_note(self):
        got = terms.parse("Kubernetes = クバネティス   # 컨테이너 관리 도구\n")
        self.assertEqual(got[0].aliases, ["クバネティス"])
        self.assertEqual(got[0].note, "컨테이너 관리 도구")

    def test_hash_inside_a_term_is_not_a_comment(self):
        got = terms.parse("C#\nF#=エフシャープ\nC++ # 언어\n")
        self.assertEqual([t.canonical for t in got], ["C#", "F#", "C++"])
        self.assertEqual(got[1].aliases, ["エフシャープ"])
        self.assertEqual(got[2].note, "언어")

    def test_indented_comment_line_is_skipped(self):
        self.assertEqual(terms.parse("   # 주석만\n"), [])

    def test_same_canonical_on_two_lines_is_merged_in_first_position(self):
        got = terms.parse("Kubernetes = クバ\nPostgreSQL\nKubernetes = クーベ\n")
        self.assertEqual([t.canonical for t in got], ["Kubernetes", "PostgreSQL"])
        self.assertEqual(got[0].aliases, ["クバ", "クーベ"])

    def test_alias_equal_to_canonical_and_empty_aliases_are_dropped(self):
        got = terms.parse("Kubernetes = Kubernetes, , クバ\n")
        self.assertEqual(got[0].aliases, ["クバ"])

    def test_line_without_canonical_is_skipped(self):
        self.assertEqual(terms.parse("= クバ\n"), [])


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, True)
        (self.data / "terms").mkdir()
        (self.data / "terms" / "proj.txt").write_text("PostgreSQL\n", encoding="utf-8")

    def test_name_reads_the_file_in_the_data_folder(self):
        got = terms.load("proj", self.data)
        self.assertEqual([t.canonical for t in got.terms], ["PostgreSQL"])
        self.assertEqual(got.file, self.data / "terms" / "proj.txt")

    def test_file_path(self):
        other = self.data / "other.txt"
        other.write_text("ステージング\n", encoding="utf-8")
        got = terms.load(str(other), self.data)
        self.assertEqual([t.canonical for t in got.terms], ["ステージング"])
        self.assertEqual(got.file, other)

    def test_comma_list(self):
        got = terms.load("PostgreSQL, ステージング", self.data)
        self.assertEqual([t.canonical for t in got.terms], ["PostgreSQL", "ステージング"])
        self.assertIsNone(got.file)
        self.assertIsNone(got.looked)

    def test_missing_name_becomes_one_term_and_reports_where_it_looked(self):
        got = terms.load("nothere", self.data)
        self.assertEqual([t.canonical for t in got.terms], ["nothere"])
        self.assertIsNone(got.file)
        self.assertEqual(got.looked, self.data / "terms" / "nothere.txt")

    def test_comma_list_items_may_carry_aliases(self):
        got = terms.load("渡邊=渡辺,リリース", self.data)
        self.assertEqual(got.terms[0].aliases, ["渡辺"])
        self.assertEqual(got.terms[1].canonical, "リリース")

    def test_single_inline_term_with_alias_is_not_treated_as_a_missing_name(self):
        got = terms.load("渡邊=渡辺", self.data)
        self.assertEqual(got.terms[0].aliases, ["渡辺"])
        self.assertIsNone(got.looked)

    def test_missing_file_path_is_an_error_not_a_term(self):
        with self.assertRaises(FileNotFoundError):
            terms.load(str(self.data / "typo.txt"), self.data)


class HintTest(unittest.TestCase):
    T = [Term("A"), Term("BB"), Term("CCC")]  # " A、BB、CCC" = 9글자

    def test_all_terms_fit(self):
        tokens, used = terms.hint(self.T, chars, limit=9)
        self.assertEqual("".join(tokens), " A、BB、CCC")
        self.assertEqual(used, 3)

    def test_cut_at_a_term_boundary(self):
        tokens, used = terms.hint(self.T, chars, limit=8)
        self.assertEqual("".join(tokens), " A、BB")
        self.assertEqual(used, 2)

    def test_nothing_fits(self):
        self.assertEqual(terms.hint(self.T, chars, limit=1), ([], 0))

    def test_only_canonical_forms_go_in(self):
        tokens, _ = terms.hint([Term("A", ["zzz"], "설명")], chars, limit=50)
        self.assertEqual("".join(tokens), " A")


class ReplacerTest(unittest.TestCase):
    def test_alias_becomes_canonical_and_is_counted(self):
        r = terms.Replacer([Term("Kubernetes", ["クバネティス"])])
        self.assertEqual(r("クバネティスとクバネティス"), "KubernetesとKubernetes")
        self.assertEqual(r.summary(), ["クバネティス→Kubernetes 2곳"])

    def test_longest_alias_first(self):
        r = terms.Replacer([Term("甲", ["あい"]), Term("乙", ["あいう"])])
        self.assertEqual(r("あいう"), "乙")

    def test_ascii_alias_only_at_word_boundaries(self):
        r = terms.Replacer([Term("Kubernetes", ["k8s"])])
        self.assertEqual(r("k8sを使う xk8sy k8s"), "Kubernetesを使う xk8sy Kubernetes")

    def test_alias_inside_its_canonical_is_left_alone(self):
        r = terms.Replacer([Term("ステージング環境", ["ステージング"])])
        self.assertEqual(r("ステージング環境とステージング"), "ステージング環境とステージング環境")
        self.assertEqual(r.summary(), ["ステージング→ステージング環境 1곳"])

    def test_replaced_text_is_not_replaced_again(self):
        r = terms.Replacer([Term("A社", ["B社"]), Term("B社", ["C社"])])
        self.assertEqual(r("C社"), "B社")

    def test_canonical_of_another_term_is_never_changed(self):
        r = terms.Replacer([Term("A社", ["B社"]), Term("B社", ["C社"])])
        self.assertEqual(r("B社"), "B社")

    def test_no_aliases_means_inactive_and_unchanged(self):
        r = terms.Replacer([Term("PostgreSQL")])
        self.assertFalse(r.active)
        self.assertEqual(r("PostgreSQL と postgresql"), "PostgreSQL と postgresql")
        self.assertEqual(r.summary(), [])


class ApplyToLinesTest(unittest.TestCase):
    def setUp(self):
        self.r = terms.Replacer([Term("十二", ["12"]), Term("Kubernetes", ["クバ"])])

    def test_txt_timestamp_prefix_is_kept(self):
        self.assertEqual(terms.apply_to_lines("[00:12:12] 12時にクバ\n", self.r), "[00:12:12] 十二時にKubernetes\n")

    def test_srt_index_and_timing_lines_are_kept(self):
        srt = "12\n00:00:12,000 --> 00:00:14,000\n12時\n\n"
        self.assertEqual(terms.apply_to_lines(srt, self.r), "12\n00:00:12,000 --> 00:00:14,000\n十二時\n\n")

    def test_header_lines_are_kept(self):
        text = "# Speaker separation (estimated) — speakers: 2 / source: クバ.mp4\n\n[00:00:05] Speaker A: クバ\n"
        self.assertEqual(
            terms.apply_to_lines(text, self.r),
            "# Speaker separation (estimated) — speakers: 2 / source: クバ.mp4\n\n[00:00:05] Speaker A: Kubernetes\n",
        )


class CheckTest(unittest.TestCase):
    def test_clean_list_has_no_problems(self):
        self.assertEqual(terms.check([Term("Kubernetes", ["クバネティス"]), Term("PostgreSQL")]), [])

    def test_alias_shared_by_two_terms(self):
        got = terms.check([Term("甲", ["あい"]), Term("乙", ["あい"])])
        self.assertEqual(len(got), 1)
        self.assertIn("あい", got[0])

    def test_alias_equal_to_another_canonical(self):
        got = terms.check([Term("A社", ["B社"]), Term("B社")])
        self.assertEqual(len(got), 1)
        self.assertIn("B社", got[0])

    def test_one_character_alias(self):
        got = terms.check([Term("甲", ["あ"])])
        self.assertEqual(len(got), 1)
        self.assertIn("あ", got[0])


if __name__ == "__main__":
    unittest.main()
