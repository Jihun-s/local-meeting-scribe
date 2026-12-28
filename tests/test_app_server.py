import http.client
import json
import os
from datetime import datetime, timedelta
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scribe"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import server  # noqa: E402
from test_app_library import MINUTES, SPEAKERS, SRT, TXT  # noqa: E402
from test_audio_tracks import silence, tone, write  # noqa: E402


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.library = self.root / "회의"
        self.library.mkdir()
        for name, text in (("회의.srt", SRT), ("회의.txt", TXT), ("회의_speakers.txt", SPEAKERS), ("회의_minutes.md", MINUTES)):
            (self.library / name).write_text(text, encoding="utf-8")
        self.app = server.App(roots=[self.library], cache_dir=self.root / "cache")
        self.httpd = server.make_server(self.app)
        self.port = self.httpd.server_address[1]
        thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.thread = thread
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.cookie = None

    def request(self, method, path, headers=None, body=None, timeout=10):
        """→ (상태, 머리, 본문). 로그인한 뒤에는 쿠키를 함께 보낸다. 진짜 명령을 띄우는 요청은 timeout을 넉넉히 준다."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        self.addCleanup(conn.close)
        send = dict(headers or {})
        if self.cookie and "Cookie" not in send:
            send["Cookie"] = self.cookie
        conn.request(method, path, body=body, headers=send)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data

    def login(self):
        status, head, _ = self.request("GET", f"/?key={self.app.token}")
        self.assertEqual(status, 303)
        self.cookie = head["set-cookie"].split(";")[0]
        return head

    def json(self, method, path, **kw):
        status, _, data = self.request(method, path, **kw)
        return status, json.loads(data)

    def meeting_id(self):
        return self.json("GET", "/api/meetings")[1][0]["id"]

    def origin(self):
        return {"Origin": f"http://127.0.0.1:{self.port}"}


class DoorTest(ServerCase):
    def knock(self, headers, body=b"", timeout=3):
        """머리만(또는 body까지) 보내고 답의 첫 줄을 읽는다. 본문을 기다리고 있으면 시간이 다 되어 실패한다"""
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
            s.sendall(("POST /api/meetings/x/hide HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n").encode() + body)
            return s.makefile("rb").readline().decode().strip()

    def test_a_big_body_is_not_read_before_the_door_is_passed(self):
        self.login()
        here, big = f"127.0.0.1:{self.port}", str(300 * 2**20)
        for name, headers in (("열쇠 없음", {"Host": here}), ("다른 주소", {"Host": "evil.example", "Cookie": self.cookie}),
                              ("다른 화면", {"Host": here, "Origin": "http://evil.example", "Cookie": self.cookie})):
            with self.subTest(name):
                self.assertIn(" 403 ", self.knock({**headers, "Content-Length": big}))   # 본문은 한 글자도 보내지 않았다

    def test_a_length_that_makes_no_sense_is_refused(self):
        for length in ("-1", "many"):
            with self.subTest(length):
                self.assertIn(" 400 ", self.knock({"Host": f"127.0.0.1:{self.port}", "Content-Length": length}))

    def test_a_refused_small_request_still_hears_why_and_the_connection_goes_on(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        for _ in range(2):   # 앱을 다시 연 뒤에 남아 있던 화면이 보내는 요청
            conn.request("POST", "/api/meetings/x/hide", body=b"{}", headers={"Cookie": "x=old", "Accept-Language": "ko"})
            r = conn.getresponse()
            self.assertEqual(r.status, 403)
            self.assertIn("앱을 다시 열어 주세요", r.read().decode())

    def test_a_big_body_from_the_app_itself_arrives_whole(self):
        self.login()
        words = "가" * 200000
        with mock.patch.object(server.Handler, "_route", lambda h, table: h._text(200, str(len(h.body)))):
            for _ in range(2):
                status, _, data = self.request("POST", "/api/anything", headers=self.origin(), body=words.encode())
                self.assertEqual((status, data), (200, b"600000"))

    def test_nothing_is_served_without_the_key(self):
        for path in ("/", "/api/meetings", "/static/app.js"):
            self.assertEqual(self.request("GET", path)[0], 403, path)

    def test_wrong_key_is_refused(self):
        self.assertEqual(self.request("GET", "/?key=wrong")[0], 403)

    def test_a_key_or_cookie_that_is_not_ascii_is_refused_like_any_wrong_one(self):
        for key in ("%C3%A9", "%ED%82%A4"):   # 글자를 견주다 죽으면 답 없이 끊긴다
            with self.subTest(key):
                self.assertEqual(self.request("GET", f"/?key={key}")[0], 403)
        for cookie in (f'{server.COOKIE}="\\351"', f"{server.COOKIE}=\u00e9", f'{server.COOKIE}="\\012"'):
            with self.subTest(cookie):
                self.assertEqual(self.request("GET", "/api/meetings", headers={"Cookie": cookie})[0], 403)
        self.login()   # 그 뒤에도 문은 그대로 열린다
        self.assertEqual(self.request("GET", "/api/meetings")[0], 200)

    def test_cookies_of_other_local_tools_do_not_lock_the_door(self):
        """브라우저로 쓸 때: 쿠키는 포트를 가리지 않아, 127.0.0.1의 다른 도구가 둔 것이 같이 온다"""
        self.login()
        for other in ('theme={"x":1}', 'x="unclosed', "a b=c", "a@b=1", "plain=1", "my_scribe_session=no"):
            for cookie in (f"{other}; {self.cookie}", f"{self.cookie}; {other}"):
                self.assertEqual(self.request("GET", "/api/meetings", headers={"Cookie": cookie})[0], 200, cookie)
            self.assertEqual(self.request("GET", "/api/meetings", headers={"Cookie": other})[0], 403, other)

    def test_no_other_program_can_share_the_port(self):
        """Windows의 SO_REUSEADDR는 돌고 있는 서버의 포트를 다른 프로그램(다른 계정의 것도)이 함께 쓰게 한다"""
        class Fake:
            asked = []

            def setsockopt(self, *what):
                self.asked.append(what)

            def bind(self, where):
                self.asked.append("bind")

            def getsockname(self):
                return ("127.0.0.1", 1)

        def bind(**now):
            Fake.asked = []
            httpd = server.Server.__new__(server.Server)
            httpd.socket, httpd.server_address = Fake(), ("127.0.0.1", 1)
            with mock.patch.multiple(server.Server, **now):
                httpd.server_bind()
            return Fake.asked

        reuse = (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.assertEqual(bind(exclusive=-5, allow_reuse_address=False), [(socket.SOL_SOCKET, -5, 1), "bind"])
        self.assertEqual(bind(exclusive=None, allow_reuse_address=True), [reuse, "bind"])
        self.assertEqual(server.Server.allow_reuse_address, os.name != "nt")
        self.assertEqual(server.Server.exclusive, getattr(socket, "SO_EXCLUSIVEADDRUSE", None))
        self.assertIsInstance(self.httpd, server.Server)
        if os.name == "nt":
            with socket.socket() as other:
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError):
                    other.bind(("127.0.0.1", self.port))

    def test_key_turns_into_a_cookie_and_leaves_the_address(self):
        head = self.login()
        self.assertEqual(head["location"], "/")
        self.assertIn("HttpOnly", head["set-cookie"])
        self.assertIn("SameSite=Strict", head["set-cookie"])
        self.assertNotIn(self.app.token, head["set-cookie"])
        status, head, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", head["content-type"])
        self.assertIn(b'src="/static/app.js"', body)
        import re
        for name in re.findall(r'(?:src|href)="(/static/[^"]+)"', body.decode("utf-8")):   # 화면이 부르는 파일은 모두 있다
            with self.subTest(name=name):
                self.assertEqual(self.request("GET", name)[0], 200)

    def test_other_host_names_are_refused_even_with_the_cookie(self):
        self.login()
        self.assertEqual(self.request("GET", "/api/meetings", headers={"Host": f"evil.example:{self.port}"})[0], 403)
        self.assertEqual(self.request("GET", "/api/meetings", headers={"Host": f"localhost:{self.port}"})[0], 200)

    def test_requests_that_change_things_must_come_from_this_page(self):
        self.login()
        path = f"/api/meetings/{self.meeting_id()}/audio/prepare"
        self.assertEqual(self.request("POST", path, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertNotEqual(self.request("POST", path, headers=self.origin())[0], 403)

    def raw(self, head, body=b"", timeout=5):
        """머리글을 그대로 보내고 첫 줄의 상태를 받는다 (http.client가 고쳐 주지 않게)"""
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
            s.sendall("\r\n".join([*head, "", ""]).encode("ascii") + body)
            return int(s.recv(4096).split(b" ", 2)[1])

    def post(self, length, *more, host=None):
        return ["POST /api/brain HTTP/1.1", f"Host: {host or f'127.0.0.1:{self.port}'}", f"Content-Length: {length}", *more]

    def test_a_stranger_is_refused_before_the_body_is_read(self):
        """본문을 보내지 않아도 바로 거절한다: 들어올 수 없는 요청의 본문을 기다리거나 메모리에 올리지 않는다"""
        self.login()
        for head in (self.post(10_000_000_000), self.post(10_000_000_000, f"Cookie: {self.cookie}", host="evil.example"),
                     self.post(10_000_000_000, f"Cookie: {self.cookie}", "Origin: http://evil.example")):
            with self.subTest(head=head[1:]):
                self.assertEqual(self.raw(head), 403)

    def test_a_refused_request_with_a_small_body_still_gets_its_answer(self):
        for _ in range(5):
            self.assertEqual(self.request("POST", "/api/brain", body=b"x" * 20_000)[0], 403)

    def test_an_oversized_body_is_not_read_into_memory(self):
        self.login()
        self.assertEqual(self.raw(self.post(server.MAX_BODY + 1, f"Cookie: {self.cookie}")), 413)

    def test_a_length_that_is_not_a_number_is_answered(self):
        self.login()
        for length in ("abc", "-1", "1e3"):
            with self.subTest(length=length):
                self.assertEqual(self.raw(self.post(length, f"Cookie: {self.cookie}")), 400)

    def test_a_body_without_a_length_is_refused(self):
        self.login()
        head = ["POST /api/brain HTTP/1.1", f"Host: 127.0.0.1:{self.port}", f"Cookie: {self.cookie}", "Transfer-Encoding: chunked"]
        self.assertEqual(self.raw(head, b"0\r\n\r\n"), 411)

    def test_every_answer_tells_the_browser_to_stay_local(self):
        self.login()
        for path in ("/", "/api/meetings", "/static/app.css"):
            head = self.request("GET", path)[1]
            self.assertIn("default-src 'self'", head["content-security-policy"], path)
            self.assertEqual(head["x-content-type-options"], "nosniff", path)
        self.assertEqual(self.request("GET", "/api/meetings")[1]["cache-control"], "no-store")

    def test_static_files_cannot_leave_their_folder(self):
        self.login()
        self.assertEqual(self.request("GET", "/static/app.js")[0], 200)
        for path in ("/static/../server.py", "/static/..%2Fserver.py", "/static/%2e%2e/server.py", "/static/missing.js",
                     "/static/%EC%97%86%EB%8A%94.js", "/static/.hidden.js"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_unknown_paths_are_not_found(self):
        self.login()
        self.assertEqual(self.request("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.request("POST", "/api/nothing", headers=self.origin())[0], 404)


class MeetingsTest(ServerCase):
    def test_list_and_one_meeting(self):
        self.login()
        status, listed = self.json("GET", "/api/meetings")
        self.assertEqual(status, 200)
        self.assertEqual([m["title"] for m in listed], ["회의"])
        self.assertEqual(listed[0]["stage"], "minutes")
        status, one = self.json("GET", f"/api/meetings/{listed[0]['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(one["transcript"][0]["text"], "안녕하세요")
        self.assertEqual(one["minutes"][0]["kind"], "h1")
        self.assertEqual(one["audio"], "none")  # 이 PC에 녹화가 없다

    def test_unknown_meeting(self):
        self.login()
        self.assertEqual(self.request("GET", "/api/meetings/0000000000000000")[0], 404)


class ListenTest(ServerCase):
    def setUp(self):
        super().setUp()
        write(self.library / "회의.mkv", [np.concatenate([tone(440, 1), silence(1)]), tone(880, 2)])
        self.login()
        self.id = self.meeting_id()

    def state(self):
        return self.json("GET", f"/api/meetings/{self.id}/audio/status")[1]["state"]

    def prepare(self):
        status, answer = self.json("POST", f"/api/meetings/{self.id}/audio/prepare", headers=self.origin())
        self.assertEqual(status, 200)
        deadline = time.time() + 20
        while self.state() == "preparing" and time.time() < deadline:
            time.sleep(0.05)
        return self.state()

    def test_listening_file_is_made_on_request(self):
        self.assertEqual(self.state(), "missing")
        self.assertEqual(self.request("GET", f"/api/meetings/{self.id}/audio")[0], 409)
        self.assertEqual(self.prepare(), "ready")
        status, head, body = self.request("GET", f"/api/meetings/{self.id}/audio")
        self.assertEqual(status, 200)
        self.assertEqual(head["content-type"], "audio/mp4")
        self.assertEqual(head["accept-ranges"], "bytes")
        self.assertEqual(int(head["content-length"]), len(body))
        self.assertGreater(len(body), 1000)

    def test_part_of_the_file_can_be_asked_for(self):
        self.prepare()
        size = len(self.request("GET", f"/api/meetings/{self.id}/audio")[2])
        whole = self.request("GET", f"/api/meetings/{self.id}/audio")[2]
        for asked, first, last in (("bytes=0-99", 0, 99), (f"bytes={size - 50}-", size - 50, size - 1), ("bytes=-10", size - 10, size - 1)):
            status, head, body = self.request("GET", f"/api/meetings/{self.id}/audio", headers={"Range": asked})
            self.assertEqual(status, 206, asked)
            self.assertEqual(head["content-range"], f"bytes {first}-{last}/{size}")
            self.assertEqual(body, whole[first:last + 1])

    def test_range_outside_the_file(self):
        self.prepare()
        size = len(self.request("GET", f"/api/meetings/{self.id}/audio")[2])
        status, head, _ = self.request("GET", f"/api/meetings/{self.id}/audio", headers={"Range": f"bytes={size}-"})
        self.assertEqual(status, 416)
        self.assertEqual(head["content-range"], f"bytes */{size}")

    def test_recording_that_cannot_be_read(self):
        (self.library / "회의.mkv").write_bytes(b"not a recording")
        self.assertEqual(self.prepare(), "failed")

    def test_meeting_without_a_recording_has_nothing_to_listen_to(self):
        (self.library / "회의.mkv").unlink()
        self.assertEqual(self.state(), "none")
        self.assertEqual(self.request("GET", f"/api/meetings/{self.id}/audio")[0], 404)


if __name__ == "__main__":
    unittest.main()


class TitleTest(ServerCase):
    """회의 제목은 나중에 바꿀 수 있다. <이름>_info.json의 title에 적고, 파일 이름은 그대로 둔다."""

    def post(self, path, data):
        return self.json("POST", path, headers=self.origin(), body=json.dumps(data).encode("utf-8"))

    def test_a_new_title_is_kept_in_app_data_and_shown_everywhere(self):
        self.login()
        ident = self.meeting_id()
        status, answer = self.post(f"/api/meetings/{ident}/title", {"title": "  주간 회의  "})
        self.assertEqual(status, 200)
        self.assertEqual(answer["title"], "주간 회의")
        self.assertEqual(answer["id"], ident)   # 파일 이름이 그대로라 가리키는 열쇠도 그대로다
        info = json.loads((self.library / "app-data" / "회의_info.json").read_text(encoding="utf-8"))
        self.assertEqual(info["title"], "주간 회의")
        self.assertEqual(self.json("GET", "/api/meetings")[1][0]["title"], "주간 회의")
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["title"], "주간 회의")
        self.assertTrue((self.library / "회의.srt").is_file())

    def test_an_empty_title_goes_back_to_the_file_name(self):
        self.login()
        ident = self.meeting_id()
        self.post(f"/api/meetings/{ident}/title", {"title": "임시"})
        status, answer = self.post(f"/api/meetings/{ident}/title", {"title": " "})
        self.assertEqual((status, answer["title"]), (200, "회의"))
        self.assertNotIn("title", json.loads((self.library / "app-data" / "회의_info.json").read_text(encoding="utf-8")))

    def test_other_things_in_the_note_stay(self):
        self.login()
        (self.library / "회의_info.json").write_text(json.dumps({"version": 1, "lang": "ja", "terms": "proj"}), encoding="utf-8")
        ident = self.meeting_id()
        self.post(f"/api/meetings/{ident}/title", {"title": "새 이름"})
        info = json.loads((self.library / "회의_info.json").read_text(encoding="utf-8"))
        self.assertEqual((info["lang"], info["terms"], info["title"]), ("ja", "proj", "새 이름"))
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["info"], {"lang": "ja", "terms": "proj"})

    def test_titles_that_cannot_be_shown_are_refused(self):
        self.login()
        ident = self.meeting_id()
        for bad in ("가" * 81, "두 줄\n제목", "탭\t제목", "\x00"):
            status, answer = self.post(f"/api/meetings/{ident}/title", {"title": bad})
            self.assertEqual(status, 409, repr(bad))
            self.assertIn("error", answer)
        self.assertFalse((self.library / "app-data").exists())
        self.assertEqual(self.request("POST", f"/api/meetings/{ident}/title", headers=self.origin(), body=b'{"title": 3}')[0], 400)
        self.assertEqual(self.request("POST", "/api/meetings/0000000000000000/title", headers=self.origin(), body=b'{"title": "x"}')[0], 404)

    def test_a_recording_that_was_not_transcribed_yet_can_be_named_too(self):
        """녹화만 있는 회의: 제목은 결과를 둘 자리(여기서는 녹화 옆)에 적히고, 다시 읽어도 보인다."""
        (self.library / "2026-12-17 100000.mkv").write_bytes(b"")
        self.login()
        ident = next(m["id"] for m in self.json("GET", "/api/meetings")[1] if m["stage"] == "recorded")
        status, answer = self.post(f"/api/meetings/{ident}/title", {"title": "아직 안 받아쓴 회의"})
        self.assertEqual((status, answer["title"], answer["id"], answer["stage"]), (200, "아직 안 받아쓴 회의", ident, "recorded"))
        self.assertTrue((self.library / "app-data" / "2026-12-17 100000_info.json").is_file())
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["title"], "아직 안 받아쓴 회의")

    def test_with_a_library_the_name_goes_where_the_results_will_go(self):
        """회의 보관함을 정해 둔 PC: 녹화만 있는 회의의 제목은 보관함의 <연-월>/<이름>/에 적힌다. 받아쓴 결과도 그 폴더로 간다."""
        recordings, shelf = self.root / "녹화", self.root / "보관함"
        recordings.mkdir()
        shelf.mkdir()
        (recordings / "2026-12-17 100000.mkv").write_bytes(b"")
        self.app.roots, self.app.library = [shelf, recordings], shelf
        self.login()
        ident = self.meeting_id()
        self.assertEqual(self.post(f"/api/meetings/{ident}/title", {"title": "보관함 회의"})[1]["title"], "보관함 회의")
        self.assertTrue((shelf / "2026-12" / "2026-12-17 100000" / "app-data" / "2026-12-17 100000_info.json").is_file())
        self.assertEqual([p.name for p in recordings.iterdir()], ["2026-12-17 100000.mkv"])
        listed = self.json("GET", "/api/meetings")[1]
        self.assertEqual([(m["id"], m["title"], m["stage"]) for m in listed], [(ident, "보관함 회의", "recorded")])
        m = self.app.meeting(ident)
        self.assertEqual(server.actions.output_folder(m, shelf), shelf / "2026-12" / "2026-12-17 100000")   # 제목을 적어도 결과 자리는 그대로다

    def test_a_broken_note_does_not_hide_the_meeting(self):
        self.login()
        (self.library / "회의_info.json").write_text("{ 깨진 파일", encoding="utf-8")
        self.assertEqual(self.json("GET", "/api/meetings")[1][0]["title"], "회의")


def write_video(path, seconds=1):
    """화면(영상) 트랙 하나와 소리 트랙 하나가 든 작은 파일. 어느 OS의 PyAV에도 있는 인코더만 쓴다."""
    import av
    with av.open(str(path), "w", format="mp4") as out:
        video = out.add_stream("mpeg4", rate=5)
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        sound = out.add_stream("aac", rate=16000)
        for i in range(5 * seconds):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), 40 * (i % 5), dtype=np.uint8), format="rgb24")
            out.mux(video.encode(frame))
        wave = (tone(440, seconds) * 0.5).astype(np.float32).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(wave, format="flt", layout="mono")
        frame.sample_rate = 16000
        resampler = av.AudioResampler(format=sound.format, layout="mono", rate=16000)
        for part in resampler.resample(frame):
            out.mux(sound.encode(part))
        out.mux(video.encode(None))
        out.mux(sound.encode(None))


class ScreenTest(ServerCase):
    """화면이 든 녹화는 영상을 볼 수 있다. 녹화 원본을 그대로(구간 요청으로) 내보내고, 소리는 섞은 듣기용 파일을 쓴다."""

    def setUp(self):
        super().setUp()
        write_video(self.library / "회의.mp4")
        write(self.library / "2026-12-17 100000.mkv", [tone(440, 1)])
        self.login()
        listed = self.json("GET", "/api/meetings")[1]
        self.seen = next(m["id"] for m in listed if m["base"] == "회의")
        self.heard = next(m["id"] for m in listed if m["base"] != "회의")

    def test_the_meeting_says_whether_there_is_a_picture(self):
        self.assertIs(self.json("GET", f"/api/meetings/{self.seen}")[1]["video"], True)
        self.assertIs(self.json("GET", f"/api/meetings/{self.heard}")[1]["video"], False)

    def test_the_recording_itself_is_served_in_ranges(self):
        size = (self.library / "회의.mp4").stat().st_size
        status, head, data = self.request("GET", f"/api/meetings/{self.seen}/video")
        self.assertEqual((status, head["content-type"], head["accept-ranges"], len(data)), (200, "video/mp4", "bytes", size))
        status, head, data = self.request("GET", f"/api/meetings/{self.seen}/video", headers={"Range": "bytes=10-19"})
        self.assertEqual((status, head["content-range"], len(data)), (206, f"bytes 10-19/{size}", 10))
        self.assertEqual(data, (self.library / "회의.mp4").read_bytes()[10:20])
        self.assertEqual(self.request("GET", f"/api/meetings/{self.seen}/video", headers={"Range": f"bytes={size}-"})[0], 416)

    def test_a_recording_without_a_picture_has_no_video(self):
        self.assertEqual(self.request("GET", f"/api/meetings/{self.heard}/video")[0], 404)
        self.assertEqual(self.request("GET", "/api/meetings/0000000000000000/video")[0], 404)

    def test_a_meeting_whose_recording_is_gone_has_no_video(self):
        (self.library / "회의.mp4").unlink()
        self.assertIs(self.json("GET", f"/api/meetings/{self.seen}")[1]["video"], False)
        self.assertEqual(self.request("GET", f"/api/meetings/{self.seen}/video")[0], 404)

    def test_the_video_needs_the_same_door(self):
        self.cookie = None
        self.assertEqual(self.request("GET", f"/api/meetings/{self.seen}/video")[0], 403)


class RunRecordTest(ServerCase):
    """언제 돌렸고 얼마나 걸렸는지를 회의의 정보 파일에 적어 둔다(앱을 껐다 켜도 남는다. 쌓이는 로그가 아니라 마지막 한 번).
    회의의 날짜가 어디서 왔는지도 알려 준다: 녹화 도구가 붙인 이름의 시각인지, 파일이 저장된 때인지."""

    def setUp(self):
        super().setUp()
        write(self.library / "2026-12-17 100000.mkv", [tone(440, 1)])
        write(self.library / "가져온 회의.mkv", [tone(440, 1)])
        self.login()
        listed = self.json("GET", "/api/meetings")[1]
        self.named = next(m for m in listed if m["base"].startswith("2026"))
        self.brought = next(m for m in listed if m["base"] == "가져온 회의")

    def test_the_date_says_where_it_came_from(self):
        self.assertEqual((self.named["dated_by"], self.named["started"]), ("name", "2026-12-17T10:00:00"))
        self.assertEqual(self.brought["dated_by"], "file")

    def test_the_last_run_is_kept_with_the_meeting(self):
        ident = self.brought["id"]
        self.assertIsNone(self.json("GET", f"/api/meetings/{ident}")[1]["last_run"])
        self.app._job_done({"key": ident, "kind": "all", "state": "done", "started": 1797500000.0, "ended": 1797500181.4})
        run = self.json("GET", f"/api/meetings/{ident}")[1]["last_run"]
        self.assertEqual((run["kind"], run["state"], run["seconds"]), ("all", "done", 181))
        self.assertEqual(datetime.fromisoformat(run["ended"]) - datetime.fromisoformat(run["started"]), timedelta(seconds=181))
        self.app._job_done({"key": ident, "kind": "minutes", "state": "failed", "started": 1797500300.0, "ended": 1797500310.0})
        self.assertEqual(self.json("GET", f"/api/meetings/{ident}")[1]["last_run"]["state"], "failed")   # 마지막 한 번만 남는다

    def test_jobs_that_are_not_about_a_meeting_or_never_started_leave_nothing(self):
        self.app._job_done({"key": "pull", "kind": "pull", "state": "done", "started": 1.0, "ended": 2.0})
        self.app._job_done({"key": self.brought["id"], "kind": "all", "state": "cancelled", "started": None, "ended": 5.0})
        self.assertIsNone(self.json("GET", f"/api/meetings/{self.brought['id']}")[1]["last_run"])
        self.assertEqual([p.name for p in self.library.iterdir() if p.name.endswith(".json")], [])


class TranslateTest(ServerCase):
    """번역해 보기: 번역 모델로 순서대로 번역해 답하고, 캐시 폴더에 남긴다. 회의 폴더의 파일은 건드리지 않는다."""

    LONG = ("# Speaker separation (estimated) — speakers: 2 / source: x.mov\n\n"
            "[00:00:01] Speaker A: 첫째 발언입니다\n\n[00:00:05] Speaker A: 둘째 발언입니다\n\n"
            "[00:00:09] Speaker B: はい、分かりました\n\n[00:00:12] Speaker B: 셋째 발언입니다\n\n[00:00:15] Speaker A: OK\n\n")

    def setUp(self):
        super().setUp()
        self.login()
        self.ident = self.json("GET", "/api/meetings")[1][0]["id"]
        self.asked = []

        def fake(lang, items):
            self.asked.append((lang, dict(items)))
            return {i: f"<{lang}> {text}" for i, text in items.items()}, "가짜 모델"

        self.app.translator = fake
        self.app.translate_budget = lambda: 1200
        self.app.translate_width = lambda: 1   # 하나씩 묻는 모델 (이 PC의 설정을 읽지 않게)

    def ask(self, **body):
        return self.json("POST", f"/api/meetings/{self.ident}/translate", headers=self.origin(), body=json.dumps(body).encode())

    def status(self):
        return self.json("GET", f"/api/meetings/{self.ident}")[1]["translation"]

    def long(self):
        (self.library / "회의_speakers.txt").write_text(self.LONG, encoding="utf-8")

    SIX = ("# Speaker separation (estimated) — speakers: 2 / source: x.mov\n\n"
           "[00:00:01] Speaker A: 첫째 발언입니다\n\n[00:00:05] Speaker A: 둘째 발언입니다\n\n"
           "[00:00:09] Speaker B: 셋째 발언입니다\n\n[00:00:12] Speaker B: 넷째 발언입니다\n\n"
           "[00:00:15] Speaker A: 다섯째 발언입니다\n\n[00:00:19] Speaker A: 여섯째 발언입니다\n\n")

    def six(self, width=3):
        """화자가 두 줄씩 말한 여섯 줄: 한도 20자에서는 토막 셋([0, 1], [2, 3], [4, 5])이 된다"""
        (self.library / "회의_speakers.txt").write_text(self.SIX, encoding="utf-8")
        self.app.translate_budget = lambda: 20
        self.app.translate_width = lambda: width

    def test_looking_at_what_is_kept_asks_no_model(self):
        status, got = self.ask(what="transcript", lang="en", start=0, kept=True)       # 언어를 고르기만 했을 때: 해 둔 것만 본다
        self.assertEqual((status, got["items"], got["next"], got["need"], got["done"], self.asked), (200, [], 0, 2, 0, []))
        told = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((told["asked"], told["got"]), (2, 2))   # 이번에 물은 줄과 받은 줄 (화면의 진행 기록이 쓴다)
        status, got = self.ask(what="transcript", lang="en", start=0, kept=True)
        self.assertEqual((len(got["items"]), got["next"], got["done"], got["model"], len(self.asked)), (2, None, 2, "가짜 모델", 1))
        self.assertEqual((got["asked"], got["got"]), (0, 0))     # 보기만 했다
        self.long()
        self.ask(what="transcript", lang="en", start=0)                                # 긴 것: 첫 토막만
        self.app.translate_budget = lambda: 10
        self.app.forget_translation(self.app.meeting(self.ident), "transcript", "en")
        first = self.ask(what="transcript", lang="en", start=0)[1]
        status, got = self.ask(what="transcript", lang="en", start=0, kept=True)
        self.assertEqual(([it["i"] for it in got["items"]], got["next"]), ([it["i"] for it in first["items"]], first["next"]))

    def test_the_transcript_in_order(self):
        status, got = self.ask(what="transcript", lang="en", start=0)
        self.assertEqual(status, 200)
        self.assertEqual((got["end"], got["next"], got["need"], got["done"], got["model"]), (1, None, 2, 2, "가짜 모델"))
        self.assertEqual(got["items"], [{"i": 0, "text": "<en> 안녕하세요"}, {"i": 1, "text": "<en> 시작하겠습니다"}])   # 화자 이름과 ※ 표시는 보내지 않는다
        self.assertEqual(self.asked, [("en", {0: "안녕하세요", 1: "시작하겠습니다"})])

    def test_lines_already_in_that_language_are_not_sent(self):
        self.long()
        got = self.ask(what="transcript", lang="ko", start=0)[1]
        self.assertEqual(self.asked, [("ko", {2: "はい、分かりました", 4: "OK"})])
        self.assertEqual(([i["i"] for i in got["items"]], got["end"], got["next"], got["need"], got["done"]), ([2, 4], 4, None, 2, 2))
        status, got = self.ask(what="transcript", lang="ko", start=0)   # 다 됐다: 묻지 않는다
        self.assertEqual((len(self.asked), got["next"], [i["i"] for i in got["items"]]), (1, None, [2, 4]))

    def test_it_stops_where_the_speaker_changes_and_goes_on_from_there(self):
        self.long()
        self.app.translate_budget = lambda: 20   # 화자A의 두 발언(8자씩)까지 들어가고, 화자B의 첫 발언은 넘친다
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual(([i["i"] for i in got["items"]], got["end"], got["next"], got["done"]), ([0, 1], 1, 2, 2))
        got = self.ask(what="transcript", lang="en", start=got["next"])[1]
        self.assertEqual(([i["i"] for i in got["items"]], got["end"], got["next"]), ([2, 3], 3, None))   # 「OK」는 이미 영어다
        self.assertEqual([sorted(items) for _, items in self.asked], [[0, 1], [2, 3]])

    def test_another_vendors_model_gets_several_parts_at_once(self):
        """다른 회사의 모델에는 토막 셋을 동시에 묻는다: 기다리는 시간이 토막 하나만큼이다. 답은 순서대로 한 번에 온다."""
        self.six()
        together = threading.Barrier(3)

        def fake(lang, items):
            together.wait(timeout=5)   # 셋이 같이 와 있어야 지나간다 (하나씩 물으면 여기서 깨진다)
            self.asked.append(sorted(items))
            return {i: f"<{lang}> {text}" for i, text in items.items()}, "가짜 모델"

        self.app.translator = fake
        status, got = self.ask(what="transcript", lang="en", start=0)
        self.assertEqual((status, sorted(self.asked)), (200, [[0, 1], [2, 3], [4, 5]]))
        self.assertEqual(([i["i"] for i in got["items"]], got["end"], got["next"], got["done"]), ([0, 1, 2, 3, 4, 5], 5, None, 6))
        self.assertEqual((got["asked"], got["got"], got["model"]), (6, 6, "가짜 모델"))
        self.assertEqual(got["items"][5]["text"], "<en> 여섯째 발언입니다")

    def test_a_model_on_this_computer_still_gets_one_part_at_a_time(self):
        self.six(width=1)
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((self.asked, got["end"], got["next"]), ([("en", {0: "첫째 발언입니다", 1: "둘째 발언입니다"})], 1, 2))

    def test_how_many_parts_at_once_comes_from_the_settings(self):
        import settings
        import translate
        from app import server

        base = settings.load()
        for provider, want in (("claude", translate.PARALLEL), ("codex", translate.PARALLEL), ("ollama", 1), ("same", 1)):
            conf = {**base, "brain": {**base["brain"], "provider": "ollama"}, "translate": {"provider": provider, "model": ""}}
            with mock.patch.object(settings, "load", return_value=conf):
                self.assertEqual(server._translate_width(), want, provider)

    def test_a_part_that_could_not_be_read_stops_the_round_there(self):
        """동시에 물은 토막 가운데 하나의 답을 읽지 못하면: 그 앞까지 받고, 그 토막은 첫 줄만 다시 묻고(전과 같다), 뒤 토막의 답은 버린다.
        뒤의 것을 적어 두면 화면에 가지 않는 줄이 생긴다(end보다 뒤). 다음 요청이 다시 묻는다."""
        self.six()

        def fake(lang, items):
            self.asked.append(sorted(items))
            return ({} if sorted(items) == [2, 3] else {i: f"ok{i}" for i in items}), "가짜 모델"

        self.app.translator = fake
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual(sorted(self.asked), [[0, 1], [2], [2, 3], [4, 5]])
        self.assertEqual(([i["i"] for i in got["items"]], got["end"], got["next"], got["done"]), ([0, 1, 2], 2, 3, 3))
        self.assertEqual((got["asked"], got["got"]), (3, 3))   # 받아 적은 것: 첫 토막 두 줄과 다시 물은 한 줄
        self.asked.clear()
        got = self.ask(what="transcript", lang="en", start=got["next"])[1]
        self.assertEqual((sorted(self.asked), [i["i"] for i in got["items"]], got["next"], got["done"]), ([[3], [4, 5]], [3, 4, 5], None, 6))

    def test_when_one_part_fails_the_parts_before_it_are_kept(self):
        import brain

        self.six()

        def fake(lang, items):
            if sorted(items) == [2, 3]:
                raise brain.BrainError("한도를 넘었습니다.")
            self.asked.append(sorted(items))
            return {i: f"ok{i}" for i in items}, "가짜 모델"

        self.app.translator = fake
        status, got = self.ask(what="transcript", lang="en", start=0)
        self.assertEqual(status, 409)
        self.assertIn("한도를 넘었습니다.", got["error"])
        kept = self.ask(what="transcript", lang="en", start=0, kept=True)[1]
        self.assertEqual(([i["i"] for i in kept["items"]], kept["next"], kept["done"]), ([0, 1], 2, 2))   # 뒤 토막([4, 5])의 답은 버렸다
        self.app.translator = lambda lang, items: (self.asked.append(sorted(items)) or {i: f"ok{i}" for i in items}, "가짜 모델")
        self.asked.clear()
        got = self.ask(what="transcript", lang="en", start=0)[1]   # 화면은 멈춘 곳(처음)부터 다시 묻는다: 적어 둔 줄은 묻지 않는다
        self.assertEqual((sorted(self.asked), [i["i"] for i in got["items"]], got["next"]), ([[2, 3], [4, 5]], [0, 1, 2, 3, 4, 5], None))

    def test_the_minutes_come_ready_to_draw(self):
        status, got = self.ask(what="minutes", lang="ja", start=0)
        self.assertEqual(status, 200)
        blocks = self.json("GET", f"/api/meetings/{self.ident}")[1]["minutes"]
        self.assertEqual((got["end"], got["next"]), (len(blocks) - 1, None))
        topic = next(i for i in got["items"] if "[00:00:01]" in i["text"])
        self.assertEqual(topic["text"], "<ja> [00:00:01] 일정")
        self.assertEqual(topic["parts"], [{"text": "<ja> "}, {"text": "00:00:01", "t": 1}, {"text": " 일정"}])   # 시각은 누를 수 있게 남는다

    def test_the_meeting_says_what_language_it_is_in_and_what_is_done(self):
        self.long()
        before = self.status()["transcript"]
        self.assertEqual(before["main"], "ko")
        self.assertEqual(before["langs"], {"ko": {"need": 2, "done": 0}, "ja": {"need": 4, "done": 0}, "en": {"need": 4, "done": 0}, "zh": {"need": 5, "done": 0}})
        self.ask(what="transcript", lang="ko", start=0)
        self.assertEqual(self.status()["transcript"]["langs"]["ko"], {"need": 2, "done": 2})
        self.assertEqual(self.status()["minutes"]["main"], "ko")
        (self.library / "회의_minutes.md").unlink()
        self.assertNotIn("minutes", self.status())

    def test_what_was_translated_is_kept_even_after_the_app_restarts(self):
        first = self.ask(what="transcript", lang="en", start=0)[1]
        again = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((first["items"], len(self.asked)), (again["items"], 1))
        kept = list((self.root / "cache" / "translate").iterdir())
        self.assertEqual([p.name for p in kept], [f"{self.ident}.transcript.en.json"])
        self.app._translated.clear()   # 앱을 껐다 켠 것처럼: 메모리의 것은 없다
        again = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((again["items"], again["model"], len(self.asked)), (first["items"], "가짜 모델", 1))
        self.ask(what="transcript", lang="ja", start=0)   # 다른 언어는 따로
        self.assertEqual([lang for lang, _ in self.asked], ["en", "ja"])

    def test_a_changed_original_is_translated_again(self):
        self.ask(what="transcript", lang="en", start=0)
        path = self.library / "회의_speakers.txt"
        before = path.stat().st_mtime_ns
        path.write_text(SPEAKERS.replace("안녕하세요", "반갑습니다"), encoding="utf-8")   # 크기는 같다: 바뀐 것은 고친 시각으로 안다
        os.utime(path, ns=(before + 10**9, before + 10**9))   # 시계의 눈금이 굵은 PC에서도 시각이 달라지게
        self.app._translated.clear()
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual(got["items"][0]["text"], "<en> 반갑습니다")

    def test_forgetting_a_translation(self):
        self.ask(what="transcript", lang="en", start=0)
        status, got = self.ask(what="transcript", lang="en", forget=True)
        self.assertEqual((status, got["transcript"]["langs"]["en"]), (200, {"need": 2, "done": 0}))
        self.assertEqual(list((self.root / "cache" / "translate").iterdir()), [])
        self.ask(what="transcript", lang="en", start=0)
        self.assertEqual(len(self.asked), 2)

    def test_a_line_the_model_left_out_is_passed_over_and_asked_again_next_time(self):
        self.app.translator = lambda lang, items: ({i: "ok" for i in items if i != 1}, "가짜 모델")
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((got["items"], got["end"], got["next"], got["done"]), ([{"i": 0, "text": "ok"}], 1, None, 1))
        self.assertEqual((got["asked"], got["got"]), (2, 1))   # 두 줄을 물었고 한 줄이 번역되지 않았다
        self.app.translator = lambda lang, items: (self.asked.append(sorted(items)) or {i: "late" for i in items}, "가짜 모델")
        self.assertEqual(self.ask(what="transcript", lang="en", start=0)[1]["items"][1]["text"], "late")
        self.assertEqual(self.asked, [[1]])

    def test_an_answer_that_could_not_be_read_is_asked_again_for_the_first_line_only(self):
        def fake(lang, items):
            self.asked.append(sorted(items))
            return ({i: "ok" for i in items} if len(items) == 1 else {}), "가짜 모델"

        self.app.translator = fake
        got = self.ask(what="transcript", lang="en", start=0)[1]
        self.assertEqual((self.asked, got["items"], got["end"], got["next"]), ([[0, 1], [0]], [{"i": 0, "text": "ok"}], 0, 1))

    def test_the_meeting_folder_is_not_touched(self):
        before = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in self.library.iterdir())
        self.ask(what="transcript", lang="en", start=0)
        self.ask(what="minutes", lang="en", start=0)
        self.assertEqual(sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in self.library.iterdir()), before)

    def test_without_a_model_or_when_it_fails_it_says_why(self):
        import brain
        from app import actions

        self.app.translator = mock.Mock(side_effect=actions.Refused("모델이 연결돼 있지 않습니다."))
        self.assertEqual(self.ask(what="transcript", lang="en", start=0), (409, {"error": "모델이 연결돼 있지 않습니다."}))
        self.app.translator = mock.Mock(side_effect=brain.BrainError("서버가 답하지 않습니다."))
        self.assertEqual(self.ask(what="transcript", lang="en", start=0)[0], 409)

    def test_bad_requests(self):
        for body in ({"what": "speakers", "lang": "en"}, {"what": "transcript", "lang": "xx"}, {"what": "transcript"}, {"lang": "en"},
                     {"what": "transcript", "lang": "en", "start": "0"}, {"what": "transcript", "lang": "en", "extra": 1}):
            self.assertEqual(self.request("POST", f"/api/meetings/{self.ident}/translate", headers=self.origin(), body=json.dumps(body).encode())[0], 400, body)
        self.assertEqual(self.request("POST", "/api/meetings/0000000000000000/translate", headers=self.origin(), body=b'{"what":"minutes","lang":"en"}')[0], 404)
        self.assertEqual(self.asked, [])

    def test_a_meeting_without_minutes_has_nothing_to_translate(self):
        (self.library / "회의_minutes.md").unlink()
        status, got = self.ask(what="minutes", lang="en", start=0)
        self.assertEqual(status, 409)
        self.assertEqual(self.asked, [])


class TranslateModelTest(ServerCase):
    """번역 모델: 바꿔 끼우지 않은 서버가 설정을 읽어 모델을 부른다(파일 고르기에서 놓쳤던 것). 설정은 임시 폴더로 돌린다."""

    def setUp(self):
        import os
        import support

        super().setUp()
        patch = mock.patch.dict(os.environ, support.env(self.root), clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.login()
        self.ident = self.json("GET", "/api/meetings")[1][0]["id"]

    def ask(self, **body):
        return self.json("POST", f"/api/meetings/{self.ident}/translate", headers=self.origin(), body=json.dumps(body).encode())

    def save(self, **body):
        return self.json("POST", "/api/translate", headers=self.origin(), body=json.dumps(body).encode())

    def test_the_server_really_asks_the_connected_model(self):
        import brain

        made = []

        class Fake:
            label = "가짜 (ollama)"

            def ask(self, system, user, schema=None):
                return json.dumps({"items": [{"i": it["i"], "text": "hello"} for it in json.loads(user)["items"]]})

        def make(conf):
            made.append((conf["provider"], conf["model"]))
            return Fake() if conf["provider"] != "none" else None

        with mock.patch.object(brain, "make", side_effect=make):
            status, got = self.ask(what="transcript", lang="en", start=0)   # 연결이 없다 (provider = none)
            self.assertEqual(status, 409)
            self.assertIn("설정", got["error"])
            self.assertEqual(self.save(provider="ollama", model="other:7b")[0], 200)
            status, got = self.ask(what="transcript", lang="en", start=0)
        self.assertEqual((status, got["items"][0], got["model"]), (200, {"i": 0, "text": "hello"}, "가짜 (ollama)"))
        self.assertEqual(made[-1], ("ollama", "other:7b"))

    def test_choosing_the_model_for_translation(self):
        import home
        import settings
        import vendors
        from app import connect

        status, now = self.json("GET", "/api/translate")
        self.assertEqual((status, now["provider"], now["label"], now["problem"]), (200, "same", None, None))
        status, now = self.save(provider="ollama", model="other:7b")
        self.assertEqual((status, now["provider"], now["model"]), (200, "ollama", "other:7b"))
        self.assertIn("other:7b", now["label"])
        self.assertEqual(settings.load()["translate"], {"provider": "ollama", "model": "other:7b"})
        self.assertEqual(settings.load()["brain"]["provider"], "none")   # 회의록 모델은 그대로다
        self.assertEqual(self.save(provider="same", model="other:7b")[1]["model"], "")
        for bad in ({"provider": "ollama", "model": ""}, {"provider": "nope", "model": "x"}, {"provider": "claude", "model": "gpt"}):
            self.assertEqual(self.save(**bad)[0], 409, bad)
        self.assertEqual(self.request("POST", "/api/translate", headers=self.origin(), body=b'{"provider": 1}')[0], 400)
        self.assertEqual(settings.load()["translate"]["provider"], "same")
        # 연결해 둔 Claude: 도구가 있을 때와 없어졌을 때 (진짜 PC를 보지 않는다)
        self.assertEqual(self.save(provider="claude", model="opus")[0], 409)           # 연결을 확인하지 않은 것은 고를 수 없다
        home.write_table("vendors", {"connected": ["claude"]})
        with mock.patch.object(vendors, "find", return_value=("/bin/claude", "path")):
            there = connect.translate_save({"provider": "claude", "model": "opus"})
        self.assertEqual(there["label"], "Claude opus")
        with mock.patch.object(vendors, "find", return_value=(None, None)):
            gone = connect.translate_status()
        self.assertEqual(gone["label"], None)
        self.assertIn("Claude", gone["problem"])
        self.assertTrue(home.machine_config_path().is_relative_to(self.root))

    def test_a_model_name_the_settings_file_cannot_hold_is_refused_and_nothing_is_written(self):
        import settings

        self.assertEqual(self.save(provider="ollama", model="other:7b")[0], 200)
        for bad in ("x'\n[brain]\nprovider = 'command'", "a\rb", "a\tb", "a\x7fb", "a\u2028b", "m" * 201):
            with self.subTest(bad):
                status, got = self.save(provider="ollama", model=bad)
                self.assertEqual((status, got["error"]), (409, "모델 이름이나 주소를 읽지 못했습니다."))
                self.assertEqual(settings.load()["translate"], {"provider": "ollama", "model": "other:7b"})   # 설정 파일이 그대로 읽힌다
        self.assertEqual(self.json("GET", "/api/translate")[0], 200)


class ListenCopiesTest(ServerCase):
    """듣기용 사본(회의 소리 전체)은 원본이 있는 동안만 둔다: 앱 밖에서 녹화를 지우거나 이름을 바꾸면 켤 때 치운다"""

    def setUp(self):
        from app import audio

        super().setUp()
        self.media = self.library / "회의.wav"
        self.media.write_bytes(b"RIFF")
        self.cache = self.app.cache_dir
        (self.cache / "translate").mkdir(parents=True)
        self.mine = audio.listen_path(self.media, self.cache)
        self.kept = self.cache / "translate" / "x.minutes.en.json"
        self.stale, self.part = self.cache / ("0" * 20 + ".m4a"), self.cache / ("1" * 20 + ".part")
        for p in (self.mine, self.kept, self.stale, self.part):
            p.write_bytes(b"0")

    def left(self):
        return sorted(p.name for p in self.cache.rglob("*") if p.is_file())

    def test_copies_whose_recording_is_gone_are_removed_and_the_rest_stay(self):
        self.assertEqual(self.app.sweep_listen(), 2)
        self.assertEqual(self.left(), sorted([self.mine.name, self.kept.name]))
        self.media.unlink()   # 앱 밖에서 지웠다
        self.assertEqual(self.app.sweep_listen(), 1)
        self.assertEqual(self.left(), [self.kept.name])   # 해 둔 번역은 건드리지 않는다

    def test_nothing_is_removed_while_a_folder_cannot_be_seen(self):
        self.app.roots = [self.library, self.root / "빠진 디스크"]   # 외장 디스크를 뽑아 둔 때: 거기 회의의 사본인지 알 수 없다
        self.assertEqual(self.app.sweep_listen(), 0)
        self.assertEqual(len(self.left()), 4)

    def test_nothing_is_removed_while_a_folder_cannot_be_opened(self):
        real = os.scandir

        def scandir(path="."):   # 폴더는 있는데 열어 주지 않는다 (macOS가 막은 폴더)
            if Path(path) == self.library:
                raise PermissionError(1, "Operation not permitted")
            return real(path)

        with mock.patch("os.scandir", scandir):
            self.assertEqual(self.app.sweep_listen(), 0)
        self.assertEqual(len(self.left()), 4)

    def test_a_piece_being_written_for_a_known_recording_stays(self):
        writing = self.mine.with_suffix(".part")   # 다른 서버가 지금 만드는 중일 수 있다
        writing.write_bytes(b"0")
        self.assertEqual(self.app.sweep_listen(), 2)
        self.assertEqual(self.left(), sorted([self.mine.name, writing.name, self.kept.name]))

    def test_without_a_cache_folder_there_is_nothing_to_do(self):
        shutil.rmtree(self.cache)
        self.assertEqual(self.app.sweep_listen(), 0)


class StaticNamesTest(unittest.TestCase):
    """화면의 스크립트들은 한 전역 공간을 같이 쓴다. 같은 이름의 함수를 두 번 선언하면 뒤의 것이 조용히 이긴다
    (실제로 겪었다: 새로 넣은 clock이 발언의 시각을 그리던 clock을 덮어 「오전 09:00:01」처럼 나왔다). 문법 검사는 이것을 잡지 못한다."""

    def test_no_function_is_declared_twice(self):
        import re

        static = Path(server.__file__).resolve().parent / "static"
        seen = {}
        for script in sorted(static.glob("*.js")):
            for hit in re.finditer(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", script.read_text(encoding="utf-8"), re.M):
                seen.setdefault(hit.group(1), []).append(script.name)
        self.assertEqual({name: where for name, where in seen.items() if len(where) > 1}, {})
        self.assertGreater(len(seen), 50)


class MediaFactsTest(ServerCase):
    """녹화의 길이와 크기: 받아쓰기 전에도 목록·회의 머리·듣기 막대에서 미리 보인다. 길이는 녹화 파일에서 읽는다(자막의 끝이 아니다)."""

    def setUp(self):
        super().setUp()
        write_video(self.library / "회의.mp4", seconds=3)
        write(self.library / "2026-12-17 100000.mkv", [tone(440, 2)])
        self.login()

    def listed(self):
        return {m["base"]: m for m in self.json("GET", "/api/meetings")[1]}

    def test_the_list_and_the_meeting_tell_the_length_and_size_of_the_recording(self):
        got = self.listed()
        # write_video의 소리는 48kHz 표본을 16kHz로 적어 화면(3초)보다 세 배 길다: 녹화의 길이는 가장 긴 트랙이다
        self.assertEqual((got["회의"]["length"], got["회의"]["size"]), (9, (self.library / "회의.mp4").stat().st_size))
        self.assertEqual(got["2026-12-17 100000"]["length"], 2)
        self.assertEqual(got["2026-12-17 100000"]["size"], (self.library / "2026-12-17 100000.mkv").stat().st_size)
        one = self.json("GET", f"/api/meetings/{got['회의']['id']}")[1]
        self.assertEqual((one["length"], one["size"]), (9, got["회의"]["size"]))

    def test_a_meeting_without_a_recording_here_has_neither(self):
        (self.library / "회의.mp4").unlink()
        got = self.listed()["회의"]
        self.assertEqual((got["length"], got["size"]), (None, None))
        self.assertEqual(got["duration"], 69)   # 자막의 끝은 그대로 준다

    def test_a_file_that_cannot_be_read_still_has_a_size(self):
        (self.library / "회의.mp4").write_bytes(b"not a movie" * 100)
        got = self.listed()["회의"]
        self.assertEqual((got["length"], got["size"]), (None, 1100))

    def test_a_changed_recording_is_read_again(self):
        self.assertEqual(self.listed()["2026-12-17 100000"]["length"], 2)
        path = self.library / "2026-12-17 100000.mkv"
        path.unlink()
        write(path, [tone(440, 4)])
        self.assertEqual(self.listed()["2026-12-17 100000"]["length"], 4)
