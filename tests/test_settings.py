import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import settings  # noqa: E402
import support  # noqa: E402


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data = self.tmp / "data"
        self.data.mkdir()
        home.write_data_dir(self.data)
        self.machine = home.machine_config_path()

    def test_defaults_without_any_file(self):
        s = settings.load()
        self.assertEqual(s["brain"]["provider"], "none")
        self.assertEqual(s["minutes"]["language"], "same")
        self.assertEqual(s["minutes"]["chunk_chars"], 3000)

    def test_data_folder_config_overrides_defaults(self):
        (self.data / "config.toml").write_text('[minutes]\nlanguage = "ko"\n', encoding="utf-8")
        s = settings.load()
        self.assertEqual(s["minutes"]["language"], "ko")
        self.assertEqual(s["minutes"]["chunk_chars"], 3000)

    def test_machine_config_overrides_data_folder_config(self):
        (self.data / "config.toml").write_text('[minutes]\nlanguage = "ko"\nchunk_chars = 2000\n', encoding="utf-8")
        with open(self.machine, "a", encoding="utf-8") as f:
            f.write('\n[minutes]\nlanguage = "ja"\n')
        s = settings.load()
        self.assertEqual((s["minutes"]["language"], s["minutes"]["chunk_chars"]), ("ja", 2000))

    def test_the_data_folder_decides_nothing_but_the_minutes(self):
        """데이터 폴더는 동기화하거나 남에게 받을 수 있다: 실행할 명령, 보낼 주소, 폴더를 거기서 정하지 못한다"""
        (self.data / "config.toml").write_text(
            '[brain]\nprovider = "command"\ncommand = ["calc"]\nbase_url = "https://192.0.2.1/v1"\nallow_remote = true\n[translate]\nprovider = "claude"\n'
            '[vendors]\nconnected = ["claude"]\n[recording]\ndir = "x"\nthen = "minutes"\n[library]\ndir = "x"\n[app]\nstop_ollama = "yes"\n[minutes]\nlanguage = "ko"\n', encoding="utf-8")
        s = settings.load()
        self.assertEqual(s, {**settings.DEFAULTS, "minutes": {**settings.DEFAULTS["minutes"], "language": "ko"}})
        with open(self.machine, "a", encoding="utf-8") as f:   # 이 PC에서 고른 모델에 받은 폴더의 주소가 섞이지 않는다
            f.write('\n[brain]\nprovider = "ollama"\nmodel = "m"\n')
        self.assertEqual(settings.load()["brain"], {**settings.DEFAULTS["brain"], "provider": "ollama", "model": "m"})

    def test_a_damaged_file_in_the_data_folder_does_not_stop_the_program(self):
        """데이터 폴더는 동기화된다: 다른 PC에서 끊긴 파일이 올 수 있다"""
        (self.data / "config.toml").write_text('[minutes]\nlanguage = "ko"\nchunk_chars = \n', encoding="utf-8")
        self.assertEqual(settings.load()["minutes"], {**settings.DEFAULTS["minutes"], "language": "ko"})
        self.assertEqual(settings.not_read(), [])

    def test_defaults_are_not_shared_between_calls(self):
        settings.load()["brain"]["options"]["x"] = 1
        self.assertEqual(settings.load()["brain"]["options"], {})


if __name__ == "__main__":
    unittest.main()
