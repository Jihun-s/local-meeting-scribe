"""말소리 구간 판정이 돌려주는 값 (모델은 돌리지 않고, 창마다의 말소리 확률을 지어서 넣는다)"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import vad  # noqa: E402


def chunks(probs):
    probs = np.array(probs, np.float32)
    with mock.patch.object(vad, "speech_probs", return_value=probs):
        return vad.speech_chunks(np.zeros(len(probs) * vad.WIN, np.float32))


class TailTest(unittest.TestCase):
    """구간마다 말이 끝난 뒤에 붙인 여유가 얼마인지 알려 준다. 받아쓰기는 그 여유에서 시작하는 문장을 버린다."""

    def test_the_padding_after_the_last_speech_is_reported(self):
        got = chunks([0.9] * 100 + [0.0] * 200)            # 3.2초 말하고 6.4초 조용하다
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["end"], 100 * vad.WIN + 6400)   # 말 끝 + 400ms
        self.assertEqual(got[0]["tail"], 6400)

    def test_speech_that_runs_to_the_end_of_the_audio_has_no_padding(self):
        got = chunks([0.0] * 50 + [0.9] * 100)
        self.assertEqual(got[-1]["end"], 150 * vad.WIN)
        self.assertEqual(got[-1]["tail"], 0)

    def test_padding_is_cut_where_the_audio_ends(self):
        got = chunks([0.9] * 100 + [0.0] * 66)              # 말이 끝나고 2.1초 뒤에 파일이 끝난다: 여유 400ms는 다 들어간다
        self.assertEqual(got[0]["tail"], 6400)
        with mock.patch.object(vad, "speech_probs", return_value=np.array([0.9] * 100 + [0.0] * 66, np.float32)):
            short = vad.speech_chunks(np.zeros(100 * vad.WIN + 3000, np.float32))   # 확률은 같은데 소리가 일찍 끝난다
        self.assertEqual(short[0]["tail"], 3000)


if __name__ == "__main__":
    unittest.main()
