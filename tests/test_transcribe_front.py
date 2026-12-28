"""받아쓰기의 앞단(scribe/transcribe.py): 인자, 용어, 출력 줄의 순서, 결과 파일. 엔진은 가짜다(모델을 읽지 않는다).

엔진이 무엇이든(Mac의 mlx-whisper, Windows의 faster-whisper) 사람이 보는 줄과 결과 파일은 앞단이 만든다.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
import transcribe  # noqa: E402

SR = 16000


class FakeEngine:
    """엔진 모듈과 엔진을 한 몸으로 흉내 낸다 (scribe/engines.py에 적힌 약속)"""

    ABOUT = "가짜 엔진"

    def __init__(self, lines=(), segments=None, lang="ko", speech=True):
        self.lines = list(lines)            # 도는 동안 내보내는 줄 (시작 시각, 글자)
        self.segments = segments            # 끝난 뒤의 구간. None이면 lines에서 만든다
        self.lang, self.speech = lang, speech
        self.calls = []

    def load(self, name):
        self.calls.append(("load", name))
        print("  (엔진이 모델을 읽으며 하는 말)", flush=True)
        return self

    def prepare(self, audio, lang=None, vad=True):
        self.calls.append(("prepare", len(audio), lang, vad))
        self.has_speech = self.speech
        return lang or (self.lang if self.speech else None)

    def encode(self, text):
        return list(text)   # 글자 하나가 토큰 하나

    def transcribe(self, on_line, tokens=None, words=None):
        self.calls.append(("transcribe", len(tokens or []), words))
        for start, text in self.lines:
            on_line(start, text)
        if self.segments is not None:
            return [dict(s) for s in self.segments]
        return [{"start": start, "end": start + 2.5, "text": text} for start, text in self.lines]


class FrontCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, support.env(self.tmp, drop=("SCRIBE_PROGRESS",), MEETING_SCRIBE_HOME=self.tmp / "data"), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.media = self.tmp / "회의.mov"
        self.media.write_bytes(b"mov")
        self.audio = np.zeros(SR * 65, np.float32)   # 1분 5초
        loader = mock.patch.object(transcribe, "load_audio", lambda path: self.audio)
        loader.start()
        self.addCleanup(loader.stop)

    def run_front(self, engine, *argv):
        """→ (종료 코드, 출력 줄들). 종료 코드는 끝까지 갔으면 0, sys.exit(글)이면 그 글"""
        out = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out):
            try:
                transcribe.main([str(self.media), *map(str, argv)], engine=engine)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines()

    def read(self, name):
        return (self.tmp / name).read_text(encoding="utf-8")


class OutputTest(FrontCase):
    LINES = [(1.0, "안녕하세요"), (61.5, "시작하겠습니다")]

    def test_the_lines_come_in_the_agreed_order(self):
        code, out = self.run_front(FakeEngine(self.LINES))
        self.assertEqual(code, 0)
        self.assertEqual(out[:5], ["[모델 로드] large-v3 (가짜 엔진)", "  (엔진이 모델을 읽으며 하는 말)", "[언어] ko / 길이 00:01:05.000",
                                   "[00:00:01] 안녕하세요", "[00:01:01] 시작하겠습니다"])
        self.assertRegex(out[5], r"^\[완료\] \d+초$")
        self.assertEqual(out[6:], [f"  {self.tmp / '회의.txt'}", f"  {self.tmp / '회의.srt'}"])

    def test_the_result_files_hold_the_segments(self):
        self.run_front(FakeEngine(self.LINES))
        self.assertEqual(self.read("회의.txt"), "[00:00:01] 안녕하세요\n[00:01:01] 시작하겠습니다\n")
        self.assertEqual(self.read("회의.srt"), "1\n00:00:01,000 --> 00:00:03,500\n안녕하세요\n\n"
                                               "2\n00:01:01,500 --> 00:01:04,000\n시작하겠습니다\n\n")

    def test_the_engine_is_told_the_model_the_language_and_whether_to_find_speech(self):
        engine = FakeEngine(self.LINES)
        self.run_front(engine, "--model", "small", "--lang", "ja", "--no-vad")
        self.assertEqual(engine.calls[:2], [("load", "small"), ("prepare", SR * 65, "ja", False)])
        engine = FakeEngine(self.LINES)
        _, out = self.run_front(engine)
        self.assertEqual(engine.calls[:2], [("load", "large-v3"), ("prepare", SR * 65, None, True)])

    def test_results_go_to_the_folder_asked_for(self):
        self.run_front(FakeEngine(self.LINES), "--out", self.tmp / "결과" / "깊이")
        self.assertTrue((self.tmp / "결과" / "깊이" / "회의.txt").is_file())
        self.assertFalse((self.tmp / "회의.txt").exists())

    def test_results_are_named_in_the_composed_form(self):
        self.media = self.tmp / (unicodedata.normalize("NFD", "주간 회의") + ".mov")
        self.media.write_bytes(b"mov")
        self.run_front(FakeEngine(self.LINES))
        names = sorted(p.name for p in self.tmp.glob("*.txt"))
        self.assertEqual(names, [unicodedata.normalize("NFC", "주간 회의.txt")])

    def test_the_lines_shown_while_it_runs_need_not_be_the_final_segments(self):
        """엔진이 도는 동안 내보내는 줄은 진행을 보이는 것이다. 결과 파일에는 엔진이 끝나고 돌려준 구간만 들어간다."""
        engine = FakeEngine([(1.0, "하나"), (5.0, "둘"), (40.0, "지어낸 말")], segments=[{"start": 1.0, "end": 4.0, "text": "하나"}])
        _, out = self.run_front(engine)
        self.assertEqual([ln for ln in out if ln.startswith("[00:")], ["[00:00:01] 하나", "[00:00:05] 둘", "[00:00:40] 지어낸 말"])
        self.assertEqual(self.read("회의.txt"), "[00:00:01] 하나\n")

    def test_progress_marks_for_the_app_come_only_when_asked(self):
        _, out = self.run_front(FakeEngine(self.LINES))
        self.assertEqual([ln for ln in out if ln.startswith("@progress")], [])
        with mock.patch.dict(os.environ, {"SCRIBE_PROGRESS": "1"}):
            _, out = self.run_front(FakeEngine(self.LINES))
        marks = [json.loads(ln.split(" ", 1)[1]) for ln in out if ln.startswith("@progress")]
        self.assertEqual(marks, [{"stage": "load"}, {"stage": "transcribe", "done": 0.0, "total": 65.0},
                                 {"stage": "transcribe", "done": 1.0, "total": 65.0}, {"stage": "transcribe", "done": 61.5, "total": 65.0}])
        self.assertLess(out.index("@progress {\"stage\": \"load\"}"), out.index("  (엔진이 모델을 읽으며 하는 말)"))


class OtherFilesTest(FrontCase):
    """결과의 이름으로 이미 있는 파일: 이 프로그램이 쓴 그대로면 새로 쓰고, 아니면 비켜 둔다"""

    LINES = [(1.0, "안녕하세요"), (61.5, "시작하겠습니다")]
    TXT = "[00:00:01] 안녕하세요\n[00:01:01] 시작하겠습니다\n"
    SRT = "1\n00:00:01,000 --> 00:00:03,500\n안녕하세요\n\n2\n00:01:01,500 --> 00:01:04,000\n시작하겠습니다\n\n"

    def put(self, name, data):
        (self.tmp / name).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    def aside(self):
        return {p.name: p.read_bytes() for p in self.tmp.iterdir() if "set-aside" in p.name}

    def clear(self):
        for p in [*self.tmp.glob("*.txt"), *self.tmp.glob("*.srt")]:
            p.unlink()

    def test_a_file_of_someone_with_the_same_name_is_set_aside(self):
        mine = "면담 메모\r\n- 다음에 물어볼 것\r\n".encode("cp949")
        self.put("회의.txt", mine)
        code, out = self.run_front(FakeEngine(self.LINES))
        self.assertEqual(code, 0)
        self.assertEqual(self.aside(), {"회의_set-aside.txt": mine})
        self.assertEqual((self.read("회의.txt"), self.read("회의.srt")), (self.TXT, self.SRT))
        self.assertIn(f"  {self.tmp / '회의_set-aside.txt'}", out)   # 어디로 갔는지 말한다
        # 그다음에는 이 프로그램이 쓴 것뿐이라 그대로 새로 쓴다
        _, out = self.run_front(FakeEngine([(2.0, "다시")]))
        self.assertEqual((list(self.aside()), self.read("회의.txt")), (["회의_set-aside.txt"], "[00:00:02] 다시\n"))
        self.assertNotIn("set-aside", "\n".join(out))

    def test_files_set_aside_before_are_not_overwritten(self):
        self.put("회의_set-aside.txt", "처음 것")
        self.put("회의_set-aside.2.srt", "둘째 것")
        self.put("회의.txt", "메모")
        self.put("회의.srt", "1\n00:00:09,000 --> 00:00:10,000\n다른 도구의 자막\n\n")
        self.run_front(FakeEngine(self.LINES))
        self.assertEqual({n: b.decode("utf-8") for n, b in self.aside().items()},   # 둘은 같은 번호로 간다
                         {"회의_set-aside.txt": "처음 것", "회의_set-aside.2.srt": "둘째 것", "회의_set-aside.3.txt": "메모",
                          "회의_set-aside.3.srt": "1\n00:00:09,000 --> 00:00:10,000\n다른 도구의 자막\n\n"})

    def test_what_is_not_as_this_program_wrote_it(self):
        for name, txt, srt in (
                ("자막만", None, self.SRT),
                ("시각이 있는 메모", self.TXT, None),
                ("시각이 다른 메모", self.TXT.replace("[00:00:01]", "[00:00:07]"), self.SRT),
                ("고친 받아쓰기", self.TXT.replace("시작하겠습니다", "시작합니다"), self.SRT),
                ("한 줄 적어 넣은 것", "내 메모\n" + self.TXT, self.SRT),
                ("자막에 적어 넣은 것", self.TXT, self.SRT + "내 메모\n"),
                ("줄을 지운 것", self.TXT.splitlines(True)[0], self.SRT)):
            with self.subTest(name):
                self.clear()
                want = {}
                for tail, text in ((".txt", txt), (".srt", srt)):
                    if text is not None:
                        self.put("회의" + tail, text)
                        want["회의_set-aside" + tail] = text.encode("utf-8")
                self.run_front(FakeEngine([(3.0, "새로 받아쓴 것")]))
                self.assertEqual(self.aside(), want)
                self.assertEqual(self.read("회의.txt"), "[00:00:03] 새로 받아쓴 것\n")

    def test_what_this_program_wrote_is_written_over(self):
        crlf = lambda text: text.replace("\n", "\r\n").encode("utf-8")   # noqa: E731
        for name, txt, srt in (
                ("그대로", self.TXT, self.SRT), ("Windows에서 쓴 것", crlf(self.TXT), crlf(self.SRT)),
                ("편집기가 BOM을 붙인 것", b"\xef\xbb\xbf" + self.TXT.encode("utf-8"), self.SRT),
                ("말소리가 없던 것", "", ""),
                ("올림한 시각", "[00:00:01] 가\n", "1\n00:00:02,000 --> 00:00:03,000\n가\n\n"),   # 1.9996초: .txt는 버림, .srt는 반올림
                ("한 시간이 넘는 것", "[101:00:01] # 가 --> 나\n", "1\n101:00:01,250 --> 101:00:03,000\n# 가 --> 나\n\n")):
            with self.subTest(name):
                self.clear()
                self.put("회의.txt", txt)
                self.put("회의.srt", srt)
                _, out = self.run_front(FakeEngine([(3.0, "새로")]))
                self.assertEqual((self.aside(), self.read("회의.txt")), ({}, "[00:00:03] 새로\n"))
                self.assertNotIn("set-aside", "\n".join(out))

    def test_results_after_replacing_terms_are_still_its_own(self):
        import terms
        self.run_front(FakeEngine(self.LINES))
        fix = terms.Replacer(terms.parse("인사 = 안녕하세요"))
        for name in ("회의.txt", "회의.srt"):
            (self.tmp / name).write_text(terms.apply_to_lines(self.read(name), fix), encoding="utf-8")
        self.assertIn("인사", self.read("회의.txt"))
        self.run_front(FakeEngine(self.LINES))
        self.assertEqual(self.aside(), {})

    def test_nothing_is_moved_when_the_recording_cannot_be_transcribed(self):
        self.put("회의.txt", "메모")
        self.audio = np.zeros(0, np.float32)
        self.run_front(FakeEngine())
        self.assertEqual((self.read("회의.txt"), self.aside()), ("메모", {}))

    def test_when_one_of_the_two_cannot_be_moved_neither_is(self):
        """하나만 옮기고 멈추면, 옮긴 것을 말하지 못한 채 끝난다 (Windows에서 다른 프로그램이 자막을 열어 둔 때)"""
        self.put("회의.txt", "메모")
        self.put("회의.srt", "내 자막")
        real = Path.rename

        def rename(path, to):
            if path.suffix == ".srt":
                raise PermissionError(13, "열려 있음", str(path))
            return real(path, to)

        with mock.patch.object(Path, "rename", rename), self.assertRaises(PermissionError):
            self.run_front(FakeEngine(self.LINES))
        self.assertEqual((self.read("회의.txt"), self.read("회의.srt"), self.aside()), ("메모", "내 자막", {}))

    def test_the_app_is_told_without_the_name_of_the_meeting(self):
        self.put("회의.txt", "메모")
        with mock.patch.dict(os.environ, {"SCRIBE_PROGRESS": "1"}):
            _, out = self.run_front(FakeEngine(self.LINES))
        told = [m["message"] for m in (json.loads(ln.split(" ", 1)[1]) for ln in out if ln.startswith("@progress")) if "message" in m]
        self.assertEqual(len(told), 1)
        self.assertIn("…_set-aside.txt", told[0])
        self.assertNotIn("회의_", told[0])


class NoSpeechTest(FrontCase):
    def test_a_recording_without_speech_gives_empty_results_and_no_language(self):
        engine = FakeEngine(speech=False)
        code, out = self.run_front(engine)
        self.assertEqual(code, 0)
        self.assertIn("[언어] - / 길이 00:01:05.000", out)
        self.assertEqual((self.read("회의.txt"), self.read("회의.srt")), ("", ""))
        self.assertNotIn("transcribe", [c[0] for c in engine.calls])
        self.assertRegex(out[-3], r"^\[완료\]")

    def test_a_language_that_was_given_is_still_named(self):
        _, out = self.run_front(FakeEngine(speech=False), "--lang", "ja")
        self.assertIn("[언어] ja / 길이 00:01:05.000", out)


class FailureTest(FrontCase):
    def test_a_missing_file_stops_before_the_model_is_read(self):
        engine = FakeEngine()
        self.media = self.tmp / "없는 파일.mov"
        code, out = self.run_front(engine)
        self.assertIn("파일이 없습니다", code)
        self.assertEqual((out, engine.calls), ([], []))

    def test_a_file_that_cannot_be_read_is_reported_after_the_model_line(self):
        """소리는 모델을 읽은 뒤에 읽는다. 못 읽는 파일이어도 [모델 로드] 줄은 나온 뒤다."""
        def broken(path):
            raise ValueError("no audio stream")
        with mock.patch.object(transcribe, "load_audio", broken):
            code, out = self.run_front(FakeEngine())
        self.assertIn("음성을 읽지 못했습니다", code)
        self.assertIn("ValueError: no audio stream", code)
        self.assertEqual(out[0], "[모델 로드] large-v3 (가짜 엔진)")
        self.assertFalse((self.tmp / "회의.txt").exists())

    def test_an_empty_recording_is_refused(self):
        self.audio = np.zeros(0, np.float32)
        code, _ = self.run_front(FakeEngine())
        self.assertIn("음성이 비어 있습니다", code)

    def test_terms_are_checked_before_the_model_is_read(self):
        engine = FakeEngine()
        code, out = self.run_front(engine, "--terms", self.tmp / "없는 용어.txt")
        self.assertNotEqual(code, 0)
        self.assertEqual((out, engine.calls), ([], []))


class TermsTest(FrontCase):
    LINES = [(1.0, "도커를 씁니다"), (3.0, "쿠버네티스도 씁니다")]

    def master(self, text):
        f = self.tmp / "용어.txt"
        f.write_text(text, encoding="utf-8")
        return f

    def test_the_hint_reaches_the_engine_as_tokens_and_as_words(self):
        engine = FakeEngine(self.LINES)
        _, out = self.run_front(engine, "--terms", self.master("Docker\nKubernetes\n"))
        self.assertEqual(engine.calls[-1], ("transcribe", len(" Docker、Kubernetes"), "Docker、Kubernetes"))
        self.assertIn("[용어] 2개 / 18토큰 (용어.txt)", out)
        self.assertLess(out.index("[언어] ko / 길이 00:01:05.000"), out.index("[용어] 2개 / 18토큰 (용어.txt)"))
        self.assertLess(out.index("[용어] 2개 / 18토큰 (용어.txt)"), out.index("[00:00:01] 도커를 씁니다"))

    def test_terms_that_do_not_fit_are_left_out_of_the_hint_and_said_so(self):
        engine = FakeEngine(self.LINES)
        _, out = self.run_front(engine, "--terms", self.master("가" * 150 + "\n" + "나" * 150 + "\n"))
        self.assertIn("[용어] 2개 중 1개 힌트 / 151토큰 (용어.txt)", out)
        self.assertEqual(engine.calls[-1], ("transcribe", 151, "가" * 150))

    def test_a_comma_list_is_named_as_such(self):
        _, out = self.run_front(FakeEngine(self.LINES), "--terms", "Docker,Kubernetes")
        self.assertIn("[용어] 2개 / 18토큰 (쉼표 목록)", out)

    def test_wrong_spellings_are_replaced_on_screen_and_in_the_files_and_counted_once(self):
        _, out = self.run_front(FakeEngine(self.LINES), "--terms", self.master("Docker = 도커\nKubernetes = 쿠버네티스\n"))
        self.assertIn("[00:00:01] Docker를 씁니다", out)
        self.assertEqual(self.read("회의.txt"), "[00:00:01] Docker를 씁니다\n[00:00:03] Kubernetes도 씁니다\n")
        counted = [ln for ln in out if ln.startswith("[치환]")]
        self.assertEqual(len(counted), 1)
        self.assertIn("1", counted[0])
        self.assertNotIn("2", counted[0])   # 화면에 한 번, 파일에 한 번 바꿨어도 한 번으로 센다
        self.assertLess(out.index(counted[0]), next(i for i, ln in enumerate(out) if ln.startswith("[완료]")))

    def test_replacing_can_be_turned_off(self):
        _, out = self.run_front(FakeEngine(self.LINES), "--terms", self.master("Docker = 도커\n"), "--no-replace")
        self.assertEqual(self.read("회의.txt"), "[00:00:01] 도커를 씁니다\n[00:00:03] 쿠버네티스도 씁니다\n")
        self.assertEqual([ln for ln in out if ln.startswith("[치환]")], [])

    def test_without_terms_the_engine_gets_no_hint(self):
        engine = FakeEngine(self.LINES)
        _, out = self.run_front(engine)
        self.assertEqual(engine.calls[-1], ("transcribe", 0, ""))
        self.assertEqual([ln for ln in out if ln.startswith("[용어]")], [])


class NamesTest(unittest.TestCase):
    """다른 곳이 이 파일에서 찾는 이름들"""

    def test_the_pieces_other_code_and_tests_use_are_still_here(self):
        for name in ("result_name", "real_segments", "progress_printer", "model_repo", "srt_ts", "hms_ms", "main"):
            self.assertTrue(callable(getattr(transcribe, name)), name)

    def test_the_front_does_not_load_an_engine_until_it_runs(self):
        """화면 서버와 테스트가 이 파일을 불러와도 엔진 패키지(mlx, faster-whisper)는 올라오지 않는다."""
        import subprocess
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import transcribe, models, engines; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in ('mlx', 'mlx_whisper', 'faster_whisper', 'ctranslate2', 'engine_mlx', 'engine_fw')))")
        done = subprocess.run([sys.executable, "-c", code, str(Path(transcribe.__file__).parent)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stdout.strip(), "[]", done.stderr)


if __name__ == "__main__":
    unittest.main()
