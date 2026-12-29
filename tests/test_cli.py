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
import home  # noqa: E402
import support  # noqa: E402


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.data = self.tmp / "data"

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue()

    def test_init_creates_the_folder_and_points_this_pc_to_it(self):
        code, out = self.run_cli("init", self.data)
        self.assertEqual(code, 0)
        self.assertTrue((self.data / "terms" / "example.txt").is_file())
        self.assertEqual(home.data_dir(), self.data)
        self.assertIn(str(self.data), out)

    def test_init_does_not_overwrite_existing_files(self):
        (self.data / "terms").mkdir(parents=True)
        mine = self.data / "terms" / "example.txt"
        mine.write_text("내 용어\n", encoding="utf-8")
        self.run_cli("init", self.data)
        self.assertEqual(mine.read_text(encoding="utf-8"), "내 용어\n")

    @unittest.skipUnless(support.WINDOWS, "「:」 뒤를 다른 스트림으로 읽는 것은 Windows뿐이다")
    def test_terms_accept_refuses_a_master_name_windows_would_write_elsewhere(self):
        self.run_cli("init", self.data)
        todo = self.tmp / "제안.txt"
        todo.write_text("[x] 새용어\n", encoding="utf-8")
        code, out = self.run_cli("terms", "accept", "--terms", "회의: 용어", todo)
        self.assertEqual((code, out), (1, "용어 마스터 이름으로 사용할 수 없습니다: 회의: 용어\n"))
        self.assertEqual(sorted(p.name for p in (self.data / "terms").iterdir() if p.name != "example.txt"), [])

    def test_where_tells_which_shared_settings_are_not_read(self):
        self.run_cli("init", str(self.data))
        shared = self.data / "config.toml"
        shared.write_text('[minutes]\nlanguage = "ko"\n', encoding="utf-8")
        self.assertNotIn("읽지 않습니다", self.run_cli("where")[1])
        shared.write_text('[minutes]\nlanguage = "ko"\n[recording]\nthen = "minutes"\n[app]\nlanguage = "en"\n', encoding="utf-8")
        out = self.run_cli("where")[1]
        self.assertIn("[recording], [app]", out)
        self.assertIn("읽지 않습니다", out)

    def test_where_tells_which_lines_could_not_be_read(self):
        self.run_cli("init", self.data)
        path = home.machine_config_path()
        path.write_text(path.read_text(encoding="utf-8") + "[recording]\nthen = minutes\n", encoding="utf-8")
        code, out = self.run_cli("where")
        self.assertEqual(code, 0)
        self.assertIn(f"읽지 못한 줄: 3 ({path})", out)

    def test_where_tells_a_broken_data_folder_line_even_when_the_default_folder_is_not_there(self):
        """그래서 기본 폴더를 보고 있다는 것을 알아야 한다"""
        path = home.machine_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('data_dir = "/내/데이', encoding="utf-8")
        self.assertIn(f"읽지 못한 줄: 1 ({path})", self.run_cli("where")[1])

    def test_where_prints_the_data_folder(self):
        self.run_cli("init", self.data)
        code, out = self.run_cli("where")
        self.assertEqual(code, 0)
        self.assertIn(str(self.data), out)

    def test_terms_apply_rewrites_the_text_and_keeps_timestamps(self):
        self.run_cli("init", self.data)
        (self.data / "terms" / "proj.txt").write_text("Kubernetes = クバ\n", encoding="utf-8")
        f = self.tmp / "회의.txt"
        f.write_text("[00:00:01] クバの話\n[00:00:09] 次へ\n", encoding="utf-8")
        code, out = self.run_cli("terms", "apply", "--terms", "proj", f)
        self.assertEqual(code, 0)
        self.assertEqual(f.read_text(encoding="utf-8"), "[00:00:01] Kubernetesの話\n[00:00:09] 次へ\n")
        self.assertIn("1곳", out)

    def test_terms_apply_without_aliases_changes_nothing(self):
        self.run_cli("init", self.data)
        (self.data / "terms" / "proj.txt").write_text("Kubernetes\n", encoding="utf-8")
        f = self.tmp / "회의.txt"
        f.write_text("[00:00:01] クバの話\n", encoding="utf-8")
        code, _ = self.run_cli("terms", "apply", "--terms", "proj", f)
        self.assertEqual(code, 0)
        self.assertEqual(f.read_text(encoding="utf-8"), "[00:00:01] クバの話\n")

    def test_terms_apply_reports_a_missing_file(self):
        self.run_cli("init", self.data)
        (self.data / "terms" / "proj.txt").write_text("Kubernetes = クバ\n", encoding="utf-8")
        code, out = self.run_cli("terms", "apply", "--terms", "proj", self.tmp / "없음.txt")
        self.assertEqual(code, 1)
        self.assertIn("없음.txt", out)


if __name__ == "__main__":
    unittest.main()
