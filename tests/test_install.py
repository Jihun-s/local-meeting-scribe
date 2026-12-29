"""설치·업데이트·제거의 논리(tools/lib.sh). 진짜 Python·uv·앱 대신 가짜를 쓰고, 임시 폴더 밖은 건드리지 않는다."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "tools" / "lib.sh"
APP_ID = "io.github.local-meeting-scribe.app"
BASE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>{ident}</string></dict></plist>
"""


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_python(path, version, log=None, machine="arm64", pip=True):
    """버전과 칩을 물으면 답하고, `-m venv <폴더>`면 그 폴더에 같은 가짜를 넣는 Python. pip=False면 pip이 돌지 않는다"""
    note = f'echo "$0 $*" >> "{log}"\n' if log else ""
    return script(path, f"""#!/bin/sh
{note}if [ "$1" = "-c" ]; then echo {version} {machine}; exit 0; fi
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then mkdir -p "$3/bin" && cp "$0" "$3/bin/python"; exit 0; fi
if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then exit {0 if pip else 1}; fi
exit 0
""")


def fake_app(folder, stamp, ident=APP_ID, mark="1"):
    app = folder / "Meeting Scribe.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    (app / "Contents" / "MacOS").mkdir()
    (app / "Contents" / "Info.plist").write_text(PLIST.format(ident=ident), encoding="utf-8")
    (app / "Contents" / "Resources" / "build-stamp").write_text(stamp + "\n", encoding="utf-8")
    (app / "Contents" / "MacOS" / "MeetingScribe").write_text(mark, encoding="utf-8")
    return app


def fake_program(folder, files=("scribe/cli.py", "install.sh", "VERSION"), manifest=True):
    for name in files:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(name, encoding="utf-8")
    if manifest:
        (folder / "MANIFEST").write_text("".join(f"{n}\n" for n in sorted({*files, "MANIFEST"})), encoding="utf-8")
    return folder


@unittest.skipUnless(sys.platform == "darwin", "Mac의 설치 스크립트")
class LibCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:{BASE_PATH}", "LANG": "en_US.UTF-8"}
        self.log = self.tmp / "calls.log"
        script(self.bin / "open", f'#!/bin/sh\necho "open $*" >> "{self.log}"\n')   # 진짜 앱을 열지 않는다

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def sh(self, code, *args, env=None):
        return subprocess.run(["/bin/zsh", "-c", f'source "{LIB}"; {code}', "zsh", *map(str, args)],
                              env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=60)

    def ok(self, code, *args, env=None):
        got = self.sh(code, *args, env=env)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        return got.stdout.strip()


class PlacesTest(LibCase):
    def test_the_usual_places_are_inside_the_home_folder(self):
        self.assertEqual(self.ok("usual_program"), f"{self.home}/.local/share/local-meeting-scribe")
        self.assertEqual(self.ok("usual_app_dir"), f"{self.home}/Applications")
        self.assertEqual(self.ok("config_dir"), f"{self.home}/.config/local-meeting-scribe")

    def test_the_places_follow_what_the_user_sets(self):
        env = {"SCRIBE_DIR": "/x/prog", "SCRIBE_APP_DIR": "/x/apps", "XDG_CONFIG_HOME": "/x/cfg"}
        self.assertEqual(self.ok("usual_program", env=env), "/x/prog")
        self.assertEqual(self.ok("usual_app_dir", env=env), "/x/apps")
        self.assertEqual(self.ok("config_dir", env=env), "/x/cfg/local-meeting-scribe")

    def test_the_app_folder_is_the_one_asked_for_then_the_one_noted_then_the_usual(self):
        """DMG로 /Applications에 둔 사람이 나중에 한 줄로 업데이트해도 ~/Applications에 하나 더 생기지 않게, 둔 자리를 적어 둔다."""
        noted = self.tmp / "Apps"
        noted.mkdir()
        conf = self.home / ".config" / "local-meeting-scribe"
        conf.mkdir(parents=True)
        (conf / "app-dir").write_text(f"{noted}\n", encoding="utf-8")
        self.assertEqual(self.ok("usual_app_dir"), str(noted))
        self.assertEqual(self.ok("usual_app_dir", env={"SCRIBE_APP_DIR": "/x/apps"}), "/x/apps")
        (conf / "app-dir").write_text(f"{self.tmp}/gone\n", encoding="utf-8")   # 없어진 폴더를 가리키는 쪽지는 따르지 않는다
        self.assertEqual(self.ok("usual_app_dir"), f"{self.home}/Applications")

    def test_the_note_tells_the_app_where_the_program_is(self):
        self.ok('write_note "$1"', self.tmp / "prog")
        self.assertEqual((self.home / ".config" / "local-meeting-scribe" / "program-path").read_text(encoding="utf-8"), f"{self.tmp}/prog\n")


class CheckMacTest(LibCase):
    def test_an_apple_silicon_mac_on_15_or_later_passes(self):
        for version in ("15.0", "15.6.1", "26.1", "27.2.1"):
            self.ok('check_mac "$1" "$2"', "Darwin arm64", version)

    def test_other_machines_are_told_why_not(self):
        for kind, version, word in (("Darwin x86_64", "15.0", "Apple Silicon"), ("Linux x86_64", "6.1", "Mac"), ("Darwin arm64", "14.7.1", "15")):
            got = self.sh('check_mac "$1" "$2"', kind, version)
            self.assertNotEqual(got.returncode, 0, (kind, version))
            self.assertIn(word, got.stderr)


class FindPythonTest(LibCase):
    def test_takes_the_newest_version_the_pinned_packages_support(self):
        fake_python(self.bin / "python3.12", "3.12")
        fake_python(self.bin / "python3.13", "3.13")
        self.assertEqual(self.ok("find_python"), str(self.bin / "python3.13"))

    def test_a_plain_python3_counts_when_its_version_fits(self):
        fake_python(self.bin / "python3", "3.14")
        self.assertEqual(self.ok("find_python"), str(self.bin / "python3"))

    def test_versions_without_builds_of_the_pinned_packages_are_passed_over(self):
        """3.11에는 고정된 av가 없고, 3.15에는 아직 없는 패키지가 있다. 이름이 아니라 실제 버전을 본다."""
        fake_python(self.bin / "python3", "3.15")
        fake_python(self.bin / "python3.11", "3.11")
        fake_python(self.bin / "python3.13", "3.15")   # 이름과 다른 버전
        self.assertNotEqual(self.sh("find_python").returncode, 0)

    def test_the_python_the_user_names_wins(self):
        fake_python(self.bin / "python3.14", "3.14")
        mine = fake_python(self.tmp / "mine" / "py", "3.12")
        self.assertEqual(self.ok("find_python", env={"PYTHON": str(mine)}), str(mine))

    def test_a_named_python_that_does_not_fit_is_an_error_not_a_silent_swap(self):
        fake_python(self.bin / "python3.14", "3.14")
        old = fake_python(self.tmp / "mine" / "py", "3.9")
        got = self.sh("find_python", env={"PYTHON": str(old)})
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(got.stdout.strip(), "")
        self.assertIn("3.12", got.stderr)

    def test_an_intel_python_is_passed_over(self):
        """Apple Silicon Mac에도 Intel용 Python(/usr/local의 옛 Homebrew 등)이 있을 수 있다. Rosetta로 돌지만 고정된 mlx가 없다."""
        fake_python(self.bin / "python3.14", "3.14", machine="x86_64")
        self.assertNotEqual(self.sh("find_python").returncode, 0)
        fake_python(self.bin / "python3.12", "3.12")
        self.assertEqual(self.ok("find_python"), str(self.bin / "python3.12"))

    def test_a_named_intel_python_is_refused_with_a_reason_that_fits(self):
        mine = fake_python(self.tmp / "mine" / "py", "3.14", machine="x86_64")
        got = self.sh("find_python", env={"PYTHON": str(mine)})
        self.assertEqual((got.returncode, got.stdout), (2, ""))
        self.assertIn("arm64", got.stderr)   # 버전은 맞으므로, 버전만 말하면 까닭을 알 수 없다

    def test_a_real_python_answers_the_question_it_is_asked(self):
        """가짜가 아니라 이 테스트를 돌리는 Python에게 묻는다"""
        import platform
        fits = platform.machine() == "arm64" and sys.version_info[:2] in ((3, 12), (3, 13), (3, 14))
        self.assertEqual(self.sh('python_ok "$1"', sys.executable).returncode == 0, fits)

    def test_apples_stand_in_python_is_not_run_on_a_mac_without_developer_tools(self):
        """개발 도구가 없는 Mac에서 /usr/bin/python3을 실행하면 macOS가 「개발자 도구를 설치하겠습니까」 창을 띄운다. 실행해 보지 않고 지나간다."""
        fake_python(self.bin / "python3", "3.14", self.log)
        script(self.bin / "xcode-select", "#!/bin/sh\nexit 2\n")
        got = self.sh('SCRIBE_STUB_DIR="$1"; find_python', self.bin)
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(self.calls(), [], "대리 실행 파일을 실행했다")

    def test_with_developer_tools_apples_python_is_asked_like_any_other(self):
        fake_python(self.bin / "python3", "3.14", self.log)
        script(self.bin / "xcode-select", "#!/bin/sh\necho /Library/Developer/CommandLineTools\n")
        self.assertEqual(self.ok('SCRIBE_STUB_DIR="$1"; find_python', self.bin), str(self.bin / "python3"))


class MakeVenvTest(LibCase):
    def setUp(self):
        super().setUp()
        self.prog = self.tmp / "prog"
        self.prog.mkdir()

    def uv_installer(self):
        """진짜 설치 스크립트 대신: 가짜 uv를 UV_UNMANAGED_INSTALL에 놓는다. 가짜 uv는 받은 말과 환경을 적고 venv를 만든 척한다."""
        uv = f"""#!/bin/sh
echo "uv $*" >> "{self.log}"
echo "env UV_PYTHON_INSTALL_DIR=$UV_PYTHON_INSTALL_DIR UV_CACHE_DIR=$UV_CACHE_DIR" >> "{self.log}"
echo "managed UV_MANAGED_PYTHON=$UV_MANAGED_PYTHON" >> "{self.log}"
for last; do :; done
mkdir -p "$last/bin" && printf '#!/bin/sh\\necho 3.14 arm64\\n' > "$last/bin/python" && chmod +x "$last/bin/python"
"""
        installer = self.tmp / "uv-install.sh"
        installer.write_text(f"""echo "installer UV_UNMANAGED_INSTALL=$UV_UNMANAGED_INSTALL" >> "{self.log}"
mkdir -p "$UV_UNMANAGED_INSTALL"
cat > "$UV_UNMANAGED_INSTALL/uv" <<'UV'
{uv}UV
chmod +x "$UV_UNMANAGED_INSTALL/uv"
""", encoding="utf-8")
        return {"SCRIBE_UV_INSTALLER": installer.as_uri()}

    def test_a_new_environment_is_made_aside_and_moved_into_place_when_it_is_filled(self):
        """앱은 .venv/bin/python이 있으면 다 깔린 것으로 안다. 패키지가 깔리기 전에는 그 자리에 두지 않는다."""
        py = fake_python(self.bin / "python3.13", "3.13", self.log)
        new = f"{self.prog}/.tools/venv.new"
        self.assertEqual(self.ok('make_venv "$1"', self.prog), new)   # 어디를 채울지 알려 준다
        self.assertIn(f"{py} -m venv {new}", self.calls())
        self.assertFalse((self.prog / ".venv").exists())
        self.ok('settle_venv "$1" "$2"', self.prog, new)
        self.assertTrue((self.prog / ".venv" / "bin" / "python").is_file())
        self.assertFalse((self.prog / ".tools").exists(), "빈 폴더를 남겼다")

    def test_what_an_interrupted_attempt_left_is_cleared_first(self):
        fake_python(self.bin / "python3.13", "3.13", self.log)
        half = self.prog / ".tools" / "venv.new" / "lib" / "half"
        half.parent.mkdir(parents=True)
        half.write_text("x", encoding="utf-8")
        self.ok('settle_venv "$1" "$(make_venv "$1")"', self.prog)
        self.assertFalse((self.prog / ".venv" / "lib").exists())
        self.assertTrue((self.prog / ".venv" / "bin" / "python").is_file())

    def test_an_environment_that_works_is_kept(self):
        fake_python(self.bin / "python3.13", "3.13", self.log)
        fake_python(self.prog / ".venv" / "bin" / "python", "3.12")
        (self.prog / ".venv" / "mark").write_text("mine", encoding="utf-8")
        self.assertEqual(self.ok('make_venv "$1"', self.prog), f"{self.prog}/.venv")   # 있는 것을 그 자리에서 채운다
        self.ok('settle_venv "$1" "$1/.venv"', self.prog)
        self.assertEqual([c for c in self.calls() if "-m venv" in c], [])
        self.assertTrue((self.prog / ".venv" / "mark").exists())

    def test_an_environment_without_a_working_pip_or_for_intel_is_made_again(self):
        """pip 없이는 패키지를 깔 수 없다: 그대로 두면 다시 설치해도 늘 같은 자리에서 멈춘다"""
        fake_python(self.bin / "python3.13", "3.13", self.log)
        for bad in ({"pip": False}, {"machine": "x86_64"}):
            with self.subTest(bad):
                shutil.rmtree(self.prog / ".venv", True)
                fake_python(self.prog / ".venv" / "bin" / "python", "3.13", **bad)
                (self.prog / ".venv" / "mark").write_text("stale", encoding="utf-8")
                self.ok('settle_venv "$1" "$(make_venv "$1")"', self.prog)
                self.assertFalse((self.prog / ".venv" / "mark").exists())
                self.assertEqual(self.ok('venv_ok "$1" && echo yes', self.prog / ".venv"), "yes")

    def test_a_python_without_pip_of_its_own_still_counts(self):
        """환경을 만드는 데에는 pip이 필요 없다(venv가 넣어 준다)"""
        fake_python(self.bin / "python3.13", "3.13", pip=False)
        self.assertEqual(self.ok("find_python"), str(self.bin / "python3.13"))

    def test_a_real_environment_works_after_it_is_moved(self):
        """진짜 venv를 만들어 옮긴다: 옮긴 자리의 python과 pip이 돌고, 자기 자리를 새 자리로 안다"""
        self.ok('settle_venv "$1" "$(make_venv "$1")"', self.prog, env={"PYTHON": sys.executable})
        py = self.prog / ".venv" / "bin" / "python"
        got = subprocess.run([str(py), "-c", "import sys, pip; print(sys.prefix); print(pip.__file__)"], capture_output=True, text=True, timeout=60, env=self.env)
        self.assertEqual(got.returncode, 0, got.stderr)
        prefix, pip = got.stdout.splitlines()
        self.assertEqual(prefix, str(self.prog / ".venv"))
        self.assertTrue(pip.startswith(prefix), pip)
        self.assertEqual(self.ok('venv_ok "$1" && echo yes', self.prog / ".venv"), "yes")

    def test_an_environment_whose_python_is_gone_is_made_again(self):
        """Homebrew가 Python을 올리면서 옛 판을 지우면 venv의 python은 끊긴 링크가 된다."""
        fake_python(self.bin / "python3.13", "3.13", self.log)
        (self.prog / ".venv" / "bin").mkdir(parents=True)
        os.symlink(self.tmp / "gone" / "python3.13", self.prog / ".venv" / "bin" / "python")
        (self.prog / ".venv" / "mark").write_text("stale", encoding="utf-8")
        self.ok('settle_venv "$1" "$(make_venv "$1")"', self.prog)
        self.assertFalse((self.prog / ".venv" / "mark").exists())
        self.assertEqual(self.ok('python_ok "$1" && echo yes', self.prog / ".venv" / "bin" / "python"), "yes")

    def test_without_a_python_it_brings_its_own_inside_the_program_folder(self):
        got = self.sh('settle_venv "$1" "$(make_venv "$1")"', self.prog, env=self.uv_installer())
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        calls = self.calls()
        self.assertIn(f"installer UV_UNMANAGED_INSTALL={self.prog}/.tools/uv", calls)
        self.assertIn(f"uv venv --seed --python 3.14 {self.prog}/.tools/venv.new", calls)
        self.assertIn(f"env UV_PYTHON_INSTALL_DIR={self.prog}/.tools/python UV_CACHE_DIR={self.prog}/.tools/cache", calls)
        self.assertTrue((self.prog / ".venv" / "bin" / "python").is_file())
        self.assertTrue((self.prog / ".tools" / "uv" / "uv").is_file())   # 환경을 옮긴 뒤에도 그 바탕(받은 Python)은 제자리에 있다
        self.assertEqual(list(self.home.iterdir()), [], "프로그램 폴더 밖(홈)에 무언가를 남겼다")
        self.assertIn("uv", got.stderr)   # 무엇을 어디에 받는지 말한다

    def test_its_own_python_means_the_one_it_downloads_not_one_uv_finds_on_the_path(self):
        """uv는 PATH에서 맞는 Python을 찾으면 받지 않고 그것을 쓴다(그러느라 /usr/bin/python3도 실행해 본다).
        여기까지 왔다면 쓸 만한 Python이 없었다는 뜻이므로, 프로그램 폴더 안에 받은 것만 쓰게 한다."""
        self.sh('make_venv "$1"', self.prog, env=self.uv_installer())
        self.assertIn("managed UV_MANAGED_PYTHON=1", self.calls())

    def test_a_tool_it_already_brought_is_not_fetched_again(self):
        env = self.uv_installer()
        for _ in range(2):
            self.ok('settle_venv "$1" "$(make_venv "$1")"', self.prog, env=env)
            shutil.rmtree(self.prog / ".venv")
        self.assertEqual(len([c for c in self.calls() if c.startswith("installer")]), 1)
        self.assertEqual(len([c for c in self.calls() if c.startswith("uv venv")]), 2)

    def test_the_tool_it_brings_is_one_fixed_version(self):
        """「최신」을 받으면 어느 날부터 다른 설치 도구와 다른 Python이 들어온다: 시험한 판의 주소만 부른다"""
        script(self.bin / "curl", f'#!/bin/sh\necho "curl $*" >> "{self.log}"\nexit 22\n')
        got = self.sh('make_venv "$1"', self.prog)
        self.assertNotEqual(got.returncode, 0)
        asked = [c for c in self.calls() if c.startswith("curl ")]
        self.assertEqual(len(asked), 1)
        self.assertRegex(asked[0], r" https://astral\.sh/uv/\d+\.\d+\.\d+/install\.sh$")

    def test_told_not_to_fetch_it_says_what_to_install_instead(self):
        got = self.sh('make_venv "$1"', self.prog, env={**self.uv_installer(), "SCRIBE_NO_UV": "1"})
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertIn("3.12", got.stderr)
        self.assertFalse((self.prog / ".tools").exists())

    def test_a_download_that_fails_stops_the_install(self):
        got = self.sh('make_venv "$1"', self.prog, env={"SCRIBE_UV_INSTALLER": (self.tmp / "nothing.sh").as_uri()})
        self.assertNotEqual(got.returncode, 0)
        self.assertFalse((self.prog / ".venv").exists())


class SyncProgramTest(LibCase):
    def setUp(self):
        super().setUp()
        self.new = fake_program(self.tmp / "pkg", files=("scribe/cli.py", "scribe/new.py", "install.sh", "VERSION"))
        self.dst = self.tmp / "prog"

    def test_a_first_install_copies_the_program(self):
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual((self.dst / "scribe" / "new.py").read_text(encoding="utf-8"), "scribe/new.py")
        self.assertTrue((self.dst / "MANIFEST").is_file())

    def test_an_update_keeps_the_environment_and_what_the_user_put_there(self):
        fake_program(self.dst, files=("scribe/cli.py", "scribe/old.py", "install.sh", "VERSION"))
        for keep in (".venv/bin/python", ".tools/uv/uv", "내 용어/주간.txt"):
            (self.dst / keep).parent.mkdir(parents=True, exist_ok=True)
            (self.dst / keep).write_text("keep", encoding="utf-8")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertFalse((self.dst / "scribe" / "old.py").exists(), "새 판에 없는 프로그램 파일이 남았다")
        self.assertTrue((self.dst / "scribe" / "new.py").exists())
        for keep in (".venv/bin/python", ".tools/uv/uv", "내 용어/주간.txt"):
            self.assertEqual((self.dst / keep).read_text(encoding="utf-8"), "keep", keep)

    def test_an_update_takes_away_the_folders_it_empties_but_not_the_ones_in_use(self):
        """지운 파일만 들어 있던 폴더는 빈 채로 남기지 않는다. 사용자가 무엇을 넣어 둔 폴더는 그대로 둔다"""
        fake_program(self.dst, files=("scribe/cli.py", "install.sh", "VERSION", "docs/drafts/old/one.md", "docs/notes/two.md"))
        (self.dst / "docs" / "notes" / "mine.txt").write_text("keep", encoding="utf-8")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertFalse((self.dst / "docs" / "drafts").exists())
        self.assertEqual([x.name for x in (self.dst / "docs" / "notes").iterdir()], ["mine.txt"])

    def test_the_mark_macos_put_on_a_downloaded_package_is_not_dropped_on_the_way(self):
        """브라우저로 받아 Finder로 푼 묶음에는 macOS의 표시가 붙어 있다. 설치가 그것을 슬쩍 지우지 않는다:
        놓인 파일에도 남아야 install.sh가 알아채고, 지울지는 사용자가 정한다."""
        marked = self.new / "scribe" / "new.py"
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", str(marked)], check=True)
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual(self.sh('quarantined "$1"', self.dst / "scribe" / "new.py").returncode, 0)
        self.assertNotEqual(self.sh('quarantined "$1"', self.dst / "scribe" / "cli.py").returncode, 0)
        self.assertEqual([p.name for p in self.dst.rglob("._*")], [])   # 표시를 옮기느라 곁파일을 남기지 않는다

    def test_a_list_of_old_files_cannot_reach_outside_the_program_folder(self):
        fake_program(self.dst)
        outside = self.tmp / "outside.txt"
        outside.write_text("mine", encoding="utf-8")
        (self.dst / "MANIFEST").write_text(f"../outside.txt\n{outside}\nscribe/cli.py\n", encoding="utf-8")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual(outside.read_text(encoding="utf-8"), "mine")

    def test_a_list_of_old_files_does_not_follow_a_link_the_user_made(self):
        fake_program(self.dst)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "one.md").write_text("mine", encoding="utf-8")
        (self.dst / "docs").symlink_to(elsewhere)
        (self.dst / "MANIFEST").write_text("docs/one.md\nscribe/cli.py\n", encoding="utf-8")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual((elsewhere / "one.md").read_text(encoding="utf-8"), "mine")

    def test_an_app_built_from_the_same_source_is_left_as_it_is(self):
        """임시 서명은 만들 때마다 달라진다. 소스가 같으면 설치된 앱을 바꾸지 않아야 macOS 권한이 남는다."""
        fake_app(self.new / "shell" / "mac", "abc", mark="new build")
        fake_app(fake_program(self.dst) / "shell" / "mac", "abc", mark="installed build")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual((self.dst / "shell/mac/Meeting Scribe.app/Contents/MacOS/MeetingScribe").read_text(encoding="utf-8"), "installed build")

    def test_an_app_built_from_new_source_replaces_the_old_one(self):
        fake_app(self.new / "shell" / "mac", "def", mark="new build")
        fake_app(fake_program(self.dst) / "shell" / "mac", "abc", mark="installed build")
        self.ok('sync_program "$1" "$2"', self.new, self.dst)
        self.assertEqual((self.dst / "shell/mac/Meeting Scribe.app/Contents/MacOS/MeetingScribe").read_text(encoding="utf-8"), "new build")
        self.assertEqual(self.ok('app_stamp "$1"', self.dst / "shell/mac/Meeting Scribe.app"), "def")

    def test_refuses_what_is_not_a_package(self):
        got = self.sh('sync_program "$1" "$2"', self.tmp / "empty", self.dst)
        self.assertNotEqual(got.returncode, 0)
        self.assertFalse(self.dst.exists())

    def test_refuses_a_folder_that_holds_something_else(self):
        self.dst.mkdir()
        (self.dst / "thesis.docx").write_text("mine", encoding="utf-8")
        got = self.sh('sync_program "$1" "$2"', self.new, self.dst)
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual([p.name for p in self.dst.iterdir()], ["thesis.docx"])

    def test_refuses_a_git_clone_and_says_how_to_update_it(self):
        fake_program(self.dst, manifest=False)
        (self.dst / ".git").mkdir()
        got = self.sh('sync_program "$1" "$2"', self.new, self.dst)
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("git pull", got.stderr)
        self.assertFalse((self.dst / "scribe" / "new.py").exists())


class PlaceAppTest(LibCase):
    def setUp(self):
        super().setUp()
        self.app = fake_app(self.tmp / "prog" / "shell" / "mac", "abc", mark="built")
        self.apps = self.home / "Applications"
        self.placed = self.apps / "Meeting Scribe.app" / "Contents" / "MacOS" / "MeetingScribe"

    def test_a_first_install_puts_the_app_where_the_user_looks_for_apps(self):
        self.assertEqual(self.ok('place_app "$1" "$2"', self.app, self.apps), "new")
        self.assertEqual(self.placed.read_text(encoding="utf-8"), "built")

    def test_the_same_build_is_left_alone(self):
        fake_app(self.apps, "abc", mark="already there")
        self.assertEqual(self.ok('place_app "$1" "$2"', self.app, self.apps), "same")
        self.assertEqual(self.placed.read_text(encoding="utf-8"), "already there")

    def test_a_new_build_replaces_it_and_says_so(self):
        old = fake_app(self.apps, "old", mark="already there")
        (old / "Contents" / "Resources" / "leftover").write_text("x", encoding="utf-8")
        self.assertEqual(self.ok('place_app "$1" "$2"', self.app, self.apps), "changed")
        self.assertEqual(self.placed.read_text(encoding="utf-8"), "built")
        self.assertFalse((old / "Contents" / "Resources" / "leftover").exists())

    def test_someone_elses_app_of_the_same_name_is_not_overwritten(self):
        fake_app(self.apps, "zzz", ident="com.example.other", mark="not ours")
        got = self.sh('place_app "$1" "$2"', self.app, self.apps)
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(self.placed.read_text(encoding="utf-8"), "not ours")


class RemoveTest(LibCase):
    def setUp(self):
        super().setUp()
        self.prog = fake_program(self.home / ".local" / "share" / "local-meeting-scribe")
        (self.prog / ".venv" / "bin").mkdir(parents=True)
        self.apps = self.home / "Applications"
        fake_app(self.apps, "abc")
        self.conf = self.home / ".config" / "local-meeting-scribe"
        self.conf.mkdir(parents=True)
        (self.conf / "program-path").write_text(f"{self.prog}\n", encoding="utf-8")
        (self.conf / "machine.toml").write_text("data_dir = '~/meeting-scribe-data'\n", encoding="utf-8")
        self.mine = [self.home / "meeting-scribe-data" / "terms" / "a.txt", self.home / "Movies" / "meeting-scribe" / "x.mov"]
        for f in self.mine:
            f.parent.mkdir(parents=True)
            f.write_text("mine", encoding="utf-8")

    def test_removes_the_program_the_app_and_the_note_but_nothing_of_the_users(self):
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertFalse(self.prog.exists())
        self.assertFalse((self.apps / "Meeting Scribe.app").exists())
        self.assertFalse((self.conf / "program-path").exists())
        self.assertTrue((self.conf / "machine.toml").exists())
        for f in self.mine:
            self.assertEqual(f.read_text(encoding="utf-8"), "mine")

    def leave(self, *names):
        """사용자가 프로그램 폴더 안에 넣어 둔 파일"""
        for name in names:
            (self.prog / name).parent.mkdir(parents=True, exist_ok=True)
            (self.prog / name).write_text("mine", encoding="utf-8")
        return names

    def left(self):
        return sorted(str(f.relative_to(self.prog)) for f in self.prog.rglob("*") if not f.is_dir() or f.is_symlink())

    def test_what_the_user_keeps_inside_the_program_folder_survives_and_is_named(self):
        """녹화 폴더나 데이터 폴더를 프로그램 폴더 안으로 정해 두었거나, 문서 옆에 메모를 넣어 둔 경우"""
        mine = self.leave("recordings/주간 회의.mov", "scribe/메모.txt", "data/terms/a.txt", "my tool/__pycache__/x.pyc", "맨 위.txt")
        out = self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertEqual(self.left(), sorted(mine))
        self.assertIn(f"직접 넣은 파일이 있어 폴더를 남겼습니다: {self.prog}", out)
        self.assertIn("외 2개", out)
        self.assertNotIn(f"지움: {self.prog}\n", out + "\n")
        self.assertFalse((self.apps / "Meeting Scribe.app").exists())

    def test_what_the_program_and_the_installer_leave_behind_goes_with_it(self):
        """목록에 없어도 설치·빌드·실행이 만든 것이면 사용자의 것이 아니다. 지운 뒤 빈 폴더도 남기지 않는다"""
        fake_program(self.prog, files=("scribe/cli.py", "scribe/app/server.py", "install.sh", "VERSION", "recorder/mac/build.sh", "shell/mac/build.sh"))
        self.leave("scribe/__pycache__/cli.cpython-314.pyc", "scribe/app/__pycache__/server.cpython-314.pyc.4321", "scribe/gone/__pycache__/old.cpython-313.pyc",
                   ".venv/lib/x.py", ".tools/uv/uv", ".tools/venv.new/bin/python", "recorder/mac/scribe-record", "recorder/mac/scribe-record.new",
                   "recorder/mac/scribe-record.stamp", "shell/mac/.build/x", "shell/mac/Meeting Scribe.app/Contents/Info.plist", ".DS_Store", "scribe/.DS_Store")
        (self.prog / "빈 폴더" / "안").mkdir(parents=True)
        out = self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertFalse(self.prog.exists(), self.left() if self.prog.exists() else "")
        self.assertIn(f"지움: {self.prog}", out)

    def test_a_folder_the_user_made_is_left_whole(self):
        """사용자가 넣은 폴더는 안의 빈 폴더까지 그의 것이다: 데이터 폴더를 git으로 관리하면 빈 refs 폴더가 없어지는 것만으로 저장소가 깨진다"""
        self.leave("data/.git/HEAD", "scribe/내 도구/a.txt")
        for name in ("data/.git/refs/heads", "scribe/내 도구/빈 곳", "scribe/빈 곳", "빈 폴더/안"):
            (self.prog / name).mkdir(parents=True)
        (self.prog / "data" / ".git" / "refs" / ".DS_Store").write_text("mine", encoding="utf-8")
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertEqual(sorted(str(f.relative_to(self.prog)) for f in self.prog.rglob("*") if f.is_dir()),
                         ["data", "data/.git", "data/.git/refs", "data/.git/refs/heads", "scribe", "scribe/내 도구", "scribe/내 도구/빈 곳"])
        self.assertTrue((self.prog / "data" / ".git" / "refs" / ".DS_Store").exists())

    def test_a_folder_it_may_not_look_into_is_the_users_and_does_not_stop_the_rest(self):
        self.leave("scribe/닫힌 곳/a.txt")
        closed = self.prog / "scribe" / "닫힌 곳"
        closed.chmod(0)
        self.addCleanup(lambda: closed.exists() and closed.chmod(0o755))
        got = self.sh('set -e; remove_install "$1" "$2"; print -- 끝', self.prog, self.apps)
        self.assertEqual((got.returncode, got.stderr), (0, ""), got.stdout)
        self.assertIn("(scribe/닫힌 곳)", got.stdout)
        self.assertIn("끝", got.stdout)
        closed.chmod(0o755)
        self.assertEqual(self.left(), ["scribe/닫힌 곳/a.txt"])

    def test_a_list_cannot_send_the_removal_outside_or_through_a_link(self):
        outside = self.home / "Documents"
        outside.mkdir()
        for name in ("one.md", "build.sh"):
            (outside / name).write_text("mine", encoding="utf-8")
        (self.prog / "docs").symlink_to(outside)
        (self.prog / "recorder").symlink_to(outside)
        with open(self.prog / "MANIFEST", "a", encoding="utf-8") as f:
            f.write(f"docs/one.md\n../../../Documents/one.md\n{outside}/one.md\nscribe\n\n")
        self.leave("scribe/mine.txt")
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertEqual(sorted(f.name for f in outside.iterdir()), ["build.sh", "one.md"])
        self.assertEqual(self.left(), ["docs", "recorder", "scribe/mine.txt"])   # 링크도 사용자가 만든 것이다

    def test_a_source_folder_without_a_list_loses_only_what_the_installer_made(self):
        """git 없이 받은 소스 폴더: 무엇이 사용자의 것인지 알 수 없으므로 설치가 만든 것만 지우고, 폴더는 직접 지우게 한다"""
        (self.prog / "MANIFEST").unlink()
        self.leave(".venv/bin/python", ".tools/uv/uv", "recorder/mac/scribe-record", "recorder/mac/main.swift", "recordings/a.mov")
        out = self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertEqual(self.left(), ["VERSION", "install.sh", "recorder/mac/main.swift", "recordings/a.mov", "scribe/cli.py"])
        self.assertIn("직접 지우세요", out)
        self.assertIn(str(self.prog), out)

    def test_a_folder_with_signs_in_its_name_is_handled_like_any_other(self):
        odd = self.home / "a [b] (c) & $d * 회의"
        self.prog.rename(odd)
        self.prog = odd
        self.leave("recordings/a [1].mov", "scribe/__pycache__/cli.cpython-314.pyc", "끝이 줄바꿈\n/a.txt")
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertEqual(self.left(), ["recordings/a [1].mov", "끝이 줄바꿈\n/a.txt"])

    def test_the_note_of_where_the_app_was_goes_with_the_app(self):
        (self.conf / "app-dir").write_text(f"{self.apps}\n", encoding="utf-8")
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertFalse((self.conf / "app-dir").exists())

    def cached(self):
        """앱이 다시 만들 수 있는 것(듣기용 소리, 번역)과, 같은 자리의 남의 캐시"""
        ours = self.home / "Library" / "Caches" / "local-meeting-scribe"
        other = self.home / "Library" / "Caches" / "com.example.other"
        for folder in (ours / "listen" / "translate", other):
            folder.mkdir(parents=True)
            (folder / "x").write_text("x", encoding="utf-8")
        return ours, other

    def test_the_cache_goes_with_the_program_and_nobody_elses_does(self):
        ours, other = self.cached()
        out = self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertFalse(ours.exists())
        self.assertIn(str(ours), out)
        self.assertTrue((other / "x").exists())

    def test_without_a_name_no_cache_is_touched(self):
        """이름이나 홈이 비면 지울 자리가 「모든 앱의 캐시」가 된다: 그때는 아무것도 지우지 않는다"""
        ours, other = self.cached()
        self.assertEqual(self.ok('cache_of "$1"', self.prog), str(ours))
        for code in ('SCRIBE_NAME=""; cache_of "$1"', 'HOME=""; cache_of "$1"'):
            got = self.sh(code, self.prog)
            self.assertEqual((got.returncode, got.stdout), (1, ""), code)
        self.assertTrue((other / "x").exists())

    def test_the_cache_stays_while_another_copy_of_the_program_uses_it(self):
        ours, _ = self.cached()
        (self.conf / "program-path").write_text(f"{self.home}/tools/scribe\n", encoding="utf-8")   # 앱은 다른 자리의 프로그램을 쓴다
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertTrue(ours.exists())

    def test_settings_go_only_when_asked(self):
        self.ok('remove_install "$1" "$2" all', self.prog, self.apps)
        self.assertFalse(self.conf.exists())
        for f in self.mine:
            self.assertTrue(f.exists())

    def test_a_git_clone_is_left_for_its_owner_to_delete(self):
        (self.prog / ".git").mkdir()
        out = self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertTrue((self.prog / "scribe" / "cli.py").exists())
        self.assertFalse((self.apps / "Meeting Scribe.app").exists())
        self.assertIn(str(self.prog), out)

    def test_a_folder_that_is_not_this_program_is_never_deleted(self):
        other = self.home / "Documents"
        other.mkdir()
        (other / "thesis.docx").write_text("mine", encoding="utf-8")
        got = self.sh('remove_install "$1" "$2"', other, self.apps)
        self.assertNotEqual(got.returncode, 0)
        self.assertTrue((other / "thesis.docx").exists())
        for target in (self.home, "/"):
            self.assertNotEqual(self.sh('remove_install "$1" "$2"', target, self.apps).returncode, 0)
        self.assertTrue(self.prog.exists())

    def test_someone_elses_app_of_the_same_name_stays(self):
        shutil.rmtree(self.apps / "Meeting Scribe.app")
        fake_app(self.apps, "zzz", ident="com.example.other")
        self.ok('remove_install "$1" "$2"', self.prog, self.apps)
        self.assertTrue((self.apps / "Meeting Scribe.app").exists())


class QuarantineTest(LibCase):
    def test_tells_a_file_the_browser_marked_from_one_it_did_not(self):
        """브라우저로 받은 파일에는 macOS가 표시를 붙이고, 그 표시가 있으면 서명 없는 실행 파일을 막는다. curl로 받은 것에는 없다."""
        plain, marked = self.tmp / "plain", self.tmp / "marked"
        for f in (plain, marked):
            f.write_text("x", encoding="utf-8")
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", str(marked)], check=True)
        self.assertNotEqual(self.sh('quarantined "$1"', plain).returncode, 0)
        self.assertEqual(self.sh('quarantined "$1"', marked).returncode, 0)


def stamp_of(folder):
    """build.sh와 같은 식: 소스가 같으면 같은 값. 앱(shell/mac)은 묶음에 넣는 아이콘과 설치 스크립트(get.sh)까지 소스다."""
    import hashlib
    names = ["main.swift", "Info.plist", "build.sh"]
    if folder.name == "mac" and folder.parent.name == "shell":
        names += ["AppIcon.icns", "../../get.sh"]
    return hashlib.sha256(b"".join((folder / n).read_bytes() for n in names)).hexdigest()


class InstallScriptTest(LibCase):
    """install.sh가 하는 일의 차례. Python·pip·모델·컴파일러는 가짜다. 실행 파일은 묶음에 든 것(미리 만든 것)을 쓴다."""

    def setUp(self):
        super().setUp()
        self.env["SCRIBE_NO_UV"] = "1"   # 가짜 Python이 맞지 않게 되어도 진짜 uv를 받으러 가지 않는다
        self.prog = self.tmp / "prog"
        for name in ("install.sh", "uninstall.sh", "get.sh", "scribe.sh", "requirements-mac.txt", "VERSION", "tools/lib.sh",
                     "recorder/mac/build.sh", "recorder/mac/main.swift", "recorder/mac/Info.plist",
                     "shell/mac/build.sh", "shell/mac/main.swift", "shell/mac/Info.plist", "shell/mac/AppIcon.icns"):
            (self.prog / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.prog / name)
        (self.prog / "scribe").mkdir()
        (self.prog / "scribe" / "cli.py").write_text("", encoding="utf-8")
        script(self.prog / "recorder" / "mac" / "scribe-record", "#!/bin/sh\n")
        (self.prog / "recorder" / "mac" / "scribe-record.stamp").write_text(stamp_of(self.prog / "recorder" / "mac") + "\n", encoding="utf-8")
        app = fake_app(self.prog / "shell" / "mac", stamp_of(self.prog / "shell" / "mac"), mark="prebuilt")
        (app / "Contents" / "MacOS" / "MeetingScribe").chmod(0o755)
        # venv 안에 놓이는 것도 같은 가짜다: pip, cli.py 호출을 적는다. SCRIBE_TEST_PIP=fail이면 pip이 실패하고, killed면 설치가 그 자리에서 끊긴다
        script(self.bin / "python3.13", f"""#!/bin/sh
if [ "$1" = "-c" ]; then echo 3.13 arm64; exit 0; fi
echo "python $*" >> "{self.log}"
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then mkdir -p "$3/bin" && cp "$0" "$3/bin/python"; exit 0; fi
if [ "$3" = "install" ] && [ "$SCRIBE_TEST_PIP" = "fail" ]; then exit 1; fi
if [ "$3" = "install" ] && [ "$SCRIBE_TEST_PIP" = "killed" ]; then kill -KILL $PPID; exit 1; fi
exit 0
""")
        script(self.bin / "swiftc", f'#!/bin/sh\necho "swiftc $*" >> "{self.log}"\nexit 1\n')
        self.placed = self.home / "Applications" / "Meeting Scribe.app"

    def install(self, *args, env=None):
        return subprocess.run([str(self.prog / "install.sh"), *args], env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=120)

    def test_a_first_install_ends_with_an_app_the_user_can_open(self):
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        calls = self.calls()
        self.assertIn(f"python -m venv {self.prog}/.tools/venv.new", calls)
        self.assertTrue((self.prog / ".venv" / "bin" / "python").is_file())
        self.assertFalse((self.prog / ".tools").exists())
        pip = [c for c in calls if " -m pip install " in c]
        self.assertEqual(len(pip), 1, calls)
        self.assertIn(f"--no-deps -r {self.prog}/requirements-mac.txt", pip[0])   # --no-deps가 빠지면 torch가 깔린다
        self.assertIn(f"python {self.prog}/scribe/cli.py models", calls)
        self.assertEqual((self.placed / "Contents" / "MacOS" / "MeetingScribe").read_text(encoding="utf-8"), "prebuilt")
        self.assertEqual((self.home / ".config/local-meeting-scribe/program-path").read_text(encoding="utf-8").strip(), str(self.prog))
        self.assertIn("[설치 완료]", got.stdout)
        self.assertIn(str(self.placed), got.stdout)
        self.assertIn("Spotlight", got.stdout)
        self.assertIn("응용 프로그램 폴더", got.stdout)
        self.assertNotIn("Launchpad", got.stdout)   # macOS 26부터 없다
        self.assertIn((ROOT / "VERSION").read_text(encoding="utf-8").strip(), got.stdout)

    def test_binaries_that_came_with_the_package_are_used_without_a_compiler(self):
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("swiftc")], [])

    def test_the_app_is_opened_only_when_asked(self):
        self.install()
        self.assertEqual([c for c in self.calls() if c.startswith("open")], [])
        self.install("--open")
        self.assertEqual([c for c in self.calls() if c.startswith("open")], [f"open {self.placed}"])
        self.install("--open", "--no-open")
        self.assertEqual(len([c for c in self.calls() if c.startswith("open")]), 1)

    def test_models_can_be_left_for_later(self):
        got = self.install("--no-models")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual([c for c in self.calls() if "cli.py models" in c], [])

    def test_running_it_again_keeps_the_same_app_and_says_nothing_about_permissions(self):
        self.install()
        before = (self.placed / "Contents" / "MacOS" / "MeetingScribe").stat().st_mtime_ns
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual((self.placed / "Contents" / "MacOS" / "MeetingScribe").stat().st_mtime_ns, before)
        self.assertNotIn("권한", got.stdout)
        self.assertEqual(len([c for c in self.calls() if " -m venv " in c]), 1)   # 돌아가는 환경은 다시 만들지 않는다

    def test_an_app_that_changed_comes_with_a_word_about_recording_permission(self):
        fake_app(self.home / "Applications", "an older build", mark="old")
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual((self.placed / "Contents" / "MacOS" / "MeetingScribe").read_text(encoding="utf-8"), "prebuilt")
        self.assertIn("권한", got.stdout)

    def test_packages_that_fail_to_install_stop_it_before_the_app_is_placed(self):
        got = self.install(env={"SCRIBE_TEST_PIP": "fail"})
        self.assertNotEqual(got.returncode, 0)
        self.assertNotIn("[설치 완료]", got.stdout)
        self.assertFalse(self.placed.exists())
        self.assertFalse((self.prog / ".venv").exists())

    def test_an_install_cut_off_while_fetching_packages_does_not_look_finished(self):
        """앱은 .venv/bin/python이 없을 때만 「마저 설치」를 내놓는다. 도중에 끊긴 설치가 그것을 남기면 앱은 켤 때마다 바로 꺼진다."""
        got = self.install(env={"SCRIBE_TEST_PIP": "killed"})
        self.assertNotEqual(got.returncode, 0)
        self.assertFalse((self.prog / ".venv").exists())
        got = self.install()   # 다시 하면 이어서 끝난다
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertTrue((self.prog / ".venv" / "bin" / "python").is_file())
        self.assertFalse((self.prog / ".tools").exists())

    def test_an_update_that_fails_keeps_the_environment_that_works(self):
        self.install()
        (self.prog / ".venv" / "mark").write_text("x", encoding="utf-8")
        got = self.install(env={"SCRIBE_TEST_PIP": "fail"})
        self.assertNotEqual(got.returncode, 0)
        self.assertTrue((self.prog / ".venv" / "mark").exists())

    def test_binaries_marked_by_the_browser_come_with_the_way_to_unblock_them(self):
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", str(self.prog / "recorder/mac/scribe-record")], check=True)
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("xattr -dr com.apple.quarantine", got.stdout)

    def test_an_app_marked_by_the_browser_is_not_opened_into_a_macos_warning(self):
        app = self.prog / "shell" / "mac" / "Meeting Scribe.app"
        subprocess.run(["xattr", "-w", "-r", "com.apple.quarantine", "0083;00000000;Safari;", str(app)], check=True)
        got = self.install("--open")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("open")], [])   # 열면 macOS가 경고로 막는다
        self.assertIn("xattr -dr com.apple.quarantine", got.stdout)
        self.assertIn("제거한 뒤 앱을 여세요", got.stdout)

    def test_the_folder_the_app_went_to_is_remembered_for_next_time(self):
        apps = self.tmp / "Apps"
        got = self.install(env={"SCRIBE_APP_DIR": str(apps)})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertTrue((apps / "Meeting Scribe.app").is_dir())
        self.assertEqual((self.home / ".config/local-meeting-scribe/app-dir").read_text(encoding="utf-8").strip(), str(apps))
        got = self.install()   # 다음에는 말하지 않아도 같은 자리를 쓴다
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertFalse(self.placed.exists())

    def test_an_app_that_could_not_be_placed_is_not_said_to_be_among_the_applications(self):
        fake_app(self.placed.parent, "zzz", ident="com.example.other")   # 같은 이름의 다른 앱이 있어 그대로 둔다
        got = self.install()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn(f"  앱: {self.prog}/shell/mac/Meeting Scribe.app\n", got.stdout)
        self.assertNotIn("Spotlight", got.stdout)

    def test_an_install_the_app_started_does_not_open_the_app_or_warn_about_its_mark(self):
        """앱이 스스로 부른 설치: 앱은 이미 열려 있고, 사용자가 macOS의 경고를 풀고 연 것이다."""
        app = self.prog / "shell" / "mac" / "Meeting Scribe.app"
        subprocess.run(["xattr", "-w", "-r", "com.apple.quarantine", "0083;00000000;Safari;", str(app)], check=True)
        got = self.install("--open", env={"SCRIBE_FROM_APP": "1"})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("open")], [])
        self.assertNotIn("xattr -dr", got.stdout)

    def test_an_install_the_app_started_still_tells_about_a_marked_recorder(self):
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0083;00000000;Safari;", str(self.prog / "recorder/mac/scribe-record")], check=True)
        got = self.install(env={"SCRIBE_FROM_APP": "1"})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertIn("xattr -dr com.apple.quarantine", got.stdout)

    def test_an_unknown_option_is_refused_before_anything_happens(self):
        got = self.install("--frobnicate")
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(self.calls(), [])

    def write_list(self):
        """묶음처럼: 지금 있는 파일이 모두 목록에 있다"""
        files = sorted(str(f.relative_to(self.prog)) for f in self.prog.rglob("*") if f.is_file())
        (self.prog / "MANIFEST").write_text("".join(f"{n}\n" for n in [*files, "MANIFEST"]), encoding="utf-8")

    def uninstall(self, *args):
        return subprocess.run([str(self.prog / "uninstall.sh"), *args], env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def test_uninstall_says_before_asking_what_of_the_users_stays_in_the_folder(self):
        self.write_list()
        self.install()
        got = self.uninstall()
        self.assertNotIn("남길 것", got.stdout)   # 넣은 것이 없으면 그런 말도 없다
        for n in range(5):
            (self.prog / "recordings").mkdir(exist_ok=True)
            (self.prog / "recordings" / f"회의 {n}.mov").write_text("mine", encoding="utf-8")
        got = self.uninstall()
        self.assertNotEqual(got.returncode, 0)
        self.assertIn(f"남길 것: 직접 넣은 파일이 있어 폴더는 남깁니다: {self.prog}  (recordings/회의 0.mov, recordings/회의 1.mov, recordings/회의 2.mov 외 2개)", got.stdout)
        got = self.uninstall("--yes")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual(sorted(f.name for f in self.prog.rglob("*")), ["recordings", *(f"회의 {n}.mov" for n in range(5))])

    def test_uninstall_does_not_list_what_it_will_not_remove(self):
        """git으로 받은 폴더, 목록이 없는 소스 폴더, 같은 이름의 다른 앱은 남는다. 묻기 전에도 그렇게 말한다"""
        self.install()
        got = self.uninstall()
        self.assertIn(f"남길 것: 묶음의 목록이 없는 소스 폴더입니다. 설치가 만든 것만 지웁니다: {self.prog}", got.stdout)
        (self.prog / ".git").mkdir()
        shutil.rmtree(self.placed)
        fake_app(self.placed.parent, "zzz", ident="com.example.other")
        got = self.uninstall()
        self.assertIn(f"남길 것: git으로 받은 폴더입니다: {self.prog}", got.stdout)
        self.assertNotIn(str(self.placed), got.stdout)
        self.assertNotIn(".venv", got.stdout)

    def test_uninstall_asks_first_and_then_removes_what_install_placed(self):
        self.write_list()
        self.install()
        cache = self.home / "Library" / "Caches" / "local-meeting-scribe"
        cache.mkdir(parents=True)
        env = {**self.env, "SCRIBE_DIR": str(self.prog)}
        got = subprocess.run([str(self.prog / "uninstall.sh")], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(got.returncode, 0)          # 물어볼 사람이 없으면 지우지 않는다
        self.assertIn("--yes", got.stdout + got.stderr)
        self.assertTrue(self.placed.exists())
        self.assertTrue(cache.exists())
        for going in (self.prog, self.placed, cache):   # 묻기 전에 지울 것을 모두 보여 준다 (캐시의 번역은 다시 만들기 비싸다)
            self.assertIn(str(going), got.stdout)
        got = subprocess.run([str(self.prog / "uninstall.sh"), "--yes"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertFalse(self.prog.exists())
        self.assertFalse(self.placed.exists())
        self.assertIn("meeting-scribe-data", got.stdout)   # 남겨 둔 사용자 것이 어디 있는지 알린다
        self.assertIn("huggingface", got.stdout)
        self.assertIn("키체인", got.stdout)                # 저장한 API 키는 지우지 않으므로 어디 있는지 알린다
        self.assertIn("local-meeting-scribe", got.stdout.split("키체인")[1])

    def test_uninstall_names_every_folder_that_may_hold_recordings(self):
        """녹화를 더 찾아보는 폴더(외장 디스크 등)도 사용자의 것이 있는 자리다"""
        self.write_list()
        self.install()
        script(self.prog / ".venv" / "bin" / "python", """#!/bin/sh
echo "[데이터 폴더] /made/up/data"
echo "  용어 마스터, 화자 목소리, 공통 설정"
echo "[녹화 폴더] /made/up/rec"
echo "  더 찾아보는 곳: /Volumes/old one/rec"
echo "  바꾸려면: scribe.sh locations"
""")
        got = subprocess.run([str(self.prog / "uninstall.sh"), "--yes"], env={**self.env, "SCRIBE_DIR": str(self.prog)}, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        for said in ("/made/up/data", "/made/up/rec", "더 찾아보는 곳: /Volumes/old one/rec"):
            self.assertIn(said, got.stdout)
        self.assertNotIn("바꾸려면", got.stdout)

    def test_help_shows_how_to_use_it_and_nothing_else(self):
        """도움말은 파일 머리의 설명을 줄 번호로 꺼낸다: 머리에 줄을 더하면 어긋난다"""
        for name, about, how in (("install.sh", "Mac(Apple Silicon", "./install.sh [--no-models] [--open | --no-open]"), ("uninstall.sh", "제거: ", "./uninstall.sh [--all] [--yes]")):
            with self.subTest(name):
                got = subprocess.run([str(self.prog / name), "--help"], env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
                self.assertEqual(got.returncode, 0, got.stderr)
                self.assertTrue(got.stdout.startswith(about), got.stdout)
                self.assertIn(how, got.stdout)
                self.assertNotIn("Copyright", got.stdout)
                self.assertNotIn("set -e", got.stdout)


class GetScriptTest(LibCase):
    """한 줄 설치(get.sh): 묶음을 받아 풀고 프로그램 폴더에 맞춘 뒤, 놓인 install.sh에 넘긴다. 묶음은 작은 가짜다."""

    def setUp(self):
        super().setUp()
        self.prog = self.home / ".local" / "share" / "local-meeting-scribe"
        self.pkg = self.package("one")

    def package(self, mark, extra=()):
        src = self.tmp / f"src-{mark}"
        shutil.rmtree(src, True)
        for name in ("tools/setup.sh", "tools/lib.sh"):
            (src / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, src / name)
        script(src / "install.sh", f'#!/bin/sh\necho "install {mark} $0 $*" >> "{self.log}"\n')
        (src / "scribe").mkdir()
        (src / "scribe" / "cli.py").write_text(mark, encoding="utf-8")
        for name in extra:
            (src / name).write_text(mark, encoding="utf-8")
        files = sorted(str(f.relative_to(src)) for f in src.rglob("*") if f.is_file()) + ["MANIFEST"]
        (src / "MANIFEST").write_text("".join(f"{n}\n" for n in files), encoding="utf-8")
        out = self.tmp / f"{mark}.tar.gz"
        subprocess.run(["tar", "-czf", str(out), "-C", str(src), "."], check=True)
        digest = subprocess.run(["shasum", "-a", "256", str(out)], capture_output=True, text=True, check=True).stdout.split()[0]
        Path(str(out) + ".sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
        return out

    def get(self, *args, pkg=None, env=None, shell="/bin/bash"):
        with open(ROOT / "get.sh", "rb") as f:   # 사용자가 하는 대로: 스크립트를 파이프로 받아 실행한다
            return subprocess.run([shell, "-s", "--", *args], stdin=f, capture_output=True, text=True, timeout=120,
                                  env={**self.env, "SCRIBE_PACKAGE": str(pkg or self.pkg), "TMPDIR": str(self.tmp), **(env or {})})

    def test_installs_into_the_usual_folder_and_hands_over_to_the_installed_script(self):
        got = self.get("--no-models")
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual((self.prog / "scribe" / "cli.py").read_text(encoding="utf-8"), "one")
        self.assertEqual(self.calls(), [f"install one {self.prog}/install.sh --open --no-models"])

    def test_runs_the_same_under_the_old_bash_that_macos_ships_and_under_zsh(self):
        for shell in ("/bin/bash", "/bin/zsh", "/bin/sh"):
            got = self.get(shell=shell)
            self.assertEqual(got.returncode, 0, shell + got.stdout + got.stderr)
        self.assertEqual(len(self.calls()), 3)

    def test_leaves_nothing_behind_in_the_temporary_folder(self):
        before = set(self.tmp.iterdir())
        self.get()
        self.assertEqual({p for p in self.tmp.iterdir() if p.name.startswith("meeting-scribe.")}, set())
        self.assertLessEqual(set(self.tmp.iterdir()) - before, {self.log})

    def test_running_it_again_updates_and_keeps_the_environment(self):
        self.get(pkg=self.package("one", extra=("gone.py",)))
        (self.prog / ".venv").mkdir()
        (self.prog / ".venv" / "mark").write_text("keep", encoding="utf-8")
        got = self.get(pkg=self.package("two"))
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual((self.prog / "scribe" / "cli.py").read_text(encoding="utf-8"), "two")
        self.assertFalse((self.prog / "gone.py").exists())
        self.assertTrue((self.prog / ".venv" / "mark").exists())
        self.assertTrue(self.calls()[-1].startswith("install two "))

    def test_a_damaged_download_installs_nothing(self):
        Path(str(self.pkg) + ".sha256").write_text("0" * 64 + "  one.tar.gz\n", encoding="utf-8")
        got = self.get()
        self.assertNotEqual(got.returncode, 0)
        self.assertFalse(self.prog.exists())
        self.assertEqual(self.calls(), [])

    def test_a_download_from_an_address_needs_its_checksum(self):
        """주소에서 받을 때 확인 값이 없거나 비었으면, 깨졌는지 알 길이 없으므로 설치하지 않는다"""
        got = self.get(pkg=self.pkg.as_uri())
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        shutil.rmtree(self.prog)
        self.log.unlink()
        note = Path(str(self.pkg) + ".sha256")
        for spoil in (lambda: note.write_text("", encoding="utf-8"), note.unlink):
            spoil()
            got = self.get(pkg=self.pkg.as_uri())
            self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
            self.assertIn("확인 값", got.stderr)
            self.assertFalse(self.prog.exists())
            self.assertEqual(self.calls(), [])

    def test_a_package_on_this_pc_may_come_without_a_checksum(self):
        Path(str(self.pkg) + ".sha256").unlink()
        got = self.get()
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    def test_a_download_that_is_not_there_says_so(self):
        got = self.get(pkg=(self.tmp / "missing.tar.gz").as_uri())
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("받지 못했습니다", got.stderr)
        self.assertIn("docs/install.ko.md", got.stderr)   # 한국어로 하는 말은 한국어 문서를 가리킨다
        self.assertFalse(self.prog.exists())

    def test_the_folder_can_be_chosen(self):
        got = self.get(env={"SCRIBE_DIR": str(self.tmp / "elsewhere")})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertTrue((self.tmp / "elsewhere" / "scribe" / "cli.py").is_file())
        self.assertFalse(self.prog.exists())

    def test_it_will_not_update_under_an_app_that_is_running(self):
        self.get()
        fake = self.home / "Applications" / "Meeting Scribe.app" / "Contents" / "MacOS"
        runner = script(fake / "MeetingScribe", "#!/bin/sh\ntrap 'kill $!; exit 0' TERM\nsleep 20 &\nwait\n")
        proc = subprocess.Popen([str(runner)])
        self.addCleanup(lambda: (proc.terminate(), proc.wait()))
        import time
        time.sleep(0.3)
        got = self.get(pkg=self.package("two"))
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("끝낸 뒤", got.stderr)
        self.assertEqual((self.prog / "scribe" / "cli.py").read_text(encoding="utf-8"), "one")

    def test_an_install_the_app_started_goes_on_while_that_app_is_open(self):
        """앱의 설치 화면이 부른 설치: 앱은 켜져 있지만 서버는 아직 없다. 서버가 켜져 있으면 그때는 멈춘다."""
        self.get()
        fake = self.home / "Applications" / "Meeting Scribe.app" / "Contents" / "MacOS"
        runner = script(fake / "MeetingScribe", "#!/bin/sh\ntrap 'kill $!; exit 0' TERM\nsleep 20 &\nwait\n")
        proc = subprocess.Popen([str(runner)])
        self.addCleanup(lambda: (proc.terminate(), proc.wait()))
        import time
        time.sleep(0.3)
        got = self.get(pkg=self.package("two"), env={"SCRIBE_FROM_APP": "1"})
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertEqual((self.prog / "scribe" / "cli.py").read_text(encoding="utf-8"), "two")
        server = subprocess.Popen(["/bin/sh", "-c", "trap 'kill $!; exit 0' TERM; sleep 20 & wait", f"{self.prog}/scribe/cli.py", "app"])
        self.addCleanup(lambda: (server.terminate(), server.wait()))
        time.sleep(0.3)
        got = self.get(pkg=self.package("three"), env={"SCRIBE_FROM_APP": "1"})
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual((self.prog / "scribe" / "cli.py").read_text(encoding="utf-8"), "two")

    def test_another_system_is_sent_to_the_windows_line(self):
        """Mac이 아닌 데서 돌리면 받기 전에 멈추고, Windows의 설치가 있는 곳을 알린다"""
        fake = self.tmp / "otherbin"
        fake.mkdir()
        (fake / "uname").write_text("#!/bin/sh\necho Linux\n", encoding="utf-8")
        (fake / "uname").chmod(0o755)
        done = self.get(env={"PATH": f"{fake}:/usr/bin:/bin"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("Windows", done.stderr)
        self.assertIn("README", done.stderr)
        self.assertNotIn("준비 중", done.stderr)


@unittest.skipUnless(sys.platform == "darwin", "Mac의 배포 스크립트")
class LatestTest(LibCase):
    """get.sh --latest: 릴리스의 최신 판 번호만 알린다. 앱의 업데이트 화면이 받기 전에 묻는다."""

    package = GetScriptTest.package

    def setUp(self):
        super().setUp()
        self.pkg = self.package("one")

    def releases(self, status, location=None, **moved):
        """GitHub의 releases/latest처럼 머리만 답하는 작은 서버. 받은 길을 적어 둔다. location이 /로 시작하면 이 서버의 다른 길이고, moved는 그다음 길들이다"""
        import http.server
        import threading
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                seen.append(self.path)
                to = {"/o/r/releases/latest": location, **moved.get("then", {})}.get(self.path)
                self.send_response(status if self.path == "/o/r/releases/latest" else 302 if to else 200)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()
            do_GET = do_HEAD

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/o/r/releases", seen

    def latest(self, **env):
        with open(ROOT / "get.sh", "rb") as f:
            return subprocess.run(["/bin/bash", "-s", "--", "--latest"], stdin=f, capture_output=True, text=True, timeout=60,
                                  env={**self.env, "TMPDIR": str(self.tmp), **env})

    def test_reads_the_version_from_where_the_latest_release_points(self):
        url, seen = self.releases(302, "/o/r/releases/tag/v0.10.2")
        got = self.latest(SCRIBE_RELEASES=url)
        self.assertEqual((got.returncode, got.stdout), (0, "0.10.2\n"), got.stderr)
        self.assertEqual(seen, ["/o/r/releases/latest", "/o/r/releases/tag/v0.10.2"])
        self.assertEqual(self.calls(), [])                       # 아무것도 받거나 설치하지 않는다

    def test_follows_a_repository_that_was_renamed(self):
        """저장소의 이름을 바꾸면 GitHub는 새 이름의 releases/latest로 먼저 넘긴다"""
        url, _ = self.releases(301, "/o/new/releases/latest", then={"/o/new/releases/latest": "/o/new/releases/tag/v0.10.3"})
        got = self.latest(SCRIBE_RELEASES=url)
        self.assertEqual((got.returncode, got.stdout), (0, "0.10.3\n"), got.stderr)

    def test_says_nothing_when_the_releases_cannot_be_read(self):
        for status, location in ((404, None), (302, "/o/r/releases"), (302, "/o/r/releases/tag/nightly")):
            with self.subTest(status=status, location=location):
                url, _ = self.releases(status, location)
                got = self.latest(SCRIBE_RELEASES=url)
                self.assertEqual((got.returncode, got.stdout), (1, ""))
        got = self.latest(SCRIBE_RELEASES="http://127.0.0.1:9/nothing")   # 닿지 않는다
        self.assertEqual((got.returncode, got.stdout), (1, ""))

    def test_a_package_on_this_pc_tells_its_own_version(self):
        pkg = self.package("v", extra=("VERSION",))
        src = self.tmp / "src-v"
        (src / "VERSION").write_text("0.9.1\n", encoding="utf-8")
        subprocess.run(["tar", "-czf", str(pkg), "-C", str(src), "."], check=True)
        got = self.latest(SCRIBE_PACKAGE=str(pkg), SCRIBE_RELEASES="http://127.0.0.1:9/nothing")
        self.assertEqual((got.returncode, got.stdout), (0, "0.9.1\n"), got.stderr)
        got = self.latest(SCRIBE_PACKAGE=str(self.pkg))           # VERSION이 없는 묶음
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        got = self.latest(SCRIBE_PACKAGE="http://127.0.0.1:9/some.tar.gz")   # 다른 곳의 묶음은 판을 모른다
        self.assertEqual((got.returncode, got.stdout), (1, ""))


@unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "git 저장소에서만 본다")
class ModeTest(unittest.TestCase):
    def test_every_script_is_kept_as_executable(self):
        """Windows의 git은 실행 권한을 모른 채 담는다. 그대로 올라가면 받은 Mac에서 ./install.sh가 돌지 않는다 (tools/lib.sh는 불러 쓰기만 한다)"""
        got = subprocess.run(["git", "ls-files", "-s", "--", "*.sh"], cwd=str(ROOT), check=True, capture_output=True, text=True, encoding="utf-8").stdout
        modes = {line.partition("\t")[2]: line.split()[0] for line in got.splitlines()}
        self.assertIn("install.sh", modes)
        self.assertEqual([name for name, mode in modes.items() if mode != "100755"], ["tools/lib.sh"])


@unittest.skipUnless(sys.platform == "darwin", "Mac의 배포 스크립트")
class ReleasePickTest(unittest.TestCase):
    """Mac 묶음에 무엇을 넣는가(tools/make-release.sh --keeps): 프로그램과 문서는 넣고, 저장소에서만 쓰는 것과 Windows에서만 쓰는 것은 뺀다."""

    def keeps(self, *names):
        got = subprocess.run([str(ROOT / "tools" / "make-release.sh"), "--keeps"], input="".join(n + "\n" for n in names),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        return got.stdout.splitlines()

    def test_the_program_and_its_documents_go_in(self):
        names = ["install.sh", "get.sh", "scribe.sh", "VERSION", "LICENSE", "README.md", "README.ko.md", "THIRD-PARTY-NOTICES.md", "requirements-mac.txt",
                 "tools/lib.sh", "tools/setup.sh", "scribe/cli.py", "scribe/app/static/app.js", "scribe/prompts/summary.md", "examples/data/README.md",
                 "recorder/mac/main.swift", "shell/mac/build.sh", "docs/install.md", "docs/install.ko.md", "docs/install-windows.md"]
        self.assertEqual(self.keeps(*names), names)

    def test_what_only_the_repository_uses_stays_out(self):
        self.assertEqual(self.keeps("tests/test_cli.py", "tests/support.py", ".gitignore", ".gitattributes", ".github/workflows/x.yml", "dist/x.tar.gz",
                                    "tools/make-release.sh", "tools/make-icon.swift", "tools/dmg-first-open.txt", "tools/some-other-tool.py",
                                    "tools/make-dmg-background.swift", "tools/make-dmg-layout.py", "tools/dmg/DS_Store", "tools/dmg/background.tiff",
                                    "tools/dmg/Open Security Settings.inetloc"), [])

    def test_of_the_documents_only_the_ones_for_readers_go_in(self):
        """맨 위의 .md는 README와 THIRD-PARTY-NOTICES, docs/는 영어와 한국어가 짝인 것만. 새 작업용 글을 적는 것을 잊어도 나가지 않는다. Windows의 묶음과 같다"""
        self.assertEqual(self.keeps("NOTES.md", "docs/todo.md", "docs/todo.ko.md", "docs/drafts/one.md", "docs/drafts/one.ko.md", "docs/picture.png"), [])

    def test_what_only_windows_uses_stays_out(self):
        """Windows 묶음은 Windows 쪽이 따로 만든다(tools/win/make_release.py)."""
        self.assertEqual(self.keeps("tools/test.cmd", "scribe.cmd", "get.ps1", "requirements-win.txt", "recorder/win/scribe_record.py",
                                    "shell/win/shell.ps1", "shell/win/page.html", "tools/win/setup.py"), [])

    def test_a_name_that_only_looks_like_one_of_those_still_goes_in(self):
        names = ["scribe/winner.py", "scribe/tests/note.md", "shell/window.txt", "requirements-mac.txt"]
        self.assertEqual(self.keeps(*names), names)


@unittest.skipUnless(sys.platform == "darwin" and (ROOT / ".git").exists() and (ROOT / "shell/mac/Meeting Scribe.app").is_dir(), "git 저장소와 만든 앱이 있어야 한다")
class ReleaseTest(unittest.TestCase):
    """배포 묶음(tools/make-release.sh): 프로그램 폴더 그대로에 미리 만든 실행 파일을 넣는다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.made = subprocess.run([str(ROOT / "tools" / "make-release.sh"), "--dirty", "--out", str(cls.tmp / "dist")],
                                  capture_output=True, text=True, timeout=600)
        cls.pkg = cls.tmp / "dist" / "local-meeting-scribe-mac-arm64.tar.gz"
        cls.dmg = cls.tmp / "dist" / "Meeting-Scribe-mac-arm64.dmg"
        cls.tree = cls.tmp / "tree"
        cls.tree.mkdir()
        if cls.pkg.is_file():
            subprocess.run(["tar", "-xzf", str(cls.pkg), "-C", str(cls.tree)], check=True)

    def test_it_builds_one_file_and_its_checksum(self):
        self.assertEqual(self.made.returncode, 0, self.made.stdout + self.made.stderr)
        digest = subprocess.run(["shasum", "-a", "256", str(self.pkg)], capture_output=True, text=True, check=True).stdout.split()[0]
        self.assertEqual(Path(str(self.pkg) + ".sha256").read_text(encoding="utf-8").split()[0], digest)

    # --- 받아서 더블클릭하는 길: 디스크 이미지 ---

    def mounted(self):
        """디스크 이미지를 읽기 전용으로, Finder에 뜨지 않게 붙인다"""
        point = Path(tempfile.mkdtemp()).resolve()
        got = subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", str(point), str(self.dmg)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.addCleanup(shutil.rmtree, point, True)
        self.addCleanup(subprocess.run, ["hdiutil", "detach", "-quiet", "-force", str(point)], capture_output=True, timeout=60)
        return point

    def test_it_also_builds_a_disk_image_and_its_checksum(self):
        self.assertTrue(self.dmg.is_file(), self.made.stdout + self.made.stderr)
        digest = subprocess.run(["shasum", "-a", "256", str(self.dmg)], capture_output=True, text=True, check=True).stdout.split()[0]
        self.assertEqual(Path(str(self.dmg) + ".sha256").read_text(encoding="utf-8").split()[0], digest)
        self.assertLess(self.dmg.stat().st_size, 5_000_000)   # 프로그램과 모델은 넣지 않는다: 앱이 처음 켜질 때 받는다

    def test_the_disk_image_holds_the_app_the_settings_shortcut_and_a_note(self):
        """창에서 누를 것은 둘뿐이다: 앱(더블클릭하면 macOS가 막는다)과 설정 바로가기. Applications 폴더 바로가기는 두지 않는다:
        끌어다 놓게 하면 「열어 보기」를 건너뛰고 설정부터 열게 되는데, 「그래도 열기」는 앱이 한 번 막힌 뒤에만 나온다. 앱은 설치가 자리를 잡아 준다."""
        import unicodedata
        point = self.mounted()
        names = sorted(unicodedata.normalize("NFC", f.name) for f in point.iterdir() if not f.name.startswith("."))
        self.assertEqual(names, ["LICENSE.txt", "Meeting Scribe.app", "NOTICE.txt", "Open Security Settings.inetloc", "READ ME FIRST.txt"])
        for name in ("LICENSE", "NOTICE"):
            self.assertEqual((point / f"{name}.txt").read_bytes(), (ROOT / name).read_bytes())
        english, _, korean = (point / "READ ME FIRST.txt").read_text(encoding="utf-8").partition("\n한국어\n")   # 영어 먼저, 한국어를 아래에
        for note, settings, button in ((english, "Privacy & Security", "Open Anyway"), (korean, "개인정보 보호 및 보안", "그래도 열기")):
            for words in (settings, button, "curl -fsSL", "Open Security Settings"):   # macOS가 처음 막을 때 푸는 길(과 그리로 가는 바로가기), 경고 없는 길
                self.assertIn(words, note)
            self.assertLess(note.index("Meeting Scribe"), note.index("Open Security Settings"))   # 앱을 먼저 열고, 그다음에 설정
        self.assertIn("double-click", english.split("\n2.")[0].lower())   # 첫 걸음은 창 안의 앱을 더블클릭하는 것이다(끌어다 놓기가 아니다)
        self.assertIn("더블클릭", korean.split("\n2.")[0])

    def test_the_disk_image_has_a_shortcut_that_opens_the_security_settings(self):
        """macOS는 앱의 코드가 돌기 전에 막으므로 앱이 안내할 수 없다. 창 안의 바로가기가 「그래도 열기」가 있는 설정 화면을 연다.
        프로그램이 아니라 주소 하나라서 받은 이미지 안에서도 막히지 않는다(열지 한 번 묻는다)."""
        import plistlib
        point = self.mounted()
        shortcut = point / "Open Security Settings.inetloc"
        self.assertEqual(plistlib.loads(shortcut.read_bytes()), {"URL": "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"})
        info = subprocess.run(["xattr", "-px", "com.apple.FinderInfo", str(shortcut)], capture_output=True, text=True)
        flags = bytes.fromhex("".join(info.stdout.split()))[8:10] if info.returncode == 0 else b""
        self.assertEqual(flags, b"\x00\x10", info.stderr)   # 확장자를 숨긴다: 창에는 「Open Security Settings」로 보인다

    def test_the_disk_image_window_is_laid_out_with_a_picture_of_the_steps(self):
        """창의 그림이 세 걸음을 보여 주고, 아이콘은 그림이 가리키는 자리에 놓인다. 배치는 한 번 만들어 커밋해 둔 것을 그대로 넣는다(Finder를 조종하지 않는다)."""
        import unicodedata
        point = self.mounted()
        layout = (point / ".DS_Store").read_bytes()
        self.assertEqual(layout, (ROOT / "tools/dmg/DS_Store").read_bytes())
        self.assertEqual((point / ".background/background.tiff").read_bytes(), (ROOT / "tools/dmg/background.tiff").read_bytes())
        for f in point.iterdir():   # 든 것 모두의 자리가 적혀 있다: 파일을 더하고 자리를 잊으면 다른 아이콘 위에 겹친다
            if f.name not in (".fseventsd", ".Trashes", ".HFS+ Private Directory Data\r", ".journal", ".journal_info_block"):
                name = unicodedata.normalize("NFC", f.name)
                self.assertIn(name.encode("utf-16-be") + b"Ilocblob", layout, name)
        self.assertIn(b"icvpblob", layout)   # 아이콘 보기의 설정(배경 그림, 아이콘 크기)
        self.assertIn(b"bwspblob", layout)   # 창의 크기
        self.assertIn(b"/.background/background.tiff", layout)
        for mine in (b"/Users/", b"/private/", b"/var/folders"):   # 만든 PC의 경로가 적히지 않았다
            self.assertNotIn(mine, layout)

    def test_the_app_on_the_disk_image_is_the_very_app_in_the_package(self):
        """어느 길로 깔아도 같은 앱이어야 macOS 권한이 갈리지 않는다."""
        point = self.mounted()
        inside, packed = point / "Meeting Scribe.app", self.tree / "shell/mac/Meeting Scribe.app"
        for name in ("Contents/MacOS/MeetingScribe", "Contents/Resources/build-stamp", "Contents/Resources/get.sh", "Contents/Info.plist", "Contents/_CodeSignature/CodeResources"):
            self.assertEqual((inside / name).read_bytes(), (packed / name).read_bytes(), name)
        got = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(inside)], capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)
        home = str(Path.home()).encode()
        for f in point.rglob("*"):
            if f.is_file() and not f.is_symlink():
                self.assertNotIn(home, f.read_bytes(), f)

    def test_the_package_runs_without_a_compiler_or_a_clone(self):
        for name in ("install.sh", "uninstall.sh", "get.sh", "scribe.sh", "VERSION", "LICENSE", "THIRD-PARTY-NOTICES.md", "requirements-mac.txt", "tools/lib.sh", "tools/setup.sh",
                     "docs/install.md", "docs/install.ko.md", "scribe/cli.py", "scribe/app/static/app.js", "recorder/mac/scribe-record", "recorder/mac/scribe-record.stamp",
                     "shell/mac/Meeting Scribe.app/Contents/MacOS/MeetingScribe", "shell/mac/Meeting Scribe.app/Contents/Resources/build-stamp"):
            self.assertTrue((self.tree / name).is_file(), name)
        for name in ("install.sh", "scribe.sh", "recorder/mac/scribe-record", "shell/mac/Meeting Scribe.app/Contents/MacOS/MeetingScribe"):
            self.assertTrue(os.access(self.tree / name, os.X_OK), name)
        for name in (".git", ".venv", "tests", ".gitignore"):
            self.assertFalse((self.tree / name).exists(), name)

    def test_the_package_holds_nothing_that_only_git_or_windows_uses(self):
        listed = (self.tree / "MANIFEST").read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(listed), 50)
        odd = [f for f in listed if f in (".gitattributes", "requirements-win.txt") or f.endswith((".cmd", ".ps1"))
               or f.startswith(("recorder/win/", "shell/win/", "tools/win/"))]
        self.assertEqual(odd, [])

    def test_the_list_of_files_matches_what_is_inside(self):
        listed = set((self.tree / "MANIFEST").read_text(encoding="utf-8").splitlines())
        inside = {str(f.relative_to(self.tree)) for f in self.tree.rglob("*") if f.is_file() or f.is_symlink()}
        self.assertEqual(listed, inside)

    def test_the_package_holds_nothing_of_the_mac_that_built_it(self):
        home = str(Path.home()).encode()
        for f in self.tree.rglob("*"):
            if f.is_file():
                self.assertNotIn(home, f.read_bytes(), f)

    def test_the_packaged_app_is_still_validly_signed(self):
        got = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(self.tree / "shell/mac/Meeting Scribe.app")], capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)

    def test_the_archive_itself_does_not_name_the_user_who_built_it(self):
        import getpass
        import gzip
        raw = gzip.open(self.pkg).read()
        self.assertNotIn(str(Path.home()).encode(), raw)
        if len(getpass.getuser()) >= 4:
            self.assertNotIn(getpass.getuser().encode(), raw)

    def test_the_built_binaries_match_their_sources(self):
        for folder, stamp in (("recorder/mac", "recorder/mac/scribe-record.stamp"), ("shell/mac", "shell/mac/Meeting Scribe.app/Contents/Resources/build-stamp")):
            self.assertEqual((self.tree / stamp).read_text(encoding="utf-8").strip(), stamp_of(self.tree / folder), folder)


if __name__ == "__main__":
    unittest.main()
