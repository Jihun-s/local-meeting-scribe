"""Windows의 받아쓰기 엔진(scribe/engine_fw.py: faster-whisper). 약속은 scribe/engines.py.

faster-whisper가 깔린 곳에서만 돈다(Mac에는 없다). 모델을 실제로 읽는 테스트는 모델이 이미 이 PC에 있을 때만 돌고, 받지 않는다.
같은 소리를 두 번 받아써도 글자가 조금 다를 수 있어서, 받아쓴 글자가 아니라 모양(언어, 시각, 순서)을 본다.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import engines  # noqa: E402

HAS_FW = importlib.util.find_spec("faster_whisper") is not None
SR = 16000


class NamesTest(unittest.TestCase):
    """엔진 패키지 없이도 답하는 것 (어느 OS에서나 돈다)"""

    def test_each_engine_reads_its_own_repository(self):
        self.assertEqual(engines.model_repo("large-v3", "mlx"), "mlx-community/whisper-large-v3-mlx")
        self.assertEqual(engines.model_repo("large-v3", "fw"), "Systran/faster-whisper-large-v3")
        self.assertEqual(engines.model_repo("small", "fw"), "Systran/faster-whisper-small")

    def test_a_repository_or_a_folder_is_taken_as_given(self):
        self.assertEqual(engines.model_repo("someone/their-model", "fw"), "someone/their-model")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(engines.model_repo(folder, "mlx"), folder)

    def test_the_engine_follows_the_os(self):
        self.assertEqual(engines.NAME, "mlx" if sys.platform == "darwin" else "fw")


@unittest.skipUnless(HAS_FW, "faster-whisper가 없다")
class WithoutModelTest(unittest.TestCase):
    def setUp(self):
        import engine_fw
        self.fw = engine_fw
        saved = engine_fw._plain
        self.addCleanup(setattr, engine_fw, "_plain", saved)
        engine_fw._plain = None

    def test_a_gpu_is_used_when_there_is_one(self):
        self.assertEqual(self.fw.pick_device(1), ("cuda", "float16"))
        self.assertEqual(self.fw.pick_device(0), ("cpu", "int8"))

    def test_features_worked_out_in_parts_are_the_same_to_the_last_bit(self):
        from faster_whisper.feature_extractor import FeatureExtractor

        whole = FeatureExtractor(feature_size=128)
        parts = self.fw.by_parts(whole)
        rng = np.random.default_rng(1)
        step = self.fw.FRAMES * 160
        for size in (200, 16000, step - 160, step, step + 1, 2 * step - 320, 2 * step - 160, 2 * step, 3 * step + 77):   # 조각의 경계에서 하나 모자란 것, 같은 것, 하나 넘는 것
            sound = (rng.standard_normal(size) * np.linspace(0.001, 0.3, size)).astype(np.float32)   # 뒤가 크다: 바닥값은 전체에서 가장 큰 값으로 정해진다
            want, got = whole(sound), parts(sound)
            self.assertEqual((want.dtype, want.shape), (got.dtype, got.shape))
            self.assertTrue(np.array_equal(want, got), size)
        self.assertTrue(np.array_equal(whole(sound, padding=0, chunk_length=30), parts(sound, padding=0, chunk_length=30)))
        self.assertEqual(parts.nb_max_frames, whole.nb_max_frames)

    def test_the_features_of_a_long_sound_do_not_fill_the_memory(self):
        import tracemalloc
        from faster_whisper.feature_extractor import FeatureExtractor

        sound = np.zeros(20 * 60 * 16000, dtype=np.float32)   # 20분. 한 번에 계산하면 소리의 열세 배쯤을 쓴다
        sound[::7] = 0.1
        features = self.fw.by_parts(FeatureExtractor(feature_size=128))
        tracemalloc.start()
        try:
            features(sound)
            used = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(used, 4 * sound.nbytes)

    def test_the_engine_works_the_features_out_in_parts(self):
        from faster_whisper.feature_extractor import FeatureExtractor

        made = mock.Mock(feature_extractor=FeatureExtractor(feature_size=128))
        with mock.patch.object(self.fw, "model_dir", return_value="x"), mock.patch("faster_whisper.WhisperModel", return_value=made), \
                mock.patch("ctranslate2.get_cuda_device_count", return_value=1):
            engine = self.fw.Engine("large-v3")
        self.assertIsNot(type(engine.model.feature_extractor), FeatureExtractor)
        self.assertEqual(engine.model.feature_extractor.mel_filters.shape[0], 128)

    def test_counting_without_the_model_says_so_instead_of_downloading(self):
        with mock.patch.object(self.fw, "model_dir", lambda name, fetch=True: None):
            with self.assertRaises(engines.Unavailable) as caught:
                self.fw.encode(" 용어")
        self.assertIn("받아쓰기 모델이 아직 이 PC에 없어", str(caught.exception))

    def test_asking_where_the_model_is_never_downloads_when_told_not_to(self):
        asked = []

        def download(repo, local_files_only=False):
            asked.append((repo, local_files_only))
            raise FileNotFoundError(repo)
        with mock.patch("faster_whisper.utils.download_model", download):
            self.assertIsNone(self.fw.model_dir("large-v3", fetch=False))
        self.assertEqual(asked, [("Systran/faster-whisper-large-v3", True)])

    def test_the_first_download_is_announced(self):
        import contextlib
        import io

        def download(repo, local_files_only=False):
            if local_files_only:
                raise FileNotFoundError(repo)
            return "/cache/" + repo
        out = io.StringIO()
        with mock.patch("faster_whisper.utils.download_model", download), contextlib.redirect_stdout(out):
            self.assertEqual(self.fw.model_dir("large-v3"), "/cache/Systran/faster-whisper-large-v3")
        self.assertEqual(out.getvalue(), "[모델] 최초 1회 다운로드: Systran/faster-whisper-large-v3 (large-v3는 약 3.1GB)\n")


def _cached():
    if not HAS_FW:
        return False
    import engine_fw
    return engine_fw.model_dir("large-v3", fetch=False) is not None


def _speak(path, text):
    """Windows에 든 음성 합성으로 시험 소리를 만든다 (16kHz 모노 wav)"""
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
              "[System.Speech.AudioFormat.AudioChannel]::Mono); $s.SetOutputToWaveFile($env:SCRIBE_WAV, $f); $s.Speak($env:SCRIBE_SAY); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, timeout=120,
                   env={**os.environ, "SCRIBE_WAV": str(path), "SCRIBE_SAY": text}, capture_output=True)


@unittest.skipUnless(sys.platform == "win32" and _cached(), "Windows에서, 받아쓰기 모델이 이미 있을 때만")
class RealModelTest(unittest.TestCase):
    """진짜 모델로 한 바퀴. 모델은 한 번만 읽는다."""

    @classmethod
    def setUpClass(cls):
        import wave

        import engine_fw
        cls.fw = engine_fw
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        def say(name, text):
            _speak(cls.tmp / name, text)
            with wave.open(str(cls.tmp / name)) as w:
                return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        # 두 말은 서로 달라야 한다: 같은 소리를 되풀이하면 모델이 둘째를 받아쓰지 않고 끝낸다
        first = say("first.wav", "Good morning everyone. Let us begin the weekly meeting. First, we will review the schedule for next month.")
        second = say("second.wav", "The second topic is the budget. Please send your numbers to the team by Friday afternoon.")
        quiet = lambda sec: np.zeros(int(SR * sec), np.float32)  # noqa: E731
        cls.audio = np.concatenate([quiet(3), first, quiet(4), second, quiet(2)])   # 무음 3초, 말, 무음 4초, 말, 무음 2초
        cls.engine = engine_fw.load("large-v3")

    def test_the_tokens_can_be_counted_before_any_sound(self):
        tokens = self.engine.encode(" Kubernetes、staging")
        self.assertGreater(len(tokens), 2)
        self.assertEqual(tokens, self.fw.encode(" Kubernetes、staging"))   # 모델을 읽지 않고 센 것과 같다

    def test_speech_is_found_and_the_times_are_those_of_the_file(self):
        lang = self.engine.prepare(self.audio)
        self.assertRegex(lang, r"^[a-z]{2,3}$")   # 어느 언어로 들리는지는 그 PC에 깔린 목소리에 달렸다
        self.assertTrue(self.engine.has_speech)
        lines = []
        segs = self.engine.transcribe(lambda start, text: lines.append((start, text)), tokens=[], words="")
        self.assertTrue(segs)   # 두 말이 한 줄로 묶일 수도 있다: 그 PC의 목소리에 달렸고, GPU와 CPU는 같게 나눈다
        self.assertEqual([(s["start"], s["text"]) for s in segs], lines)   # 이 엔진은 구간이 나오는 대로 줄을 낸다
        total = len(self.audio) / SR
        starts = [s["start"] for s in segs]
        self.assertEqual(starts, sorted(starts))
        self.assertGreaterEqual(starts[0], 2.0)                                # 앞의 무음 3초가 시각에 살아 있다
        self.assertGreater(segs[-1]["end"], total - 4)                         # 가운데 무음 4초도: 빠졌다면 끝이 그만큼 당겨진다(둘째 말은 끝의 무음 2초 앞에서 끝난다)
        for s in segs:
            self.assertTrue(0 <= s["start"] < s["end"] <= total + 0.5, s)
            self.assertTrue(s["text"] and s["text"] == s["text"].strip())

    def test_a_given_language_is_kept_and_the_hint_is_accepted(self):
        self.assertEqual(self.engine.prepare(self.audio, "en"), "en")
        words = "Kubernetes、staging"
        segs = self.engine.transcribe(lambda start, text: None, tokens=self.engine.encode(" " + words), words=words)
        self.assertTrue(segs)

    def test_sound_without_speech_gives_no_language_and_nothing_to_transcribe(self):
        self.assertIsNone(self.engine.prepare(np.zeros(SR * 5, np.float32)))
        self.assertFalse(self.engine.has_speech)
        self.assertEqual(self.engine.transcribe(lambda start, text: self.fail("줄이 나오면 안 된다")), [])
        self.assertEqual(self.engine.prepare(np.zeros(SR * 5, np.float32), "ja"), "ja")   # 받은 언어는 그대로 돌려준다

    def test_without_speech_finding_the_whole_sound_is_given_to_the_model(self):
        self.engine.prepare(self.audio[:SR * 20], "en", vad=False)
        self.assertTrue(self.engine.has_speech)
        self.assertEqual(len(self.engine.speech), SR * 20)


if __name__ == "__main__":
    unittest.main()
