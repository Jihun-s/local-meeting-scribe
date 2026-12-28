import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import diarize  # noqa: E402
from app import audio  # noqa: E402
from test_audio_tracks import level, silence, tone, write  # noqa: E402


class RangeTest(unittest.TestCase):
    def test_whole_file_when_no_range_is_asked(self):
        self.assertIsNone(audio.parse_range(None, 1000))
        self.assertIsNone(audio.parse_range("", 1000))

    def test_start_and_end(self):
        self.assertEqual(audio.parse_range("bytes=0-99", 1000), (0, 99))
        self.assertEqual(audio.parse_range("bytes=500-", 1000), (500, 999))

    def test_last_bytes(self):
        self.assertEqual(audio.parse_range("bytes=-100", 1000), (900, 999))
        self.assertEqual(audio.parse_range("bytes=-5000", 1000), (0, 999))

    def test_end_past_the_file_is_cut_to_the_file(self):
        self.assertEqual(audio.parse_range("bytes=0-5000", 1000), (0, 999))

    def test_start_past_the_file_cannot_be_served(self):
        for bad in ("bytes=1000-", "bytes=5-2", "bytes=-0"):
            with self.assertRaises(audio.BadRange, msg=bad):
                audio.parse_range(bad, 1000)

    def test_forms_we_do_not_serve_fall_back_to_the_whole_file(self):
        for other in ("items=0-1", "bytes=a-b", "bytes=0-1,5-6", "bytes="):
            self.assertIsNone(audio.parse_range(other, 1000), other)


class ListenFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.media, self.cache = self.tmp / "회의.mkv", self.tmp / "cache"
        write(self.media, [np.concatenate([tone(440, 1), silence(1)]), np.concatenate([silence(1), tone(880, 1)])])

    def test_every_track_can_be_heard(self):
        out = audio.ensure(self.media, self.cache)
        self.assertEqual(out.suffix, ".m4a")
        heard = diarize.load_audio(out)
        self.assertAlmostEqual(len(heard) / diarize.SR, 2.0, delta=0.15)
        self.assertGreater(level(heard[: diarize.SR]), 0.1)    # 첫 트랙(PC 소리)
        self.assertGreater(level(heard[diarize.SR:]), 0.1)     # 둘째 트랙(마이크)

    def test_made_once_and_reused(self):
        first = audio.ensure(self.media, self.cache)
        stamp = first.stat().st_mtime_ns
        self.assertEqual(audio.ensure(self.media, self.cache), first)
        self.assertEqual(first.stat().st_mtime_ns, stamp)
        self.assertEqual(audio.listen_path(self.media, self.cache), first)

    def test_changed_recording_gets_a_new_file(self):
        first = audio.ensure(self.media, self.cache)
        write(self.media, [tone(440, 3)])
        self.assertNotEqual(audio.ensure(self.media, self.cache), first)

    def test_nothing_half_written_is_left_behind(self):
        audio.ensure(self.media, self.cache)
        self.assertEqual([p.suffix for p in self.cache.iterdir()], [".m4a"])

    def test_file_without_sound_is_refused(self):
        broken = self.tmp / "빈.mov"
        broken.write_bytes(b"not a recording")
        with self.assertRaises(audio.Unreadable):
            audio.ensure(broken, self.cache)
        self.assertEqual(list(self.cache.glob("*")), [])


if __name__ == "__main__":
    unittest.main()
