"""看同行：从闲鱼卡片里认出常卖日版碟的卖家，读他们主页卖掉了什么，再变成“去日本找什么”。只靠规则，不用 AI。"""
import functools
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import core
import discover as D

SOLD_DAYS = 90      # 同行卖出的记录留多久
MAX_PEERS = 24      # 自动认的同行最多几个
MAX_HUNTS, MAX_ARTISTS, MAX_SHOP = 80, 30, 220   # 同时开着的“单品”“艺人”范围上限，还有你自己加的卖家的货
HUNT_CNY = 80       # 卖出价到这个数才值得专门去日本找

SCHEMA = """
CREATE TABLE IF NOT EXISTS peer(
  id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', live_n INTEGER NOT NULL DEFAULT 0, sold_n INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
  auto INTEGER NOT NULL DEFAULT 1, seen_n INTEGER NOT NULL DEFAULT 0, runs INTEGER NOT NULL DEFAULT 0, last_run TEXT, fresh INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', added TEXT);
"""
JAPAN = re.compile(r"日版|日本版|日本盘|日专|日本首版|初回|限定盘|限定盤|期间生产|[ぁ-んァ-ヶ]")
OTHER = re.compile(r"美版|欧版|英版|德版|法国版|法版|韩版|台版|港版|引进版|国版|大陆版|印尼版|租赁|宣传盘|见本")
MUSIC = re.compile(r"cd|lp|黑胶|专辑|单曲|ost|原声|blu-?ray|蓝光|(?<![a-z])bd(?![a-z])|dvd|初回|限定盘|限定盤|通常[盘盤版]", re.I)
GOODS = re.compile(r"ps[1-5]?\s?游戏|游戏机|amiibo|手办|杂志|月号|画册|出票|门票|演唱会票|会员|胸牌|海报|卡片|应援|运费|补款|补差|补拍|定金|尾款|合集|套装出")
JUNK = re.compile(r"专拍|专用|现货|全新|未拆封?|仅拆|拆封|首版|正版|正规|保正|特价|直输盘|日本本土版?|日本|日版|日专|美品|带侧标?|无侧标?|侧标|初回带?|通常|限定|完全|期间|生产|盘|版|绝版|稀有|包邮|唱片|黑胶|彩胶|专辑|单曲|双碟装?|单碟|碟|配件齐全?|主题曲|主题歌|片头曲|片尾曲|插曲|动画|动漫|剧场|原声带?|音乐|乐队|视觉系|周年|纪念|收藏|二手|成色|品相|特典|年"
                  r"|(?<![a-z])(?:\d?cd|\d?dvd|\d?lp|\d?bd|blu-?ray|ost|op|ed|tv|ep|sacd|vol|disc|the best|feat|ver)(?![a-z])", re.I)
CHINESE = re.compile(r"[的们这那你吗吧呢啊给让带为从个么没还很发请买卖]")


def seller_of(img):
    m = re.search(r"/uploaded/i\d/(\d{6,})/", img or "")
    return m[1] if m else ""


@functools.cache
def jp_chars():
    """简体 → 日文汉字。一个简体对应几个字时取日文常用的（JIS 第一水准）。"""
    out = {}
    for a, b in D.PAIRS:
        try:
            e = a.encode("euc_jp")
        except UnicodeEncodeError:
            continue
        if len(e) == 2 and e[0] - 0xA0 <= 47:
            out.setdefault(b, a)
    for b in list(out):  # 系、国 这类日文也这么写，不换；云、后 例外
        try:
            if b not in "云后" and b.encode("euc_jp")[0] - 0xA0 <= 47:
                del out[b]
        except UnicodeEncodeError:
            pass
    return str.maketrans(out)


def to_jp(s):
    """宇宙战舰 → 宇宙戦艦 这类能一对一换的才换；换完还有日文里没有的字就返回空。"""
    s = s.translate(jp_chars())
    try:
        s.encode("euc_jp")
    except UnicodeEncodeError:
        return ""
    return "" if CHINESE.search(s) else s


def tokens(title):
    """标题 → 日本卖家也会写的词：假名、英文；中文说明丢掉。标题被截断时最后半个词不要。"""
    t = re.sub(r"[‾~〜～]", " ", unicodedata.normalize("NFKC", title))
    if len(title) >= 28:
        t = re.sub(r"[a-z0-9ぁ-んァ-ヶー一-鿿]+$", "", t, flags=re.I)
    t = JUNK.sub(" ", t)
    out = []
    for w in re.findall(r"[A-Za-z][A-Za-z0-9*'’.&-]*|[ぁ-んァ-ヶー一-鿿々]+", t):
        kana = re.search(r"[ぁ-んァ-ヶ]", w)
        w = re.sub(r"^[のをはがとにで](?=.{2})", "", w.strip(".'’-&"))
        if (kana or w.isascii()) and len(w) > 1 and w.lower() not in {x.lower() for x in out}:
            out.append(w if w.isascii() else to_jp(w) or w)
    return out


def jp_name(alias):
    """别名里挑日本卖家会写的那个：有假名的 > 日文汉字的 > 英文的。"""
    al = [a.strip() for a in re.split(r"[|｜]", alias or "") if a.strip()]
    kana, han = [a for a in al if re.search(r"[ぁ-んァ-ヶ]", a)], [a for a in al if not a.isascii()]
    return kana[0] if kana else next((a for a in han if a.translate(D.SIMP) != a), "") or (to_jp(han[0]) if han else "") or (al[0] if al else "")


def japanese(title, trust=False):
    """trust：你自己加的卖家，标题里不写“日版”也算，写明别国版的照样不算。"""
    return (trust or bool(JAPAN.search(title))) and not OTHER.search(title) and not GOODS.search(title)


def artist_of(title):
    """“椎名林檎《本能》”“椎名林檎 本能 日版CD”开头的名字。看不准就返回空，由出现次数再把关。"""
    t = JUNK.sub(" ", re.sub(r"[【\[(（][^】\])）]*[】\])）]", " ", unicodedata.normalize("NFKC", title))).strip(" /·-:")
    m = re.match(r"([^《「『/\[]{2,24}?)\s*[《「『]", t) or re.match(r"([A-Za-z][A-Za-z0-9*'.]*(?: [A-Za-z][A-Za-z0-9*'.]*){0,3})(?=\s*[ぁ-んァ-ヶ一-鿿《/]|$)", t) or re.match(r"([ぁ-んァ-ヶー一-鿿々]{2,14})(?=\s|/|$)", t)
    w = m[1].strip() if m else ""
    return "" if len(w) < 2 or CHINESE.search(w) or w.isdigit() else w


class Peers:
    def __init__(self, finder):
        self.f, self.s = finder, finder.s
        with self.s.db() as c:
            c.executescript(SCHEMA)

    def rows(self):
        with self.s.db() as c:
            out = [dict(r) for r in c.execute("SELECT * FROM peer ORDER BY enabled DESC, last_run IS NULL, fresh DESC, sold_n DESC, seen_n DESC")]
            for p in out:
                p["top"] = [dict(r) for r in c.execute("SELECT id,title,cny FROM xycard WHERE seller=? AND sold>0 AND cny BETWEEN 60 AND 3000 ORDER BY sold DESC, sold_at DESC, cny DESC LIMIT 40", (p["id"],)) if japanese(r["title"], not p["auto"]) and MUSIC.search(r["title"])][:3]
        return out

    def save(self, d):
        """页面上加同行、开关。只认主页链接或商品链接里的编号。"""
        if "enabled" in d:
            with self.s.db() as c:
                c.execute("UPDATE peer SET enabled=?, auto=0 WHERE id=?", (int(bool(d["enabled"])), str(d["id"])))
            return
        text = str(d.get("url", "")).strip()
        m = re.search(r"userId=(\d{6,20})", text, re.I) or re.fullmatch(r"(\d{6,20})", text)
        if not m and (i := re.search(r"goofish\.com/item\?(?:.*&)?id=(\d+)", text)):
            with self.s.db() as c:
                r = c.execute("SELECT seller FROM xycard WHERE id=? AND seller<>''", (i[1],)).fetchone()
            m = r and [None, r[0]]
        if not m:
            raise ValueError("要贴对方主页的网址，里面有 userId= 那种")
        with self.s.db() as c:
            c.execute("INSERT INTO peer(id,auto,added) VALUES(?,0,?) ON CONFLICT(id) DO UPDATE SET enabled=1, auto=0, note=''", (m[1], core.now()))

    def delete(self, i):
        with self.s.db() as c:  # 留一行关着的，免得下一轮又自动认回来
            c.execute("UPDATE peer SET enabled=0, auto=0, note='你删掉的' WHERE id=?", (str(i),))

    def scout(self):
        """在平时搜到的卡片里反复出现、又不是代购帖的卖家，就是同行。"""
        seen = {}
        with self.s.db() as c:
            for r in c.execute("SELECT seller,title FROM xycard WHERE seller<>'' AND sold=0"):
                if not D.RESELL.search(r["title"]):
                    seen[r["seller"]] = seen.get(r["seller"], 0) + 1
            c.executemany("UPDATE peer SET seen_n=? WHERE id=? AND runs=0", [(n, k) for k, n in seen.items()])
            room = MAX_PEERS - c.execute("SELECT count(*) FROM peer WHERE enabled=1").fetchone()[0]
            known = {r[0] for r in c.execute("SELECT id FROM peer")}
            new = sorted(((n, k) for k, n in seen.items() if n >= 3 and k not in known), reverse=True)[:max(0, room)]
            c.executemany("INSERT INTO peer(id,seen_n,added) VALUES(?,?,?)", [(k, n, core.now()) for n, k in new])

    def due(self, n):
        """没看过的先看。卖得快的每天看一次，慢的两天，没动静的四天。"""
        t, out = datetime.now(timezone.utc), []
        for p in self.rows():
            hours = 20 if p["fresh"] >= 3 else 46 if p["fresh"] or p["runs"] < 2 else 94
            if p["enabled"] and (not p["last_run"] or datetime.fromisoformat(p["last_run"]) < t - timedelta(hours=hours)):
                out.append(p)
        out.sort(key=lambda p: (p["last_run"] is not None, p["auto"], -p["seen_n"], -p["fresh"]))
        return out[:n]

    def take(self, pid, x):
        """收一次主页结果。第一次看到的已售出不知道是哪天卖的，之后新冒出来的才算“刚卖掉”。"""
        at, sold = core.now(), [k for k in x["cards"] if k.get("sold")]
        with self.s.db() as c:
            p = c.execute("SELECT * FROM peer WHERE id=?", (pid,)).fetchone()
            if not p:
                return
            old = {r["id"]: r["sold"] for r in c.execute("SELECT id,sold FROM xycard WHERE seller=?", (pid,))}
        self.f.add_xy([k for k in x["cards"] if not k.get("sold")], seller=pid)
        self.f.add_xy(sold, seller=pid)
        first_known = next((i for i, k in enumerate(sold) if old.get(k["id"])), 0)
        fresh = [k["id"] for i, k in enumerate(sold) if p["runs"] and not old.get(k["id"]) and (i < first_known or k["id"] in old)]
        cards = x["cards"]
        share = sum(japanese(k["title"]) and bool(MUSIC.search(k["title"])) for k in cards) / len(cards) if cards else 0
        drop = p["auto"] and p["runs"] == 0 and (share < 0.3 or x.get("sold_n", 0) < 20)
        with self.s.db() as c:
            c.executemany("UPDATE xycard SET sold=1, sold_at=? WHERE id=? AND sold=0", [(at, k["id"]) for k in sold])
            c.executemany("UPDATE xycard SET sold=2, sold_at=? WHERE id=?", [(at, i) for i in fresh])
            c.execute("UPDATE peer SET name=?, live_n=?, sold_n=?, runs=runs+1, last_run=?, fresh=?, enabled=?, note=? WHERE id=?",
                      (x.get("name") or p["name"], x.get("live_n", 0), x.get("sold_n", 0), at, len(fresh), int(p["enabled"] and not drop),
                       ("日版碟太少" if share < 0.3 else "卖出太少，没有参考价值") if drop else "", pid))

    def learn(self):
        """同行卖掉的东西 → 给已有范围加热度，没有的艺人和单品加进找货范围。"""
        since = (datetime.now(timezone.utc) - timedelta(days=SOLD_DAYS)).isoformat()
        with self.s.db() as c:
            sold = [dict(r) for r in c.execute("SELECT x.*, p.name, p.auto FROM xycard x LEFT JOIN peer p ON p.id=x.seller WHERE x.sold>0 AND x.seen>?", (since,))]
            seeds = [dict(r) for r in c.execute("SELECT * FROM seed")]
            sold = [r for r in sold if japanese(r["title"], r["auto"] == 0) and MUSIC.search(r["title"]) and r["cny"] >= 20]
            heat, home = {}, {}
            artists = [s for s in seeds if s["alias"] and s["kind"] not in ("hunt", "want", "shop")]
            for r in sold:
                r["w"] = (3 if r["sold"] == 2 else 1) * min(2, r["cny"] / 80)
                for s in artists:
                    if D.has_alias(s["alias"], r["title"]):
                        heat[s["id"]] = heat.get(s["id"], 0) + r["w"]
                        at = min(D.flat(r["title"]).find(a) % 999 for a in D.alias_list(s["alias"]))  # 标题里写在最前面的才是主角
                        if at < home.get(r["id"], (999,))[0]:
                            home[r["id"]] = (at, s)
            c.execute("UPDATE seed SET heat=0 WHERE kind NOT IN ('hunt','want','shop')")
            c.executemany("UPDATE seed SET heat=? WHERE id=?", [(round(v, 1), k) for k, v in heat.items()])
            if c.execute("SELECT count(*) FROM seed WHERE enabled=1 AND kind='shop'").fetchone()[0] >= MAX_SHOP:  # 满了：只是在售、搜过三次都没利润的先让位
                c.execute("UPDATE seed SET enabled=0, note=note||'；先让位给别的' WHERE kind='shop' AND enabled=1 AND runs>=3 AND value<1 AND found=0 AND note LIKE '%在售%'")
            room = {k: n - c.execute("SELECT count(*) FROM seed WHERE enabled=1 AND kind=?", (k,)).fetchone()[0] for k, n in (("hunt", MAX_HUNTS), ("artist", MAX_ARTISTS), ("shop", MAX_SHOP))}

            # 新艺人：在已售出里至少出现 3 次
            names = {}
            for r in sold:
                a = "" if r["id"] in home else artist_of(r["title"])
                if a:
                    names.setdefault(D.flat(a), []).append((a, r))
            new = []
            for k, l in names.items():
                name = l[0][0]
                jp = name if re.search(r"[A-Za-zぁ-んァ-ヶ]", name) else to_jp(name)
                if len(l) >= 3 and jp:
                    new.append((sum(r["w"] for _, r in l), name, f"{jp} CD 限定", "|".join(dict.fromkeys([name, jp])), f"同行卖出过 {len(l)} 件"))
            for w, name, kw, alias, note in sorted(new, reverse=True)[:max(0, room["artist"])]:
                c.execute("INSERT OR IGNORE INTO seed(label,keywords,alias,kind,heat,note) VALUES(?,?,?,'artist',?,?)", (name, kw, alias, round(w, 1), note))

            # 单品：卖出价够高、名字日本卖家也看得懂的，直接去日本找这一件
            # 你自己加的卖家，在售的也算：他们肯进货，就说明这件有赚头
            live = [dict(r) for r in c.execute("SELECT x.*, p.name, p.auto FROM xycard x JOIN peer p ON p.id=x.seller WHERE p.auto=0 AND p.enabled=1 AND x.sold=0 AND x.seen>?", (since,))]
            for r in live:
                r["w"] = min(2, r["cny"] / 80) * (0.5 + min(1, r["want"] / 50))
                near = [(D.flat(r["title"]).find(a) % 999, s) for s in artists for a in D.alias_list(s["alias"]) if D.has_alias(s["alias"], r["title"])]
                if near:
                    home[r["id"]] = min(near, key=lambda x: x[0])
            live = [r for r in live if japanese(r["title"], True) and MUSIC.search(r["title"])]
            hunts = []
            for r in sold + live:
                ws, s = tokens(r["title"]), home.get(r["id"], (0, None))[1]
                if r["cny"] < HUNT_CNY or D.RESELL.search(r["title"]):
                    continue
                al = re.split(r"[|｜]", s["alias"]) if s else []
                rest = [w for w in ws if not any(D.flat(w) in D.flat(a) or D.flat(a) in D.flat(w) for a in al)] if s else ws
                if sum(len(w) * (1 if w.isascii() else 2) for w in rest) < (4 if s else 9) or not s and len(rest) < 2:
                    continue
                who = jp_name(s["alias"]) if s else ""
                rest = [w for w in rest if w not in ("レコード", "アナログ")]
                kw = " ".join([who, *rest[:3 if who else 4], "レコード" if re.search("黑胶|LP", r["title"], re.I) else "CD"]).strip()
                hunts.append((r["w"] * r["cny"], " ".join([who, *rest[:3 if who else 4]]).strip()[:60], kw[:100], s["alias"] if s else "", r["w"], f"{r['name'] or '同行'}{'卖出' if r['sold'] else '在售'} ¥{r['cny']:g}", "hunt" if r["auto"] else "shop"))
            for _, label, kw, alias, w, note, kind in sorted(hunts, reverse=True):
                if room[kind] > 0:
                    room[kind] -= c.execute("INSERT OR IGNORE INTO seed(label,keywords,alias,kind,heat,note) VALUES(?,?,?,?,?,?)", (label, kw, alias, kind, round(w, 1), note)).rowcount


def chance(sold_new, sold_old, want, live_n, comps):
    """卖得掉的把握，0 到 1。同行真卖掉过最有分量，其次想要人数；同款在售的越多越难卖。
    是排序用的估计，不是统计出来的概率。"""
    heat = 0.5 + 2 * sold_new + sold_old + math.log2(1 + want / max(1, live_n)) / 2
    return heat / (heat + 1 + 0.4 * live_n) * (1 - 0.4 / max(1, comps))
