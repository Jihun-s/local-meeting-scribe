"""모델이 이 PC에 있는지 보기와 미리 받기 (scribe/models.py, `scribe.sh models`). 네트워크는 쓰지 않는다."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))

import cli  # noqa: E402
import models  # noqa: E402


class Hub:
    """huggingface_hub 대신: 무엇이 캐시에 있는지 정해 두고, 받으라고 한 것을 적는다"""

    def __init__(self, cached=()):
        self.cached = set(cached)
        self.fetched = []

    def _get(self, repo, local_files_only):
        if repo in self.cached:
            return f"/cache/{repo}"
        if local_files_only:
            raise FileNotFoundError(repo)
        self.fetched.append(repo)
        self.cached.add(repo)
        return f"/cache/{repo}"

    def snapshot_download(self, repo, local_files_only=False):
        return self._get(repo, local_files_only)

    def hf_hub_download(self, repo, filename, local_files_only=False):
        return self._get(repo, local_files_only)


class ModelsCase(unittest.TestCase):
    def setUp(self):
        # 목록의 모양을 보는 테스트는 어느 OS에서나 모델이 셋인 Mac의 목록으로 돈다 (Windows의 목록은 둘이다: StatusTest가 본다)
        patch = mock.patch.object(models, "ITEMS", models.items("mlx"))
        patch.start()
        self.addCleanup(patch.stop)

    def use(self, hub):
        for name in ("snapshot_download", "hf_hub_download"):
            patch = mock.patch.object(models, name, getattr(hub, name))
            patch.start()
            self.addCleanup(patch.stop)
        return hub

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["models", *args])
        return code, out.getvalue()


class StatusTest(ModelsCase):
    def test_names_the_same_models_the_pipeline_loads(self):
        import diarize
        import engines
        import transcribe
        import vad
        by = {m["key"]: m for m in models.items()}   # 이 PC의 엔진이 쓰는 목록
        self.assertEqual(by["transcribe"]["repo"], transcribe.model_repo("large-v3"))
        self.assertEqual(models.items()[0]["key"], "transcribe")   # 준비 화면이 첫째를 받아쓰기 모델로 본다
        self.assertEqual((by["speakers"]["repo"], by["speakers"]["file"]), (diarize.REPO, diarize.MODEL))
        self.assertEqual("vad" in by, engines.NAME == "mlx")
        mac = {m["key"]: m for m in models.items("mlx")}
        self.assertEqual(mac["transcribe"]["repo"], "mlx-community/whisper-large-v3-mlx")
        self.assertEqual((mac["vad"]["repo"], mac["vad"]["file"]), (vad.REPO, vad.MODEL))

    def test_the_windows_engine_needs_no_separate_speech_finding_model(self):
        """faster-whisper에는 말소리 찾기가 들어 있다."""
        self.assertEqual([(m["key"], m["repo"]) for m in models.items("fw")],
                         [("transcribe", "Systran/faster-whisper-large-v3"), ("speakers", "Wespeaker/wespeaker-voxceleb-resnet34-LM")])

    def test_says_which_are_on_this_machine_without_fetching(self):
        hub = self.use(Hub(cached=[models.ITEMS[1]["repo"]]))
        self.assertEqual([m["present"] for m in models.status()], [False, True, False])
        self.assertEqual(hub.fetched, [])


class FetchTest(ModelsCase):
    def test_fetches_only_what_is_missing_and_says_how_big_it_is(self):
        hub = self.use(Hub(cached=[models.ITEMS[0]["repo"]]))
        said = []
        got = models.fetch(said.append)
        self.assertEqual(hub.fetched, [models.ITEMS[1]["repo"], models.ITEMS[2]["repo"]])
        self.assertEqual(got, ["speakers", "vad"])
        self.assertTrue(any("26.5MB" in line for line in said), said)
        self.assertFalse(any("3.1GB" in line for line in said), said)

    def test_nothing_to_fetch_is_quiet_about_downloads(self):
        hub = self.use(Hub(cached=[m["repo"] for m in models.ITEMS]))
        self.assertEqual(models.fetch(lambda line: None), [])
        self.assertEqual(hub.fetched, [])


class ProgressTest(ModelsCase):
    """큰 모델(3GB)을 받는 동안 얼마나 받았는지 줄로 알린다. 앱의 설치 화면과 준비 화면이 이 줄을 읽어 진행률을 그린다."""

    def setUp(self):
        import shutil
        import tempfile
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_counts_what_has_arrived_including_files_still_coming(self):
        blobs = self.tmp / "blobs"
        blobs.mkdir()
        (blobs / "aaa").write_bytes(b"x" * 300)
        (blobs / "bbb.incomplete").write_bytes(b"x" * 200)
        self.assertEqual(models.received(self.tmp), 500)
        self.assertEqual(models.received(self.tmp / "nothing-yet"), 0)

    def test_the_line_gives_both_amounts_and_a_percent_the_screens_can_read(self):
        item = models.ITEMS[0]
        line = models.progress_line(item, 1_200_000_000, 3_100_000_000)
        self.assertRegex(line, r"^\[모델\] 받아쓰기 받는 중: 1\.2GB / 3\.1GB \(38%\)$")
        self.assertRegex(models.progress_line(item, 40_000_000, None), r"^\[모델\] 받아쓰기 받는 중: 40MB$")   # 전체 크기를 모를 때
        self.assertIn("(99%)", models.progress_line(item, 3_100_000_000, 3_100_000_000))   # 끝났다는 말은 다 받은 뒤에 한다

    def test_while_a_model_downloads_progress_lines_come_out(self):
        import time
        hub = self.use(Hub(cached=[models.ITEMS[1]["repo"], models.ITEMS[2]["repo"]]))
        folder = self.tmp / "cache"

        def slow(repo, local_files_only=False):
            if local_files_only:
                raise FileNotFoundError(repo)
            (folder / "blobs").mkdir(parents=True)
            for i in range(4):
                (folder / "blobs" / f"part{i}.incomplete").write_bytes(b"x" * 250)
                time.sleep(0.05)
            hub.cached.add(repo)
            return str(folder)
        said = []
        with mock.patch.object(models, "snapshot_download", slow), mock.patch.object(models, "cache_folder", lambda repo: folder), \
                mock.patch.object(models, "total_size", lambda item: 1000):
            got = models.fetch(said.append, every=0.01)
        self.assertEqual(got, ["transcribe"])
        seen = [line for line in said if "받는 중" in line]
        self.assertTrue(seen, said)
        self.assertRegex(seen[-1], r"\(\d+%\)$")
        self.assertEqual(len(seen), len(set(seen)))   # 같은 줄을 되풀이하지 않는다

    def test_an_unknown_total_never_stops_the_download(self):
        hub = self.use(Hub())
        with mock.patch.object(models, "total_size", lambda item: None), mock.patch.object(models, "cache_folder", lambda repo: self.tmp / "none"):
            self.assertEqual(len(models.fetch(lambda line: None, every=0.01)), 3)
        self.assertEqual(len(hub.fetched), 3)


class CommandTest(ModelsCase):
    def test_check_reports_and_fails_when_one_is_missing(self):
        hub = self.use(Hub(cached=[models.ITEMS[0]["repo"]]))
        code, out = self.run_cli("--check")
        self.assertEqual(code, 1)
        self.assertEqual(hub.fetched, [])
        self.assertIn("받아쓰기", out)
        self.assertIn("없음", out)

    def test_check_passes_when_all_are_there(self):
        self.use(Hub(cached=[m["repo"] for m in models.ITEMS]))
        code, out = self.run_cli("--check")
        self.assertEqual(code, 0)
        self.assertNotIn("없음", out)

    def test_without_check_it_fetches_the_missing_ones(self):
        hub = self.use(Hub())
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(len(hub.fetched), 3)

    def test_a_failed_download_is_reported_not_thrown(self):
        hub = self.use(Hub())

        def broken(*a, local_files_only=False, **kw):
            raise FileNotFoundError("x") if local_files_only else OSError("network unreachable")
        with mock.patch.object(models, "snapshot_download", broken):
            code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("받지 못했습니다", out)
        self.assertEqual(len(hub.fetched), 2)   # 나머지는 받는다


class VersionTest(unittest.TestCase):
    def test_the_command_prints_the_version_file(self):
        import about
        want = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(want, r"^\d+\.\d+\.\d+$")
        self.assertEqual(about.version(), want)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["version"]), 0)
        self.assertIn(want, out.getvalue())


class EngineFilesTest(unittest.TestCase):
    """faster-whisper는 저장소에서 읽는 파일만 받는다. 「있는가」도 그 파일들로 본다(저장소 전체를 요구하면 받아 둔 모델이 없다고 나온다)."""

    def asked(self, item):
        seen = []

        def snapshot(repo, local_files_only=False, **more):
            seen.append((repo, local_files_only, more))
            return "folder"

        with mock.patch.object(models, "snapshot_download", snapshot):
            self.assertTrue(models.present(item))
        return seen

    def test_the_windows_model_is_looked_for_by_the_files_its_engine_reads(self):
        item = models.items("fw")[0]
        self.assertEqual(self.asked(item), [(item["repo"], True, {"allow_patterns": [
            "config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]})])

    def test_the_mac_model_is_the_whole_repository_as_before(self):
        item = models.items("mlx")[0]
        self.assertNotIn("only", item)
        self.assertEqual(self.asked(item), [(item["repo"], True, {})])


if __name__ == "__main__":
    unittest.main()
