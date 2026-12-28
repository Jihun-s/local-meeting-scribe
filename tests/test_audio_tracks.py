import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import diarize  # noqa: E402

RATE = 48000


def tone(freq, seconds):
    t = np.arange(int(RATE * seconds)) / RATE
    return (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds):
    return np.zeros(int(RATE * seconds), dtype=np.float32)


def write(path, tracks):
    """tracks: float32 배열 여러 개 → 소리 트랙이 여러 개인 파일"""
    with av.open(str(path), "w") as c:
        streams = [c.add_stream("pcm_s16le", rate=RATE, layout="mono") for _ in tracks]
        for stream, data in zip(streams, tracks):
            pcm = (data * 32767).astype(np.int16)
            for start in range(0, len(pcm), 4800):
                frame = av.AudioFrame.from_ndarray(pcm[None, start:start + 4800], format="s16", layout="mono")
                frame.sample_rate = RATE
                frame.pts = start
                for packet in stream.encode(frame):
                    c.mux(packet)
        for stream in streams:
            for packet in stream.encode(None):
                c.mux(packet)


def level(x):
    return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0


class LoadAudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_video_without_sound_is_told_as_such(self):
        path = self.tmp / "화면만.mp4"
        with av.open(str(path), "w") as c:
            stream = c.add_stream("mpeg4", rate=5)
            stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
            for _ in range(5):
                for packet in stream.encode(av.VideoFrame.from_ndarray(np.zeros((48, 64, 3), dtype=np.uint8), format="rgb24")):
                    c.mux(packet)
            for packet in stream.encode(None):
                c.mux(packet)
        with self.assertRaisesRegex(ValueError, "소리 트랙이 없는 파일"):
            diarize.load_audio(path)

    def test_every_audio_track_is_mixed_in(self):
        path = self.tmp / "two.mkv"
        write(path, [np.concatenate([tone(440, 1), silence(1)]), np.concatenate([silence(1), tone(880, 1)])])
        audio = diarize.load_audio(path)
        self.assertAlmostEqual(len(audio) / diarize.SR, 2.0, delta=0.05)
        first, second = audio[: diarize.SR], audio[diarize.SR:]
        self.assertGreater(level(first), 0.15)   # 첫 트랙의 소리
        self.assertGreater(level(second), 0.15)  # 둘째 트랙의 소리 (전에는 첫 트랙만 읽어 0이었다)

    def test_tracks_of_different_length_keep_the_longest(self):
        path = self.tmp / "uneven.mkv"
        write(path, [tone(440, 1), tone(880, 3)])
        self.assertAlmostEqual(len(diarize.load_audio(path)) / diarize.SR, 3.0, delta=0.05)

    def test_a_single_track_file_reads_as_before(self):
        path = self.tmp / "one.mkv"
        write(path, [tone(440, 1.5)])
        audio = diarize.load_audio(path)
        self.assertEqual(audio.dtype, np.float32)
        self.assertAlmostEqual(len(audio) / diarize.SR, 1.5, delta=0.05)
        self.assertAlmostEqual(level(audio), 0.3 / np.sqrt(2), delta=0.02)

    def test_loud_tracks_do_not_overflow(self):
        path = self.tmp / "loud.mkv"
        write(path, [tone(440, 1) * 3, tone(440, 1) * 3])
        self.assertLessEqual(float(np.abs(diarize.load_audio(path)).max()), 1.0)


if __name__ == "__main__":
    unittest.main()
