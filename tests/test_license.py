"""라이선스: GPL-3.0-or-later. LICENSE는 원문 그대로 두고, 저작권 표시와 덧붙인 조건(GPL 7조)은 NOTICE에 적는다.

둘 다 두 OS의 배포 묶음에 함께 넣는다. 소스 파일의 머리는 NOTICE를 가리킨다: 7조는 덧붙인 조건이 어디 있는지를 소스 파일에 적으라고 한다.
"""
import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "win"), str(ROOT / "scribe")]
import about  # noqa: E402
import make_release  # noqa: E402

GPL3 = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"   # https://www.gnu.org/licenses/gpl-3.0.txt
MARKS = (f"{about.NOTICE}. Additional terms: see NOTICE", "SPDX-License-Identifier: GPL-3.0-or-later")
SOURCES = (".py", ".pyw", ".js", ".css", ".ps1", ".cmd", ".sh", ".swift")


def sources():
    """머리글이 있어야 하는 파일: 프로그램의 소스 (테스트와 폴더로 받은 것은 뺀다)"""
    places = [ROOT / name for name in ("scribe", "recorder", "shell", "tools")]
    found = [p for place in places for p in place.rglob("*")] + list(ROOT.iterdir())
    skip = {".venv", ".tools", "__pycache__", "build", "bin", "dist"}
    return sorted(p for p in found if p.suffix in SOURCES and p.is_file() and not skip & set(p.relative_to(ROOT).parts))


class LicenseTest(unittest.TestCase):
    def test_the_license_is_the_gpl_word_for_word(self):
        """글을 보태거나 고치면 GitHub가 라이선스를 알아보지 못하고, GPL 자체도 고치는 것을 허락하지 않는다"""
        text = (ROOT / "LICENSE").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(text).hexdigest(), GPL3)

    def test_the_notice_has_the_owner_and_the_added_terms(self):
        text = " ".join((ROOT / "NOTICE").read_text(encoding="utf-8").split())
        for said in (about.NOTICE, about.HOME, "either version 3 of the License, or (at your option) any later version", "WITHOUT ANY WARRANTY",
                     "7(b)", "7(c)", "7(e)", "NVIDIA", "WebView2", "THIRD-PARTY-NOTICES.md"):
            self.assertIn(said, text)

    def test_every_readme_points_to_both(self):
        readmes = sorted(ROOT.glob("README*.md"))
        self.assertEqual(len(readmes), 4)
        for path in readmes:
            text = path.read_text(encoding="utf-8")
            self.assertIn("[GPL-3.0-or-later](LICENSE)", text, path.name)
            self.assertIn("[NOTICE](NOTICE)", text, path.name)

    def test_every_source_file_says_whose_it_is_and_where_the_terms_are(self):
        """파일 하나만 떼어 가도 누구의 것이고 조건이 어디 있는지 남는다"""
        files = sources()
        self.assertGreater(len(files), 60)
        for path in files:
            name = path.relative_to(ROOT).as_posix()
            head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:8])
            for mark in MARKS:
                self.assertIn(mark, head, name)

    def test_the_windows_bundle_carries_them(self):
        self.assertEqual(make_release.pick(["LICENSE", "NOTICE", "VERSION", "tests/test_cli.py"]), ["LICENSE", "NOTICE", "VERSION"])

    @unittest.skipUnless(sys.platform == "darwin", "Mac의 배포 스크립트")
    def test_the_mac_bundle_carries_them(self):
        got = subprocess.run([str(ROOT / "tools" / "make-release.sh"), "--keeps"], input="LICENSE\nNOTICE\ntests/test_cli.py\n",
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(got.stdout.splitlines(), ["LICENSE", "NOTICE"])


if __name__ == "__main__":
    unittest.main()
