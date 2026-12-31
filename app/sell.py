"""大概多久能卖掉。标准来自同行真实成交，不是拍脑袋：Kuro 隔几天再看同行主页，上次在售、这次进了已售出的，就是一笔成交。
看得越多越准，不用人调。

2026-12-31 第一次用真实成交检验（34 家同行，1,652 件在售，平均隔 5 天，卖掉 22 件）：
- 平均每月只卖掉 8% 左右，一半的碟要挂大半年。
- 价钱最说明问题：40–150 元每月约 13%，150–300 元约 6%，300 元以上 203 件一件没卖。
- 想要人数没有用：想要超过 50 人的 56 件，一件没卖。拿它猜谁会卖掉，和瞎猜一样。所以不计入。
- 艺人有一点用，影响不大。"""
import math
import re
from datetime import datetime

SCHEMA = """CREATE TABLE IF NOT EXISTS hold(id TEXT PRIMARY KEY, title TEXT, cny REAL, born TEXT, last TEXT, sold INTEGER NOT NULL DEFAULT 0);"""
# sold：0 一直在售；1 看着它卖掉的；2 第一次看到时就已经卖了，不知道哪天卖的
BANDS = (40, 150, 300, 1e9)
START = {40: 0.05, 150: 0.12, 300: 0.07, 1e9: 0.04}  # 每月卖掉的比例。数据少的时候先用这个，见上面的检验
WEIGHT = 5          # 起点值相当于已经看过 5 笔成交，真实成交越多，起点值越不重要
FAST, SLOW = 0.35, 0.15  # 三个月内卖掉的可能：到三成五算好卖；不到一成半算难卖，比 150–300 元的一般水平还慢


def band(cny):
    return next(b for b in BANDS if cny <= b)


MID = {40: 25, 150: 90, 300: 210, 1e9: 420}  # 每档大约的中间价


def at_price(by, cny):
    """两档之间平滑过渡，免得 150 和 151 元差出一倍。"""
    pts = [(math.log(MID[b]), math.log(by[b])) for b in BANDS]
    x = min(max(math.log(max(cny, 1)), pts[0][0]), pts[-1][0])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return math.exp(y0 + (y1 - y0) * (x - x0) / (x1 - x0))


def months(a, b):
    return max(0, (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 86400 / 30)


def watch(c, cards, at):
    """收一次同行主页：记下谁还在售、谁卖掉了。"""
    for k in cards:
        m = re.match(r"([\d.]+)(万)?", str(k.get("price") or "").replace(",", ""))
        cny = float(m[1]) * (1e4 if m[2] else 1) if m else 0
        if not k.get("id") or cny < 15 or "专拍" in k["title"]:
            continue
        if k.get("sold"):
            c.execute("INSERT INTO hold(id,title,cny,born,last,sold) VALUES(?,?,?,?,?,2) ON CONFLICT(id) DO UPDATE SET sold=CASE WHEN sold=0 THEN 1 ELSE sold END, last=CASE WHEN sold=0 THEN excluded.last ELSE last END", (str(k["id"]), k["title"][:60], cny, at, at))
        else:
            c.execute("INSERT INTO hold(id,title,cny,born,last) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last=excluded.last, cny=excluded.cny, sold=0", (str(k["id"]), k["title"][:60], cny, at, at))


def rates(rows):
    """每个价位每月卖掉的比例。rows：hold 表的行。"""
    out = {}
    for b in BANDS:
        l = [r for r in rows if r["sold"] < 2 and band(r["cny"]) == b]
        out[b] = (sum(r["sold"] == 1 for r in l) + WEIGHT) / (sum(months(r["born"], r["last"]) for r in l) + WEIGHT / START[b])
    return out


def pull(rows, has):
    """这个艺人的货比一般的好卖多少倍。只按同行主页上已售和在售的比例，件数少就往 1 靠，最多差四成。"""
    if not rows:
        return 1.0
    base = sum(r["sold"] > 0 for r in rows) / len(rows)
    mine = [r for r in rows if has(r["title"])]
    return min(1.4, max(0.7, (sum(r["sold"] > 0 for r in mine) + 12 * base) / (len(mine) + 12) / base)) if base else 1.0


def estimate(usual, fresh, old, gone, ages):
    """这一款每月卖掉的可能。usual：同价位、同艺人的一般水平。
    同款卖掉过几件往上加，在售的挂了多久还没卖掉往下减；没有同款的证据，就还是一般水平。
    old 是不知道哪天卖的，算半笔；gone 是搜不到了的，可能只是下架，也算半笔。"""
    return (2 + fresh + 0.5 * old + 0.5 * gone) / (2 / usual + 3 * old + sum(0.5 * min(a, 730) / 30 for a in ages))


def verdict(rate):
    """→ (好卖/一般/难卖, 三个月内卖掉的可能, 一半机会卖掉要几个月)"""
    p = 1 - math.exp(-3 * rate)
    return "好卖" if p >= FAST else "难卖" if p < SLOW else "一般", p, math.log(2) / rate
