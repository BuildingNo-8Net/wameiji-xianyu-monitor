"""费用、成本、利润、设置、装箱到卖出的记录。只用标准库。"""
import json
import math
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
# 挖煤姬「费用构成」「竹蜻蜓」「日本邮政」三页公布的价目，2026-12-26 抄录。单位日元，(不超过多少克, 运费)。
# 竹蜻蜓有活动价时更便宜，这里按原价算。
ROUTES = ["竹蜻蜓", "EMS", "海运", "航空件"]
FREIGHT = [
    [(500, 800), (1000, 1000), (1500, 1250), (2000, 1500), (2500, 1870), (3000, 2170), (3500, 2770), (4000, 3070), (4500, 3370), (5000, 3670), (5500, 4070), (6000, 4470), (6500, 4870), (7000, 5270), (7500, 5770), (8000, 6270), (8500, 6770), (9000, 7270), (9500, 7770), (10000, 8270)],
    [(500, 1450), (600, 1600), (700, 1750), (800, 1900), (900, 2050), (1000, 2200), (1250, 2500), (1500, 2800), (1750, 3100), (2000, 3400), (2500, 3900), (3000, 4400), (3500, 4900), (4000, 5400), (4500, 5900), (5000, 6400), (5500, 6900), (6000, 7400), (7000, 8200), (8000, 9000), (9000, 9800), (10000, 10600)],
    [(k * 1000, 1400 + 400 * k) for k in range(1, 11)],
    [(k * 1000, 1350 + 700 * k) for k in range(1, 11)],
]
TAX_FREE = 50        # 一个包裹税额不超过 50 元免征，超过就全额交
BOX_VALUE = 2000     # 个人包裹总价上限（元）
FREE_MERGE = 10      # 10 个订单以内免费合单，第 11 个起每个 100 日元
LP = re.compile(r"(?<![a-z])\d?lp(?![a-z])|レコード|アナログ|黑胶", re.I)

DEFAULT_FEES = {
    "rate": (0.0432, "汇率（1 日元 = ? 元）", "每次检查自动更新为挖煤姬页面汇率"),
    "route": (0, "国际物流", "按挖煤姬公布的价目算"),
    "own_per_kg": (0, "自定国际运费（元/kg）", "填 0 用公布价目；账单对不上时填你的实际单价"),
    "wrap_jpy": (300, "箱内加固（日元/箱）", "强化加固 1–2 kg 的公布价；CD 壳破了不赔"),
    "jp_ship_jpy": (450, "日本国内运费（日元/件，店铺件）", "估算；骏河屋满 1500 日元免，已自动算"),
    "tare_g": (300, "包装箱自重（g）", "估算"),
    "box_goods_g": (1590, "一箱商品总重（g）", "用来把运费摊到每件"),
    "sale_discount": (0.85, "闲鱼成交折扣", "挂价打几折能卖掉"),
    "xy_fee": (0.006, "闲鱼手续费率", "旧项目默认值"),
    "cn_ship": (10, "国内发货（元/件）", "估算"),
    "pack": (2, "包材（元/件）", "估算"),
    "risk": (0.05, "风险预留率", "版本不符、品相、丢件"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- 成本 ----------
def proxy_jpy(jpy, site):
    """代购手续费，挖煤姬公布的分档。"""
    if site == "surugaya":
        return min(1000, max(50, jpy * 0.03))
    return 200 if jpy < 7000 else 300 if jpy > 10000 else jpy * 0.03


def jp_ship(jpy, site, f):
    if site in FREE_SHIP or site == "surugaya" and jpy >= 1500:
        return 0
    return 440 if site == "surugaya" else f["jp_ship_jpy"]


def goods_cny(jpy, site, f):
    """商品价、手续费、日本运费，海关也按这个数计税。"""
    return (jpy + proxy_jpy(jpy, site) + jp_ship(jpy, site, f)) * f["rate"]


def tax_rate(title):
    return 0.2 if LP.search(title or "") else 0.13


def freight_jpy(g, route):
    """整箱国际运费加发送手续费。"""
    t = FREIGHT[route]
    ship = next((y for top, y in t if g <= top), t[-1][1] * g / t[-1][0])
    free = 3000 if route == 0 else 2000
    return ship + (0 if route == 1 or g <= free else 200 if g <= 5000 else 300 if g <= 8000 else 400)


def freight(g, f, route=None):
    if route is None and f["own_per_kg"]:
        return g / 1000 * f["own_per_kg"]
    return freight_jpy(g, int(f["route"] if route is None else route)) * f["rate"]


def share_per_g(f):
    return (freight(f["box_goods_g"] + f["tare_g"], f) + f["wrap_jpy"] * f["rate"]) / f["box_goods_g"]


def net_revenue(w, f):
    sale = w["xy_price"] * f["sale_discount"]
    return sale * (1 - f["xy_fee"]) - f["cn_ship"] - w["extra_ship"] - f["pack"]


def landed_cost(jpy, site, w, f):
    """单件都按要交税算，免得算高了；整箱够不够免税线，在箱子里按实际算。"""
    return goods_cny(jpy, site, f) * (1 + tax_rate(w.get("title"))) + w["weight_g"] * share_per_g(f)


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
                if not 0 <= v < 1e6 or (k in ("rate", "box_goods_g", "sale_discount") and v == 0) or k == "route" and v not in range(len(ROUTES)):
                    raise ValueError(f"{DEFAULT_FEES[k][1]} 的数值不对")
                f[k] = v
        self.put("fees", f)

    # ----- 装箱到卖出 -----
    def pick(self, x):
        """x 是发现页的一行。"""
        with self.db() as c:
            c.execute("INSERT OR IGNORE INTO pick(url,name,title,img,site,jpy,weight_g,extra_ship,sell,added,updated) VALUES(?,?,?,?,?,?,?,0,?,?,?)",
                      (x["url"], x["title"][:60], x["title"], x["img"], x["site"], x["jpy"], x["weight_g"], x["sell"], now(), now()))

    def unpick(self, ids=(), url=None, urls=()):
        with self.db() as c:
            for i in ids:
                c.execute("DELETE FROM pick WHERE id=?", (int(i),))
            for u in [*urls, *([url] if url else [])]:
                c.execute("DELETE FROM pick WHERE url=?", (u,))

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
    """这一箱真实的总账：运费按实际总重查价目，税按整箱算，不用平均数。"""
    if not picks:
        return {"n": 0, "jpy": 0, "weight": 0, "cost": 0, "revenue": 0, "profit": 0, "tips": []}
    g = sum(p["weight_g"] for p in picks)
    gross = g + f["tare_g"]
    each = [(goods_cny(p["jpy"], p["site"], f), tax_rate(p["title"])) for p in picks]
    goods, duty = sum(v for v, _ in each), sum(v * t for v, t in each)
    tax = duty if duty > TAX_FREE else 0
    extra = (f["wrap_jpy"] + 100 * max(0, len(picks) - FREE_MERGE)) * f["rate"]
    ship = freight(gross, f)
    cost = goods + tax + ship + extra
    rev = sum(net_revenue({**p, "xy_price": p["sell"]}, f) for p in picks)
    tips = []
    if goods + extra + ship > BOX_VALUE:
        tips.append(f"超过个人包裹 {BOX_VALUE} 元的上限，会被退运，要分箱")
    if tax:
        tips.append(f"税额超过 {TAX_FREE} 元，整箱要交税 ¥{tax:.0f}")
    else:
        left = (TAX_FREE - duty) / 0.13
        tips.append(f"还没到交税线，再放约 ¥{left:.0f} 的 CD 才要交税" if left >= 20 else "正好贴着免税线，再放就要整箱交税")
    if not f["own_per_kg"]:
        top = next((t for t, _ in FREIGHT[int(f["route"])] if gross <= t), 0)
        if top - gross >= 100:
            tips.append(f"再放 {top - gross:.0f} g 运费不变，大约 {int((top - gross) // 130) or 1} 张普通 CD")
    if len(picks) > FREE_MERGE:
        tips.append(f"超过 {FREE_MERGE} 个订单，合单费多 {100 * (len(picks) - FREE_MERGE)} 日元")
    return {"n": len(picks), "jpy": round(sum(p["jpy"] for p in picks)), "weight": round(g), "cost": round(cost), "ship": round(ship + extra), "tax": round(tax), "duty": round(duty, 1),
            "revenue": round(rev), "profit": round(rev - cost * (1 + f["risk"])), "tips": tips, "routes": [{"name": n, "cny": round(freight(gross, f, i))} for i, n in enumerate(ROUTES)]}
