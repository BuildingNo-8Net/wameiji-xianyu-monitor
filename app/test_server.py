"""python -m unittest test_server   （公网口的门禁：不登录什么都拿不到）"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from datetime import datetime

os.environ.pop("KURO_PORT", None)  # 测试里写的是默认端口
import cli
import core
import discover
import server

PW = "test-pass-1"


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = server.store, server.finder
        server.store = core.Store(Path(self.tmp.name) / "t.db")
        server.finder = discover.Finder(server.store)
        server.guard = server.Guard()
        server.set_password(PW)
        self.pub, self.loc = (ThreadingHTTPServer(("127.0.0.1", 0), h) for h in (server.PublicHandler, server.Handler))
        for s in (self.pub, self.loc):
            threading.Thread(target=s.serve_forever, daemon=True).start()

    def tearDown(self):
        for s in (self.pub, self.loc):
            s.shutdown()
            s.server_close()
        server.store, server.finder = self.old
        self.tmp.cleanup()

    def req(self, path, body=None, cookie="", ip="1.1.1.1", srv=None, **hdr):
        h = {"X-Client-IP": ip, "Cookie": cookie, **({"X-Kuro": "1"} if body is not None else {}), **{k.replace("_", "-"): v for k, v in hdr.items()}}
        r = urllib.request.Request(f"http://127.0.0.1:{(srv or self.pub).server_port}{path}", json.dumps(body).encode() if body is not None else None, h)
        try:
            with urllib.request.urlopen(r, timeout=5) as x:
                return x.status, x.read().decode(), x.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    def login(self):
        code, _, h = self.req("/api/login", {"password": PW})
        self.assertEqual(code, 200)
        c = h["Set-Cookie"]
        self.assertTrue("HttpOnly" in c and "Secure" in c and "SameSite=Lax" in c)
        return c.split(";")[0]

    def test_everything_locked_without_login(self):
        self.assertIn("password", self.req("/")[1])
        for p in ("/app.js", "/app.webmanifest", "/api/state", "/index.html", "/data/kuro.db", "/../server.py"):
            self.assertEqual(self.req(p)[0], 401, p)
        for p in ("/api/check", "/api/fees", "/api/password", "/api/open-login", "/api/seed", "/api/rules", "/api/startup"):
            self.assertEqual(self.req(p, {"password": "hacked1"})[0], 401, p)
        self.assertEqual(self.req("/api/state", cookie="kuro=guess")[0], 401)
        self.assertEqual(self.req("/api/state", Host="127.0.0.1:8790")[0], 401)

    def test_login_logout_and_password_change(self):
        c = self.login()
        self.assertEqual(self.req("/api/state", cookie=c)[0], 200)
        self.req("/api/logout", {}, c)
        self.assertEqual(self.req("/api/state", cookie=c)[0], 401)
        c = self.login()
        self.assertEqual(self.req("/api/password", {"password": "123"}, c)[0], 400)
        self.assertEqual(self.req("/api/password", {"password": "another-1"}, c)[0], 200)
        self.assertEqual(self.req("/api/state", cookie=c)[0], 401)
        self.assertEqual(self.req("/api/login", {"password": PW})[0], 401)

    def test_guessing_is_throttled(self):
        for _ in range(5):
            self.assertEqual(self.req("/api/login", {"password": "x"})[0], 401)
        self.assertEqual(self.req("/api/login", {"password": PW})[0], 429)
        self.assertEqual(self.req("/api/login", {"password": PW}, ip="2.2.2.2")[0], 200)
        for i in range(35):
            self.req("/api/login", {"password": "x"}, ip=f"3.3.3.{i}")
        self.assertEqual(self.req("/api/login", {"password": PW}, ip="4.4.4.4")[0], 429)

    def test_cross_site_and_rebinding_blocked(self):
        c = self.login()
        self.assertEqual(self.req("/api/fees", {"rate": 1}, c, X_Kuro="0")[0], 403)
        self.assertEqual(self.req("/", srv=self.loc, Host="evil.com")[0], 403)
        self.assertEqual(self.req("/api/state", srv=self.loc, Host="evil.com")[0], 401)
        self.assertEqual(self.req("/api/state", srv=self.loc, Host="127.0.0.1:8790")[0], 200)

    def test_state_not_modified_and_bad_input(self):
        c = self.login()
        v = json.loads(self.req("/api/state", cookie=c)[1])["v"]
        self.assertEqual(json.loads(self.req("/api/state?v=" + v, cookie=c)[1]), {"same": True})
        self.assertEqual(self.req("/api/seed", {"label": "x"}, c)[0], 400)
        self.assertEqual(self.req("/api/picks", [], c)[0], 400)
        self.assertEqual(self.req("/api/nope", {}, c)[0], 404)

    def test_cloud_copy_needs_key_and_has_no_password(self):
        key, old = "k" * 40, server.sync_ok
        c = self.login()
        for bad in ("", "x", key):
            self.assertEqual(self.req("/api/export", X_Kuro_Sync=bad)[0], 401)
        server.sync_ok = lambda k: k == key
        try:
            code, body, _ = self.req("/api/export", X_Kuro_Sync=key)
            self.assertEqual(self.req("/api/export", cookie=c)[0], 404)
            self.assertEqual(self.req("/api/export", srv=self.loc, X_Kuro_Sync=key)[0], 401)
        finally:
            server.sync_ok = old
        d = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(list(d["sessions"]), [server.sha(c.split("=")[1])])
        self.assertIn("/app.js", d["files"])
        self.assertNotIn(server.store.get("password"), body)
        self.assertNotIn(c.split("=")[1], body)

    def test_quit_only_on_this_computer(self):
        old, hit = server.quit_all, threading.Event()
        server.quit_all = hit.set
        try:
            self.assertEqual(self.req("/api/quit", {}, self.login())[0], 404)
            self.assertFalse(hit.is_set())
            self.assertEqual(self.req("/api/quit", {}, srv=self.loc, Host="127.0.0.1:8790")[0], 200)
            self.assertTrue(hit.wait(2))
        finally:
            server.quit_all = old

    def test_account_names_stay_on_this_computer(self):
        old, server.profiles = server.profiles, lambda: [{"id": "P1", "name": "我的账号", "default": True}]
        try:
            self.assertEqual(self.req("/api/profiles", cookie=self.login())[0], 404)
            self.assertIn("我的账号", self.req("/api/profiles", srv=self.loc, Host="127.0.0.1:8790")[1])
        finally:
            server.profiles = old

    def test_backup_and_restore(self):
        db, on = cli.DB, cli.on
        cli.DB, cli.on = Path(self.tmp.name) / "new" / "kuro.db", lambda: None
        try:
            server.store.put("profile", "Profile 9")
            server.store.save_fees({"wrap_jpy": 77})
            cli.copy(server.store.path, Path(self.tmp.name) / "b.db")
            for _ in range(2):  # 第二次恢复时，原来的数据要另存
                r = cli.restore(Path(self.tmp.name) / "b.db")
            self.assertTrue(Path(r["old_saved_as"]).exists())
            new = core.Store(cli.DB)
            self.assertEqual(new.fees()["wrap_jpy"], 77)
            self.assertIsNone(new.get("profile"))
            (Path(self.tmp.name) / "x.db").write_bytes(b"")
            self.assertRaises(ValueError, cli.restore, Path(self.tmp.name) / "x.db")
        finally:
            cli.DB, cli.on = db, on

    def test_schedule(self):
        at = lambda h: datetime.fromtimestamp(server.next_run(datetime(2026, 12, 25, h, 30)))
        old = server.state["finished"]
        server.state["finished"] = None
        self.assertIsNone(server.next_run())  # 首次设置没做完，不自动找
        server.store.put("ready", 1)
        try:
            self.assertEqual(at(10), datetime(2026, 12, 25, 10, 30))
            self.assertEqual(at(3), datetime(2026, 12, 25, 9, 0))
            server.finder.save_rules({"end": 22})
            self.assertEqual(at(23), datetime(2026, 12, 26, 9, 0))
            server.store.put("sites", {"xianyu": {"status": "captcha"}})
            self.assertIsNone(server.next_run())  # 要人处理时停下
        finally:
            server.state["finished"] = old


if __name__ == "__main__":
    unittest.main()
