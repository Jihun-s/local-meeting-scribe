import contextlib
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import support  # noqa: E402


class HomeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = support.env(self.tmp)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = self.tmp / "cfg" / "local-meeting-scribe" / "machine.toml"

    def test_config_path_follows_xdg_config_home(self):
        self.assertEqual(home.machine_config_path(), self.cfg)

    def test_a_value_that_would_break_the_settings_file_is_refused(self):
        home.write_data_dir(self.tmp / "data")
        before = self.cfg.read_text(encoding="utf-8")
        for bad in ("a\nb", "a\rb", "a\x7fb", "a\x85b", "a\u2028b", "a\ud800b"):
            with self.subTest(bad=ascii(bad)), self.assertRaises(ValueError):
                home.write_data_dir(f"/tmp/{bad}")
        self.assertEqual(self.cfg.read_text(encoding="utf-8"), before)

    def test_unusual_but_harmless_folder_names_are_kept(self):
        for name in ("회의\u3000자료", "a\u00a0b", "it's \"quoted\"", "a\tb"):
            with self.subTest(name=ascii(name)):
                home.write_data_dir(f"/tmp/{name}")
                self.assertEqual(home.machine_config()["data_dir"], f"/tmp/{name}")

    def test_config_path_defaults_to_dot_config(self):
        del os.environ["XDG_CONFIG_HOME"]
        with mock.patch.object(sys, "platform", "darwin"):   # Windows에서 돌려도 Mac·Linux의 길을 본다
            self.assertEqual(
                home.machine_config_path(),
                self.tmp / "home" / ".config" / "local-meeting-scribe" / "machine.toml",
            )

    def test_config_path_on_windows_uses_appdata(self):
        os.environ["APPDATA"] = str(self.tmp / "AppData")
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(
                home.machine_config_path(),
                self.tmp / "AppData" / "local-meeting-scribe" / "machine.toml",
            )

    def test_cache_folder_is_outside_the_data_folder(self):
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(home.cache_dir(), self.tmp / "home" / "Library" / "Caches" / "local-meeting-scribe")
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.tmp / "c")}):
            self.assertEqual(home.cache_dir(), self.tmp / "c" / "local-meeting-scribe")
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "local")}):
            self.assertEqual(home.cache_dir(), self.tmp / "local" / "local-meeting-scribe" / "Cache")

    def test_default_when_nothing_is_set(self):
        self.assertEqual(home.data_dir(), self.tmp / "home" / "meeting-scribe-data")
        self.assertEqual(home.data_dir_source(), "기본값")

    def test_machine_config_is_used(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text('data_dir = "/data/scribe"\n', encoding="utf-8")
        self.assertEqual(home.data_dir(), Path("/data/scribe"))
        self.assertIn("machine.toml", home.data_dir_source())

    def test_env_var_wins_over_machine_config(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text('data_dir = "/data/scribe"\n', encoding="utf-8")
        os.environ[home.ENV] = "/from/env"
        self.assertEqual(home.data_dir(), Path("/from/env"))
        self.assertIn(home.ENV, home.data_dir_source())

    def test_tilde_is_expanded(self):
        os.environ[home.ENV] = "~/my-data"
        self.assertEqual(home.data_dir(), self.tmp / "home" / "my-data")

    def test_write_creates_the_file(self):
        written = home.write_data_dir("/data/new")
        self.assertEqual(written, self.cfg)
        self.assertEqual(home.data_dir(), Path("/data/new"))

    def test_write_keeps_other_lines(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text('# 이 PC의 설정\nwork_dir = "/rec"\ndata_dir = "/old"\n', encoding="utf-8")
        home.write_data_dir("/data/new")
        text = self.cfg.read_text(encoding="utf-8")
        self.assertIn("# 이 PC의 설정", text)
        self.assertIn('work_dir = "/rec"', text)
        self.assertNotIn("/old", text)
        self.assertEqual(home.data_dir(), Path("/data/new"))

    def test_write_keeps_data_dir_a_top_level_key_when_tables_exist(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text('work_dir = "/rec"\n\n[recorder]\nmode = "audio"\n', encoding="utf-8")
        home.write_data_dir("/data/new")
        self.assertEqual(home.data_dir(), Path("/data/new"))
        self.assertIn('mode = "audio"', self.cfg.read_text(encoding="utf-8"))

    def test_windows_path_survives_a_round_trip(self):
        win = r"C:\Users\me\My Drive\scribe data"
        home.write_data_dir(win)
        self.assertEqual(str(home.data_dir()), win)

    def damaged(self, text):
        self.cfg.parent.mkdir(parents=True, exist_ok=True)
        self.cfg.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return home.machine_config()

    def test_a_line_that_cannot_be_read_does_not_take_the_others_with_it(self):
        whole = {"data_dir": "/data/scribe", "recording": {"dir": "/rec"}}
        text = 'data_dir = "/data/scribe"\n\n[recording]\ndir = "/rec"\n'
        for broken in ('then = "minu', "then = minutes\n", "then\n", 'dir = "/두 번째"\n', b'then = "\xb0\xa1"\n'):   # 끊긴 것, 따옴표를 빠뜨린 것, 겹친 것, UTF-8이 아닌 것
            with self.subTest(broken):
                raw = text.encode("utf-8") + (broken if isinstance(broken, bytes) else broken.encode("utf-8"))
                self.assertEqual(self.damaged(raw), whole)
                self.assertEqual((home.data_dir(), home.broken_lines(self.cfg), self.cfg.read_bytes()), (Path("/data/scribe"), [5], raw))   # 파일은 고치지 않는다
        self.assertEqual((self.damaged(text), home.broken_lines(self.cfg)), (whole, []))
        self.assertEqual((self.damaged(""), self.damaged(b"\xff\xfe\x00")), ({}, {}))

    def test_the_lines_under_a_broken_table_name_do_not_join_the_table_above(self):
        got = self.damaged('[brain]\nprovider = "ollama"\n[translate\nmodel = "x"\n[library]\ndir = "/lib"\n')
        self.assertEqual((got, home.broken_lines(self.cfg)), ({"brain": {"provider": "ollama"}, "library": {"dir": "/lib"}}, [3, 4]))

    def test_a_setting_can_be_written_into_a_damaged_file(self):
        self.damaged('[library]\ndir = "/li\n[recording]\nthen = "minutes"\n')
        home.write_table("library", {"dir": "/new"})
        self.assertEqual(home.machine_config(), {"library": {"dir": "/new"}, "recording": {"then": "minutes"}})

    def test_a_file_saved_with_a_byte_order_mark_is_read_whole(self):
        """Windows의 메모장과 PowerShell이 「UTF-8(BOM)」로 저장한다. 첫 줄(대개 data_dir)을 잃으면 기본 폴더로 열린다"""
        text = b"\xef\xbb\xbf" + 'data_dir = "/데이터"\n[library]\ndir = "/lib"\n'.encode("utf-8")
        self.assertEqual((self.damaged(text), home.broken_lines(self.cfg)), ({"data_dir": "/데이터", "library": {"dir": "/lib"}}, []))
        home.write_data_dir("/새 데이터")
        self.assertEqual(home.machine_config(), {"data_dir": "/새 데이터", "library": {"dir": "/lib"}})

    def test_a_setting_can_be_written_beside_letters_that_are_not_utf8(self):
        line = 'dir = "D:/녹화"'.encode("cp949")
        self.damaged(b"[recording]\n" + line + b"\n")
        home.write_table("app", {"language": "ko"})
        home.write_data_dir("/data")
        self.assertEqual(home.machine_config(), {"data_dir": "/data", "recording": {}, "app": {"language": "ko"}})
        self.assertIn(line, self.cfg.read_bytes().splitlines())   # 사람이 적은 줄은 그대로 남는다

    def test_settings_can_be_read_while_they_are_being_written(self):
        """Windows: 바꿔 끼우는 동안에는 열 수 없다. 저장 위치를 옮기는 중에 화면이 상태를 물으면 서버가 답하지 못했다"""
        home.write_table("recording", {"dir": "/tmp/0"})
        self.read_while_writing()

    def test_settings_are_never_seen_empty_when_the_file_cannot_be_replaced(self):
        """다른 프로그램이 열어 두면 있던 파일에 쓴다. 비우고 쓰면 그사이 읽는 쪽에는 설정이 없는 것으로 보여, 기본 폴더로 돌아간다"""
        home.write_table("recording", {"dir": "/tmp/0"})
        with mock.patch.object(home.os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(home, "_patiently", lambda do: do()):   # 기다리지 않고 바로 있던 파일에 쓴다
            self.read_while_writing()

    def test_the_first_settings_are_written_even_when_the_file_cannot_be_put_in_place(self):
        """설정 파일이 아직 없는 첫 저장(설치 직후): 옆에 쓴 것을 다른 프로그램이 잡고 있어 바꿔 끼우지 못해도 설정은 남아야 한다"""
        with mock.patch.object(home.os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(home, "_patiently", lambda do: do()):
            home.write_table("recording", {"dir": "/r"})
        self.assertEqual(self.cfg.read_text(encoding="utf-8"), "[recording]\ndir = '/r'\n")
        self.assertEqual([p.name for p in self.cfg.parent.iterdir()], [self.cfg.name], "쓰다 만 것이 남지 않는다")

    def test_on_windows_a_refused_file_is_tried_again_for_a_moment(self):
        """Windows: 바꿔 끼우는 순간의 거절(PermissionError)은 곧 풀린다. 스무 번까지 다시 해 보고, 끝내 안 되면 그 오류를 올린다.
        다른 OS에서는 기다리지 않는다. Mac에서 이 파일을 고치다 Windows의 다시 해 보기를 망가뜨리지 않게, OS를 가리지 않고 본다"""
        def refused(times):
            left = [times]

            def do():
                if left[0]:
                    left[0] -= 1
                    raise PermissionError(13, "in use")
                return "읽음"
            return do

        with mock.patch.object(home.time, "sleep") as sleep:
            with mock.patch.object(home.os, "name", "nt"):
                self.assertEqual(home._patiently(refused(2)), "읽음")
                self.assertEqual(sleep.call_count, 2)
                self.assertEqual(home._patiently(refused(20)), "읽음")
                with self.assertRaises(PermissionError):
                    home._patiently(refused(21))
            sleep.reset_mock()
            with mock.patch.object(home.os, "name", "posix"), self.assertRaises(PermissionError):
                home._patiently(refused(1))
            sleep.assert_not_called()

    def read_while_writing(self):
        done, got = threading.Event(), []

        def read():
            while not done.is_set():
                try:
                    got.append("recording" in home.machine_config())
                except OSError as e:
                    got.append(e)

        readers = [threading.Thread(target=read) for _ in range(2)]
        for t in readers:
            t.start()
        try:
            for i in range(300):
                home.write_table("recording", {"dir": f"/tmp/{i}" + "x" * (i % 40)})   # 짧아질 때도 있다
        finally:
            done.set()
            for t in readers:
                t.join()
        self.assertEqual([g for g in got if g is not True][:3], [])
        self.assertEqual(self.cfg.read_text(encoding="utf-8"), "[recording]\ndir = '/tmp/299" + "x" * 19 + "'\n")

    def test_settings_survive_a_write_that_is_cut_off(self):
        """쓰는 도중에 꺼지거나 디스크가 차도 전의 설정이 남는다"""
        home.write_data_dir(self.tmp / "data")
        home.write_table("recording", {"dir": "/r"})
        before = self.cfg.read_bytes()
        with mock.patch.object(home.os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                home.write_table("recording", {"dir": "/other"})
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertEqual([p.name for p in self.cfg.parent.iterdir()], [self.cfg.name], "쓰다 만 것이 남지 않는다")

    @unittest.skipIf(os.name == "nt", "링크를 만들 권한이 없을 수 있다")
    def test_a_settings_file_that_is_a_link_stays_a_link(self):
        real = self.tmp / "synced.toml"
        real.write_text('data_dir = "/a"\n', encoding="utf-8")
        real.chmod(0o600)
        self.cfg.parent.mkdir(parents=True)
        self.cfg.symlink_to(real)
        home.write_table("recording", {"dir": "/r"})
        self.assertTrue(self.cfg.is_symlink())
        self.assertIn('data_dir = "/a"', real.read_text(encoding="utf-8"))
        self.assertIn("[recording]", real.read_text(encoding="utf-8"))
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)

    def test_settings_are_saved_when_another_program_holds_the_file(self):
        """Windows: 다른 프로그램이 열어 둔 파일은 바꿔 끼울 수 없지만 쓸 수는 있다"""
        home.write_data_dir(self.tmp / "data")
        with mock.patch.object(home.os, "replace", side_effect=PermissionError(13, "in use")):
            home.write_table("recording", {"dir": "/r"})
        self.assertIn("[recording]", self.cfg.read_text(encoding="utf-8"))
        self.assertEqual([p.name for p in self.cfg.parent.iterdir()], [self.cfg.name])

    def test_a_settings_file_that_was_read_only_can_be_saved_again(self):
        """Windows: 읽기 전용인 파일은 바꾸지 못한다. 쓰다 만 것까지 읽기 전용으로 남으면, 읽기 전용을 풀어도 다시는 저장하지 못한다"""
        home.write_data_dir(self.tmp / "data")
        self.cfg.chmod(0o444)
        with contextlib.suppress(PermissionError):   # Mac에서는 써진다
            home.write_table("recording", {"dir": "/r"})
        self.assertEqual([p.name for p in self.cfg.parent.iterdir()], [self.cfg.name])
        self.cfg.chmod(0o644)
        home.write_table("recording", {"dir": "/other"})
        self.assertEqual(home.machine_config()["recording"]["dir"], "/other")

    def test_path_with_single_quote_survives_a_round_trip(self):
        odd = "/data/it's here"
        home.write_data_dir(odd)
        self.assertEqual(home.data_dir(), Path(odd))


if __name__ == "__main__":
    unittest.main()
