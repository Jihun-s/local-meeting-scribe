"""녹화 파일 가져오기: 올려서 녹화 폴더에 두기, 또는 복사하지 않고 있는 자리를 기억하기."""
import errno
import http.client
import json
import os
import sys
import threading
import time
import unicodedata
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import actions, library, pick, server  # noqa: E402
from test_app_server import SRT, ServerCase  # noqa: E402


def this_month():   # 이름에 날짜가 없는 파일의 회의별 폴더는 가져온 달에 든다
    return f"{datetime.now():%Y-%m}"


def library_title(m):
    from app import library

    return library.summary(m)["title"]


class ImportCase(ServerCase):
    def setUp(self):
        super().setUp()
        self.rec = self.root / "녹화"
        self.memo = self.root / "cfg" / "recordings.json"
        self.app.roots = [self.rec, self.library]
        self.app.recording, self.app.memo = self.rec, self.memo
        self.addCleanup(self.app.close)
        self.login()

    def upload(self, name, data, **headers):
        return self.json("POST", "/api/import?name=" + quote(name), headers={**self.origin(), **headers}, body=data)

    def bases(self):
        return sorted(m["base"] for m in self.json("GET", "/api/meetings")[1])


class UploadTest(ImportCase):
    def test_a_dropped_file_lands_in_the_recording_folder_and_becomes_a_meeting(self):
        data = bytes(range(256)) * 2000          # 512KB: 여러 조각으로 나뉘어 온다
        status, answer = self.upload("주간 회의.m4a", data)
        self.assertEqual((status, answer["name"]), (201, "주간 회의.m4a"))
        self.assertEqual((self.rec / this_month() / "주간 회의" / "주간 회의.m4a").read_bytes(), data)   # <연-월>/<이름>/
        self.assertEqual(self.json("GET", f"/api/meetings/{answer['id']}")[1]["base"], "주간 회의")
        self.assertEqual(list(self.rec.rglob("*.part")), [])

    def test_the_same_file_again_is_not_copied_twice_but_another_file_gets_its_own_name(self):
        first = self.upload("회의녹음.wav", b"a" * 100)[1]
        self.assertEqual((first["kept"], self.upload("회의녹음.wav", b"a" * 100)[1]), (False, {**first, "kept": True}))   # 화면이 「가져왔다」고 하지 않는다
        status, other = self.upload("회의녹음.wav", b"b" * 50)
        self.assertEqual((status, other["name"]), (201, "회의녹음 (2).wav"))
        self.assertEqual(sorted(p.name for p in self.rec.rglob("*.wav")), ["회의녹음 (2).wav", "회의녹음.wav"])

    def test_another_recording_of_the_same_name_and_size_is_not_thrown_away(self):
        """녹음기는 같은 이름(REC0001.WAV)을 되풀이해 쓰고, 정해진 크기에서 파일을 나눈다"""
        first = self.upload("REC0001.WAV", b"a" * 100)[1]
        status, other = self.upload("REC0001.WAV", b"a" * 99 + b"b")
        self.assertEqual((status, other["name"], other["kept"]), (201, "REC0001 (2).WAV", False))
        self.assertNotEqual(other["id"], first["id"])
        month = self.rec / this_month()
        self.assertEqual((month / "REC0001" / "REC0001.WAV").read_bytes(), b"a" * 100)
        self.assertEqual((month / "REC0001 (2)" / "REC0001 (2).WAV").read_bytes(), b"a" * 99 + b"b")
        for data, same in ((b"a" * 100, first), (b"a" * 99 + b"b", other)):   # 번호가 붙은 것과도 견준다
            self.assertEqual(self.upload("REC0001.WAV", data)[1], {**same, "kept": True})
        self.assertEqual(sorted(p.name for p in month.rglob("*")), ["REC0001", "REC0001 (2)", "REC0001 (2).WAV", "REC0001.WAV"])   # 받던 조각도, 빈 폴더도 남지 않는다

    def test_only_a_file_of_the_same_name_and_size_is_read_to_compare(self):
        self.upload("회의녹음.wav", b"a" * 100)
        with mock.patch.object(actions, "same_content", side_effect=AssertionError("큰 파일을 까닭 없이 읽는다")):
            self.assertEqual(self.upload("회의녹음.wav", b"b" * 50)[1]["name"], "회의녹음 (2).wav")
            self.assertEqual(self.upload("다른 녹음.wav", b"a" * 100)[1]["name"], "다른 녹음.wav")

    def test_two_recordings_of_one_name_coming_at_the_same_time_are_both_kept(self):
        """앞의 것이 다 오기 전에 다른 폴더의 같은 이름을 또 끌어다 놓거나 옮겨 온다. 같은 조각에 섞어 쓰면 둘 다 잃는다"""
        file = self.root / "카드" / "REC0001.WAV"
        file.parent.mkdir()
        file.write_bytes(b"c" * 1000)
        others = (lambda: self.upload("REC0001.WAV", b"b" * 1000),
                  lambda: self.json("POST", "/api/import/path", headers=self.origin(), body=json.dumps({"path": str(file), "move": True})))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/import?name=REC0001.WAV")
        for key, value in {**self.origin(), "Cookie": self.cookie, "Content-Length": "1000"}.items():
            conn.putheader(key, value)
        conn.endheaders(b"a" * 500)
        until = time.monotonic() + 5
        while not list(self.rec.rglob("*.part")) and time.monotonic() < until:
            time.sleep(0.01)
        answers = []
        threads = [threading.Thread(target=lambda do=do: answers.append(do()[0])) for do in others]
        for thread in threads:
            thread.start()
        time.sleep(0.3)
        conn.send(b"a" * 500)
        self.assertEqual(conn.getresponse().status, 201)
        for thread in threads:
            thread.join(10)
        self.assertEqual(answers, [201, 201])
        self.assertEqual(sorted(p.read_bytes() for p in self.rec.rglob("*") if p.is_file()), [c * 1000 for c in (b"a", b"b", b"c")])
        self.assertFalse(file.exists())   # 옮겨 온 것

    def test_contents_are_compared_to_the_end(self):
        a, b, short = self.root / "a.wav", self.root / "b.wav", self.root / "c.wav"
        a.write_bytes(b"0" * 5000)
        b.write_bytes(b"0" * 4999 + b"1")
        short.write_bytes(b"0" * 4999)
        with mock.patch.object(actions, "BLOCK", 1000):
            self.assertEqual([actions.same_content(a, other) for other in (a, b, short, self.root / "없음.wav")], [True, False, False, False])

    def test_names_that_could_leave_the_folder_or_are_not_recordings_are_refused(self):
        for name in ("../밖.wav", "a/b.wav", ".숨김.wav", "문서.pdf", "", "x" * 250 + ".wav", "이름\x00.wav"):
            status, answer = self.upload(name, b"data")
            self.assertEqual(status, 409, name)
            self.assertIn("error", answer)
        self.assertFalse(self.rec.exists() and any(self.rec.iterdir()))

    def test_on_windows_a_name_the_disk_cannot_hold_is_refused(self):
        # 「:」 뒤는 그 파일의 다른 스트림으로 읽힌다. 나머지는 쓰다가 죽어 답 없이 끊겼다
        with mock.patch.object(actions, "WINDOWS", True):
            for name in ("x.mp4:s.mp4", "10:30 회의.wav", "a*b.wav", "what?.wav", 'a"b.wav', "a<b>.wav", "a|b.wav", "nul.wav", "COM1.wav"):
                with self.subTest(name):
                    status, answer = self.upload(name, b"data")
                    self.assertEqual((status, answer["error"]), (409, "파일 이름을 읽지 못했습니다."))
        self.assertFalse(self.rec.exists() and any(self.rec.iterdir()))

    @unittest.skipIf(os.name == "nt", "Windows에는 이런 이름의 파일이 있을 수 없다")
    def test_elsewhere_a_name_with_a_colon_comes_in_as_before(self):
        status, answer = self.upload("10:30 회의.wav", b"data")   # Finder에서 「10/30 회의」로 지은 이름이 이렇게 저장된다
        self.assertEqual((status, answer["name"]), (201, "10:30 회의.wav"))

    def test_a_full_disk_is_noticed_before_copying(self):
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=10)):
            status, answer = self.upload("회의.wav", b"x" * 100)
        self.assertEqual(status, 409)
        self.assertIn("공간", answer["error"])

    def test_an_upload_that_stops_halfway_leaves_nothing_behind(self):
        # 서버가 받기를 마칠 때까지 기다린다. 「폴더가 비었다」로 기다리면 안 된다: 서버는 폴더를 만든 뒤에 .part를 여므로,
        # 바쁜 PC에서는 그 사이의 빈 폴더를 보고 너무 일찍 끝난다(Windows의 전체 시험에서 기다림을 10초로 늘려도 났다)
        received = threading.Event()
        real = server.Handler._receive

        def watched(handler, dest, length):
            try:
                return real(handler, dest, length)
            finally:
                received.set()

        self.addCleanup(setattr, server.Handler, "_receive", real)
        server.Handler._receive = watched
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", "/api/import?name=" + quote("끊긴.wav"))
        for key, value in {**self.origin(), "Cookie": self.cookie, "Content-Length": "1000"}.items():
            conn.putheader(key, value)
        conn.endheaders()
        conn.send(b"x" * 10)
        conn.close()
        self.assertTrue(received.wait(30), "서버가 받기를 마치지 않았다")
        self.assertEqual((self.rec.exists(), list(self.rec.iterdir())), (True, []))

    def test_uploads_need_the_same_door_as_everything_else(self):
        self.cookie = None
        self.assertEqual(self.request("POST", "/api/import?name=x.wav", headers=self.origin(), body=b"data")[0], 403)
        self.assertFalse(self.rec.exists())


class InPlaceTest(ImportCase):
    def post(self, data):
        return self.json("POST", "/api/import/path", headers=self.origin(), body=json.dumps(data).encode("utf-8"))

    def test_a_big_file_can_stay_where_it_is(self):
        big = self.root / "다른 곳" / "큰 회의.mp4"
        big.parent.mkdir()
        big.write_bytes(b"0" * 10)
        status, answer = self.post({"path": str(big)})
        self.assertEqual(status, 201)
        self.assertTrue(big.exists())
        self.assertFalse(self.rec.exists())                                  # 복사하지 않았다
        self.assertEqual(self.json("GET", f"/api/meetings/{answer['id']}")[1]["has_media"], True)
        self.assertEqual(json.loads(self.memo.read_text(encoding="utf-8")), {"files": [str(big)]})
        (big.parent / "옆 파일.mp4").write_bytes(b"1")
        self.assertEqual(self.bases(), ["큰 회의", "회의"])                    # 그 폴더의 다른 파일까지 끌려오지 않는다
        big.unlink()
        self.assertEqual(self.bases(), ["회의"])                              # 파일이 없어지면 목록에서도 빠진다

    def test_what_is_not_a_recording_on_this_pc_is_refused(self):
        (self.root / "문서.pdf").write_bytes(b"x")
        for path in (str(self.root / "없는 파일.mp4"), str(self.root / "문서.pdf"), "상대/경로.mp4", str(self.root), ""):
            status, answer = self.post({"path": path})
            self.assertEqual(status, 409, path)
            self.assertIn("error", answer)
        self.assertFalse(self.memo.exists())


    def test_another_recording_of_the_same_name_and_size_is_told_not_dropped(self):
        def put(folder, data):
            path = self.root / folder / "REC0001.WAV"
            path.parent.mkdir()
            path.write_bytes(data)
            return path

        a, b, copy = put("가", b"a" * 100), put("나", b"b" * 100), put("사본", b"a" * 100)
        first = self.post({"path": str(a)})[1]
        status, answer = self.post({"path": str(b)})   # 사람의 파일이라 번호를 붙일 수 없다
        self.assertEqual((status, answer.get("error")), (409, actions.SAME_NAME))
        self.assertEqual(self.post({"path": str(copy)}), (201, {**first, "kept": True}))
        self.assertEqual(actions.remembered(self.memo), [a])


class MoveTest(ImportCase):
    """「녹화 폴더로 옮기기」를 체크하고 가져온 파일: 회의별 폴더로 옮기고 원래 자리에는 남기지 않는다. 옮기지 못하면 아무것도 바뀌지 않는다."""

    def setUp(self):
        super().setUp()
        self.out = self.root / "밖"
        self.file = self.out / "2026-11-05 100000.mp4"
        self.out.mkdir()
        self.file.write_bytes(b"v" * 5000)
        os.utime(self.file, (1.7e9, 1.7e9))
        self.home = self.rec / "2026-11" / "2026-11-05 100000"

    def bring(self, path=None, move=True):
        return self.json("POST", "/api/import/path", headers=self.origin(), body=json.dumps({"path": str(path or self.file), "move": move}).encode("utf-8"))

    def other_drive(self):
        """다른 드라이브에서 오는 것처럼: 이름 바꾸기로는 옮길 수 없다"""
        real = os.rename

        def rename(a, b):
            if library.inside(a, [self.out]):
                raise OSError(errno.EXDEV, "다른 드라이브")
            real(a, b)

        patcher = mock.patch.object(actions.os, "rename", rename)
        patcher.start()
        self.addCleanup(patcher.stop)

    def files(self):
        return sorted(library.nfc(p.relative_to(self.root).as_posix()) for d in (self.out, self.rec) if d.exists() for p in d.rglob("*") if p.is_file())

    def test_it_moves_to_the_folder_of_the_meeting(self):
        for drive in ("같은 드라이브", "다른 드라이브"):
            with self.subTest(drive):
                if drive == "다른 드라이브":
                    self.home.joinpath(self.file.name).rename(self.file)
                    self.other_drive()
                status, answer = self.bring()
                self.assertEqual((status, answer["name"], answer["kept"]), (201, self.file.name, False), answer)
                self.assertEqual(self.files(), [f"녹화/2026-11/2026-11-05 100000/{self.file.name}"])
                self.assertEqual((self.home / self.file.name).stat().st_mtime, 1.7e9)       # 언제 찍은 것인지가 남는다
                self.assertEqual(self.app.meeting(answer["id"]).media, self.home / self.file.name)
                self.assertEqual(actions.remembered(self.memo), [])

    def test_a_name_without_a_date_goes_by_when_the_file_was_saved(self):
        plain = self.out / "주간 회의.m4a"
        plain.write_bytes(b"a" * 10)
        os.utime(plain, (1.7e9, 1.7e9))
        self.bring(plain)
        self.assertTrue((self.rec / f"{datetime.fromtimestamp(1.7e9):%Y-%m}" / "주간 회의" / "주간 회의.m4a").is_file())

    def test_without_the_check_it_stays(self):
        status, answer = self.bring(move=False)
        self.assertEqual((status, answer["kept"], self.files()), (201, False, [f"밖/{self.file.name}"]))

    def test_a_file_used_in_place_joins_its_results_later(self):
        first = self.bring(move=False)[1]
        self.home.mkdir(parents=True)
        (self.home / "2026-11-05 100000.srt").write_text(SRT, encoding="utf-8")
        status, answer = self.bring()
        self.assertEqual((status, answer["id"]), (201, first["id"]))
        self.assertEqual(self.files(), [f"녹화/2026-11/2026-11-05 100000/2026-11-05 100000{e}" for e in (".mp4", ".srt")])
        self.assertEqual((self.bases().count("2026-11-05 100000"), actions.remembered(self.memo)), (1, []))

    def test_another_meeting_with_the_name_gets_a_number(self):
        self.upload(self.file.name, b"another")
        status, answer = self.bring()
        self.assertEqual((status, answer["name"]), (201, "2026-11-05 100000 (2).mp4"))
        self.assertFalse(self.file.exists())

    def test_the_same_recording_already_here_leaves_the_file_alone(self):
        first = self.upload(self.file.name, self.file.read_bytes())[1]
        status, answer = self.bring()
        self.assertEqual((status, answer["id"], answer["kept"], self.file.exists()), (201, first["id"], True, True))

    def test_another_recording_of_the_same_name_and_size_moves_under_a_number(self):
        self.upload(self.file.name, b"w" * 5000)
        status, answer = self.bring()
        self.assertEqual((status, answer["name"], answer["kept"], self.file.exists()), (201, "2026-11-05 100000 (2).mp4", False, False))
        self.assertEqual((self.rec / "2026-11" / "2026-11-05 100000 (2)" / answer["name"]).read_bytes(), b"v" * 5000)

    def test_the_same_recording_needs_no_room(self):
        self.upload(self.file.name, self.file.read_bytes())
        with mock.patch.object(actions.shutil, "disk_usage", return_value=mock.Mock(free=10)), mock.patch.object(actions, "_same_drive", return_value=False):
            status, answer = self.bring()
        self.assertEqual((status, answer.get("kept"), self.file.exists()), (201, True, True))

    def test_a_file_already_in_the_recording_folder_is_not_moved(self):
        self.rec.mkdir(exist_ok=True)
        inside = self.rec / "2026-11-06 100000.mp4"
        inside.write_bytes(b"x")
        status, answer = self.bring(inside)
        self.assertEqual((status, answer["kept"], inside.exists()), (201, True, True))     # 화면이 「옮겼다」고 하지 않는다

    def test_a_file_in_another_folder_the_app_searches_moves(self):
        self.app.roots.append(self.out)
        before = self.app.meeting_of(self.file).id
        status, answer = self.bring()
        self.assertEqual((status, answer["id"], answer["kept"]), (201, before, False))
        self.assertEqual(self.files(), [f"녹화/2026-11/2026-11-05 100000/{self.file.name}"])

    def test_nothing_changes_when_it_cannot_move(self):
        before = self.files()
        with mock.patch.object(actions.os, "rename", side_effect=PermissionError("열려 있다")):
            status, answer = self.bring()
        self.assertEqual((status, self.files(), self.rec.exists() and any(self.rec.iterdir())), (409, before, False))
        self.assertNotIn("밖", answer["error"])
        self.other_drive()
        real = Path.unlink

        def held(p, *a, **k):   # 복사는 됐는데 원래 것을 지울 수 없다: 두 벌로 남기지 않는다
            if p == self.file:
                raise PermissionError("열려 있다")
            real(p, *a, **k)

        with mock.patch.object(Path, "unlink", held):
            self.assertEqual(self.bring()[0], 409)
        self.assertEqual((self.files(), any(self.rec.iterdir())), (before, False))

    def test_a_link_is_not_moved(self):
        """링크만 옮기면 끊어지고, 원본은 다른 곳에 남는다"""
        link = self.out / "링크.mp4"
        try:
            link.symlink_to(self.file.name)
        except OSError:
            self.skipTest("이 PC에서는 링크를 만들 수 없다")
        status, answer = self.bring(link)
        self.assertEqual((status, answer["error"]), (409, "링크는 옮길 수 없습니다. 원본 파일을 선택해 주세요."))
        self.assertEqual((link.exists(), self.file.exists(), self.bring(link, move=False)[0]), (True, True, 201))

    def test_on_the_mac_a_refusal_points_at_the_permission(self):
        """Mac에서는 열려 있는 파일도 옮겨진다. 막는 것은 폴더 접근 권한이나 잠긴 파일이다"""
        for platform, shown in (("darwin", True), ("win32", False)):
            with self.subTest(platform), mock.patch.object(actions.sys, "platform", platform), \
                 mock.patch.object(actions.os, "rename", side_effect=PermissionError(errno.EPERM, "Operation not permitted")):
                status, answer = self.bring()
                self.assertEqual((status, "파일 및 폴더" in answer["error"], self.file.exists()), (409, shown, True), answer)

    def test_a_folder_the_mac_does_not_open_is_not_called_missing(self):
        real = Path.stat

        def closed(p, **k):
            if p == self.file:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return real(p, **k)

        for move in (True, False):
            with self.subTest(move=move), mock.patch.object(actions.sys, "platform", "darwin"), \
                 mock.patch.object(Path, "stat", closed), mock.patch.object(Path, "is_file", lambda p, **k: p != self.file and os.path.isfile(p)):
                status, answer = self.bring(move=move)
            self.assertEqual((status, "파일 및 폴더" in answer["error"], self.file.exists()), (409, True, True), answer)

    def test_another_drive_needs_room_and_the_same_drive_does_not(self):
        with mock.patch.object(actions.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            with mock.patch.object(actions, "_same_drive", return_value=False):
                self.assertEqual((self.bring()[0], self.file.exists()), (409, True))
            self.assertEqual((self.bring()[0], self.file.exists()), (201, False))

    def test_not_while_that_meeting_is_being_worked_on_or_the_storage_moves(self):
        self.bring(move=False)
        with mock.patch.object(self.app.jobs, "active", return_value={"id": "j1"}):
            self.assertEqual((self.bring()[0], self.file.exists()), (409, True))

    def test_the_screen_can_ask_how_far_it_is(self):
        self.assertEqual(self.json("GET", "/api/import/progress")[1], {"name": None, "percent": 0})
        self.other_drive()
        seen, clashes = [], []

        def look(done, size):
            real(done, size)
            seen.append(self.json("GET", "/api/import/progress")[1])
            clashes.append([self.bring()[0], self.json("POST", "/api/locations/tidy", headers=self.origin(), body=b"{}")[0]])   # 옮기는 동안에는 다른 옮기기를 받지 않는다

        real = self.app._brought
        with mock.patch.object(self.app, "_brought", look):
            self.assertEqual(self.bring()[0], 201)
        self.assertEqual((seen, clashes), ([{"name": self.file.name, "percent": 100}], [[409, 409]]))
        self.assertEqual(self.json("GET", "/api/import/progress")[1]["name"], None)

    def test_with_a_library_the_recording_lies_in_the_recording_folder(self):
        self.app.library = self.library
        self.bring()
        self.assertEqual(self.files(), [f"녹화/{self.file.name}"])

    def test_picked_files_move_too(self):
        with mock.patch.object(pick, "available", lambda: True):
            self.app.pick = lambda: [str(self.file), str(self.out / "없음.mp4")]
            status, answer = self.json("POST", "/api/import/pick", headers=self.origin(), body=b'{"move": true}')
        self.assertEqual((status, [("error" in p, p.get("kept")) for p in answer["picked"]]), (200, [(False, False), (True, None)]))
        self.assertTrue((self.home / self.file.name).is_file())


class PickTest(ImportCase):
    """파일 고르기 창: 웹 화면은 고른 파일의 자리를 알 수 없으므로 프로그램이 OS의 창을 띄운다. 고른 파일은 복사하지 않고 그 자리에서 쓴다."""

    def post(self):
        return self.json("POST", "/api/import/pick", headers=self.origin())

    def picks(self, *paths, available=True):
        self.asked = []
        self.app.pick = lambda: self.asked.append(1) or [str(p) for p in paths]
        patcher = mock.patch.object(pick, "available", lambda: available)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_server_really_asks_the_dialog(self):
        """다른 테스트는 app.pick을 바꿔 끼운다. 여기서는 그대로 두고 창을 띄우는 함수만 가짜로 한다:
        서버가 그 함수를 받아쓸 수 있는 확장자와 함께 부르는가. (바꿔 끼운 테스트만 있어서, 설치된 앱에서 창이 뜨지 않는 것을 놓쳤다.)"""
        from app import library as library_module

        media = self.root / "밖" / "회의.mp4"
        media.parent.mkdir()
        media.write_bytes(b"x")
        with mock.patch.object(pick, "available", lambda: True), mock.patch.object(pick, "files", return_value=[str(media)]) as files:
            status, answer = self.post()
        self.assertEqual((status, [p["name"] for p in answer["picked"]]), (200, ["회의.mp4"]))
        files.assert_called_once_with(library_module.MEDIA)

    def test_picked_files_stay_where_they_are(self):
        a, b = self.root / "다른 곳" / "첫 회의.mp4", self.root / "다른 곳" / "둘째 회의.m4a"
        a.parent.mkdir()
        a.write_bytes(b"0")
        b.write_bytes(b"1")
        self.picks(a, b)
        status, answer = self.post()
        self.assertEqual(status, 200)
        self.assertEqual([p["name"] for p in answer["picked"]], ["첫 회의.mp4", "둘째 회의.m4a"])
        self.assertTrue(all(p["id"] for p in answer["picked"]))
        self.assertFalse(self.rec.exists())                                  # 복사하지 않았다
        self.assertEqual(self.bases(), ["둘째 회의", "첫 회의", "회의"])
        self.assertEqual(json.loads(self.memo.read_text(encoding="utf-8")), {"files": [str(a), str(b)]})

    def test_a_meeting_says_where_its_results_go(self):
        """화면의 「결과는 …에 둡니다」가 맞게 나오도록: library(회의 보관함) | recording(녹화 폴더의 회의별 폴더) | beside(녹화 파일 옆).
        (실제로 봤다: 복사하지 않고 쓰는 파일인데 화면은 「녹화 파일 옆에 둡니다」라고 했다.)"""
        outside = self.root / "다른 곳" / "밖 회의.mp4"
        outside.parent.mkdir()
        outside.write_bytes(b"0")
        self.picks(outside)
        linked = self.post()[1]["picked"][0]["id"]
        copied = self.upload("안 회의.m4a", b"1")[1]["id"]
        where = lambda ident: self.json("GET", f"/api/meetings/{ident}")[1]["results"]   # noqa: E731
        self.assertEqual((where(linked), where(copied)), ("recording", "beside"))   # 회의 보관함을 정하지 않았다
        self.app.library = self.library
        self.assertEqual((where(linked), where(copied)), ("library", "library"))

    def test_results_of_a_file_used_in_place_go_to_the_recording_folder(self):
        """복사하지 않고 쓰는 파일 옆에는 아무것도 쓰지 않는다. 그 폴더는 앱의 것이 아니고(동기화 폴더일 수 있고, 같은 이름의 결과가 이미 있을 수 있다),
        앱은 그 폴더를 훑지 않아서 거기 둔 결과를 보지 못한다(실제로 겪었다: 받아쓰기가 끝났는데 화면에는 안 한 것으로 나왔다)."""
        a = self.root / "다른 곳" / "첫 회의.mp4"
        a.parent.mkdir()
        a.write_bytes(b"0")
        self.picks(a)
        ident = self.post()[1]["picked"][0]["id"]
        self.app.library = None
        self.app.roots = [self.rec]
        m = self.app.meeting(ident)
        self.assertEqual(self.app.results(m), self.rec / this_month() / "첫 회의")
        self.app.rename(m, "주간 점검")                                       # 받아쓰기 전에 적는 정보 파일도 같은 곳에
        self.assertEqual([p.name for p in a.parent.iterdir()], ["첫 회의.mp4"])
        for tail, text in ((".srt", "1\n00:00:00,000 --> 00:00:01,000\n네\n"), (".txt", "네\n")):
            (self.rec / this_month() / "첫 회의" / f"첫 회의{tail}").write_text(text, encoding="utf-8")
        done = self.app.meeting(ident)                                         # 같은 회의로 보이고, 결과와 원래 자리의 녹화가 이어진다
        self.assertEqual((done.id, "srt" in done.files, done.media, library_title(done)), (ident, True, a, "주간 점검"))
        self.assertEqual(self.app.results(done), self.rec / this_month() / "첫 회의")

    def test_with_a_library_they_go_there(self):
        a = self.root / "다른 곳" / "첫 회의.mp4"
        a.parent.mkdir()
        a.write_bytes(b"0")
        self.picks(a)
        m = self.app.meeting(self.post()[1]["picked"][0]["id"])
        self.app.library = self.library   # 회의 보관함을 정해 둔 경우
        self.assertEqual(self.app.results(m), self.library / this_month() / "첫 회의")

    def test_closing_the_window_without_picking_changes_nothing(self):
        self.picks()
        self.assertEqual(self.post(), (200, {"picked": []}))
        self.assertFalse(self.memo.exists())

    def test_a_file_that_is_not_a_recording_is_reported_and_the_rest_come_in(self):
        good, bad = self.root / "회의 녹음.wav", self.root / "문서.pdf"
        good.write_bytes(b"0")
        bad.write_bytes(b"1")
        self.picks(bad, good)
        picked = self.post()[1]["picked"]
        self.assertEqual([(p["name"], "error" in p, bool(p.get("id"))) for p in picked], [("문서.pdf", True, False), ("회의 녹음.wav", False, True)])

    def test_the_screen_is_told_whether_this_pc_can_open_the_window(self):
        self.picks()
        self.assertIs(self.json("GET", "/api/options")[1]["picker"], True)
        self.picks(available=False)
        self.assertIs(self.json("GET", "/api/options")[1]["picker"], False)
        status, answer = self.post()
        self.assertEqual(status, 409)
        self.assertIn("error", answer)
        self.assertEqual(self.asked, [])

    def test_a_window_that_cannot_open_is_an_answer_not_a_crash(self):
        self.picks()
        self.app.pick = mock.Mock(side_effect=pick.Unavailable("창을 띄우지 못했습니다."))
        status, answer = self.post()
        self.assertEqual((status, answer), (409, {"error": "창을 띄우지 못했습니다."}))

    def test_it_needs_the_same_door_as_everything_else(self):
        self.picks()
        self.assertEqual(self.request("POST", "/api/import/pick", headers={"Origin": "http://evil.example"})[0], 403)
        self.cookie = None
        self.assertEqual(self.request("POST", "/api/import/pick", headers=self.origin())[0], 403)
        self.assertEqual(self.asked, [])


class PickedPathsTest(unittest.TestCase):
    """창이 돌려준 것(Windows: 폴더\0파일\0파일\0\0, 하나면 전체 경로\0\0)을 경로들로 읽는다."""

    def test_one_file(self):
        self.assertEqual(pick.paths("C:\\녹화\\회의.mp4\0\0" + "x" * 5), ["C:\\녹화\\회의.mp4"])

    def test_several_files_come_as_a_folder_and_names(self):
        self.assertEqual(pick.paths("C:\\녹화\0첫 회의.mp4\0둘째.m4a\0\0"), ["C:\\녹화\\첫 회의.mp4", "C:\\녹화\\둘째.m4a"])

    def test_nothing(self):
        self.assertEqual(pick.paths("\0\0"), [])

    def test_the_window_it_was_opened_over_is_always_unlocked_afterwards(self):
        """고르기 창이 열린 동안 Windows는 주인 창을 잠근다. 창이 열린 채로 자식이 죽으면 잠긴 채 남아 앱이 눌리지 않는다(실제로 겪었다)."""
        for code, out in ((0, b'["C:/a.mp4"]'), (1, b""), (0, b"not json")):
            woken = []
            done = mock.Mock(returncode=code, stdout=out)
            with mock.patch.object(pick, "system", lambda: "win"), mock.patch.object(pick, "foreground", lambda: 4242), \
                    mock.patch.object(pick, "wake", woken.append), mock.patch.object(pick.subprocess, "run", return_value=done) as run:
                try:
                    got = pick.files([".mp4"])
                except pick.Unavailable:
                    got = None
            self.assertEqual(woken, [4242], code)
            self.assertEqual(run.call_args[0][0][-2:], ["4242", ".mp4"])   # 주인 창은 서버가 정해 자식에게 알려 준다
            self.assertEqual(got, ["C:/a.mp4"] if out.startswith(b"[") else None)
        with mock.patch.object(pick, "system", lambda: "win"), mock.patch.object(pick, "foreground", lambda: 7), \
                mock.patch.object(pick, "wake", woken.append), mock.patch.object(pick.subprocess, "run", side_effect=OSError("no")):
            self.assertRaises(pick.Unavailable, pick.files, [".mp4"])
        self.assertEqual(woken[-1], 7)

    def test_the_filter_lists_what_the_library_takes(self):
        text = pick.file_filter("녹화", [".mov", ".mp4"], "모든 파일")
        self.assertEqual(text, "녹화\0*.mov;*.mp4\0모든 파일\0*.*\0\0")


class MacPickTest(unittest.TestCase):
    """Mac의 파일 고르기 창: osascript가 창을 띄우고 고른 경로들을 JSON으로 돌려준다. 여기서는 창을 띄우지 않는다(부르는 꼴과 답을 읽는 것만 본다)."""

    def ask(self, code=0, out=b"[]\n", err=b""):
        untouched = mock.Mock(side_effect=AssertionError("Mac에서는 Windows의 창 손잡이를 다루지 않는다"))
        done = mock.Mock(returncode=code, stdout=out, stderr=err)
        with mock.patch.object(pick, "system", lambda: "mac"), mock.patch.object(pick, "foreground", untouched), \
                mock.patch.object(pick, "wake", untouched), mock.patch.object(pick.subprocess, "run", return_value=done) as run:
            return pick.files([".mov", ".mp4"]), run

    def test_the_dialog_gets_the_title_and_the_extensions_without_dots(self):
        chosen = ["/Users/someone/녹화/첫 회의.mov", "/Volumes/외장/둘째.mp4"]
        got, run = self.ask(out=json.dumps(chosen, ensure_ascii=False).encode("utf-8") + b"\n")
        self.assertEqual(got, chosen)
        argv = run.call_args[0][0]
        self.assertEqual(argv[:4], ["osascript", "-l", "JavaScript", "-e"])   # PATH에서 찾는다: 테스트가 가짜로 바꿔 끼울 수 있다
        self.assertEqual(argv[4], pick.MAC_SCRIPT)
        self.assertEqual(argv[5:], [pick.TITLE, "mov", "mp4"])
        self.assertIs(run.call_args[1]["stdin"], pick.subprocess.DEVNULL)

    def test_closing_the_dialog_without_picking_gives_nothing(self):
        self.assertEqual(self.ask(out=b"[]\n")[0], [])
        # 닫은 것이 오류로 올라와도(-128: 사용자가 취소) 고르지 않은 것이다
        self.assertEqual(self.ask(code=1, out=b"", err="execution error: Error: 사용자가 취소했습니다. (-128)\n".encode("utf-8"))[0], [])

    def test_a_dialog_that_cannot_open_is_said_so(self):
        for code, out, err in ((1, b"", b"execution error: Error: no window server (-1719)\n"), (0, b"not json", b""), (0, b'{"a": 1}', b"")):
            with self.assertRaises(pick.Unavailable, msg=(code, out)):
                self.ask(code, out, err)
        with mock.patch.object(pick, "system", lambda: "mac"), mock.patch.object(pick.subprocess, "run", side_effect=OSError("no")):
            self.assertRaises(pick.Unavailable, pick.files, [".mov"])

    @unittest.skipUnless(sys.platform == "darwin", "Mac의 osacompile로 스크립트의 문법을 본다")
    def test_the_script_is_valid_javascript_for_automation(self):
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:   # 컴파일만 한다: 실행하지 않으므로 창이 뜨지 않는다
            done = subprocess.run(["/usr/bin/osacompile", "-l", "JavaScript", "-o", str(Path(tmp) / "pick.scpt"), "-e", pick.MAC_SCRIPT],
                                  capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual((done.returncode, done.stderr), (0, b""))


class PickSystemTest(unittest.TestCase):
    def test_a_dialog_exists_on_windows_and_on_the_mac(self):
        for platform, system in (("win32", "win"), ("darwin", "mac"), ("linux", "")):
            with mock.patch.object(pick.sys, "platform", platform):
                self.assertEqual((pick.system(), pick.available()), (system, bool(system)), platform)

    def test_elsewhere_the_screen_is_told_to_type_the_path(self):
        with mock.patch.object(pick, "system", lambda: ""), mock.patch.object(pick.subprocess, "run") as run:
            self.assertRaises(pick.Unavailable, pick.files, [".mp4"])
        run.assert_not_called()


class MemoTest(ImportCase):
    def test_remembering_twice_keeps_one_entry_and_forgets_missing_files(self):
        a, b = self.root / "a.wav", self.root / "b.wav"
        a.write_bytes(b"1")
        b.write_bytes(b"2")
        for path in (a, b, a):
            actions.remember(self.memo, path)
        self.assertEqual(actions.remembered(self.memo), [a, b])
        b.unlink()
        self.assertEqual(actions.remembered(self.memo), [a])
        self.assertEqual(actions.remembered(self.root / "없는 메모.json"), [])
        self.memo.write_text("{깨진", encoding="utf-8")
        self.assertEqual(actions.remembered(self.memo), [])

    def test_a_recording_on_a_disk_that_is_not_connected_is_not_lost(self):
        """외장 디스크를 뽑은 동안 다른 녹화를 가져오거나 지워도, 다시 꽂으면 그 녹화가 목록에 돌아온다"""
        disk, away = self.root / "외장", self.root / "뽑은 디스크"
        disk.mkdir()
        far, near, other = disk / "먼 회의.wav", self.root / "가까운 회의.wav", self.root / "다른 회의.wav"
        for path in (far, near, other):
            path.write_bytes(b"1")
        actions.remember(self.memo, far)
        disk.rename(away)
        for path in (near, other, near):
            actions.remember(self.memo, path)
        self.assertEqual(actions.remembered(self.memo), [near, other])
        actions.forget(self.memo, near)
        self.assertEqual(actions.remembered(self.memo), [other])
        away.rename(disk)
        self.assertEqual(actions.remembered(self.memo), [far, other])

    def test_a_path_spelled_in_the_other_form_is_the_same_one(self):
        """한글 이름은 조합형과 분리형으로 올 수 있다. 디스크가 없어 파일을 볼 수 없을 때도 같은 것으로 안다"""
        there = self.root / "뽑은 디스크" / "먼 회의.wav"
        for form in ("NFC", "NFD"):
            actions.remember(self.memo, Path(unicodedata.normalize(form, str(there))))
        self.assertEqual(len(json.loads(self.memo.read_text(encoding="utf-8"))["files"]), 1)
        actions.forget(self.memo, Path(unicodedata.normalize("NFD", str(there))))
        self.assertEqual(json.loads(self.memo.read_text(encoding="utf-8")), {"files": []})

    def test_a_file_reached_another_way_is_remembered_once(self):
        """링크를 지나온 길, Windows에서는 대소문자만 다른 길"""
        (self.root / "가").mkdir()
        (self.root / "가" / "회의.wav").write_bytes(b"1")
        for path in (self.root / "가" / "회의.wav", self.root / "가" / ".." / "가" / "회의.wav"):
            actions.remember(self.memo, path)
        self.assertEqual(actions.remembered(self.memo), [self.root / "가" / "회의.wav"])

    def test_forgetting_what_was_never_remembered_writes_nothing(self):
        actions.forget(self.memo, self.root / "a.wav")
        self.assertFalse(self.memo.exists())
