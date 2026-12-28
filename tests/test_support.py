"""테스트 도우미(tests/support.py) 자체: 어느 OS에서 돌려도 진짜 사용자 폴더를 건드리지 않게 하는 것이 일이다."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import record  # noqa: E402
import support  # noqa: E402


class EnvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def use(self, env):
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_home_settings_and_cache_are_inside_the_folder_on_this_os(self):
        self.use(support.env(self.tmp))
        self.assertEqual(Path.home(), self.tmp / "home")
        self.assertEqual(Path("~/x").expanduser(), self.tmp / "home" / "x")
        self.assertEqual(home.machine_config_path(), self.tmp / "cfg" / "local-meeting-scribe" / "machine.toml")
        self.assertEqual(home.data_dir(), self.tmp / "home" / "meeting-scribe-data")
        self.assertIn(self.tmp, home.cache_dir().parents)

    def test_they_are_inside_the_folder_on_the_other_os_too(self):
        self.use(support.env(self.tmp))
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform=platform), mock.patch.object(sys, "platform", platform):
                self.assertEqual(home.machine_config_path(), self.tmp / "cfg" / "local-meeting-scribe" / "machine.toml")

    def test_a_child_process_sees_the_same_places(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import home; print(home.machine_config_path()); print(home.data_dir())"
        done = subprocess.run([sys.executable, "-c", code, str(Path(home.__file__).parent)], env=support.env(self.tmp, PYTHONUTF8="1"),
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.stdout.splitlines(), [str(self.tmp / "cfg" / "local-meeting-scribe" / "machine.toml"),
                                                    str(self.tmp / "home" / "meeting-scribe-data")], done.stderr)

    def test_the_data_folder_of_this_pc_is_not_inherited(self):
        with mock.patch.dict(os.environ, {home.ENV: "/somewhere/real", "FAKE_EXIT": "1"}):
            env = support.env(self.tmp, drop=("FAKE_EXIT",))
            self.assertNotIn(home.ENV, env)
            self.assertNotIn("FAKE_EXIT", env)
            self.assertEqual(support.env(self.tmp, MEETING_SCRIBE_HOME=self.tmp / "data")[home.ENV], str(self.tmp / "data"))

    def test_what_it_gives_can_be_overridden_or_removed(self):
        env = support.env(self.tmp)
        env["XDG_CONFIG_HOME"] = env["APPDATA"] = str(self.tmp / "other")
        del env["LOCALAPPDATA"]
        self.use(env)
        self.assertEqual(home.machine_config_path(), self.tmp / "other" / "local-meeting-scribe" / "machine.toml")

    def test_a_path_written_into_the_settings_file_reads_back_the_same(self):
        for path in (self.tmp / "녹화 폴더", r"C:\Users\me\My Drive\x", "/data/it's here"):
            with self.subTest(path=path):
                self.use(support.env(self.tmp))
                cfg = home.machine_config_path()
                cfg.parent.mkdir(parents=True, exist_ok=True)
                cfg.write_text(f"[recording]\ndir = {support.toml_string(path)}\n", encoding="utf-8")
                self.assertEqual(home.machine_config()["recording"]["dir"], str(path))


class FakeToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_fake_recorder_runs_through_the_recorder_command_with_the_same_arguments(self):
        fake = support.executable(self.tmp / "fake-record", "import sys\nprint('|'.join(sys.argv[1:]))\nsys.exit(3)\n")
        self.assertEqual(fake.suffix, ".py" if support.WINDOWS else "")
        with mock.patch.dict(os.environ, {"SCRIBE_RECORD_BIN": str(fake)}):
            self.assertTrue(record.available())
            done = subprocess.run(record.command("--out", self.tmp / "a b.mov", "--levels"), capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout.strip()), (3, f"--out|{self.tmp / 'a b.mov'}|--levels"))

    def test_a_fake_tool_is_found_by_name_and_only_the_given_folders_are_searched(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        with mock.patch.dict(os.environ, {"PATH": support.search_path(bin_dir)}):
            self.assertIsNone(shutil.which("ollama"))
            support.path_tool(bin_dir, "ollama", "import sys\nprint(' '.join(sys.argv[1:]))\nsys.exit(4)\n")
            exe = shutil.which("ollama")
            self.assertIsNotNone(exe)
            done = subprocess.run([exe, "pull", "m:1"], capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout.strip()), (4, "pull m:1"))


if __name__ == "__main__":
    unittest.main()
