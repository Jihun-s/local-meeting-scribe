"""OS마다 다른 말(scribe/words.py): 명령줄과 화면의 안내가 그 OS에 있는 명령을 가리킨다.

Windows 묶음에는 .sh가 없고 pkill도 없다. 두 OS의 글을 어느 PC에서나 본다(words.SYSTEM을 바꿔 끼운다).
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import minutes  # noqa: E402
import proposals  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402
from app import actions, said  # noqa: E402

MAC = {"tool": "scribe.sh", "run": "./scribe.sh", "transcribe": "transcribe.sh", "diarize": "diarize.sh"}
WIN = {"tool": "scribe.cmd", "run": "scribe.cmd", "transcribe": "transcribe.cmd", "diarize": "diarize.cmd"}
BOTH = (("mac", MAC, WIN), ("win", WIN, MAC))


class WordsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, support.env(self.tmp), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def on(self, system):
        return mock.patch.object(words, "SYSTEM", system)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = cli.main([str(a) for a in argv])
            except SystemExit as e:   # --help, 틀린 인자
                code = e.code
        return code, out.getvalue()


class CommandLineTest(WordsCase):
    def test_the_usage_names_the_command_of_this_system(self):
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                out = self.run_cli("--help")[1] + self.run_cli("terms", "--help")[1] + self.run_cli("nothing")[1]
                self.assertIn(f"usage: {mine['tool']} ", out)
                self.assertNotIn(other["tool"], out)

    def test_where_and_locations_tell_the_command_to_type(self):
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                out = self.run_cli("where")[1] + self.run_cli("locations")[1] + self.run_cli("locations", "move")[1]
                self.assertIn(f"{mine['tool']} init <폴더>", out)
                self.assertEqual(out.count(f"{mine['tool']} locations move|use"), 2)
                self.assertNotIn(other["tool"], out)

    def test_without_an_addon_the_setup_command_is_the_one_of_this_system(self):
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                (self.tmp / "회의.txt").write_text("[00:00:01] 말\n", encoding="utf-8")
                code, out = self.run_cli("minutes", self.tmp / "회의.txt")
                self.assertEqual(code, 1)
                self.assertIn(f"로컬 LLM(Ollama)을 쓰려면: {mine['run']} brain setup ", out)
                self.assertNotIn(other["tool"], out)

    def test_speaker_commands_name_the_tools_of_this_system(self):
        (self.tmp / "회의.txt").write_text("[00:00:01] 말\n", encoding="utf-8")
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                out = self.run_cli("speakers", "name", self.tmp / "회의.txt", "A=김")[1] + self.run_cli("speakers", "list")[1]
                self.assertIn(f"먼저 {mine['diarize']} <원본 파일> 로 화자를 구분하세요.", out)
                self.assertIn(f"{mine['tool']} speakers name <파일> A=이름", out)
                self.assertNotIn(other["tool"], out)
                self.assertNotIn(other["diarize"], out)

    def test_the_suggestion_file_tells_the_command_of_this_system(self):
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                text = proposals.render([], "회의.mp4", "proj")
                self.assertIn(f"# Then run: {mine['tool']} terms accept --terms proj <this file>", text)
                self.assertNotIn(other["tool"], text)

    def test_a_missing_transcript_names_the_transcribe_command(self):
        for system, mine, other in BOTH:
            with self.subTest(system), self.on(system):
                with self.assertRaises(FileNotFoundError) as caught:
                    minutes.find_transcript(str(self.tmp / "없는회의.mp4"))
                self.assertIn(mine["transcribe"], str(caught.exception))
                self.assertNotIn(other["transcribe"], str(caught.exception))

    def test_how_to_stop_the_ollama_the_app_started(self):
        with self.on("mac"):
            self.assertEqual(words.ollama_stop(), "pkill -f 'ollama serve'")   # Mac의 글자는 그대로다
        with self.on("win"):
            self.assertEqual(words.ollama_stop(), "taskkill /IM ollama.exe /F")

    def test_nothing_in_the_command_line_still_spells_a_mac_only_command(self):
        """글에 적는 명령 이름은 words를 거친다: 주석과 맨 위 설명이 아닌 줄에 .sh나 pkill을 직접 적지 않는다"""
        import ast

        for name in ("cli.py", "proposals.py", "minutes.py"):
            tree = ast.parse((Path(cli.__file__).parent / name).read_text(encoding="utf-8"))
            doc = ast.get_docstring(tree, clean=False) or ""
            found = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                     and node.value != doc and (".sh" in node.value or "pkill" in node.value)]
            self.assertEqual(found, [], name)


class ScreenTest(WordsCase):
    def test_the_app_tells_how_to_set_the_data_folder_on_this_system(self):
        for system, command in (("mac", "./scribe.sh init"), ("win", "scribe.cmd init")):
            with self.subTest(system), self.on(system):
                with self.assertRaises(actions.Refused) as caught:
                    actions.master_file(None, "proj")
                told = str(caught.exception)
                self.assertEqual(told, f"데이터 폴더가 지정되지 않았습니다. 터미널에서 {command} 을 먼저 실행하세요.")
                for code in ("en", "ja", "zh"):
                    there = said.tell(told, code)
                    self.assertIn(command, there)
                    self.assertIsNone(said.HANGUL.search(there), there)


if __name__ == "__main__":
    unittest.main()
