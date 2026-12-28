"""화자 구분을 명령으로 돌릴 때의 안내 (scribe/diarize.py)"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import diarize  # noqa: E402
import words  # noqa: E402


class NoTranscriptTest(unittest.TestCase):
    def test_it_names_the_transcribe_command_of_this_system(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for system, mine, other in (("mac", "transcribe.sh", "transcribe.cmd"), ("win", "transcribe.cmd", "transcribe.sh")):
            with self.subTest(system), mock.patch.object(words, "SYSTEM", system):
                with self.assertRaises(SystemExit) as caught:
                    diarize.run(str(tmp / "회의.mp4"))
                told = str(caught.exception)
                self.assertIn(str(tmp / "회의.srt"), told)
                self.assertIn(f"먼저 {mine} 로 받아쓰세요.", told)
                self.assertNotIn(other, told)


if __name__ == "__main__":
    unittest.main()
