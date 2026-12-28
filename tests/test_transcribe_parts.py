"""받아쓰기의 작은 조각들: 결과 파일의 이름, 모델이 낸 구간 다듬기 (모델은 돌리지 않는다)"""
import sys
import unicodedata
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import transcribe  # noqa: E402


class ResultNameTest(unittest.TestCase):
    def test_results_take_the_recording_name_without_its_extension(self):
        self.assertEqual(transcribe.result_name("/x/2026-01-02 030405 weekly.v2.mp4"), "2026-01-02 030405 weekly.v2")

    def test_results_are_named_in_the_composed_form_whatever_form_the_recording_is_stored_in(self):
        """macOS의 녹화 도구는 한글·가나 이름을 분리형(NFD)으로 저장한다. 결과까지 그 꼴이면 동기화된 Windows에서 자모가 풀려 보인다."""
        nfd = unicodedata.normalize("NFD", "2026-01-02 030405 주간 デザイン")
        self.assertNotEqual(nfd, unicodedata.normalize("NFC", nfd))
        self.assertEqual(transcribe.result_name(f"/x/{nfd}.mov"), unicodedata.normalize("NFC", nfd))


class RealSegmentsTest(unittest.TestCase):
    """모델이 낸 구간을 실제로 준 소리에 맞춘다.
    마지막 30초 창에 소리가 조금만 남으면 나머지는 무음으로 채워지고, 모델은 거기에 없는 말을 지어내 30초짜리 구간으로 낸다."""

    def seg(self, start, end, text="말"):
        return {"start": start, "end": end, "text": text}

    def test_a_segment_that_starts_in_the_padding_after_the_last_speech_is_not_speech(self):
        said = [self.seg(0.0, 14.2), self.seg(14.2, 29.6), self.seg(30.0, 60.0, "지어낸 문장")]
        got = transcribe.real_segments(said, total=30.27, tail=0.4)
        self.assertEqual([s["text"] for s in got], ["말", "말"])

    def test_no_segment_ends_after_the_audio_does(self):
        got = transcribe.real_segments([self.seg(20.0, 30.0)], total=27.5, tail=0.4)
        self.assertEqual(got, [self.seg(20.0, 27.5)])

    def test_speech_near_the_end_stays_when_nothing_was_added_after_it(self):
        said = [self.seg(0.0, 9.0), self.seg(9.8, 10.0, "네")]
        self.assertEqual(transcribe.real_segments(said, total=10.0, tail=0.0), said)   # VAD를 끈 경우도 이쪽이다

    def test_the_given_segments_are_left_as_they_were(self):
        said = [self.seg(20.0, 30.0)]
        transcribe.real_segments(said, total=27.5, tail=0.4)
        self.assertEqual(said, [self.seg(20.0, 30.0)])


class ProgressLineTest(unittest.TestCase):
    """받아쓰는 동안 화면에 내보내는 줄. 결과 파일에 들어가지 않을 줄은 여기서도 내보내지 않는다."""

    def printed(self, line, **kw):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            transcribe.progress_printer(lambda t, is_end=False: t + 4.0, lambda text: text, **kw)(line)
        return out.getvalue()

    def test_a_line_is_shown_at_its_time_in_the_recording(self):
        self.assertIn("[00:00:16] 말", self.printed("[00:12.000 --> 00:14.000] 말", total=60.0))

    def test_a_line_that_starts_in_the_padding_after_the_last_speech_is_not_shown(self):
        self.assertEqual(self.printed("[00:30.000 --> 01:00.000] 지어낸 문장", total=60.0, stop=29.87), "")
        self.assertIn("말", self.printed("[00:29.000 --> 00:30.000] 말", total=60.0, stop=29.87))


if __name__ == "__main__":
    unittest.main()
