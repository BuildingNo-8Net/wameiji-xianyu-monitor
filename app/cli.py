"""Kuro 命令行：给 agent 和习惯敲命令的人用。输出都是 JSON，方便读。
  kuro doctor            检查这台电脑缺什么
  kuro start | stop      在后台启动 / 退出
  kuro shortcut          在桌面放一个 Kuro 图标
  kuro status            现在的状态、两个网站的登录情况、下一轮时间
  kuro list [数量]       有利润的商品，机会好的在前
  kuro login             在 ego lite 打开两个网站的登录页，由用户自己登录
  kuro profiles          列出 ego lite 的账号空间
  kuro profile 编号      选用哪个账号空间
  kuro ready             首次设置完成，允许自动找货
  kuro run [--wait]      现在找一轮；--wait 等到找完
  kuro add 名称 日文搜索词 [标题里必须有的名字，竖线隔开]
  kuro password          设公网访问的密码，在提示后输入
  kuro url 网址          记下公网地址，显示在设置里
  kuro backup 文件       备份全部数据
  kuro restore 文件      换电脑时恢复（先 kuro stop）；原数据会另存一份"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "data" / "kuro.db"
URL = f"http://127.0.0.1:{int(os.environ.get('KURO_PORT') or 8790)}"


class Off(Exception):
    pass


def call(path, body=None, timeout=60):
    req = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), {"X-Kuro": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:  # 本机地址不走系统代理
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise ValueError(json.load(e).get("error", str(e)))
    except (urllib.error.URLError, ConnectionError) as e:
        raise Off("Kuro 没在运行，先执行 kuro start") from e


def on():
    try:
        return call("/api/state", timeout=10)
    except Off:
        return None


def start():
    if not on():
        exe = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen([str(exe if exe.exists() else sys.executable), str(HERE / "server.py"), "--no-open"], cwd=HERE,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000208)  # 独立进程，没有窗口
        end = time.time() + 20
        while not on():
            if time.time() > end:
                raise ValueError("20 秒没启动起来，看 app/data/kuro.log")
            time.sleep(0.5)
    return {"running": True, "page": URL}


def shortcut():
    import server
    server.shortcut(None)
    return {"ok": True}


def status():
    d = call("/api/state")
    s = d["state"]
    return {"setup": d["setup"], "running_round": s["running"], "message": s["message"], "last_finished": s["finished"],
            "next_round": time.strftime("%Y-%m-%d %H:%M", time.localtime(s["next"])) if s["next"] else None,
            "sites": d["sites"], "good": len(d["feed"]), "waiting": d["waiting"], "box": d["box"], "page": URL, "public_url": d["url"]}


def doctor():
    import server  # 只借用它找 ego lite 的办法
    d = on()
    todo = []
    if not server.ego():
        todo.append("让用户到 https://lite.ego.app 安装 ego lite，并走完首次引导")
    if not d:
        todo.append("kuro start")
    elif not d["setup"]["ready"]:
        todo.append("kuro login，请用户登录挖煤姬和闲鱼；登录好后 kuro ready，再 kuro run")
    elif any(x["status"] != "ok" for x in d["sites"].values()):
        todo.append("kuro login，请用户重新登录或完成验证；好了再 kuro run")
    return {"ok": not todo, "python": sys.version.split()[0], "ego_lite": server.ego(), "kuro_running": bool(d), "todo": todo}


def show(n=20):
    return [{"title": x["title"], "profit_cny": x["profit"], "margin": x["margin"], "buy_jpy": x["jpy"], "sell_cny": x["sell"], "score": x["score"],
             "meruki": x["jp"][0]["url"], "xianyu": [f"https://www.goofish.com/item?id={k['id']}" for k in x["xy"][:3]]} for x in call("/api/state")["feed"][:int(n)]]


def run(wait=""):
    call("/api/check", {})
    time.sleep(2)
    while wait == "--wait" and call("/api/state")["state"]["running"]:
        time.sleep(5)
    return status()


def password():
    import getpass
    import server
    server.set_password(getpass.getpass("新密码（至少 12 位）：") if sys.stdin.isatty() else sys.stdin.readline().strip())
    return {"ok": True}


def url(u):
    import core
    if not u.startswith("https://"):
        raise ValueError("网址要以 https:// 开头")
    core.Store().put("public_url", u.rstrip("/"))
    return {"public_url": u.rstrip("/")}


def copy(src, dst):
    with closing(sqlite3.connect(src)) as a, closing(sqlite3.connect(dst)) as b:
        a.backup(b)


def backup(path):
    p = Path(path).resolve()
    if p.exists():
        raise ValueError(f"{p} 已经存在，换个名字")
    if not DB.exists():
        raise ValueError("还没有数据")
    copy(DB, p)
    return {"saved": str(p), "note": "里面有网站密码的指纹和你的找货记录，自己保管，别上传"}


def restore(path):
    p = Path(path).resolve()
    if on():
        raise ValueError("先执行 kuro stop")
    with closing(sqlite3.connect(f"{p.as_uri()}?mode=ro", uri=True)) as c:
        if not {"setting", "product", "seed"} <= {r[0] for r in c.execute("SELECT name FROM sqlite_master")}:
            raise ValueError("这不是 Kuro 的备份")
    DB.parent.mkdir(exist_ok=True)
    old = DB.with_name(f"恢复前_{time.strftime('%Y%m%d_%H%M%S')}.db")
    if DB.exists():
        copy(DB, old)
    copy(p, DB)
    with closing(sqlite3.connect(DB)) as c, c:  # 新电脑的账号空间编号和登录情况都不一样，重新走一遍首次设置
        c.execute("DELETE FROM setting WHERE key IN ('profile','ready','last_result','sites','sessions','public_url')")
    return {"restored": str(p), "old_saved_as": str(old) if old.exists() else None, "next": "kuro start，再打开页面重新登录两个网站"}


def add(label, keywords, alias=""):
    call("/api/seed", {"label": label, "keywords": keywords, "alias": alias})
    return {"added": label}


def post(path, body=None):
    call(path, body or {})
    return {"ok": True}


CMDS = {"doctor": doctor, "start": start, "stop": lambda: post("/api/quit"), "shortcut": shortcut, "status": status, "list": show, "login": lambda: post("/api/open-login"),
        "profiles": lambda: call("/api/profiles"), "profile": lambda i: post("/api/profile", {"id": i}), "ready": lambda: post("/api/ready"),
        "run": run, "add": add, "password": password, "url": url, "backup": backup, "restore": restore}


def main(argv):
    if not argv or argv[0] not in CMDS:
        print(__doc__)
        return 0 if not argv or argv[0] in ("help", "--help", "-h") else 2
    try:
        print(json.dumps(CMDS[argv[0]](*argv[1:]), ensure_ascii=False, indent=2))
        return 0
    except (Off, ValueError, OSError, sqlite3.Error) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except TypeError:
        print(json.dumps({"error": "参数个数不对，执行 kuro 看用法"}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
