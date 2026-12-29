"""화면에서 사람이 정하는 것: 화자 이름, 용어 제안, 용어 마스터"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import minutes  # noqa: E402
import speakers  # noqa: E402
from app import actions  # noqa: E402
from test_app_server import ServerCase  # noqa: E402
from test_speakers import DAMAGED, X, Y  # noqa: E402
import support  # noqa: E402

PROPOSALS = (
    "# Term suggestions — source: 회의.mov\n# Keep the lines you accept, and put - in front of the lines you reject.\n"
    "# Then run: scribe.sh terms accept --terms proj <this file>\n\n"
    "정식어 = 잘못어   # 3 times, first at [00:00:01] “잘못어를”\n"
    "새용어   # new term, 2 times, first at [00:01:05] “새용어가”\n"
    "다른말 = 틀린말   # 1 time, first at [00:01:05] “틀린말”\n"
)


class PeopleCase(ServerCase):
    def setUp(self):
        super().setUp()
        self.data = self.root / "data"
        env = support.env(self.root, MEETING_SCRIBE_HOME=self.data)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app.data_dir = self.data
        self.addCleanup(self.app.close)
        self.login()
        self.id = self.meeting_id()

    def post(self, path, data, **kw):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data).encode("utf-8"), **kw)

    def detail(self):
        return self.json("GET", f"/api/meetings/{self.id}")[1]

    def file(self, name):
        return (self.library / name).read_text(encoding="utf-8")

    def notes(self, **parts):
        meta = {"source": "회의.mov", "date": "2026-01-01", "brain": "test", "title": "주간 점검", "summary": "", "names": {"B": "이바다?"}}
        minutes.save_notes(self.library / "회의_minutes.json", minutes.Notes(**parts), meta, "ko")


class SpeakerNamesTest(PeopleCase):
    def name(self, names):
        return self.post(f"/api/meetings/{self.id}/speakers", {"names": names})

    def test_a_guess_is_confirmed_and_the_header_follows(self):
        status, done = self.name({"B": "이바다"})
        self.assertEqual((status, done["named"], done["minutes"]), (200, {"B": "이바다"}, "old"))   # 구조 파일이 없는 회의록은 그대로
        self.assertIn("# Names: Speaker A=김하늘, Speaker B=이바다\n", self.file("회의_speakers.txt"))
        self.assertNotIn("Names (guessed)", self.file("회의_speakers.txt"))
        b = self.detail()["speakers"][1]
        self.assertEqual((b["name"], b["guess"]), ("이바다", None))

    def test_the_minutes_follow_when_their_structure_was_kept(self):
        self.notes(actions=[{"t": "00:01:05", "who": "B", "what": "점검한다", "due": ""}])
        status, done = self.name({"B": "박나무"})
        self.assertEqual((status, done["minutes"]), (200, "redrawn"))
        self.assertIn("- [00:01:05] 박나무 — 점검한다", self.file("회의_minutes.md"))

    def test_minutes_corrected_by_hand_are_kept_and_the_answer_says_where(self):
        self.notes()
        self.name({"B": "박나무"})                         # 여기부터는 프로그램이 쓴 글을 안다
        (self.library / "회의_minutes.edited.md").unlink()   # 바탕의 회의록은 이 구조로 쓴 것이 아니어서 남겨졌다
        status, done = self.name({"B": "이바다"})
        self.assertEqual((status, done["message"]), (200, None))
        for code, words in (("ko", "직접 수정한 회의록"), ("en", "edited by hand"), ("ja", "手で直した"), ("zh", "手动修改")):
            with self.subTest(lang=code):
                mine = self.file("회의_minutes.md") + f"내가 적은 줄 {code}\n"
                (self.library / "회의_minutes.md").write_text(mine, encoding="utf-8")
                status, done = self.json("POST", f"/api/meetings/{self.id}/speakers", headers={**self.origin(), "Accept-Language": code},
                                         body=json.dumps({"names": {"B": f"이름{code}"}}).encode("utf-8"))
                self.assertEqual((status, done["minutes"]), (200, "redrawn"))
                self.assertIn(words, done["message"])
                kept = done["message"].split("…")[1].split(".md")[0] + ".md"
                self.assertEqual(self.file("회의" + kept), mine)
                self.assertNotIn("회의" + kept, done["message"])   # 회의의 이름은 서버의 글에 넣지 않는다

    def test_the_voice_is_remembered_and_offered_next_time(self):
        speakers.save_clusters(self.library / "회의_speakers.json", {"A": X, "B": Y}, {"A": 3.0, "B": 4.0}, "회의.mov")
        self.assertEqual(self.json("GET", "/api/options")[1]["people"], [])
        status, done = self.name({"B": "이바다"})
        self.assertEqual((status, done["learned"]), (200, ["이바다"]))
        self.assertEqual(self.json("GET", "/api/options")[1]["people"], ["이바다"])
        self.assertTrue((self.data / "speakers" / "voices.json").is_file())

    def test_a_damaged_voice_file_does_not_keep_the_app_from_opening(self):
        path = self.data / "speakers" / "voices.json"
        path.parent.mkdir(parents=True)
        for text in DAMAGED:
            with self.subTest(text):
                path.write_text(text, encoding="utf-8")
                status, answer = self.json("GET", "/api/options")
                self.assertEqual((status, answer["people"], path.read_text(encoding="utf-8")), (200, [], text))

    def test_an_empty_name_takes_a_wrong_guess_away(self):
        status, done = self.name({"B": ""})
        self.assertEqual((status, done["cleared"]), (200, ["B"]))
        b = self.detail()["speakers"][1]
        self.assertEqual((b["name"], b["guess"]), (None, None))

    def test_what_cannot_be_done_is_said_and_nothing_changes(self):
        before = self.file("회의_speakers.txt")
        for names in ({"Q": "누구"}, {"A": "이름=값"}, {"A": "줄\n바꿈"}):
            status, answer = self.name(names)
            self.assertEqual(status, 409, names)
            self.assertTrue(answer["error"])
        for body in ({"names": ["A"]}, {"names": {"A": 3}}, {"names": {}}, {}):
            self.assertEqual(self.request("POST", f"/api/meetings/{self.id}/speakers", headers=self.origin(),
                                          body=json.dumps(body).encode())[0], 400, body)
        self.assertEqual(self.file("회의_speakers.txt"), before)

    def test_a_meeting_without_speakers_cannot_be_named(self):
        (self.library / "회의_speakers.txt").unlink()
        self.assertEqual(self.name({"A": "김하늘"})[0], 409)


class ProposalsTest(PeopleCase):
    def setUp(self):
        super().setUp()
        (self.library / "회의_term-suggestions.txt").write_text(PROPOSALS, encoding="utf-8")
        (self.library / "회의.txt").write_text("[00:00:01] 잘못어를 씁니다\n[00:01:05] 틀린말도 씁니다\n", encoding="utf-8")
        (self.library / "회의_speakers.txt").write_text(
            "# Speaker separation (estimated) — speakers: 1 / source: 회의.mov\n# Speaking time: Speaker A 00:00:07\n\n[00:00:01] Speaker A: 잘못어를 씁니다 틀린말도 씁니다\n\n",
            encoding="utf-8")
        self.items = self.detail()["proposals"]["items"]
        self.master = self.data / "terms" / "proj.txt"

    def decide(self, **data):
        return self.post(f"/api/meetings/{self.id}/proposals", {"terms": "proj", **data})

    def test_proposals_are_shown_with_what_was_counted(self):
        p = self.detail()["proposals"]
        self.assertEqual(p["terms"], "proj")
        self.assertEqual([(i["canonical"], i["alias"], i["rejected"]) for i in p["items"]],
                         [("정식어", "잘못어", False), ("새용어", None, False), ("다른말", "틀린말", False)])
        self.assertEqual(p["items"][0]["note"][1], {"text": "00:00:01", "t": 1})   # 시각은 누를 수 있다
        self.assertEqual(len({i["id"] for i in p["items"]}), 3)

    def test_accepted_go_to_the_master_rejected_are_remembered_and_the_rest_stays(self):
        status, done = self.decide(accept=[{"id": self.items[0]["id"]}], reject=[self.items[1]["id"]])
        self.assertEqual((status, done["terms"], done["aliases"], done["rejected"]), (200, 1, 1, 1))
        self.assertIn("정식어 = 잘못어", self.master.read_text(encoding="utf-8"))
        self.assertIn("새용어", (self.data / "terms" / "proj.rejected.txt").read_text(encoding="utf-8"))
        left = self.detail()["proposals"]["items"]
        self.assertEqual([i["canonical"] for i in left], ["다른말"])
        self.assertEqual(self.json("GET", "/api/meetings")[1][0]["todo"]["proposals"], 1)

    def test_an_accepted_spelling_is_applied_to_this_meeting(self):
        self.notes(decisions=[{"t": "00:00:01", "text": "잘못어를 쓰기로 했다"}],
                   term_fixes=[{"t": "00:00:01", "seen": "잘못어", "should_be": "정식어", "why": ""}])
        status, done = self.decide(accept=[{"id": self.items[0]["id"]}])
        self.assertEqual((status, done["replaced"]), (200, 2))   # 받아쓰기 1곳 + 화자 구분 1곳
        self.assertEqual(self.file("회의.txt"), "[00:00:01] 정식어를 씁니다\n[00:01:05] 틀린말도 씁니다\n")   # 승인하지 않은 것은 그대로
        self.assertIn("Speaker A: 정식어를 씁니다 틀린말도 씁니다", self.file("회의_speakers.txt"))
        md = self.file("회의_minutes.md")
        self.assertIn("정식어를 쓰기로 했다", md)
        self.assertIn("「잘못어」→「정식어」", md)   # 용어 메모는 무엇을 고쳤는지의 기록이라 그대로 둔다

    def test_accepting_a_term_keeps_minutes_corrected_by_hand(self):
        self.notes(decisions=[{"t": "00:00:01", "text": "잘못어를 쓰기로 했다"}])
        (self.library / "회의_minutes.md").write_text("손으로 고친 것\n", encoding="utf-8")
        status, done = self.decide(accept=[{"id": self.items[0]["id"]}])
        self.assertEqual(status, 200)
        self.assertIn("「…_minutes.edited.md」", done["message"])
        self.assertEqual(self.file("회의_minutes.edited.md"), "손으로 고친 것\n")
        self.assertIn("정식어를 쓰기로 했다", self.file("회의_minutes.md"))
        self.assertIsNone(self.decide(accept=[{"id": self.items[2]["id"]}])[1]["message"])
        self.assertIsNone(self.decide(reject=[self.items[1]["id"]])[1]["message"])

    def test_a_term_the_minutes_do_not_have_leaves_corrected_minutes_alone(self):
        """받아쓰기에만 있는 표기를 받아들였다고, 고친 회의록이 옆으로 밀려나지 않는다"""
        import minutes
        self.notes(decisions=[{"t": "00:00:01", "text": "금요일에 낸다"}])
        minutes.redraw(self.library / "회의_minutes.md")   # 여기부터는 프로그램이 쓴 글을 안다
        for p in self.library.glob("*_minutes.edited*"):
            p.unlink()
        mine = self.file("회의_minutes.md") + "내가 적은 줄\n"
        (self.library / "회의_minutes.md").write_text(mine, encoding="utf-8")
        status, done = self.decide(accept=[{"id": self.items[0]["id"]}])
        self.assertEqual((status, done["message"]), (200, None))
        self.assertEqual((self.file("회의_minutes.md"), list(self.library.glob("*_minutes.edited*"))), (mine, []))

    def test_the_proper_spelling_can_be_corrected_before_accepting(self):
        self.decide(accept=[{"id": self.items[0]["id"], "canonical": "바른말"}])
        self.assertIn("바른말 = 잘못어", self.master.read_text(encoding="utf-8"))
        self.assertIn("바른말를 씁니다", self.file("회의.txt"))   # 표기만 바꾼다 (조사는 원문 그대로)

    def test_a_proposal_that_changed_meanwhile_is_not_decided_blindly(self):
        (self.library / "회의_term-suggestions.txt").write_text(PROPOSALS.replace("정식어 = 잘못어", "정식어 = 딴말"), encoding="utf-8")
        status, answer = self.decide(accept=[{"id": self.items[0]["id"]}])
        self.assertEqual(status, 409)
        self.assertFalse(self.master.exists())

    def test_the_master_must_be_named_properly(self):
        for terms in ("../밖", "a/b", ".숨김", "proj.rejected", "", "Z:evil", "새: 것", "nul"):
            status, _ = self.post(f"/api/meetings/{self.id}/proposals", {"terms": terms, "accept": [{"id": self.items[0]["id"]}]})
            self.assertEqual(status, 409, terms)
        self.assertEqual(list(self.data.rglob("*.txt")), [])


class TermMasterTest(PeopleCase):
    def setUp(self):
        super().setUp()
        (self.data / "terms").mkdir(parents=True)
        self.master = self.data / "terms" / "proj.txt"
        self.master.write_text("# 프로젝트\n정식어 = 잘못어\n", encoding="utf-8")

    def save(self, **data):
        return self.post("/api/terms", {"name": "proj", **data})

    def test_a_master_is_read_for_editing(self):
        self.assertEqual(self.json("GET", "/api/terms?name=proj")[1], {"name": "proj", "exists": True, "text": "# 프로젝트\n정식어 = 잘못어\n"})
        self.assertEqual(self.json("GET", "/api/terms?name=%EC%83%88%EA%B2%83")[1], {"name": "새것", "exists": False, "text": ""})

    def test_saving_keeps_the_previous_text_once(self):
        status, done = self.save(text="정식어 = 잘못어, 틀린어\n새말\n")
        self.assertEqual((status, done["saved"], done["problems"], done["terms"]), (200, True, [], 2))
        self.assertEqual(self.master.read_text(encoding="utf-8"), "정식어 = 잘못어, 틀린어\n새말\n")
        self.assertEqual((self.data / "terms" / ".previous" / "proj.txt").read_text(encoding="utf-8"), "# 프로젝트\n정식어 = 잘못어\n")
        self.assertEqual(self.json("GET", "/api/options")[1]["masters"], ["proj"])   # 이전 글은 마스터로 세지 않는다

    def test_problems_are_shown_before_anything_is_saved(self):
        text = "정식어 = 잘못어\n다른말 = 잘못어\n"   # 같은 표기가 두 용어에
        status, done = self.save(text=text)
        self.assertEqual((status, done["saved"], len(done["problems"])), (200, False, 1))
        self.assertEqual(self.master.read_text(encoding="utf-8"), "# 프로젝트\n정식어 = 잘못어\n")
        status, done = self.save(text=text, anyway=True)
        self.assertEqual((status, done["saved"]), (200, True))
        self.assertEqual(self.master.read_text(encoding="utf-8"), text)

    def test_a_new_master_can_be_started(self):
        status, done = self.post("/api/terms", {"name": "새것", "text": "첫말\n"})
        self.assertEqual((status, done["saved"]), (200, True))
        self.assertEqual(self.json("GET", "/api/options")[1]["masters"], ["proj", "새것"])

    def test_names_that_would_leave_the_folder_are_refused(self):
        for name in ("../밖", "a/b", ".숨김", "proj.rejected", "", "x" * 200):
            self.assertEqual(self.post("/api/terms", {"name": name, "text": "말\n"})[0], 409, name)
            self.assertEqual(self.json("GET", "/api/terms?name=" + __import__("urllib.parse").parse.quote(name))[0], 409, name)
        self.assertEqual(sorted(p.name for p in self.data.rglob("*") if p.is_file()), ["proj.txt"])

    def test_names_that_windows_cannot_keep_as_a_file_are_refused_on_both_systems(self):
        # Windows에서 「:」 뒤는 다른 스트림이나 드라이브로 읽힌다: 저장됐다고 하고 목록에서 사라졌다
        for name in ("회의: 용어", "Z:evil", "a*b", "what?", 'a"b', "a<b", "a>b", "a|b", "NUL", "con", "COM1", "nul.old"):
            with self.subTest(name):
                status, answer = self.post("/api/terms", {"name": name, "text": "말\n"})
                self.assertEqual((status, answer["error"]), (409, "용어 마스터 이름으로 사용할 수 없습니다. 문자와 숫자로 짧게 입력하세요 (예: proj)."))
                self.assertEqual(self.json("GET", "/api/terms?name=" + __import__("urllib.parse").parse.quote(name))[0], 409)
        self.assertEqual(sorted(p.name for p in self.data.rglob("*")), ["proj.txt", "terms"])
        self.assertEqual(self.json("GET", "/api/options")[1]["masters"], ["proj"])

    @unittest.skipIf(os.name == "nt", "Windows에는 이런 이름의 파일이 있을 수 없다")
    def test_an_old_master_with_such_a_name_still_opens_where_the_system_keeps_it(self):
        (self.data / "terms" / "옛: 이름.txt").write_text("말\n", encoding="utf-8")
        name = __import__("urllib.parse").parse.quote("옛: 이름")
        self.assertEqual(self.json("GET", "/api/terms?name=" + name)[1]["exists"], True)
        self.assertEqual(self.post("/api/terms", {"name": "옛: 이름", "text": "새말\n"})[0], 200)
        with mock.patch.object(actions, "WINDOWS", True):
            self.assertEqual(self.json("GET", "/api/terms?name=" + name)[0], 409)

    def test_the_hint_report_comes_from_the_same_command_as_the_terminal(self):
        # 진짜 명령을 띄운다. Mac에서는 받아쓰기 패키지를 불러오는데, 갓 깐 환경에서 처음 불러올 때는 6초쯤 걸리고 PC가 바쁘면 더 걸린다
        status, done = self.post("/api/terms/check", {"name": "proj"}, timeout=60)
        self.assertEqual(status, 200)
        self.assertIn("용어 1개, 잘못된 표기 1개", done["report"])
        # 토큰은 Mac에서는 패키지에 든 토크나이저로 세고, Windows에서는 받아 둔 모델의 것으로 센다(이 테스트의 임시 홈에는 모델이 없다)
        self.assertIn("힌트: 전부" if sys.platform == "darwin" else "힌트: 받아쓰기 모델이 아직", done["report"])
