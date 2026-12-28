import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
import progress  # noqa: E402


def said(*args, **env):
    out = io.StringIO()
    with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
        os.environ.pop("SCRIBE_PROGRESS", None) if "SCRIBE_PROGRESS" not in env else None
        progress.emit(*args)
    return out.getvalue()


class ProgressTest(unittest.TestCase):
    def test_says_nothing_unless_the_app_asked(self):
        self.assertEqual(said("transcribe", 10, 100), "")

    def test_line_is_one_json_object_after_the_mark(self):
        self.assertEqual(said("transcribe", 12.34, 100, SCRIBE_PROGRESS="1"),
                         '@progress {"stage": "transcribe", "done": 12.3, "total": 100}\n')
        self.assertEqual(said("diarize", SCRIBE_PROGRESS="1"), '@progress {"stage": "diarize"}\n')

    def test_something_to_say_after_it_ends(self):
        out = io.StringIO()
        for on in ({}, {"SCRIBE_PROGRESS": "1"}):
            with mock.patch.dict(os.environ, on), contextlib.redirect_stdout(out):
                if not on:
                    os.environ.pop("SCRIBE_PROGRESS", None)
                progress.tell("따로 두었습니다")
        self.assertEqual(out.getvalue(), '@progress {"message": "따로 두었습니다"}\n')
        self.assertEqual(progress.parse(out.getvalue()), {"message": "따로 두었습니다"})

    def test_reads_back_only_progress_lines(self):
        self.assertEqual(progress.parse('@progress {"stage": "minutes", "done": 2, "total": 5}\n'),
                         {"stage": "minutes", "done": 2, "total": 5})
        for other in ("[00:00:01] 안녕하세요", "", "@progress 깨진 줄", '@progress ["stage"]', '@progress {"done": 1}', '@progress {"message": 1}'):
            self.assertIsNone(progress.parse(other), other)


if __name__ == "__main__":
    unittest.main()
