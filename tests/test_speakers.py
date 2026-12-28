import contextlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import home  # noqa: E402
import speakers  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402


def unit(*v):
    a = np.array(v, dtype=np.float32)
    return a / np.linalg.norm(a)


X, Y, Z = unit(1, 0, 0), unit(0, 1, 0), unit(0, 0, 1)
HEAD = "# Speaker separation (estimated) — speakers: 2 / source: 회의.mov\n# Speaking time: Speaker A 00:01:05, Speaker B 00:00:20\n"
BODY = "\n[00:00:05] Speaker A: おはようございます\n\n[00:01:10] Speaker B: 渡辺です\n\n"


# 깨진 목소리 마스터: 빈 파일, 쓰다가 끊긴 것, 꼴이 다른 것
DAMAGED = ("", '{"version": 1, "people": {"渡辺": {"voices": [{"vector": [0.1, 0.', "[]", "{}", '{"people": null}', '{"people": ["渡辺"]}',
           '{"people": {"渡辺": {}}}', '{"people": {"渡辺": {"voices": [{"from": "회의.mov"}]}}}', '{"people": {"渡辺": {"voices": [{"vector": ["x"], "from": "회의.mov"}]}}}')


class MatchTest(unittest.TestCase):
    PEOPLE = {"渡辺": [X], "田中": [Y]}

    def test_names_the_cluster_that_sounds_like_a_known_person(self):
        got = speakers.match({"A": unit(1, 0.2, 0), "B": Z}, self.PEOPLE)
        self.assertEqual(list(got), ["A"])
        self.assertEqual(got["A"][0], "渡辺")
        self.assertAlmostEqual(got["A"][1], 0.98, places=2)

    def test_a_person_with_several_voices_matches_by_the_closest(self):
        got = speakers.match({"A": Z}, {"渡辺": [X, unit(0, 0.1, 1)]})
        self.assertEqual(got["A"][0], "渡辺")

    def test_no_name_below_the_threshold(self):
        self.assertEqual(speakers.match({"A": unit(1, 1, 1)}, self.PEOPLE, threshold=0.6), {})

    def test_no_name_when_two_people_are_about_as_close(self):
        self.assertEqual(speakers.match({"A": unit(1, 0.97, 0)}, self.PEOPLE), {})

    def test_one_person_names_only_the_closest_cluster(self):
        got = speakers.match({"A": unit(1, 0.3, 0), "B": unit(1, 0.1, 0)}, self.PEOPLE)
        self.assertEqual({k: v[0] for k, v in got.items()}, {"B": "渡辺"})

    def test_empty_master_names_nobody(self):
        self.assertEqual(speakers.match({"A": X}, {}), {})


class HeaderTest(unittest.TestCase):
    def test_no_names_yet(self):
        self.assertEqual(speakers.read_names(HEAD + BODY), ({}, {}))

    def test_names_are_written_after_the_header_and_read_back(self):
        text = speakers.write_names(HEAD + BODY, {"A": "渡辺"}, {"B": ("田中", 0.724)})
        self.assertEqual(text, HEAD + "# Names: Speaker A=渡辺\n# Names (guessed): Speaker B=田中 0.72\n" + BODY)
        self.assertEqual(speakers.read_names(text), ({"A": "渡辺"}, {"B": ("田中", 0.72)}))

    def test_writing_again_replaces_the_old_lines(self):
        once = speakers.write_names(HEAD + BODY, {"A": "渡辺"}, {"B": ("田中", 0.7)})
        twice = speakers.write_names(once, {"A": "渡辺", "B": "鈴木"}, {"B": ("田中", 0.7)})
        self.assertEqual(twice, HEAD + "# Names: Speaker A=渡辺, Speaker B=鈴木\n" + BODY)  # 확정한 화자의 추정은 뺀다

    def test_body_is_never_touched(self):
        text = speakers.write_names(HEAD + BODY, {"A": "渡辺"}, {})
        self.assertTrue(text.endswith(BODY))

    def test_name_with_reserved_characters_is_refused(self):
        for bad in ["a=b", "a,b", "", "  "]:
            with self.assertRaises(ValueError):
                speakers.check_name(bad)
        self.assertEqual(speakers.check_name(" 渡辺 "), "渡辺")


class MasterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = self.tmp / "speakers" / "voices.json"

    def test_missing_master_is_empty(self):
        self.assertEqual(speakers.people(speakers.load(self.path)), {})

    def test_learned_voice_survives_saving(self):
        master = speakers.load(self.path)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=65.4, day="2026-12-10")
        speakers.save(self.path, master)
        again = speakers.load(self.path)
        self.assertEqual(list(speakers.people(again)), ["渡辺"])
        np.testing.assert_allclose(speakers.people(again)["渡辺"][0], X, atol=1e-4)
        self.assertEqual(again["people"]["渡辺"]["voices"][0]["from"], "회의.mov")

    def test_the_same_recording_learned_twice_is_kept_once(self):
        master = speakers.load(self.path)
        for _ in range(2):
            speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        speakers.learn(master, "渡辺", unit(1, 0.5, 0), source="다른 회의.mov", seconds=30, day="2026-12-11")
        self.assertEqual(len(master["people"]["渡辺"]["voices"]), 2)

    def test_forget_removes_the_person(self):
        master = speakers.load(self.path)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        self.assertTrue(speakers.forget(master, "渡辺"))
        self.assertFalse(speakers.forget(master, "渡辺"))
        self.assertEqual(speakers.people(master), {})

    def test_a_damaged_master_names_nobody_and_is_left_alone(self):
        self.path.parent.mkdir()
        for text in DAMAGED:
            with self.subTest(text):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(speakers.people(speakers.load(self.path)), {})
                self.assertEqual(([p.name for p in self.path.parent.iterdir()], self.path.read_text(encoding="utf-8")), (["voices.json"], text))

    def test_a_master_that_cannot_be_opened_names_nobody_but_is_not_replaced(self):
        """잠깐 읽지 못한 것을 빈 것으로 알고 저장하면 기억한 목소리가 모두 사라진다"""
        self.path.mkdir(parents=True)   # 열 수 없는 자리
        self.assertEqual(speakers.people(speakers.load(self.path)), {})
        with self.assertRaises(OSError):
            speakers.load_to_change(self.path)

    def test_a_master_written_by_a_newer_version_is_left_alone(self):
        """데이터 폴더를 두 PC가 같이 쓰면 한쪽만 업데이트한 때가 있다. 새 꼴의 파일을 깨진 것으로 알고 치우면 기억한 목소리가 사라진다"""
        self.path.parent.mkdir()
        text = json.dumps({"version": 2, "people": {"渡辺": {"voices": []}}})
        self.path.write_text(text, encoding="utf-8")
        self.assertEqual(speakers.people(speakers.load(self.path)), {})
        with self.assertRaisesRegex(OSError, "더 새 버전"):
            speakers.load_to_change(self.path)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [self.path.name])
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_a_damaged_master_is_kept_beside_before_a_new_one_is_written(self):
        self.path.parent.mkdir()
        for text in ("깨진 것", "또 깨진 것"):
            self.path.write_text(text, encoding="utf-8")
            master = speakers.load_to_change(self.path)
            speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
            speakers.save(self.path, master)
            self.assertEqual(list(speakers.people(speakers.load(self.path))), ["渡辺"])
        self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in self.path.parent.iterdir() if p != self.path},
                         {"voices.damaged.json": "깨진 것", "voices.damaged (2).json": "또 깨진 것"})

    def test_saving_that_stops_halfway_leaves_the_old_master(self):
        master = speakers.load(self.path)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        speakers.save(self.path, master)
        before = self.path.read_bytes()
        with self.assertRaises(TypeError):
            speakers.save(self.path, {**master, "쓰다가": object()})
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_file_another_program_is_reading_is_still_saved(self):
        """Windows는 다른 프로그램이 열어 둔 파일을 바꿔 끼우지 못하게 한다(쓰는 것은 된다)"""
        master = speakers.load(self.path)
        speakers.save(self.path, master)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        with mock.patch.object(speakers.os, "replace", side_effect=PermissionError("열려 있다")):
            speakers.save(self.path, master)
        self.assertEqual((list(speakers.people(speakers.load(self.path))), [p.name for p in self.path.parent.iterdir()]), (["渡辺"], ["voices.json"]))

    @unittest.skipIf(os.name == "nt", "Windows에서는 링크를 만들 권한이 따로 있어야 한다")
    def test_a_linked_master_stays_a_link(self):
        """다른 폴더(동기화 등)의 파일을 링크로 쓰는 사람의 것을 이 폴더의 파일로 바꿔 버리지 않는다"""
        real = self.tmp / "동기화" / "내 목소리.json"
        real.parent.mkdir()
        real.parent.chmod(0o755)
        self.path.parent.mkdir()
        self.path.symlink_to(real)
        real.write_text("깨진 것", encoding="utf-8")
        master = speakers.load_to_change(self.path)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        speakers.save(self.path, master)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(list(speakers.people(speakers.load(real))), ["渡辺"])
        self.assertEqual((real.with_name("voices.damaged.json").read_text(encoding="utf-8"), stat.S_IMODE(real.parent.stat().st_mode)), ("깨진 것", 0o755))

    @unittest.skipIf(os.name == "nt", "Windows의 사용자 폴더는 다른 계정이 읽지 못한다")
    def test_other_accounts_cannot_read_the_voices(self):
        data = self.path.parent.parent
        data.chmod(0o755)
        mode = lambda p: stat.S_IMODE(p.stat().st_mode)   # noqa: E731
        master = speakers.load(self.path)
        speakers.save(self.path, master)
        self.assertEqual((mode(self.path.parent), mode(self.path), mode(data)), (0o700, 0o600, 0o755))   # 데이터 폴더는 일부러 같이 쓰는 것일 수 있다
        self.path.parent.chmod(0o755)   # 전에 만든 것도 저장할 때 조인다
        self.path.chmod(0o644)
        speakers.save(self.path, master)
        self.assertEqual((mode(self.path.parent), mode(self.path)), (0o700, 0o600))
        self.path.write_text("깨진 것", encoding="utf-8")
        self.path.chmod(0o644)
        speakers.load_to_change(self.path)
        self.assertEqual(mode(self.path.with_name("voices.damaged.json")), 0o600)

    def test_a_folder_that_takes_no_permissions_still_keeps_the_voices(self):
        master = speakers.load(self.path)
        speakers.learn(master, "渡辺", X, source="회의.mov", seconds=60, day="2026-12-10")
        with mock.patch.object(speakers.os, "chmod", side_effect=PermissionError("네트워크 폴더")):
            speakers.save(self.path, master)
        self.assertEqual(list(speakers.people(speakers.load(self.path))), ["渡辺"])

    def test_cluster_voices_round_trip(self):
        side = self.tmp / "회의_speakers.json"
        speakers.save_clusters(side, {"A": X, "B": Y}, {"A": 65.0, "B": 20.0}, source="회의.mov")
        vectors, seconds, source = speakers.load_clusters(side)
        np.testing.assert_allclose(vectors["B"], Y, atol=1e-4)
        self.assertEqual((seconds, source), ({"A": 65.0, "B": 20.0}, "회의.mov"))


class AfterDiarizeTest(unittest.TestCase):
    """화자 구분이 끝나면: 묶음별 목소리를 옆에 적고, 마스터에 아는 사람이 있으면 추정 이름을 머리줄에 적는다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        home.write_data_dir(self.tmp / "data")
        self.file = self.tmp / "회의_speakers.txt"
        self.file.write_text(HEAD + BODY, encoding="utf-8")

    def test_cluster_voices_are_saved_in_app_data_by_the_speaker_file(self):
        said = speakers.after_diarize(self.file, {"A": X, "B": Y}, {"A": 65.0, "B": 20.0}, "회의.mov")
        vectors, _, source = speakers.load_clusters(self.tmp / "app-data" / "회의_speakers.json")
        self.assertEqual((sorted(vectors), source), (["A", "B"], "회의.mov"))
        self.assertEqual(said, [])
        self.assertEqual(self.file.read_text(encoding="utf-8"), HEAD + BODY)

    def test_known_voice_gets_a_guessed_name(self):
        master = speakers.load(speakers.master_path())
        speakers.learn(master, "渡辺", Y, source="지난 회의.mov", seconds=60, day="2026-12-01")
        speakers.save(speakers.master_path(), master)
        said = speakers.after_diarize(self.file, {"A": X, "B": unit(0, 1, 0.1)}, {"A": 65.0, "B": 20.0}, "회의.mov")
        self.assertEqual(speakers.read_names(self.file.read_text(encoding="utf-8")), ({}, {"B": ("渡辺", 1.0)}))
        self.assertEqual(said, ["화자B=渡辺 1.00"])
        self.assertEqual(speakers.master_path(), self.tmp / "data" / "speakers" / "voices.json")


class SpeakersCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        home.write_data_dir(self.tmp / "data")
        self.first = self.meeting("회의1", {"A": X, "B": Y})
        self.second = self.meeting("회의2", {"A": unit(0.1, 1, 0), "B": Z})  # 회의2의 화자A는 회의1의 화자B와 같은 목소리

    def meeting(self, name, vectors):
        (self.tmp / f"{name}.txt").write_text("[00:00:05] おはようございます\n[00:01:10] 渡辺です\n", encoding="utf-8")
        path = self.tmp / f"{name}_speakers.txt"
        path.write_text(HEAD + BODY, encoding="utf-8")
        speakers.save_clusters(speakers.clusters_path(path), vectors, {"A": 65.0, "B": 20.0}, f"{name}.mov")
        return path

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()

    def names(self, path):
        return speakers.read_names(path.read_text(encoding="utf-8"))

    def master(self):
        return speakers.load(speakers.master_path())

    def test_naming_writes_the_header_and_remembers_the_voice(self):
        code, out = self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(self.first), ({"B": "渡辺"}, {}))
        voices = self.master()["people"]["渡辺"]["voices"]
        self.assertEqual([(v["from"], v["seconds"]) for v in voices], [("회의1.mov", 20.0)])
        self.assertTrue(self.first.read_text(encoding="utf-8").endswith(BODY))

    def test_any_file_of_the_meeting_can_be_given(self):
        code, out = self.run_cli("speakers", "name", self.tmp / "회의1.mov", "A=田中")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(self.first)[0], {"A": "田中"})

    def test_naming_one_speaker_later_keeps_the_earlier_names(self):
        self.run_cli("speakers", "name", self.first, "A=田中")
        self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.assertEqual(self.names(self.first)[0], {"A": "田中", "B": "渡辺"})

    def test_correcting_a_name_moves_the_voice_to_the_new_name(self):
        self.run_cli("speakers", "name", self.first, "B=田中")
        self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.assertEqual(list(self.master()["people"]), ["渡辺"])

    def test_naming_over_a_damaged_master_keeps_a_copy_of_it(self):
        speakers.master_path().parent.mkdir(parents=True)
        speakers.master_path().write_text('{"people": {"田中', encoding="utf-8")
        code, out = self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.assertEqual((code, list(self.master()["people"])), (0, ["渡辺"]), out)
        self.assertEqual(speakers.master_path().with_name("voices.damaged.json").read_text(encoding="utf-8"), '{"people": {"田中')

    def test_a_damaged_master_is_told_instead_of_saying_nobody_is_there(self):
        speakers.master_path().parent.mkdir(parents=True)
        speakers.master_path().write_text('{"people": {"田中', encoding="utf-8")
        for args in (("list",), ("forget", "田中")):
            code, out = self.run_cli("speakers", *args)
            self.assertEqual(code, 1, out)
            self.assertIn(f"목소리 마스터를 읽지 못했습니다(깨졌거나 열 수 없는 파일): {speakers.master_path()}", out)
        self.assertEqual(speakers.master_path().read_text(encoding="utf-8"), '{"people": {"田中')

    def test_unknown_speaker_label_changes_nothing(self):
        code, out = self.run_cli("speakers", "name", self.first, "A=田中", "C=鈴木")
        self.assertEqual(code, 1)
        self.assertIn("화자C", out)
        self.assertEqual(self.names(self.first), ({}, {}))
        self.assertEqual(self.master()["people"], {})

    def test_no_learn_only_writes_the_header(self):
        self.run_cli("speakers", "name", self.first, "B=渡辺", "--no-learn")
        self.assertEqual(self.names(self.first)[0], {"B": "渡辺"})
        self.assertEqual(self.master()["people"], {})

    def test_without_cluster_voices_the_name_is_written_but_not_learned(self):
        speakers.clusters_path(self.first).unlink()
        code, out = self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(self.first)[0], {"B": "渡辺"})
        self.assertIn(words.tool("diarize"), out)   # Mac은 diarize.sh, Windows는 diarize.cmd

    def test_a_learned_voice_is_recognised_in_the_next_meeting(self):
        self.run_cli("speakers", "name", self.first, "B=渡辺")
        code, out = self.run_cli("speakers", "match", self.second)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names(self.second), ({}, {"A": ("渡辺", 1.0)}))
        self.assertIn("화자A=渡辺", out)

    def test_an_empty_name_takes_the_name_back_and_forgets_that_voice(self):
        self.run_cli("speakers", "name", self.first, "A=佐藤", "B=渡辺")
        done = speakers.rename(self.first, {"B": ""})
        self.assertEqual((done["named"], done["cleared"]), ({}, ["B"]))
        self.assertEqual(self.names(self.first), ({"A": "佐藤"}, {}))
        self.assertEqual(list(self.master()["people"]), ["佐藤"])   # 渡辺로 배운 이 회의의 목소리는 잊는다

    def test_an_empty_name_drops_a_wrong_guess(self):
        self.run_cli("speakers", "name", self.first, "B=渡辺")
        self.run_cli("speakers", "match", self.second)
        self.assertEqual(self.names(self.second)[1]["A"][0], "渡辺")
        speakers.rename(self.second, {"A": ""})
        self.assertEqual(self.names(self.second), ({}, {}))
        self.assertEqual(list(self.master()["people"]), ["渡辺"])   # 다른 회의에서 배운 목소리는 그대로

    def test_rename_refuses_a_speaker_that_is_not_in_the_meeting(self):
        with self.assertRaises(ValueError):
            speakers.rename(self.first, {"A": "佐藤", "Q": "渡辺"})
        self.assertEqual(self.names(self.first), ({}, {}))

    def test_list_and_forget(self):
        self.run_cli("speakers", "name", self.first, "B=渡辺", "A=田中")
        _, out = self.run_cli("speakers", "list")
        self.assertIn("渡辺", out)
        self.assertIn("田中", out)
        code, _ = self.run_cli("speakers", "forget", "渡辺")
        self.assertEqual(code, 0)
        self.assertEqual(list(self.master()["people"]), ["田中"])
        code, _ = self.run_cli("speakers", "forget", "없는사람")
        self.assertEqual(code, 1)

    def test_meeting_without_speaker_file_is_explained(self):
        (self.tmp / "회의3.txt").write_text("[00:00:05] x\n", encoding="utf-8")
        code, out = self.run_cli("speakers", "name", self.tmp / "회의3.txt", "A=田中")
        self.assertEqual(code, 1)
        self.assertIn(words.tool("diarize"), out)   # Mac은 diarize.sh, Windows는 diarize.cmd


if __name__ == "__main__":
    unittest.main()
