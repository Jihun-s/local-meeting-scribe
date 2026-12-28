"""Mac의 받아쓰기 엔진(scribe/engine_mlx.py: mlx-whisper). 약속은 scribe/engines.py.

mlx-whisper가 깔린 곳에서만 돈다(Windows에는 없다). 모델은 읽지 않는다: 특징(로그 멜)을 나눠 계산하는 것만 본다.
"""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))


@unittest.skipUnless(importlib.util.find_spec("mlx_whisper"), "mlx-whisper가 없다")
class FeaturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import engine_mlx
        import mlx.core as mx
        from mlx_whisper import audio
        cls.eng, cls.mx, cls.whole = engine_mlx, mx, staticmethod(audio.log_mel_spectrogram)

    def test_features_in_parts_are_the_same_to_the_bit(self):
        rng = np.random.default_rng(1)
        step = self.eng.FRAMES * 160
        for size in (201, 800, 16000, step - 160, step - 1, step, step + 1, step + 1600, step // 2 + 1600, 2 * step - 160, 2 * step, 3 * step + 77):   # 조각의 경계에서 하나 모자란 것, 같은 것, 조금 넘는 것, 프레임이 홀수인 것
            sound = (rng.standard_normal(size) * np.linspace(0.001, 0.3, size)).astype(np.float32)   # 뒤가 크다: 바닥값은 전체에서 가장 큰 값으로 정해진다
            for padding in (0, 480000):
                want, got = self.whole(sound, n_mels=128, padding=padding), self.eng.mel_by_parts(sound, n_mels=128, padding=padding)
                self.assertEqual((want.dtype, want.shape), (got.dtype, got.shape))
                self.assertTrue(np.array_equal(np.array(want), np.array(got)), (size, padding))

    def test_the_features_of_a_long_sound_do_not_fill_the_memory(self):
        sound = np.zeros(20 * 60 * 16000, dtype=np.float32)   # 20분. 한 번에 계산하면 소리의 열 배쯤을 쓰고, 그만큼을 쥐고 있는다
        sound[::7] = 0.1
        self.mx.clear_cache()
        before = self.mx.get_active_memory()
        self.mx.reset_peak_memory()
        mel = self.eng.mel_by_parts(sound, n_mels=128, padding=480000)
        self.assertEqual(mel.shape, (123000, 128))
        self.assertLess(self.mx.get_peak_memory() - before, 4 * sound.nbytes)
        self.assertLess(self.mx.get_cache_memory(), sound.nbytes)   # 다 쓴 자리를 쥐고 있지 않다

    def test_the_library_uses_it_only_while_transcribing(self):
        mt, seen = self.eng.mt, []

        def transcribe(speech, **options):
            seen.append(mt.log_mel_spectrogram)
            raise RuntimeError("그만")
        engine = self.eng.Engine.__new__(self.eng.Engine)
        engine.path, engine.model, engine.lang, engine.tail = "x", mock.Mock(), "ja", 0.0
        engine.speech, engine.tmap = np.zeros(16000, np.float32), lambda t, is_end=False: t
        with mock.patch.object(mt, "transcribe", transcribe), self.assertRaisesRegex(RuntimeError, "그만"):
            engine.transcribe(lambda *a: None)
        self.assertEqual(seen, [self.eng.mel_by_parts])
        self.assertIs(mt.log_mel_spectrogram, self.whole)


if __name__ == "__main__":
    unittest.main()
