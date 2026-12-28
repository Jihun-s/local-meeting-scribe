import contextlib
import io
import os
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli  # noqa: E402
import home  # noqa: E402
import settings  # noqa: E402
import support  # noqa: E402
import words  # noqa: E402


class WriteTableTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, support.env(self.tmp), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self):
        return tomllib.loads(home.machine_config_path().read_text(encoding="utf-8"))

    def test_creates_the_file_and_the_table(self):
        home.write_table("brain", {"provider": "ollama", "model": "m1"})
        self.assertEqual(self.config(), {"brain": {"provider": "ollama", "model": "m1"}})

    def test_keeps_everything_else(self):
        home.write_data_dir(self.tmp / "data")
        with open(home.machine_config_path(), "a", encoding="utf-8") as f:
            f.write('\n[brain]\nprovider = "none"  # 아직\nnum_ctx = 4096\n\n[recording]\ndir = "/rec"\n')
        home.write_table("brain", {"provider": "ollama", "model": "m:1"})
        self.assertEqual(self.config(), {"data_dir": str(self.tmp / "data"),
                                         "brain": {"provider": "ollama", "num_ctx": 4096, "model": "m:1"},
                                         "recording": {"dir": "/rec"}})

    def test_adds_the_table_after_other_tables(self):
        home.machine_config_path().parent.mkdir(parents=True)
        home.machine_config_path().write_text('[recording]\ndir = "/rec"\n', encoding="utf-8")
        home.write_table("brain", {"model": "m1"})
        self.assertEqual(self.config(), {"recording": {"dir": "/rec"}, "brain": {"model": "m1"}})


OLLAMA = '''import os, sys
# 가짜 ollama: 받은 인자를 한 줄에 하나씩 덧붙여 적고, FAKE_EXIT의 값으로 끝난다
with open({calls!r}, "a", encoding="utf-8") as f:
    f.write("".join(a + "\\n" for a in sys.argv[1:]))
sys.exit(int(os.environ.get("FAKE_EXIT") or 0))
'''


class BrainSetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = self.tmp / "calls.txt"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        env = support.env(self.tmp, drop=("FAKE_EXIT",), PATH=support.search_path(self.bin))
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        home.write_data_dir(self.tmp / "data")

    def install_ollama(self):
        support.path_tool(self.bin, "ollama", OLLAMA.format(calls=str(self.calls)))

    def setup_cli(self, *argv, check=0):
        out = io.StringIO()
        with mock.patch.object(cli, "cmd_brain_check", return_value=check) as checked, contextlib.redirect_stdout(out):
            code = cli.main(["brain", "setup", *argv])
        return code, out.getvalue(), checked

    def brain(self):
        return home.machine_config().get("brain")

    def test_without_ollama_it_says_how_to_install_and_changes_nothing(self):
        with mock.patch.object(words, "SYSTEM", "mac"):
            code, out, checked = self.setup_cli()
        self.assertEqual(code, 1)
        self.assertIn("brew install ollama", out)
        self.assertIsNone(self.brain())
        checked.assert_not_called()

    def test_on_windows_it_does_not_send_people_to_homebrew(self):
        with mock.patch.object(words, "SYSTEM", "win"):
            code, out, checked = self.setup_cli()
        self.assertEqual(code, 1)
        self.assertIn("https://ollama.com", out)
        self.assertNotIn("brew", out)
        self.assertNotIn("Mac", out)
        self.assertIsNone(self.brain())

    def test_pulls_the_recommended_model_writes_the_setting_and_checks(self):
        self.install_ollama()
        code, out, checked = self.setup_cli()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls.read_text(encoding="utf-8").split(), ["pull", settings.RECOMMENDED_MODEL])
        self.assertEqual(self.brain(), {"provider": "ollama", "model": settings.RECOMMENDED_MODEL})
        checked.assert_called_once()

    def test_another_model_can_be_chosen(self):
        self.install_ollama()
        self.setup_cli("--model", "small:4b")
        self.assertEqual(self.calls.read_text(encoding="utf-8").split(), ["pull", "small:4b"])
        self.assertEqual(self.brain()["model"], "small:4b")

    def test_a_model_already_chosen_is_kept(self):
        self.install_ollama()
        home.write_table("brain", {"provider": "ollama", "model": "mine:1b", "num_ctx": 4096})
        self.setup_cli()
        self.assertEqual(self.calls.read_text(encoding="utf-8").split(), ["pull", "mine:1b"])
        self.assertEqual(self.brain(), {"provider": "ollama", "model": "mine:1b", "num_ctx": 4096})

    def test_failed_download_changes_nothing_and_points_at_the_server(self):
        self.install_ollama()
        with mock.patch.dict(os.environ, {"FAKE_EXIT": "1"}):
            code, out, checked = self.setup_cli()
        self.assertEqual(code, 1)
        self.assertIn("ollama serve", out)
        self.assertIsNone(self.brain())
        checked.assert_not_called()

    def test_another_add_on_is_not_overwritten(self):
        self.install_ollama()
        home.write_table("brain", {"provider": "command", "command": ["my-agent"]})
        code, out, _ = self.setup_cli()
        self.assertEqual(code, 1)
        self.assertIn("command", out)
        self.assertEqual(self.brain(), {"provider": "command", "command": ["my-agent"]})
        self.assertFalse(self.calls.exists())

    def test_a_failed_check_is_reported(self):
        self.install_ollama()
        code, _, _ = self.setup_cli(check=1)
        self.assertEqual(code, 1)
        self.assertEqual(self.brain()["provider"], "ollama")  # 설정은 남는다: 서버만 띄우면 된다


if __name__ == "__main__":
    unittest.main()
