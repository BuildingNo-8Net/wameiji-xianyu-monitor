"""Kuro 选货台。运行：python server.py
本机页面  http://127.0.0.1:8790  （不用密码）
公网入口  127.0.0.1:8791        （只给 Cloudflare 隧道用，必须登录）
换端口：设环境变量 KURO_PORT，公网入口是它加 1"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

import core
import discover
import judge
import peers

PORT = int(os.environ.get("KURO_PORT") or 8790)
PUBLIC_PORT = PORT + 1
WEB = core.HERE / "web"
SEEDS_PER_RUN, XY_PER_RUN, PEERS_PER_RUN, XY_SEEDS = 36, 20, 2, 5  # 每轮在挖煤姬、闲鱼搜几次，看几个同行主页，低频读取；闲鱼的次数里最多几次用来搜艺人
SESSION_DAYS = 30
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SITE_NAME = {"meruki": "挖煤姬", "xianyu": "闲鱼"}
NEED = {"login": "需要重新登录", "captcha": "出现了安全验证"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".webp": "image/webp", ".png": "image/png", ".webmanifest": "application/manifest+json"}
OPEN_FILES = {"/style.css", "/kuro.webp", "/kuro-chibi.webp", "/icon.png"}  # 登录页要用，不含任何数据

store = core.Store()
finder = discover.Finder(store)
rivals = peers.Peers(finder)
lock = threading.Lock()
state = {"running": False, "message": "", "level": "", "finished": None, "next": None, "done": 0, "total": 0}


# ---------- 登录 ----------
def hash_pw(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def check_pw(pw):
    saved = store.get("password")
    return bool(saved) and hmac.compare_digest(hash_pw(pw, bytes.fromhex(saved.split(":")[0])), saved)


def set_password(pw):
    if not 6 <= len(pw) <= 100:
        raise ValueError("密码至少 6 位")
    store.put("password", hash_pw(pw))
    store.put("sessions", {})  # 改密码后，所有设备都要重新登录


class Guard:
    """六位数字密码只有一百万种，靠限速挡暴力猜：每个来源 15 分钟 5 次，全站每小时 40 次。"""
    def __init__(self):
        self.fails, self.lock = [], threading.Lock()

    def blocked(self, ip):
        t = time.time()
        with self.lock:
            self.fails = [x for x in self.fails if t - x[0] < 3600]
            return len(self.fails) >= 40 or sum(1 for at, who in self.fails if who == ip and t - at < 900) >= 5

    def fail(self, ip):
        with self.lock:
            self.fails.append((time.time(), ip))


guard = Guard()
session_lock = threading.Lock()


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session():
    token = secrets.token_urlsafe(32)
    with session_lock:
        live = {k: v for k, v in store.get("sessions", {}).items() if v > time.time()}
        live[sha(token)] = time.time() + SESSION_DAYS * 86400
        store.put("sessions", live)
    return token


def end_session(token):
    with session_lock:
        live = store.get("sessions", {})
        live.pop(sha(token), None)
        store.put("sessions", live)


# ---------- 桌面通知 ----------
def toast(title, body):
    xml = (f'<toast activationType="protocol" launch="http://127.0.0.1:{PORT}/"><visual><binding template="ToastGeneric">'
           f'<image placement="appLogoOverride" hint-crop="circle" src="{escape((WEB / "icon.png").as_uri())}"/>'
           f"<text>{escape(title)}</text><text>{escape(body)}</text></binding></visual></toast>")
    ps = ("$ErrorActionPreference='Stop';[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
          "[void][Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom,ContentType=WindowsRuntime];"
          "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
          f"$x.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{base64.b64encode(xml.encode()).decode()}')));"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
          "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show("
          "(New-Object Windows.UI.Notifications.ToastNotification $x))")
    try:
        return subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", base64.b64encode(ps.encode("utf-16-le")).decode()],
                              capture_output=True, timeout=20, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---------- 采集 ----------
def ego():
    exe = Path.home() / ".local/share/ego/active_version_dir/ego-browser.exe"
    return str(exe) if exe.exists() else shutil.which("ego-browser")


def run_browser(job, on_result, timeout):
    """跑 collect.mjs；每出一个结果就交给 on_result，页面能边查边看。"""
    run = str(time.time_ns())
    out, log = core.DATA / "result.json", core.DATA / "collect.log"
    (core.DATA / "job.json").write_text(json.dumps({"run": run, "profile": store.get("profile"), **job}, ensure_ascii=False), encoding="utf-8")
    cmd = ego()
    if not cmd:
        raise RuntimeError("没找到 ego lite，先到 https://lite.ego.app 安装，再打开它走完首次引导")
    seen, res = 0, {}

    def drain():
        nonlocal seen, res
        try:
            now = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # 还没写，或正在写
        if now.get("run") == run:
            res = now
            while seen < len(res["results"]):
                on_result(res["results"][seen])
                seen += 1

    with open(log, "wb") as lf:
        p = subprocess.Popen([cmd, "nodejs", "-e", f"await import('{(core.HERE / 'collect.mjs').as_uri()}')"],
                             stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, creationflags=NO_WINDOW)
        end = time.time() + timeout
        while p.poll() is None:
            if time.time() > end:
                p.kill()
                break
            time.sleep(1)
            drain()
    drain()
    if not res.get("done"):
        tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        why = next((x for x in tail if "Error" in x), tail[-1] if tail else "没有输出")
        raise RuntimeError("浏览器没跑完：" + why[:160])
    return res


def blocked():
    return {k: v["status"] for k, v in store.get("sites", {}).items() if v["status"] in NEED}


def check():
    """跑一轮：挑几个选品范围去挖煤姬找货，再拿找到的商品去闲鱼查同版。返回 False 表示已有一轮在跑。"""
    if not lock.acquire(blocking=False):
        return False
    try:
        r = finder.rules()
        rivals.scout()
        seeds, look = finder.next_seeds(SEEDS_PER_RUN), rivals.due(PEERS_PER_RUN)
        first = finder.seed_queries(seeds, XY_SEEDS)
        state.update(running=True, level="", done=0, total=len(seeds) + len(look) + XY_PER_RUN, message="正在挖煤姬找货，同时去闲鱼比价")
        sites, bad, ran = {}, 0, []

        def on_result(x):
            nonlocal bad
            state["done"] += 1
            good = x["status"] in ("ok", "empty")
            bad += not good
            if good or x["status"] in NEED:
                sites[x["site"]] = {"status": "ok" if good else x["status"], "at": core.now()}
            if not good:
                return
            if x["site"] == "meruki":
                finder.add_items(x["id"], x["cards"])
                ran.append(x["id"])
            elif x["id"].startswith("peer:"):
                rivals.take(x["id"][5:], x)
            else:
                finder.add_xy(x["cards"], None if x["id"].startswith("seed:") else x["id"])

        def run(seeds, xianyu, look=()):
            if len(xianyu) + len(look) > XY_PER_RUN:
                raise RuntimeError(f"闲鱼这次要搜 {len(xianyu)} 次，超过上限，已停下")
            if not seeds and not xianyu and not look:
                return {}
            res = run_browser({"meruki": [{"id": s["id"], "keywords": s["keywords"], "min": r["min_jpy"], "max": r["max_jpy"]} for s in seeds],
                               "xianyu": xianyu, "peers": [{"id": "peer:" + p["id"], "peer": p["id"]} for p in look]}, on_result, 90 + 55 * max(len(seeds) // 4, len(xianyu) + 2 * len(look)))
            if res.get("rate"):
                store.save_fees({"rate": res["rate"]})
            return res["blocked"]

        stop = run(seeds, first, look)
        rivals.learn()
        if not stop:
            state["message"] = "正在核对同版"
            finder.price_waiting()
            more = [{"id": p["key"], "keywords": p["query"]} for p in finder.next_products(XY_PER_RUN - len(first) - len(look))]
            state.update(total=state["done"] + len(more), message="正在去闲鱼比价")
            stop = run([], more)
        finder.price_waiting()
        wrong = 0
        if store.get("ai"):
            state["message"] = "AI 正在核对是不是同一张"
            wrong = judge.check(finder)
        fresh = finder.settle(ran)
        store.put("sites", {**store.get("sites", {}), **sites})
        msg = f"找完一轮，新发现 {len(fresh)} 件有利润的" + (f"，AI 挑出 {wrong} 处认错的" if wrong else "")
        if stop:
            msg = "，".join(f"{SITE_NAME[s]}{NEED[v]}" for s, v in stop.items()) + "。请到电脑上的 ego lite 处理，再点「现在找一轮」"
            toast("Kuro 需要你处理一下", msg)
        elif bad:
            msg += f"；{bad} 个没读到，下次再试"
        state.update(message=msg, level="error" if stop else "warn" if bad else "ok")
        if fresh and not stop:
            best = max(fresh, key=lambda a: a["score"])  # 最值得看的，不是数字最大的
            toast(f"新发现 {len(fresh)} 件有利润的", f"最高的一件：{best['title'][:40]}，{best['jpy']} 日元，稳妥算赚 ¥{best['safe']}")
    except Exception as e:  # 后台线程：任何错误都要显示在页面上，不能静默
        state.update(message=f"这一轮没跑完：{e}", level="error")
    finally:
        try:
            store.daily_backup()
        except (OSError, sqlite3.Error) as e:
            print("自动备份没成：", e)
        state.update(running=False, finished=core.now())
        store.put("last_result", {k: state[k] for k in ("message", "level", "finished")})
        lock.release()
    return True


def ready():
    """首次设置做完了没有。以前就在用的，找过货就算做完。"""
    return bool(store.get("ready") or store.get("last_result"))


def profiles():
    if not lock.acquire(blocking=False):
        raise ValueError("正在用浏览器，稍等一下再试")
    try:
        res = run_browser({"mode": "profiles"}, lambda r: None, 40)
    except RuntimeError as e:
        raise ValueError(f"连不上 ego lite：先打开它，走完首次引导再试（{e}）")
    finally:
        lock.release()
    return [{"id": p["id"], "name": p["name"], "default": p["isDefault"]} for p in res["profiles"]]


def open_login():
    if not lock.acquire(blocking=False):
        return
    try:
        run_browser({"mode": "login"}, lambda r: None, 60)
        state.update(message="已在电脑的 ego lite 打开闲鱼和挖煤姬，登录后点「现在找一轮」", level="warn", finished=core.now())
    except Exception as e:
        state.update(message=f"打不开登录窗口：{e}", level="error", finished=core.now())
    finally:
        lock.release()


def next_run(now=None):
    """下一轮的时间戳；关着，或要你登录、过验证时返回 None，不反复打扰站点。"""
    r, now = finder.rules(), now or datetime.now()
    if not r["on"] or blocked() or not ready():
        return None
    last = state["finished"]
    at = max(now, datetime.fromisoformat(last).astimezone().replace(tzinfo=None) + timedelta(minutes=r["every"])) if last else now
    if at.hour >= r["end"]:
        at = at.replace(hour=r["start"], minute=0, second=0) + timedelta(days=1)
    elif at.hour < r["start"]:
        at = at.replace(hour=r["start"], minute=0, second=0)
    return at.timestamp()


def auto_loop():
    finder.recheck()
    time.sleep(20)  # 开机自启时，等网络和浏览器就绪
    while True:
        if not state["running"]:
            state["next"] = next_run()
            if state["next"] and state["next"] <= time.time() + 1:
                check()
        time.sleep(5)


# ---------- 开机自动启动 ----------
STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Kuro.lnk"


def shortcut(path, args=""):
    """带看板娘图标的快捷方式。直接指向没有窗口的 pythonw，不经过 cmd，所以不会闪黑窗。path 为 None 时放到桌面。"""
    exe = Path(sys.executable).with_name("pythonw.exe")
    q = lambda x: "'" + str(x).replace("'", "''") + "'"
    where = q(path) if path else "(Join-Path ([Environment]::GetFolderPath('Desktop')) 'Kuro 闲鱼猎手.lnk')"
    ps = (f"$ErrorActionPreference='Stop';$l=(New-Object -ComObject WScript.Shell).CreateShortcut({where});$l.TargetPath={q(exe if exe.exists() else shutil.which('pythonw'))};"
          f"$l.Arguments={q(chr(34) + str(core.HERE / 'server.py') + chr(34) + ' ' + args)};$l.WorkingDirectory={q(core.HERE)};$l.IconLocation={q(str(core.HERE / 'kuro.ico') + ',0')};$l.Save()")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", base64.b64encode(ps.encode("utf-16-le")).decode()], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=NO_WINDOW)
    if r.returncode:
        raise ValueError("快捷方式没建成")


def set_startup(on):
    if on:
        shortcut(STARTUP, "--no-open")
    else:
        STARTUP.unlink(missing_ok=True)


# ---------- 公网隧道 ----------
def tunnel_loop():
    """data/tunnel.txt 里有隧道 ID 才开，用电脑上已登录的 wrangler 连接。断了自动重连；退出 Kuro 时一起结束。"""
    try:
        tid = (core.DATA / "tunnel.txt").read_text().strip()
    except OSError:
        return
    exe = shutil.which("wrangler")
    if not tid or not exe:
        print("没找到 wrangler，公网地址打不开；本机页面不受影响。")
        return
    while True:
        with open(core.DATA / "tunnel.log", "wb") as lf:
            subprocess.run([exe, "tunnel", "run", tid], cwd=core.DATA, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, creationflags=NO_WINDOW)
        time.sleep(15)


def quit_all():
    """连同隧道和后台浏览器一起结束。"""
    time.sleep(0.5)  # 让页面先收到回复
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(os.getpid())], capture_output=True, creationflags=NO_WINDOW)


# ---------- 给云端留一份 ----------
def web_version():
    return max((WEB / n).stat().st_mtime_ns for n in ("app.js", "style.css", "index.html")) // 10 ** 9


def export(have):
    """kuro-gate 每 5 分钟来取一次，电脑关了就用它显示。只给已登录设备的指纹，不给密码。"""
    snap = snapshot(True)
    d = {"state": snap, "sessions": {k: v for k, v in store.get("sessions", {}).items() if v > time.time()}, "web": str(snap["app"])}
    if have != d["web"]:
        d["files"] = {"/" + p.name: [TYPES[p.suffix], base64.b64encode(p.read_bytes()).decode()] for p in WEB.iterdir() if p.suffix in TYPES and p.name != "login.html"}
    return d


def sync_ok(key):
    try:
        want = (core.DATA / "sync.txt").read_text().strip()
    except OSError:
        return False
    return len(want) >= 32 and hmac.compare_digest(want.encode(), key.encode())


# ---------- 接口 ----------
def snapshot(public):
    f, picks = store.fees(), store.picks()
    return {"app": web_version(), "state": state, "public": public, "url": store.get("public_url"), "sites": store.get("sites", {}), "rules": finder.rules(), "startup": STARTUP.exists(), "ai": {"on": bool(store.get("ai")), "can": bool(judge.command())}, "setup": {"ready": ready(), "ego": bool(ego())},
            "feed": finder.feed(), "waiting": finder.waiting(), "seeds": finder.plan(), "peers": rivals.rows(),
            "picks": picks, "box": core.box_total([p for p in picks if p["state"] == "want"], f),
            "fees": [{"key": k, "label": v[1], "note": v[2], "value": f[k], **({"options": core.ROUTES} if k == "route" else {})} for k, v in core.DEFAULT_FEES.items()]}


def act(path, d):
    if path in ("/api/check", "/api/open-login"):
        if lock.locked():
            raise ValueError("正在找货，等这一轮结束")
        threading.Thread(target=check if path == "/api/check" else open_login, daemon=True).start()
    elif path == "/api/profile":
        store.put("profile", str(d["id"]) if d.get("id") else None)
    elif path == "/api/ready":
        store.put("ready", 1)
    elif path == "/api/pick":
        x = next(({**x, **i} for x in finder.feed(all_rows=True) for i in x["jp"] if i["url"] == d["url"]), None)
        if not x:
            raise ValueError("商品已经不在列表里，刷新后再试")
        store.pick({**x, "sell": next((k["cny"] for k in x["xy"] if k["id"] == d.get("xy")), x["sell"])})
    elif path == "/api/fill":
        got = finder.fill([p for p in store.picks() if p["state"] == "want"])
        if not got:
            raise ValueError("没有合适的能再放了：要么已经到交税线、2 kg 或 10 件，要么剩下的不够稳妥")
        for x in got:
            store.pick({**x, "site": x["jp"][0]["site"], "img": x["jp"][0]["img"], "sell": x["safe_sell"]})  # 卖价按稳妥的填
        return {"urls": [x["url"] for x in got]}
    elif path == "/api/hide":
        finder.hide(d["keys"], d.get("on", True))
    elif path == "/api/obi":
        finder.set_obi(str(d["url"]), str(d.get("v", "")))
    elif path == "/api/not-same":
        finder.not_same(d["keys"], str(d["id"]), d.get("on", True))
    elif path == "/api/seed":
        finder.save_seed(d)
    elif path == "/api/seed/delete":
        finder.delete_seed(d["id"])
    elif path == "/api/peer":
        rivals.save(d)
    elif path == "/api/peer/delete":
        rivals.delete(d["id"])
    elif path == "/api/rules":
        finder.save_rules(d)
    elif path == "/api/ai":
        store.put("ai", int(bool(d["on"])))
    elif path == "/api/startup":
        set_startup(bool(d["on"]))
    elif path == "/api/unpick":
        store.unpick(d.get("ids", []), d.get("url"), d.get("urls", []))
    elif path == "/api/picks":
        store.update_picks(d["ids"], d)
    elif path == "/api/fees":
        store.save_fees(d)
    elif path == "/api/password":
        set_password(str(d["password"]))
    else:
        return None
    return {}


class Handler(BaseHTTPRequestHandler):
    public = False
    timeout = 30

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in {"Content-Type": ctype, "Content-Length": str(len(data)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer", **dict(headers)}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def file(self, name):
        p = WEB / name
        cache = "max-age=86400" if p.suffix in (".webp", ".png") else "no-cache"
        self.send(200, p.read_bytes(), TYPES[p.suffix], {"Cache-Control": cache}.items())

    def token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "kuro":
                return v
        return ""

    def authed(self):
        if not self.public:  # 本机端口只认本机地址，防止别的网页用域名指过来
            return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
        return store.get("sessions", {}).get(sha(self.token()), 0) > time.time()

    def do_GET(self):
        u = urlsplit(self.path)
        if u.path in OPEN_FILES:
            return self.file(u.path[1:])
        if self.public and u.path == "/api/export" and sync_ok(self.headers.get("X-Kuro-Sync") or ""):
            return self.send(200, export(parse_qs(u.query).get("web", [""])[0]))
        ok = self.authed()
        if u.path == "/":
            if not ok and not self.public:
                return self.send(403, {"error": "forbidden"})
            return self.file("index.html" if ok else "login.html")
        if not ok:
            return self.send(401, {"error": "请先登录"})
        if u.path in ("/app.js", "/app.webmanifest"):
            return self.file(u.path[1:])
        if u.path == "/api/profiles" and not self.public:  # 账号名只在本机显示
            try:
                return self.send(200, {"profiles": profiles(), "now": store.get("profile")})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if u.path == "/api/state":
            body = json.dumps(snapshot(self.public), ensure_ascii=False)
            v = hashlib.md5(body.encode()).hexdigest()
            if parse_qs(u.query).get("v") == [v]:
                return self.send(200, {"same": True})
            return self.send(200, f'{{"v":"{v}",{body[1:]}'.encode())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 200_000 or self.headers.get("X-Kuro") != "1":  # 自定义请求头：别的网站没法替你提交
                return self.send(403, {"error": "forbidden"})
            d = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(d, dict):
                raise ValueError("请求格式不对")
            if self.public and self.path == "/api/login":
                return self.login(str(d.get("password", "")))
            if not self.authed():
                return self.send(401, {"error": "请先登录"})
            if self.path == "/api/logout":
                end_session(self.token())
                return self.send(200, {"ok": True}, headers={"Set-Cookie": "kuro=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"}.items())
            if self.path == "/api/quit" and not self.public:  # 只能在电脑上退出，在外面关了就开不回来
                threading.Thread(target=quit_all, daemon=True).start()
                return self.send(200, {"ok": True})
            r = act(self.path, d)
            if r is None:
                return self.send(404, {"error": "not found"})
            self.send(200, {"ok": True, **r})
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.send(400, {"error": str(e)})

    def login(self, pw):
        ip = self.headers.get("X-Client-IP") or "?"
        if guard.blocked(ip):
            return self.send(429, {"error": "试错太多次了，15 分钟后再来"})
        if not check_pw(pw):
            guard.fail(ip)
            return self.send(401, {"error": "密码不对"})
        cookie = f"kuro={new_session()}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; Secure; SameSite=Lax"
        self.send(200, {"ok": True}, headers={"Set-Cookie": cookie}.items())


class PublicHandler(Handler):
    public = True


def main():
    if "--set-password" in sys.argv:
        set_password(sys.stdin.readline().strip())
        print("密码已设置")
        return 0
    if sys.stdout is None:  # 后台运行，没有黑色窗口
        sys.stdout = sys.stderr = open(core.DATA / "kuro.log", "w", encoding="utf-8", buffering=1)
    state.update(store.get("last_result", {}))  # 重启后仍显示上次结果
    url = f"http://127.0.0.1:{PORT}/"
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"  # Windows 上允许复用会让两个实例同时监听
    try:
        local, public = ThreadingHTTPServer(("127.0.0.1", PORT), Handler), ThreadingHTTPServer(("127.0.0.1", PUBLIC_PORT), PublicHandler)
    except OSError:
        print("Kuro 已经开着，直接打开页面：", url)
        if "--no-open" not in sys.argv:
            webbrowser.open(url)
        return 0
    for fn in (auto_loop, tunnel_loop, public.serve_forever):
        threading.Thread(target=fn, daemon=True).start()
    print("Kuro 选货台已启动\n  本机：", url, "\n  公网：", store.get("public_url") or "还没配置", "\n在「设置」里点「退出 Kuro」停止。")
    if "--no-open" not in sys.argv:
        webbrowser.open(url)
    try:
        local.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
