"""API 키 보관함: 주소마다 따로, OS의 비밀번호 보관함에. 테스트는 임시 파일을 보관함으로 쓴다(진짜 보관함을 건드리지 않는다)."""
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import keys  # noqa: E402
import support  # noqa: E402


class OriginTest(unittest.TestCase):
    def test_a_key_belongs_to_one_server_not_to_a_path(self):
        self.assertEqual(keys.origin("https://API.example.com/v1/"), "https://api.example.com")
        self.assertEqual(keys.origin("https://api.example.com:443/x"), "https://api.example.com")
        self.assertEqual(keys.origin("http://127.0.0.1:1234/v1"), "http://127.0.0.1:1234")
        self.assertEqual(keys.origin("https://user:pw@api.example.com/v1"), "https://api.example.com")
        self.assertNotEqual(keys.origin("https://api.example.com"), keys.origin("https://api.example.com:8443"))
        self.assertNotEqual(keys.origin("https://api.example.com"), keys.origin("http://api.example.com"))

    def test_only_https_or_this_computer_may_get_a_key(self):
        for url, ok in (("https://api.example.com/v1", True), ("http://127.0.0.1:1234/v1", True), ("http://localhost:1/v1", True),
                        ("http://[::1]:1/v1", True), ("http://api.example.com/v1", False), ("http://192.0.2.1/v1", False),
                        ("http://127.0.0.1.example.com/v1", False), ("ftp://api.example.com", False), ("", False)):
            with self.subTest(url=url):
                self.assertEqual(keys.may_send(url), ok)


class CleanTest(unittest.TestCase):
    def test_blanks_around_a_pasted_key_are_dropped(self):
        self.assertEqual(keys.clean("  sk-abc_DEF.123\r\n"), "sk-abc_DEF.123")

    def test_what_cannot_be_a_key_is_refused(self):
        for text in ("", "   ", "a b", "키", 'a"b', "a\\b", "a'b", "a\nb", "a\x00b", "x" * 1001, "Bearer sk-1"):
            with self.subTest(text=text[:12]):
                self.assertRaises(keys.Unavailable, keys.clean, text)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, support.env(self.tmp), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_keys_are_kept_per_server(self):
        self.assertIsNone(keys.get("https://a.example/v1"))
        keys.put("https://a.example/v1", "key-a")
        keys.put("https://b.example/v1", "key-b")
        self.assertEqual((keys.get("https://a.example/other"), keys.get("https://b.example"), keys.get("https://c.example")), ("key-a", "key-b", None))
        keys.put("https://a.example", "key-a2")
        self.assertEqual(keys.get("https://a.example/v1"), "key-a2")
        keys.drop("https://a.example/v1")
        self.assertEqual((keys.get("https://a.example/v1"), keys.get("https://b.example")), (None, "key-b"))
        keys.drop("https://a.example/v1")   # 없는 것을 지워도 괜찮다

    def test_a_bad_key_or_server_is_not_kept(self):
        self.assertRaises(keys.Unavailable, keys.put, "https://a.example", "a b")
        self.assertRaises(keys.Unavailable, keys.put, "http://a.example", "key")
        self.assertIsNone(keys.get("https://a.example"))

    def test_tests_never_use_the_real_store(self):
        self.assertIsInstance(keys._store(), keys.FileStore)


class KeychainTest(unittest.TestCase):
    """Mac의 키체인은 security 명령으로 쓴다. 키가 명령줄에 실리면 다른 프로그램이 ps로 볼 수 있다: 표준 입력으로만 준다."""

    def run_with(self, *answers):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw.get("input")))
            code, out = answers[len(calls) - 1]
            return mock.Mock(returncode=code, stdout=out, stderr="")

        return keys.KeychainStore(run=run), calls

    def test_the_key_never_appears_on_a_command_line(self):
        store, calls = self.run_with((0, ""), (0, "sk-secret\n"))
        store.put("https://api.example.com", "sk-secret")
        for cmd, _ in calls:
            self.assertNotIn("sk-secret", " ".join(cmd))
        self.assertEqual(calls[0][0], ["/usr/bin/security", "-i"])
        self.assertIn("sk-secret", calls[0][1])
        self.assertIn("https://api.example.com", calls[0][1])
        self.assertTrue(calls[0][1].startswith("add-generic-password -U "))

    def test_a_key_that_did_not_stick_is_reported(self):
        """security -i 는 안에서 돈 명령이 실패해도 0으로 끝날 수 있다: 다시 읽어 본다"""
        store, _ = self.run_with((0, ""), (44, ""))
        self.assertRaises(keys.Unavailable, store.put, "https://api.example.com", "sk-secret")

    def test_reading_and_deleting(self):
        store, calls = self.run_with((0, "sk-secret\n"), (44, ""), (0, ""), (44, ""))
        self.assertEqual(store.get("https://api.example.com"), "sk-secret")
        self.assertIsNone(store.get("https://api.example.com"))
        store.drop("https://api.example.com")
        store.drop("https://api.example.com")
        self.assertEqual([c[0][1] for c in calls], ["find-generic-password"] * 2 + ["delete-generic-password"] * 2)


@unittest.skipUnless(os.environ.get("SCRIBE_TEST_KEYSTORE") == "1", "진짜 비밀번호 보관함을 쓴다: SCRIBE_TEST_KEYSTORE=1 로 한 번 돌린다")
class RealStoreTest(unittest.TestCase):
    def test_round_trip_in_the_real_store(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRIBE_KEYS_FILE", None)
            url = f"https://test-{uuid.uuid4().hex[:12]}.invalid"
            self.assertNotIsInstance(keys._store(), keys.FileStore)
            self.addCleanup(keys.drop, url)
            self.assertIsNone(keys.get(url))
            long = "sk-" + "Ab9_-." * 160
            for value in ("sk-first", "sk-second", long):
                keys.put(url, value)
                self.assertEqual(keys.get(url), value)
            keys.drop(url)
            self.assertIsNone(keys.get(url))


if __name__ == "__main__":
    unittest.main()
