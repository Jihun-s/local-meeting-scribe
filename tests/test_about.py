"""누가 만들었고 어디가 공식 자리인가: scribe/about.py 한 곳에서 정하고, 화면 · 명령줄 · 업데이트가 그것을 쓴다."""
import contextlib
import io
import plistlib
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scribe"))
import about  # noqa: E402
import cli  # noqa: E402


class AboutTest(unittest.TestCase):
    def test_the_owner_and_the_official_page(self):
        self.assertEqual(about.COPYRIGHT, f"© 2026 {about.OWNER}")
        self.assertEqual(about.HOME, f"https://github.com/{about.OWNER}/local-meeting-scribe")
        self.assertEqual(about.RELEASES, about.HOME + "/releases")
        self.assertEqual(about.LICENSE, about.HOME + "/blob/main/LICENSE")
        self.assertIn(about.NOTICE, (ROOT / "NOTICE").read_text(encoding="utf-8"))   # 저작권 표시와 같다(LICENSE는 GPL의 원문이라 이름이 없다)

    def test_the_version_command_says_who_made_it_and_where_it_lives(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["version"]), 0)
        self.assertEqual(out.getvalue().splitlines(), [f"local-meeting-scribe {about.version()}", f"{about.NOTICE}  {about.HOME}"])
        out.getvalue().encode("ascii")   # 어느 콘솔에서도 찍힌다

    def test_the_fetch_scripts_look_at_the_same_address(self):
        self.assertIn("'" + about.RELEASES + "'", (ROOT / "get.ps1").read_text(encoding="ascii"))
        self.assertIn(about.RELEASES, (ROOT / "get.sh").read_text(encoding="utf-8"))
        self.assertIn('"' + about.RELEASES + '/latest"', (ROOT / "shell" / "mac" / "main.swift").read_text(encoding="utf-8"))

    def test_the_address_is_written_once_in_the_program(self):
        """화면과 껍데기는 주소를 따로 적지 않는다: 저장소를 옮기면 한 곳만 고친다"""
        for path in [*(ROOT / "scribe").rglob("*.py"), *(ROOT / "scribe" / "app" / "static").glob("*.js"), ROOT / "shell" / "win" / "scribe_shell.pyw"]:
            if path.name != "about.py":
                self.assertNotIn("github.com/" + about.OWNER, path.read_text(encoding="utf-8"), path.name)

    def test_the_windows_fetch_script_names_its_owner_at_the_top(self):
        head = (ROOT / "get.ps1").read_text(encoding="ascii").split("\n\n")[0]
        self.assertTrue(all(line.startswith("#") for line in head.splitlines()))
        self.assertIn(f"# Copyright (c) 2026 {about.OWNER}", head)
        self.assertTrue(re.search(r"^# Official page: " + re.escape(about.HOME) + "$", head, re.M))

    def test_the_mac_fetch_script_names_its_owner_at_the_top(self):
        head = (ROOT / "get.sh").read_text(encoding="utf-8").split("\n\n")[0].splitlines()
        self.assertEqual(head[0], "#!/bin/bash")
        self.assertTrue(head[1].startswith(f"# {about.NOTICE}"))
        self.assertIn(f"# Official page: {about.HOME}", head)

    def test_the_mac_app_and_recorder_name_their_owner(self):
        """Finder의 「정보 가져오기」에 보이는 저작권. 앱의 판은 프로그램의 판(VERSION)이 아니므로 1.0에 못 박아 둔다: 따라 올리면 릴리스마다 앱이 바뀌어 권한이 풀린다"""
        app, recorder = (plistlib.loads((ROOT / name).read_bytes()) for name in ("shell/mac/Info.plist", "recorder/mac/Info.plist"))
        for got in (app, recorder):
            self.assertEqual(got["NSHumanReadableCopyright"], about.COPYRIGHT)
        self.assertEqual(app["CFBundleShortVersionString"], "1.0")
        self.assertEqual((app["CFBundleIdentifier"], recorder["CFBundleIdentifier"]), ("io.github.local-meeting-scribe.app", "io.github.local-meeting-scribe.record"))   # 바꾸면 권한이 처음부터다


if __name__ == "__main__":
    unittest.main()
