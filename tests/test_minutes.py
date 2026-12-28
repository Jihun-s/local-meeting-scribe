import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import minutes  # noqa: E402
from minutes import Line  # noqa: E402

PLAIN = """[00:00:05] おはようございます
[00:00:09] 今日はリリースの件です
[00:01:10] 渡辺です よろしくお願いします
"""

SPEAKERS = """# Speaker separation (estimated) — speakers: 2 / source: 회의.mp4
# Speaking time: Speaker A 00:01:05, Speaker B 00:00:20

[00:00:05] Speaker A: おはようございます 今日はリリースの件です ※00:00:09 Speaker B?

[00:01:10] Speaker B: 渡辺です よろしくお願いします

"""

LINES = [
    Line(5, "A", "おはようございます"),
    Line(9, "A", "今日はリリースの件です クバネティスの設定"),
    Line(70, "B", "渡辺です よろしくお願いします"),
]


def reply(**kw):
    base = {"topics": [], "decisions": [], "actions": [], "open": [], "term_fixes": [], "new_terms": []}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


class ReadTest(unittest.TestCase):
    def test_plain_transcript_lines(self):
        self.assertEqual(minutes.read_lines(PLAIN)[1], Line(9, None, "今日はリリースの件です"))

    def test_speaker_file_gives_labels_and_drops_the_flag(self):
        first = minutes.read_lines(SPEAKERS)[0]
        self.assertEqual((first.sec, first.speaker), (5, "A"))
        self.assertNotIn("※", first.text)

    def test_speaker_is_taken_from_the_paragraph_that_started_last(self):
        lines = minutes.with_speakers(minutes.read_lines(PLAIN), minutes.read_lines(SPEAKERS))
        self.assertEqual([l.speaker for l in lines], ["A", "A", "B"])

    def test_speaker_times_come_from_the_header(self):
        self.assertEqual(minutes.speaker_times(SPEAKERS), [("A", "00:01:05"), ("B", "00:00:20")])
        self.assertEqual(minutes.speaker_times(PLAIN), [])


class ChunkTest(unittest.TestCase):
    def test_cuts_at_line_boundaries_under_the_limit(self):
        lines = [Line(i, None, "あ" * 10) for i in range(10)]
        chunks = minutes.chunk(lines, 35)
        self.assertEqual([len(c) for c in chunks], [3, 3, 3, 1])
        self.assertEqual([l for c in chunks for l in c], lines)

    def test_a_line_longer_than_the_limit_stands_alone(self):
        lines = [Line(0, None, "あ" * 5), Line(1, None, "い" * 100), Line(2, None, "う" * 5)]
        self.assertEqual([len(c) for c in minutes.chunk(lines, 20)], [1, 1, 1])

    def test_chunk_text_shows_time_and_speaker(self):
        self.assertEqual(minutes.chunk_text(LINES[:1]), "[00:00:05] A: おはようございます")
        self.assertEqual(minutes.chunk_text([Line(5, None, "x")]), "[00:00:05] x")


class ParseNotesTest(unittest.TestCase):
    def test_reads_json_wrapped_in_a_code_fence_and_prose(self):
        text = "はい、どうぞ。\n```json\n" + reply(decisions=[{"t": "00:00:09", "text": "金曜にリリース"}]) + "\n```\n以上です"
        notes = minutes.parse_notes(text, LINES)
        self.assertEqual(notes.decisions, [{"t": "00:00:09", "text": "金曜にリリース"}])

    def test_not_json_gives_none(self):
        self.assertIsNone(minutes.parse_notes("すみません、わかりません", LINES))
        self.assertIsNone(minutes.parse_notes('{"topics": [', LINES))

    def test_time_outside_the_chunk_snaps_to_the_nearest_line(self):
        notes = minutes.parse_notes(reply(open=[{"t": "00:01:00", "text": "担当は?"}, {"t": "いつか", "text": "予算は?"}]), LINES)
        self.assertEqual([o["t"] for o in notes.open], ["00:01:10", "00:00:05"])

    def test_term_fix_must_quote_text_that_is_really_there(self):
        notes = minutes.parse_notes(reply(term_fixes=[
            {"t": "00:00:09", "seen": "クバネティス", "should_be": "Kubernetes", "why": "製品名"},
            {"t": "00:00:09", "seen": "ドッカー", "should_be": "Docker", "why": "言っていない"},
            {"t": "00:00:09", "seen": "渡辺", "should_be": "渡辺", "why": "同じ"},
        ]), LINES)
        self.assertEqual([f["seen"] for f in notes.term_fixes], ["クバネティス"])
        self.assertEqual(notes.dropped, 2)

    def test_term_fix_is_for_terms_not_for_rewording(self):
        lines = [Line(5, "A", "ポッドさんの件 デプロイを使いに電車が必要 クラスで講習環境を確認")]
        notes = minutes.parse_notes(reply(term_fixes=[
            {"t": "00:00:05", "seen": "講習環境", "should_be": "検証環境", "why": ""},
            {"t": "00:00:05", "seen": "ポッドさん", "should_be": "ポッド", "why": "글자만 뺌"},
            {"t": "00:00:05", "seen": "クラス", "should_be": "クラスター", "why": "다른 말의 일부"},
            {"t": "00:00:05", "seen": "デプロイを使いに電車", "should_be": "デプロイを使いに、電車", "why": "문장 고치기"},
        ]), lines)
        self.assertEqual([f["seen"] for f in notes.term_fixes], ["講習環境"])

    def test_numbers_and_single_characters_are_not_terms(self):
        lines = [Line(5, "A", "512の件はBで対応 K8sと連携")]
        notes = minutes.parse_notes(reply(new_terms=["512", "B", "K8s"]), lines)
        self.assertEqual(notes.new_terms, ["K8s"])

    def test_new_term_must_be_in_the_text(self):
        notes = minutes.parse_notes(reply(new_terms=["リリース", "ステージング", ""]), LINES)
        self.assertEqual(notes.new_terms, ["リリース"])
        self.assertEqual(notes.dropped, 1)

    def test_empty_and_malformed_items_are_dropped(self):
        notes = minutes.parse_notes(reply(
            topics=[{"t": "00:00:05", "title": " ", "points": ["a"]}, {"t": "00:00:09", "title": "リリース", "points": ["金曜", "", 3]}, "x"],
            actions=[{"t": "00:00:09", "what": "手順書を書く"}, {"t": "00:00:09", "who": "A", "what": ""}],
            decisions="なし",
        ), LINES)
        self.assertEqual(notes.topics, [{"t": "00:00:09", "title": "リリース", "points": ["金曜"]}])
        self.assertEqual(notes.actions, [{"t": "00:00:09", "who": "", "what": "手順書を書く", "due": ""}])
        self.assertEqual(notes.decisions, [])


class AssembleTest(unittest.TestCase):
    def notes(self, **kw):
        return minutes.parse_notes(reply(**kw), LINES)

    def test_items_are_merged_in_time_order_without_duplicates(self):
        a = self.notes(decisions=[{"t": "00:01:10", "text": "B"}], new_terms=["リリース"])
        b = self.notes(decisions=[{"t": "00:00:05", "text": "A"}, {"t": "00:01:10", "text": "B"}], new_terms=["リリース", "渡辺"])
        merged = minutes.assemble([a, b])
        self.assertEqual([d["text"] for d in merged.decisions], ["A", "B"])
        self.assertEqual(merged.new_terms, ["リリース", "渡辺"])

    def test_the_same_topic_continuing_into_the_next_chunk_is_one_topic(self):
        a = self.notes(topics=[{"t": "00:00:05", "title": "リリース", "points": ["金曜"]}])
        b = self.notes(topics=[{"t": "00:00:09", "title": "リリース", "points": ["手順書"]}, {"t": "00:01:10", "title": "自己紹介", "points": []}])
        merged = minutes.assemble([a, b])
        self.assertEqual(merged.topics, [
            {"t": "00:00:05", "title": "リリース", "points": ["金曜", "手順書"]},
            {"t": "00:01:10", "title": "自己紹介", "points": []},
        ])

    def test_dropped_counts_add_up(self):
        a = self.notes(new_terms=["ない言葉"])
        self.assertEqual(minutes.assemble([a, a]).dropped, 2)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.notes = minutes.parse_notes(reply(
            topics=[{"t": "00:00:09", "title": "リリース", "points": ["金曜に出す"]}],
            decisions=[{"t": "00:00:09", "text": "金曜にリリース"}],
            actions=[{"t": "00:01:10", "who": "B", "what": "手順書を書く", "due": "木曜"}],
            term_fixes=[{"t": "00:00:09", "seen": "クバネティス", "should_be": "Kubernetes", "why": "製品名"}],
        ), LINES)
        self.meta = {"source": "회의.mp4", "date": "2026-12-10", "brain": "m1 (127.0.0.1)", "title": "リリース打合せ",
                     "summary": "金曜にリリースする。", "speakers": [("A", "00:01:05"), ("B", "00:00:20")], "skipped": []}

    def test_japanese_minutes_have_every_section_with_times(self):
        md = minutes.render(self.notes, self.meta, "ja")
        self.assertTrue(md.startswith("# 議事録: リリース打合せ\n"))
        for part in ["話者A 00:01:05", "## 概要\n\n金曜にリリースする。", "### [00:00:09] リリース", "- 金曜に出す",
                     "## 決定事項\n\n- [00:00:09] 金曜にリリース", "- [00:01:10] 話者B — 手順書を書く (期限: 木曜)",
                     "「クバネティス」→「Kubernetes」", "m1 (127.0.0.1)"]:
            self.assertIn(part, md)

    def test_speaker_label_in_an_action_is_written_out(self):
        md = minutes.render(self.notes, self.meta, "ja")
        self.assertIn("- [00:01:10] 話者B — 手順書を書く", md)
        self.notes.actions[0]["who"] = "渡辺"
        self.assertIn("- [00:01:10] 渡辺 — 手順書を書く", minutes.render(self.notes, self.meta, "ja"))

    def test_a_guessed_name_keeps_its_question_mark_in_actions(self):
        self.meta["names"] = {"A": "渡辺", "B": "田中?"}
        self.assertIn("- [00:01:10] 田中? — 手順書を書く", minutes.render(self.notes, self.meta, "ja"))  # 글자 B로 온 것
        self.notes.actions[0]["who"] = "田中"  # 이름으로 돌아와도 같다
        md = minutes.render(self.notes, self.meta, "ja")
        self.assertIn("- [00:01:10] 田中? — 手順書を書く", md)
        self.notes.actions[0]["who"] = "渡辺"
        self.assertIn("- [00:01:10] 渡辺 — 手順書を書く", minutes.render(self.notes, self.meta, "ja"))

    def test_empty_sections_say_so_instead_of_disappearing(self):
        md = minutes.render(self.notes, self.meta, "ko")
        self.assertIn("## 미해결·확인 사항\n\n- (없음)", md)
        self.assertIn("# 회의록: ", md)
        self.assertIn("화자A", md)

    def test_skipped_ranges_are_listed(self):
        self.meta["skipped"] = [("00:10:00", "00:15:00")]
        self.assertIn("00:10:00–00:15:00", minutes.render(self.notes, self.meta, "en"))

    def test_the_speaker_line_has_no_blank_before_the_colon_in_any_language(self):
        self.meta["names"] = {"A": "Kim"}
        for lang, line in (("ko", "- 화자: Kim(화자A) 00:01:05, 화자B 00:00:20"), ("ja", "- 話者: Kim(話者A) 00:01:05, 話者B 00:00:20"),
                           ("en", "- Speaker: Kim(Speaker A) 00:01:05, Speaker B 00:00:20")):
            self.assertIn(line, minutes.render(self.notes, self.meta, lang).split("\n")[3], lang)

    def test_the_heading_names_the_model_that_wrote_it(self):
        for lang, label in (("ko", "모델"), ("ja", "モデル"), ("en", "Model")):
            self.assertIn(f"  /  {label}: m1 (127.0.0.1)\n", minutes.render(self.notes, self.meta, lang))

    def test_a_vendor_tool_on_its_default_model_says_so(self):
        self.meta["brain"] = "Codex"   # 기본 모델로 부르면 이름만 남는다
        self.assertIn("  /  모델: Codex 기본 모델\n", minutes.render(self.notes, self.meta, "ko"))
        self.assertIn("  /  モデル: Codexのデフォルトモデル\n", minutes.render(self.notes, self.meta, "ja"))
        self.assertIn("  /  Model: Codex default model\n", minutes.render(self.notes, self.meta, "en"))
        self.meta["brain"] = "Claude haiku"
        self.assertIn("  /  모델: Claude haiku\n", minutes.render(self.notes, self.meta, "ko"))


class MadeByTest(unittest.TestCase):
    def test_the_model_and_the_date_are_read_back_from_the_heading(self):
        for md in ("# 회의록: x\n\n- 원본: x.mov  /  작성: 2026-12-11  /  애드온: test\n",   # 예전 이름표
                   "# 회의록: x\n\n- 원본: x.mov  /  작성: 2026-12-11  /  모델: test\n- 화자: 화자A 00:00:03\n",
                   "# 議事録: x\n\n- 元ファイル: x.mov  /  作成: 2026-12-11  /  モデル: test\n",
                   "# Minutes: x\n\n- Source: a / b.mov  /  Created: 2026-12-11  /  Add-on: test\n"):
            self.assertEqual(minutes.made_by(md), {"model": "test", "date": "2026-12-11"}, md)

    def test_text_without_that_heading_gives_nothing(self):
        for md in ("", "# 회의록: x\n\n본문만 있다\n", "# 회의록: x\n\n## 개요\n\n- 모델: 이것은 본문이다\n",
                   "# 회의록: x\n\n- 원본: x.mov  /  작성: 2026-12-11  /  모델: \n"):
            self.assertIsNone(minutes.made_by(md), md)

    def test_language_is_guessed_from_the_text(self):
        self.assertEqual(minutes.detect_language(["今日はリリースの件です"]), "ja")
        self.assertEqual(minutes.detect_language(["오늘은 릴리스 건입니다 リリース"]), "ko")
        self.assertEqual(minutes.detect_language(["Today we talk about the release"]), "en")

    def test_a_few_words_of_another_language_do_not_change_the_language(self):
        english = ["Today we talk about the release"] * 30
        for word in ("はい", "네"):
            self.assertEqual(minutes.detect_language([*english, word]), "en", word)
        self.assertEqual(minutes.detect_language(["오늘은 릴리스 이야기를 합니다"] * 30 + ["はい、そうです"] * 3), "ko")
        self.assertEqual(minutes.detect_language(["今日はリリースの件です"] * 60 + ["了解"] * 20 + ["OK"] * 70), "ja")   # 한자뿐인 줄도 일본어다

    def test_a_language_minutes_cannot_be_written_in_gives_english(self):
        for lines in (["我们下周发布新版本"] * 5, ["1", "2"], []):
            self.assertEqual(minutes.detect_language(lines), "en", lines)


if __name__ == "__main__":
    unittest.main()
