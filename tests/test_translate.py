"""그 자리에서 번역해 보기: 프롬프트, 글을 끊는 곳, 모델의 답 읽기. 모델은 가짜다."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
import translate  # noqa: E402
import vendors  # noqa: E402


class FakeBrain:
    label = "가짜 모델"

    def __init__(self, reply=None):
        self.asked, self.reply = [], reply

    def ask(self, system, user, schema=None):
        self.asked.append((system, user, schema))
        if self.reply is not None:
            return self.reply
        items = json.loads(user)["items"]
        return json.dumps({"items": [{"i": it["i"], "text": "[번역] " + it["text"]} for it in items]}, ensure_ascii=False)


class LanguageTest(unittest.TestCase):
    """원문의 언어는 글자의 종류로 본다(모델에 묻지 않는다)."""

    def test_a_line_by_its_letters(self):
        for text, want in (("안녕하세요", "ko"), ("それでは始めます", "ja"), ("会議を始めます", "ja"), ("Let's begin.", "en"),
                           ("API 설계를 봅니다", "ko"), ("APIの設計です", "ja"), ("会議資料", "han"), ("12:30 …", ""), ("  ", "")):
            self.assertEqual(translate.kind(text), want, text)

    def test_the_main_language_is_the_one_most_lines_are_in(self):
        self.assertEqual(translate.main_language(["안녕하세요", "네", "はい", "OK"]), "ko")
        self.assertEqual(translate.main_language(["はい", "会議資料", "次へ"]), "ja")
        self.assertEqual(translate.main_language(["123", ""]), "")

    def test_lines_of_only_han_are_chinese_unless_the_meeting_has_enough_kana(self):
        self.assertEqual(translate.main_language(["我们开始开会", "下周完成设计", "OK"]), "zh")
        self.assertEqual(translate.main_language(["我们开始开会", "下周完成设计", "同意", "没有问题", "下一个议题", "はい"]), "zh")   # 일본어 한 줄이 섞인 중국어 회의
        self.assertEqual(translate.main_language(["決定事項", "会議資料", "担当者", "来週までに直します"]), "ja")                      # 한자뿐인 머리글이 많은 일본어 회의록

    def test_into_and_out_of_chinese(self):
        self.assertEqual(translate.needed(["我们开始开会", "下周完成设计", "OK", "12:30"], "zh"), [2])
        self.assertEqual(translate.needed(["我们开始开会", "下周完成设计"], "ja"), [0, 1])
        self.assertEqual(translate.needed(["はい", "次へ", "会議資料"], "zh"), [0, 1, 2])   # 일본어 회의의 한자뿐인 줄은 일본어다: 중국어로는 번역한다
        self.assertEqual(translate.needed(["네", "会議資料"], "zh"), [0, 1])                 # 어느 쪽인지 모르면 번역한다

    def test_which_lines_need_translating(self):
        texts = ["안녕하세요", "はい、始めます", "OK", "会議資料", "12:30", ""]
        self.assertEqual(translate.needed(texts, "ko"), [1, 2, 3])
        self.assertEqual(translate.needed(texts, "en"), [0, 1, 3])
        self.assertEqual(translate.needed([*texts, "네", "그래요"], "ja"), [0, 2, 3, 6, 7])   # 한자뿐인 줄: 주된 언어가 일본어가 아니면 모르는 것으로 보고 번역한다
        self.assertEqual(translate.needed(["はい", "次へ", "会議資料", "네"], "ja"), [3])   # 주된 언어가 일본어면 한자뿐인 줄도 일본어다
        self.assertEqual(translate.needed(["はい", "次へ"], "ja"), [])

    def test_kanji_only_lines_count_for_the_language_they_belong_to(self):
        self.assertEqual(translate.main_language(["始めます"] * 10 + ["了解"] * 8 + ["OK"] * 12), "ja")
        self.assertEqual(translate.main_language(["我们开始开会"] * 5 + ["OK"] * 3), "zh")


class TakeTest(unittest.TestCase):
    """한 번에 보낼 토막: 순서대로, 글자 수 한도까지, 화자가 바뀌는 곳에서 끊는다."""

    def test_takes_as_many_as_fit_in_order(self):
        texts = ["가" * 100] * 10
        self.assertEqual(translate.take(texts, list(range(10)), budget=350), [0, 1, 2])
        self.assertEqual(translate.take(texts, [8, 9], budget=350), [8, 9])
        self.assertEqual(translate.take(texts, [1, 5, 7, 9], budget=250), [1, 5])
        self.assertEqual(translate.take(texts, [], budget=350), [])

    def test_one_long_item_still_goes(self):
        self.assertEqual(translate.take(["가" * 5000, "나"], [0, 1], budget=350), [0])

    def test_it_cuts_where_the_speaker_changes(self):
        texts = ["가" * 100] * 8
        turns = ["A", "A", "B", "B", "B", "A", "A", "A"]
        self.assertEqual(translate.take(texts, list(range(8)), budget=450, turns=turns), [0, 1])        # 2~4는 한 사람의 말: 쪼개지 않고 다음으로
        self.assertEqual(translate.take(texts, [2, 3, 4, 5, 6, 7], budget=450, turns=turns), [2, 3, 4])
        self.assertEqual(translate.take(texts, list(range(8)), budget=250, turns=turns), [0, 1])        # 딱 경계에서 찼다
        self.assertEqual(translate.take(texts, [2, 3, 4, 5], budget=250, turns=turns), [2, 3])          # 한 사람의 말이 한도보다 길면 한도에서

    def test_without_speakers_only_the_budget_cuts(self):
        texts = ["가" * 100] * 5
        self.assertEqual(translate.take(texts, list(range(5)), budget=350, turns=[None] * 5), [0, 1, 2])


class BatchesTest(unittest.TestCase):
    """동시에 물을 토막들: take가 끊는 대로 이어서, 정한 수까지."""

    def test_consecutive_parts_up_to_the_count(self):
        texts = ["가" * 100] * 10
        self.assertEqual(translate.batches(texts, list(range(10)), 350, None, 3), [[0, 1, 2], [3, 4, 5], [6, 7, 8]])
        self.assertEqual(translate.batches(texts, list(range(10)), 350, None, 1), [[0, 1, 2]])   # 하나씩 묻는 모델: take와 같다
        self.assertEqual(translate.batches(texts, [7, 8, 9], 350, None, 3), [[7, 8, 9]])          # 남은 것이 적으면 있는 만큼
        self.assertEqual(translate.batches(texts, [], 350, None, 3), [])

    def test_each_part_is_cut_where_take_cuts(self):
        texts = ["가" * 100] * 8
        turns = ["A", "A", "B", "B", "B", "A", "A", "A"]
        self.assertEqual(translate.batches(texts, list(range(8)), 450, turns, 3), [[0, 1], [2, 3, 4], [5, 6, 7]])   # 화자가 바뀌는 곳


class ModelTest(unittest.TestCase):
    """번역에 쓸 모델: 기본은 회의록 모델과 같다. 따로 고르면 [translate]가 정한다."""

    BRAIN = {"provider": "ollama", "model": "gemma4:12b", "base_url": "", "command": [], "timeout": 600}

    FOUND = staticmethod(lambda key: (f"/bin/{key}", "path"))
    CONNECTED = ("claude", "codex")

    KNOWN = {"shell_tool", "unified_exec", "apps", "plugins", "tui_workspace"}   # 이 판의 Codex가 아는 기능 (vendors.known_features)

    def setUp(self):
        patch = mock.patch.object(vendors, "known_features", side_effect=lambda exe: self.KNOWN)
        patch.start()
        self.addCleanup(patch.stop)

    def conf(self, **tr):
        return {"brain": dict(self.BRAIN), "translate": {"provider": "same", "model": "", **tr}, "vendors": {"connected": list(self.CONNECTED)}}

    def test_the_same_as_the_minutes_model_by_default(self):
        self.assertEqual(translate.brain_conf(self.conf()), (self.BRAIN, None))

    def test_another_ollama_model(self):
        conf, name = translate.brain_conf(self.conf(provider="ollama", model="other:7b"))
        self.assertEqual((conf["provider"], conf["model"], name), ("ollama", "other:7b", None))
        conf, _ = translate.brain_conf({"brain": {**self.BRAIN, "provider": "command", "base_url": "http://x/v1"},
                                        "translate": {"provider": "ollama", "model": "other:7b"}})
        self.assertEqual(conf["base_url"], "")   # 회의록 모델이 Ollama가 아니면 그 주소를 물려받지 않는다

    def test_claude_through_its_own_command(self):
        conf, name = translate.brain_conf(self.conf(provider="claude", model="opus"), finder=self.FOUND)
        self.assertEqual((conf["provider"], name), ("command", "Claude opus"))
        self.assertEqual(conf["command"][:4], ["/bin/claude", "-p", "--model", "opus"])
        self.assertIn("--tools", conf["command"])            # 도구와 기본 지시문을 뺀다 (docs/local-llm.md)
        self.assertEqual(translate.brain_conf(self.conf(provider="claude"), finder=self.FOUND)[0]["command"][3], "sonnet")

    def test_codex_reads_only_and_works_in_an_empty_folder(self):
        conf, name = translate.brain_conf(self.conf(provider="codex", model="gpt-x.1"), finder=self.FOUND, workdir=lambda: "/empty")
        cmd = conf["command"]
        self.assertEqual((conf["provider"], name, cmd[:2], cmd[-1]), ("command", "Codex gpt-x.1", ["/bin/codex", "exec"], "-"))   # 프롬프트는 표준 입력으로
        self.assertEqual((cmd[cmd.index("--sandbox") + 1], cmd[cmd.index("-C") + 1], cmd[cmd.index("-m") + 1]), ("read-only", "/empty", "gpt-x.1"))
        for flag in ("--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"):
            self.assertIn(flag, cmd)
        conf, name = translate.brain_conf(self.conf(provider="codex"), finder=self.FOUND, workdir=lambda: "/empty")
        self.assertEqual(name, "Codex")
        self.assertNotIn("-m", conf["command"])              # 모델을 고르지 않으면 Codex의 기본 모델

    def test_codex_is_called_with_everything_that_acts_turned_off(self):
        """회의에서 누가 한 말이 지시처럼 읽혀도 파일을 읽거나 웹이나 계정에 이은 앱(메일 등)을 쓰지 못하게: 읽기 전용 샌드박스는 읽는 것을 막지 않는다"""
        cmd = translate.brain_conf(self.conf(provider="codex"), finder=self.FOUND, workdir=lambda: "/empty")[0]["command"]
        off = [cmd[i + 1] for i, word in enumerate(cmd) if word == "--disable"]
        self.assertEqual(sorted(off), ["apps", "plugins", "shell_tool", "unified_exec"])   # 이 판이 아는 것만: 모르는 이름을 주면 Codex가 오류로 끝난다
        self.assertEqual(cmd[cmd.index("-c") + 1], 'web_search="disabled"')
        self.assertLess(max(i for i, word in enumerate(cmd) if word in ("--disable", "-c")), cmd.index("-"))

    def test_a_codex_that_cannot_have_its_shell_turned_off_is_not_used(self):
        for self.KNOWN in (set(), {"apps", "plugins"}):   # 묻지 못했다 / 이름이 바뀌었다
            with self.subTest(self.KNOWN), self.assertRaises(translate.Unavailable) as e:
                translate.brain_conf(self.conf(provider="codex"), finder=self.FOUND, workdir=lambda: "/empty")
            self.assertIn("Codex를 최신 버전으로", str(e.exception))
        self.assertTrue(translate.brain_conf(self.conf(provider="claude"), finder=self.FOUND))   # Claude는 묻지 않는다

    def test_another_vendors_model_has_to_be_connected_first(self):
        self.CONNECTED = ("codex",)
        with self.assertRaises(translate.Unavailable) as e:
            translate.brain_conf(self.conf(provider="claude", model="opus"), finder=self.FOUND)
        self.assertIn("연결", str(e.exception))
        with self.assertRaises(translate.Unavailable):
            translate.brain_conf({"brain": dict(self.BRAIN), "translate": {"provider": "codex", "model": ""}}, finder=self.FOUND)   # 옛 설정 파일

    def test_the_minutes_model_may_itself_be_another_vendors(self):
        base = {**self.BRAIN, "provider": "claude", "model": "opus"}
        self.assertEqual(translate.brain_conf({"brain": base, "translate": {"provider": "same", "model": ""}}), (base, None))

    def test_claude_without_the_command_or_with_an_unknown_model(self):
        self.assertRaises(translate.Unavailable, translate.brain_conf, self.conf(provider="claude", model="opus"), lambda key: (None, None))
        self.assertRaises(translate.Unavailable, translate.brain_conf, self.conf(provider="claude", model="x; rm"), self.FOUND)
        self.assertRaises(translate.Unavailable, translate.brain_conf, self.conf(provider="codex", model="x; rm"), self.FOUND, lambda: "/e")
        self.assertRaises(translate.Unavailable, translate.brain_conf, self.conf(provider="codex", model="-C"), self.FOUND, lambda: "/e")
        self.assertRaises(translate.Unavailable, translate.brain_conf, self.conf(provider="nope"))

    def test_another_vendors_model_is_asked_for_several_parts_at_once(self):
        """다른 회사의 모델은 토막을 동시에 물어도 된다(시간은 모델이 쓰는 데 든다). 이 PC의 모델은 한 대가 계산하므로 하나씩."""
        self.assertGreater(translate.PARALLEL, 1)
        self.assertEqual(translate.width(self.conf(provider="claude", model="haiku")), translate.PARALLEL)
        self.assertEqual(translate.width(self.conf(provider="codex")), translate.PARALLEL)
        same = {"provider": "same", "model": ""}
        self.assertEqual(translate.width({"brain": {**self.BRAIN, "provider": "claude", "model": "opus"}, "translate": same}), translate.PARALLEL)
        self.assertEqual(translate.width(self.conf()), 1)                                        # 회의록 모델과 같게: Ollama
        self.assertEqual(translate.width(self.conf(provider="ollama", model="other:7b")), 1)
        for provider in ("none", "openai", "command"):   # 손으로 적은 명령은 무엇을 부르는지 모른다
            self.assertEqual(translate.width({"brain": {**self.BRAIN, "provider": provider}, "translate": same}), 1, provider)

    def test_the_budget_follows_the_kind_of_model(self):
        self.assertEqual(translate.budget({"provider": "ollama"}), 1200)
        self.assertEqual(translate.budget({"provider": "command"}), 1500)
        self.assertEqual(translate.budget({"provider": "claude"}), 1500)


class FindTest(unittest.TestCase):
    """명령줄 도구 찾기: PATH가 먼저, 없으면 알려진 설치 자리와 데스크톱 앱 안."""

    def test_the_path_comes_first(self):
        got = vendors.find("claude", which=lambda name: f"/p/{name}", spots=lambda key: [("app", __file__)])
        self.assertEqual(got, ("/p/claude", "path"))

    def test_then_the_first_known_place_that_exists(self):
        got = vendors.find("codex", which=lambda name: None, spots=lambda key: [("installed", "/no/such/codex"), ("app", __file__), ("app", "/other")])
        self.assertEqual(got, (__file__, "app"))

    def test_nothing_found(self):
        self.assertEqual(vendors.find("codex", which=lambda name: None, spots=lambda key: [("app", "/no/such")]), (None, None))

    def test_the_real_places_can_be_listed_on_this_computer(self):
        for key in vendors.VENDORS:
            for kind, path in vendors.spots(key):
                self.assertIn(kind, ("installed", "app"))
                self.assertTrue(str(path))


class CatalogTest(unittest.TestCase):
    """고를 수 있는 모델: Claude는 별칭 셋, Codex는 도구가 알려 주는 목록(판마다 바뀐다)."""

    class Done:
        def __init__(self, code, out):
            self.returncode, self.stdout = code, out

    def test_claude_has_fixed_names(self):
        self.assertEqual(vendors.catalog("claude", "/bin/claude", run=None), ["haiku", "sonnet", "opus"])

    def test_the_features_codex_knows_are_asked_once_for_each_version(self):
        asked = []

        def run(cmd, **kw):
            asked.append(cmd)
            return self.Done(0, "shell_tool       stable             true\napps   under development  false\n\n")

        with mock.patch.dict(vendors._known, clear=True), mock.patch.object(vendors, "_mtime", side_effect=[1, 1, 2]):
            for _ in range(3):
                self.assertEqual(vendors.known_features("/bin/codex", run=run), {"shell_tool", "apps"})
        self.assertEqual(asked, [["/bin/codex", "features", "list"]] * 2)   # 실행 파일이 바뀌면 다시 묻는다

    def test_a_codex_that_does_not_answer_is_asked_again_next_time(self):
        def broken(cmd, **kw):
            raise OSError("no")

        with mock.patch.dict(vendors._known, clear=True):
            self.assertEqual(vendors.known_features("c", run=broken), set())
            self.assertEqual(vendors.known_features("c", run=lambda cmd, **kw: self.Done(2, "usage")), set())
            self.assertEqual(vendors.known_features("c", run=lambda cmd, **kw: self.Done(0, "shell_tool stable true")), {"shell_tool"})

    def test_codex_lists_what_the_tool_shows(self):
        asked = []

        def run(cmd, **kw):
            asked.append((cmd, kw.get("timeout")))
            return self.Done(0, json.dumps({"models": [{"slug": "gpt-a", "visibility": "list"}, {"slug": "hidden", "visibility": "hide"},
                                                       {"slug": "x; rm", "visibility": "list"}, {"slug": "gpt-b.1", "visibility": "list"}, {"visibility": "list"}]}))

        self.assertEqual(vendors.catalog("codex", "/bin/codex", run=run), ["gpt-a", "gpt-b.1"])
        self.assertEqual(asked[0][0], ["/bin/codex", "debug", "models"])
        self.assertTrue(asked[0][1])

    def test_a_tool_that_fails_gives_no_list(self):
        self.assertEqual(vendors.catalog("codex", "c", run=lambda cmd, **kw: self.Done(1, "")), [])
        self.assertEqual(vendors.catalog("codex", "c", run=lambda cmd, **kw: self.Done(0, "not json")), [])

        def broken(cmd, **kw):
            raise OSError("no")

        self.assertEqual(vendors.catalog("codex", "c", run=broken), [])


class RunTest(unittest.TestCase):
    def test_a_line_sent_back_untranslated_is_not_a_translation(self):
        """실제로 겪었다: 모델이 일본어 15줄을 그대로 돌려줬고 「번역 완료」로 남았다. 다른 글자로 쓴 줄이 그대로면 번역이 아니다."""

        class Echo:
            def ask(self, system, user, schema=None):
                return user

        self.assertEqual(translate.run(Echo(), {1: "はい、分かりました", 2: "OK", 3: "API v2"}, "ko"), {2: "OK", 3: "API v2"})   # 로마자뿐인 줄은 그대로일 수 있다
        self.assertEqual(translate.run(Echo(), {1: "네, 알겠습니다"}, "en"), {})
        calls = []

        class Counting(Echo):
            def ask(self, system, user, schema=None):
                calls.append(1)
                return user

        translate.run(Counting(), {1: "はい", 2: "OK"}, "ko")
        self.assertEqual(len(calls), 2)   # 그대로 온 줄은 한 번만 더 묻고 그만둔다
        calls.clear()
        translate.run(Counting(), {2: "OK"}, "ko")
        self.assertEqual(len(calls), 1)   # 로마자뿐인 줄이 그대로인 것은 다시 묻지 않는다

    def test_the_model_is_told_which_language_the_lines_are_in(self):
        """실제로 겪었다: 원문의 언어를 말해 주지 않으면 Claude haiku가 일본어 60줄을 거듭 그대로 돌려줬다(말해 주면 세 번 다 번역)."""
        brain = FakeBrain()
        translate.run(brain, {1: "はい、分かりました", 2: "次の議題です", 3: "API v2"}, "ko")
        self.assertIn("from Japanese into Korean", brain.asked[0][0])
        translate.run(brain, {1: "안녕하세요", 2: "OK"}, "en")
        self.assertIn("from Korean into English", brain.asked[1][0])
        translate.run(brain, {1: "OK", 2: "12:30"}, "ko")
        self.assertIn("from English into Korean", brain.asked[2][0])
        self.assertEqual(translate.source({1: "議題", 2: "概要"}), "Japanese or Chinese")
        self.assertEqual(translate.source({1: "12:30"}), "their original language")

    def test_lines_sent_back_untranslated_are_asked_once_more(self):
        class EchoFirst:
            def __init__(self):
                self.asked = []

            def ask(self, system, user, schema=None):
                items = json.loads(user)["items"]
                self.asked.append([item["i"] for item in items])
                if len(self.asked) == 1:   # 처음에는 2번 줄만 번역하고 나머지는 그대로 돌려준다
                    return json.dumps({"items": [{"i": item["i"], "text": "둘" if item["i"] == 2 else item["text"]} for item in items]})
                return json.dumps({"items": [{"i": item["i"], "text": "번역 " + str(item["i"])} for item in items]})

        brain = EchoFirst()
        self.assertEqual(translate.run(brain, {1: "はい", 2: "二つ", 3: "三つです"}, "ko"), {1: "번역 1", 2: "둘", 3: "번역 3"})
        self.assertEqual(brain.asked, [[1, 2, 3], [1, 3]])   # 다시 묻는 것은 한 번, 그대로 온 줄만

    def test_each_item_comes_back_in_its_place(self):
        brain = FakeBrain()
        got = translate.run(brain, {3: "안녕하세요", 4: "[00:01:05] 일정"}, "en")
        self.assertEqual(got, {3: "[번역] 안녕하세요", 4: "[번역] [00:01:05] 일정"})
        system, user, schema = brain.asked[0]
        self.assertIn("English", system)
        self.assertEqual(json.loads(user), {"items": [{"i": 3, "text": "안녕하세요"}, {"i": 4, "text": "[00:01:05] 일정"}]})
        self.assertEqual(schema, translate.SCHEMA)

    def test_items_the_model_left_out_or_made_up_are_dropped(self):
        reply = json.dumps({"items": [{"i": 1, "text": "one"}, {"i": 9, "text": "made up"}, {"i": 2, "text": "  "}, {"i": "x"}, "junk"]})
        self.assertEqual(translate.run(FakeBrain(reply), {1: "하나", 2: "둘", 3: "셋"}, "en"), {1: "one"})

    def test_an_answer_that_is_not_json_gives_nothing(self):
        self.assertEqual(translate.run(FakeBrain("죄송합니다"), {1: "하나"}, "en"), {})
        self.assertEqual(translate.run(FakeBrain('{"items": "no"}'), {1: "하나"}, "en"), {})

    def test_text_around_the_json_is_ignored(self):
        self.assertEqual(translate.run(FakeBrain('Here:\n```json\n{"items":[{"i":1,"text":"one"}]}\n```'), {1: "하나"}, "en"), {1: "one"})

    def test_nothing_to_translate_asks_nothing(self):
        brain = FakeBrain()
        self.assertEqual(translate.run(brain, {}, "ja"), {})
        self.assertEqual(brain.asked, [])

    def test_a_short_han_word_may_be_the_same_in_japanese_and_chinese(self):
        class Echo:
            def ask(self, system, user, schema=None):
                return user
        long = "我们下周之前完成这个设计"
        self.assertEqual(translate.run(Echo(), {1: "参加者", 2: long}, "ja"), {1: "参加者"})   # 긴 줄이 그대로 왔으면 번역하지 않은 것이다
        self.assertEqual(translate.run(Echo(), {1: "参加者"}, "zh"), {1: "参加者"})
        self.assertEqual(translate.run(Echo(), {1: "参加者"}, "ko"), {})

    def test_the_model_is_asked_for_simplified_chinese(self):
        brain = FakeBrain('{"items": []}')
        translate.run(brain, {1: "はい、分かりました"}, "zh")
        self.assertIn("from Japanese into Simplified Chinese", brain.asked[0][0])

    def test_only_known_languages(self):
        self.assertEqual(sorted(translate.LANGS), ["en", "ja", "ko", "zh"])
        self.assertRaises(ValueError, translate.run, FakeBrain(), {1: "하나"}, "xx")


if __name__ == "__main__":
    unittest.main()
