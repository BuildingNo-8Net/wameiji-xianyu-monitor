"""费用、成本、利润、设置、装箱到卖出的记录。只用标准库。"""
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

SITE = {"mercari": "煤炉", "rakuma": "乐天闲置", "paypay": "雅虎闲置", "surugaya": "骏河屋", "rakuten": "乐天市场",
        "yahoo": "雅虎日拍", "lashinbang": "Lashinbang", "yahooshopping": "雅虎商城", "bunjang": "闪电市场",
        "minne": "minne", "market": "挖煤姬市场"}
FREE_SHIP = {"mercari", "rakuma", "paypay"}  # 个人闲置平台按卖家包邮算，其余按店铺件加日本运费
AUCTION = {"yahoo"}  # 显示的是当前出价，不能当成交价

BAD = re.compile(r"ジャンク|(ケース|帯|特典|ディスク|盤面|本|冊子|付録|タペストリー)のみ|欠品|レンタル|まとめ|セット売り"
                 r"|\bset\b|空箱|専用|様専|特典無し|特典グッズ|付録[①②③④]", re.I)

# 闲鱼标题里不能拿来定价的：求购、合集、空盒、只卖周边
BAD_XY = re.compile(r"求购|收购|^收|[\[【]收[\]】]|暂不收|收一张|慢收|回收|租赁|出租|仅封面|空盒|只有盒|无碟|单碟|仅特典|代拍|仅展示|【展示|比价|参考用|参考帖"
                    r"|不拆出|不拆卖|不单出|不单卖|只套出|整套出|见本|[两二三四五六七八九十\d]\s*张(?:打包|均|一套|都收)|专辑\s*[2-9]\s*张|无光盘|闲置\s*打包"
                    r"|合集|合售|大全套|捆出|打包出|痛包|假货|翻版|盗版")
XY_ACC = re.compile(r"色纸|文件夹|挂布|挂画|海报|吧唧|徽章|亚克力|立牌|书签|替换卡|特典卡|卡片")
XY_FMT = re.compile(r"cd|dvd|bd|蓝光|blu|游戏|ps4|ps5|psv|vita|switch|光盘|卡带|lp|黑胶|专辑|画集|本体|盘|盤", re.I)
# 与 demand/pilot_box.py 同一套参数。除汇率外都是估算，拿到账单后在页面里改。
DEFAULT_FEES = {
    "rate": (0.0432, "汇率（1 日元 = ? 元）", "每次检查自动更新为挖煤姬页面汇率"),
    "proxy_jpy": (300, "代购手续费（日元/件）", "估算，待账单"),
    "jp_ship_jpy": (450, "日本国内运费（日元/件，店铺件）", "估算，待账单"),
    "box_fee_jpy": (500, "合箱打包费（日元/箱）", "估算，待账单"),
    "intl_per_kg": (90, "国际运费（元/kg）", "估算，待账单，影响最大"),
    "tare_g": (300, "包装箱自重（g）", "估算"),
    "box_goods_g": (1590, "一箱商品总重（g）", "试点箱 8 件的估重"),
    "sale_discount": (0.85, "闲鱼成交折扣", "挂价打几折能卖掉"),
    "xy_fee": (0.006, "闲鱼手续费率", "旧项目默认值"),
    "cn_ship": (10, "国内发货（元/件）", "估算"),
    "pack": (2, "包材（元/件）", "估算"),
    "risk": (0.05, "风险预留率", "版本不符、品相、丢件"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- 成本 ----------
def share_per_g(f):
    ship = (f["box_goods_g"] + f["tare_g"]) / 1000 * f["intl_per_kg"]
    return (ship + f["box_fee_jpy"] * f["rate"]) / f["box_goods_g"]


def net_revenue(w, f):
    sale = w["xy_price"] * f["sale_discount"]
    return sale * (1 - f["xy_fee"]) - f["cn_ship"] - w["extra_ship"] - f["pack"]


def landed_cost(jpy, site, w, f):
    ship = 0 if site in FREE_SHIP else f["jp_ship_jpy"]
    return (jpy + f["proxy_jpy"] + ship) * f["rate"] + w["weight_g"] * share_per_g(f)


def profit(jpy, site, w, f):
    return net_revenue(w, f) - landed_cost(jpy, site, w, f) * (1 + f["risk"])


# ---------- 存储 ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS pick(
  id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, name TEXT, title TEXT,
  img TEXT, site TEXT, jpy INTEGER NOT NULL, weight_g REAL NOT NULL, extra_ship REAL NOT NULL DEFAULT 0, sell REAL NOT NULL,
  state TEXT NOT NULL DEFAULT 'want', paid_cny REAL, sold_cny REAL, added TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
STATES = ("want", "bought", "listed", "sold")
class Store:
    def __init__(self, path=None):
        self.path = Path(path or DATA / "kuro.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def daily_backup(self, keep=7):
        """每天留一份，只留最近几天的。数据库坏了或误删，用 kuro restore 换回来。"""
        d = self.path.parent / "backup"
        p = d / f"kuro-{datetime.now():%Y%m%d}.db"
        if p.exists():
            return
        d.mkdir(exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with closing(sqlite3.connect(self.path)) as a, closing(sqlite3.connect(tmp)) as b:
            a.backup(b)
        tmp.replace(p)
        for old in sorted(d.glob("kuro-????????.db"))[:-keep]:
            old.unlink()

    def get(self, key, default=None):
        with self.db() as c:
            r = c.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, key, value):
        with self.db() as c:
            c.execute("INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def fees(self):
        saved = self.get("fees", {})
        return {k: float(saved.get(k, v[0])) for k, v in DEFAULT_FEES.items()}

    def save_fees(self, new):
        f = self.fees()
        for k, v in new.items():
            if k in f:
                v = float(v)
                if not 0 <= v < 1e6 or (k in ("rate", "box_goods_g", "sale_discount") and v == 0):
                    raise ValueError(f"{DEFAULT_FEES[k][1]} 的数值不对")
                f[k] = v
        self.put("fees", f)

    # ----- 装箱到卖出 -----
    def pick(self, x):
        """x 是发现页的一行。"""
        with self.db() as c:
            c.execute("INSERT OR IGNORE INTO pick(url,name,title,img,site,jpy,weight_g,extra_ship,sell,added,updated) VALUES(?,?,?,?,?,?,?,0,?,?,?)",
                      (x["url"], x["title"][:60], x["title"], x["img"], x["site"], x["jpy"], x["weight_g"], x["sell"], now(), now()))

    def unpick(self, ids=(), url=None):
        with self.db() as c:
            for i in ids:
                c.execute("DELETE FROM pick WHERE id=?", (int(i),))
            if url:
                c.execute("DELETE FROM pick WHERE url=?", (url,))

    def update_picks(self, ids, d):
        row = {}
        if "state" in d:
            if d["state"] not in STATES:
                raise ValueError("没有这个状态")
            row["state"] = d["state"]
        for k in ("jpy", "weight_g", "sell", "paid_cny", "sold_cny"):
            if k in d:
                if d[k] in ("", None) and k in ("paid_cny", "sold_cny"):
                    row[k] = None
                    continue
                try:
                    row[k] = float(d[k])
                except (TypeError, ValueError):
                    raise ValueError("这里要填数字")
                if not 0 <= row[k] < 1e7:
                    raise ValueError("数值不对")
        if row:
            row["updated"] = now()
            with self.db() as c:
                for i in ids:
                    c.execute(f"UPDATE pick SET {','.join(k + '=?' for k in row)} WHERE id=?", [*row.values(), int(i)])

    def picks(self):
        f = self.fees()
        with self.db() as c:
            out = [dict(r) for r in c.execute("SELECT * FROM pick ORDER BY added DESC, id DESC")]
        for p in out:
            p["site_name"] = SITE.get(p["site"], p["site"])
            p["cost"] = round(landed_cost(p["jpy"], p["site"], p, f), 1)
            p["profit"] = round(net_revenue({**p, "xy_price": p["sell"]}, f) - p["cost"] * (1 + f["risk"]), 1)
        return out


def box_total(picks, f):
    """这一箱真实的总账：国际运费按这箱实际总重算，不用平均数。"""
    if not picks:
        return {"n": 0, "jpy": 0, "weight": 0, "cost": 0, "revenue": 0, "profit": 0}
    g = sum(p["weight_g"] for p in picks)
    jpy = sum(p["jpy"] + f["proxy_jpy"] + (0 if p["site"] in FREE_SHIP else f["jp_ship_jpy"]) for p in picks) + f["box_fee_jpy"]
    cost = jpy * f["rate"] + (g + f["tare_g"]) / 1000 * f["intl_per_kg"]
    rev = sum(net_revenue({**p, "xy_price": p["sell"]}, f) for p in picks)
    return {"n": len(picks), "jpy": round(sum(p["jpy"] for p in picks)), "weight": round(g), "cost": round(cost),
            "revenue": round(rev), "profit": round(rev - cost * (1 + f["risk"]))}
