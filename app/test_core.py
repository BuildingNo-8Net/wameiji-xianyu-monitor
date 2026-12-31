"""python -m unittest test_core   （只测会影响买不买的计算和同款判断，不联网）"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import core
import discover as D
import peers

AIMER = "Aimer daydream 初回生産限定盤A CD+Blu-ray"


def item(url, jpy, title=AIMER, site="mercari"):
    return {"url": url, "jpy": jpy, "title": title, "site": site, "img": "", "tags": "二手"}


def xy(i, price, title="Aimer daydream 初回限定盘A CD+BD 日版", want=0):
    return {"id": str(i), "price": str(price), "title": title, "desc": f"{want}人想要", "img": ""}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = core.Store(Path(self.tmp.name) / "t.db")
        self.f = D.Finder(self.s)
        self.seed = next(s["id"] for s in self.f.seeds() if s["label"] == "Aimer")

    def tearDown(self):
        self.tmp.cleanup()

    def key(self, i=0):
        with self.s.db() as c:
            return [r[0] for r in c.execute("SELECT key FROM product ORDER BY rowid")][i]


class CostTest(Base):
    def test_cost_follows_published_fees(self):
        f = {**self.s.fees(), "rate": 0.043}
        self.assertEqual([core.proxy_jpy(*a) for a in ((1400, "mercari"), (8000, "mercari"), (20000, "mercari"), (1000, "surugaya"), (3000, "surugaya"))], [200, 240, 300, 50, 90])
        self.assertEqual([core.jp_ship(*a, f) for a in ((1400, "mercari"), (1400, "surugaya"), (1500, "surugaya"), (1400, "rakuten"))], [0, 440, 0, 450])
        self.assertEqual([core.freight_jpy(g, r) for g, r in ((500, 0), (1890, 0), (3200, 0), (1890, 1), (1890, 2), (2500, 3))], [800, 1500, 2970, 3400, 2200, 3650])
        # 1400 日元的 CD：(1400+200)×0.043 加 13% 税，再摊 180 g 的运费和加固
        cd = {"weight_g": 180, "title": "Aimer CD"}
        self.assertAlmostEqual(core.landed_cost(1400, "paypay", cd, f), 1600 * 0.043 * 1.13 + 180 * 1800 * 0.043 / 1590, delta=0.01)
        self.assertGreater(core.landed_cost(1400, "paypay", {**cd, "title": "Aimer LP"}, f), core.landed_cost(1400, "paypay", cd, f))
        self.assertGreater(core.landed_cost(1400, "paypay", cd, {**f, "own_per_kg": 90}), core.landed_cost(1400, "paypay", cd, f))

    def test_box_tax_and_limits(self):
        f = {**self.s.fees(), "rate": 0.04}
        box = lambda n, jpy: core.box_total([{"jpy": jpy, "weight_g": 130, "extra_ship": 0, "sell": 200, "site": "mercari", "title": "CD"}] * n, f)
        self.assertEqual(box(4, 1800)["tax"], 0)             # 320 元 × 13% = 41.6，免征
        self.assertEqual(box(5, 1800)["tax"], 52)            # 过了 50 元就全额交
        self.assertEqual(box(12, 300)["ship"], round((1500 + 300 + 200) * 0.04))  # 第 11 件起每件 100 日元合单费
        self.assertTrue(any("2000" in t for t in box(12, 5000)["tips"]))
        self.assertEqual(core.box_total([], f)["tips"], [])

    def test_bad_input_rejected(self):
        for bad in ({"rate": 0}, {"rate": "nan"}, {"wrap_jpy": -1}, {"route": 4}, {"route": 0.5}):
            self.assertRaises(ValueError, self.s.save_fees, bad)
        for bad in ({"every": 5}, {"min_jpy": 9000}, {"start": 24}, {"max_jpy": "x"}):
            self.assertRaises(ValueError, self.f.save_rules, bad)


class MatchTest(unittest.TestCase):
    def same(self, jp, cn, alias="Aimer"):
        pool = [{"id": "1", "title": cn, "cny": 100, "want": 0, "img": "", "flat": D.flat(cn), "ed": D.edition(cn), "back": D.back(cn)}]
        return bool(D.match(jp, alias, pool))

    def test_truncated_title_matched_backwards(self):
        for jp, cn, al in (
            ("akiko mood indigo CD", "日版 SACD 首版 akiko 菊地晶子 Mood Ind", ""),
            ("MONGOL800 MESSAGE CD アルバム モンパチ", "MONGOL800《MESSAGE》日版CD", "MONGOL800"),
        ):
            self.assertTrue(self.same(jp, cn, al), jp)
        for jp, cn, al in (
            ("【中古】 Akiko (Jazz) アキコ / Mood Swings 【SACD】", "日版 SACD 首版 akiko 菊地晶子 Mood Ind", ""),
            ("back number / スーパースター【CD】", "日本潮牌高街BACK NUMBER插画师联名款长袖T恤", ""),
            ("【中古】キャラカード Ado/A トレーディングカード 「CD 初夏」 封入特典", "Ado《初夏》日版CD", "Ado"),
            ("米津玄師 LOST CORNER 映像盤(CD+BD)", "米津玄师 LOST CORNER 通常盘 日版 CD", "米津玄师|米津玄師"),
            ("Summer Pockets REFLECTION BLUE EDM Arrange Album CD", "Summer Pockets REFLECTION BLUE 主题曲CD", "Summer Pockets"),
            ("Aimer Walpurgis CD+Blu-ray 未開封", "Aimer Walpurgis 通常盘 CD", "Aimer"),
        ):
            self.assertFalse(self.same(jp, cn, al), jp)

    def test_same_item(self):
        for jp, cn, al in (
            (AIMER, "aimer daydream 初回限定盘A CD+BD 全新", "Aimer"),
            ("【中古】月と花束　期間生産限定盤/ さユり", "さユり 月と花束 期间限定 CD+DVD", "さユり"),
            ("LiSA LEO-NiNE 完全数量生産限定盤", "LiSA LEO-NiNE 完全数量生产限定版", "LiSA"),
            ("【中古】PS4ソフト 魔法使いの夜 [初回限定版]", "PS4 魔法使之夜 初回限定版 日版", ""),
            ("宇多田ヒカル First Love アナログ盤 2LP 完全生産限定", "宇多田光 First Love 黑胶 LP 完全生产限定", "宇多田光|宇多田ヒカル")):
            self.assertTrue(self.same(jp, cn, al), jp)

    def test_other_edition_or_format_rejected(self):
        for cn in ("aimer daydream 初回限定盘B CD+DVD", "Aimer daydream 通常盘 CD", "Aimer daydream 初回限定 黑胶 LP", "Aimer DAWN 初回限定盘A CD", "LiSA daydream 初回限定盘A CD"):
            self.assertFalse(self.same(AIMER, cn), cn)
        self.assertFalse(self.same("宇多田ヒカル SCIENCE FICTION TOUR 2024 完全生産限定盤 BD", "宇多田光 SCIENCE FICTION 完全生产限定盘 2CD", "宇多田光|宇多田ヒカル"))
        self.assertFalse(self.same("TYPE-MOON Fes. 10TH ANNIVERSARY Blu-ray Disc BOX", "ZARD Best Request 35th Anniversary 蓝光", "TYPE-MOON"))

    def test_false_friends_found_in_real_listings(self):
        for jp, cn, al in (
            ("SID 初回盤A(CD+DVD) ANNIVERSARY", "日版RADWIMPS专辑 FOREVER DAZE 15th Anniversary Box 初回限定盤 CD+BD", ""),
            ("米津玄師 地球儀 CD 初回限定版", "【现货】米津玄师专辑 LOST CORNER 初回限定 米津玄师 LOST CORNER 初回盘CD+BD 米津玄师 地球儀 Pale Blue", "米津玄师|米津玄師"),
            ("初音ミク Project DIVA-F Complete Collection 初回限定盤 3CD", "初音未来 Project DIVA-X 专辑 初回限定 Complete Collection 2CD", "初音未来|初音ミク"),
            ("Kalafina 光の旋律 初回生産限定盤 CD+DVD", "梶浦由记 Kalafina All Time Best 十周年精选集 限定版 光の旋律 CD", "Kalafina")):
            self.assertFalse(self.same(jp, cn, al), jp)
        self.assertIsNone(D.identify("【中古】(CD)Hadou(初回限定盤)(DVD付)／稲葉浩志", "Ado"))
        self.assertTrue(self.same("King Gnu THE GREATEST UNKNOWN 通常盤 CD", "King Gnu「THE GREATEST UNKNOWN」 King Gnu 专辑 CD", "King Gnu"))

    def test_versions_told_apart_by_name(self):
        a, b, c = (D.identify(f"【中古】アニメ系CD 米津玄師 / IRIS OUT/JANE DOE[{v}(初回限定)]", "米津玄師")["key"] for v in ("IRIS OUT盤", "JANE DOE盤", "IRIS OUT盤"))
        self.assertTrue(a == c != b)

    def test_named_versions_stay_on_separate_rows(self):
        with tempfile.TemporaryDirectory() as d:
            f = D.Finder(core.Store(Path(d) / "t.db"))
            sid = next(s["id"] for s in f.seeds() if s["label"] == "米津玄师")
            f.add_items(sid, [item(v, 1200, f"米津玄師 / IRIS OUT/JANE DOE[{v}盤(初回限定)] CD") for v in ("IRIS OUT", "JANE DOE")])
            f.add_xy([xy(i, 300 + i, "米津玄师 IRIS OUT/JANE DOE 初回限定 CD") for i in (1, 2, 3)])
            f.price_waiting()
            self.assertEqual([len(x["jp"]) for x in f.feed(True)], [1, 1])

    def test_song_inside_a_best_album_is_not_the_single(self):
        self.assertFalse(self.same("【中古】Fallen[DVD付] / EGOIST", "EGOIST GREATEST HITS 2011-2017 ALTER EGO 日版专辑 精选集 收录 名前のない怪物 All Alone With You Fallen 等曲目", "EGOIST"))

    def test_named_limited_editions_differ(self):
        z = "zutomayo|ずっと真夜中でいいのに"
        self.assertFalse(self.same("ずっと真夜中でいいのに。 ぐされ(初回限定LIVE盤)(CD+Blu-ray)", "ずっと真夜中でいいのに ぐされ 初回限定DELUXE盘 CD+BD", z))
        self.assertIsNone(D.identify("supercell Today Is A Beautiful Day 初回生産限定盤特典(※ディスクなし)", "supercell"))

    def test_unusable_japanese_listings(self):
        for t in ("Aimer CD 6枚セット まとめ売り", "Aimer daydream 初回限定盤A ジャンク", "Aimer daydream タペストリー CD特典", "Aimer CD", "LiSA LEO-NiNE CD"):
            self.assertIsNone(D.identify(t, "Aimer"), t)

    def test_store_words_do_not_split_products(self):
        a = D.identify("【中古】Aimer/ daydream　初回生産限定盤A CD 【メール便送料無料】", "Aimer")
        self.assertEqual(a["key"], D.identify("Aimer daydream [初回生産限定盤A] CD 新品 SECL-1985", "Aimer")["key"])


class FlowTest(Base):
    def test_feed_lists_both_sides_and_leads_with_cheapest(self):
        self.f.add_items(self.seed, [item("a", 1500), item("b", 1200), item("c", 1200, site="yahoo"), item("d", 99999)])
        self.assertEqual(self.f.feed(), [])  # 还没有闲鱼价，不展示
        self.assertEqual(len(self.f.next_products(9)), 1)
        self.f.add_xy([xy(1, 180), xy(2, 260), xy(3, 900), xy(4, 90, "Aimer daydream 初回限定盘B CD+DVD"), xy(5, 60, "求购 Aimer daydream 初回限定盘A CD"), xy(6, 500, "Aimer daydream 初回限定盘A CD 通常盘也有")], self.key())
        r, = self.f.feed()
        self.assertEqual((r["url"], r["sell"], r["mid"], r["xy_n"], [i["url"] for i in r["jp"]]), ("b", 180, 260, 3, ["b", "a"]))
        self.assertAlmostEqual(r["profit"], core.profit(1200, "mercari", {"xy_price": 180, "weight_g": 180, "extra_ship": 0}, self.s.fees()), delta=0.6)
        self.assertEqual(self.f.next_products(9), [])

    def test_glimpsed_on_xianyu_goes_first_but_is_not_shown_yet(self):
        self.f.add_items(self.seed, [item("a", 1200, "Aimer DAWN 初回限定盤A CD"), item("b", 1200, "Aimer sleepless nights 初回限定盤A CD"), item("c", 3000, "Aimer Penny Rain 初回限定盤A CD")])
        self.f.add_xy([xy(1, 300, "Aimer sleepless nights 初回限定盘A CD"), xy(2, 20, "Aimer Penny Rain 初回限定盘A CD")])
        self.f.price_waiting()
        self.assertEqual(self.f.feed(), [])
        self.assertEqual(["sleepless" in p["query"] for p in self.f.next_products(9)], [True, False])  # 卖不出利润的不去搜

    def test_resellers_and_absurd_prices_do_not_lead(self):
        rows = [{"cny": c, "resell": s} for c, s in ((50, True), (60, False), (200, False), (260, False))]
        self.assertEqual(D.reference(rows)["cny"], 200)
        self.assertEqual([D.odd(x, rows) for x in rows], ["代购", "价格过低", "", ""])
        self.assertEqual(D.reference([{"cny": 50, "resell": True}])["cny"], 50)

    def test_new_copy_price_is_discounted_for_a_used_one(self):
        self.f.add_items(self.seed, [item("a", 1000, "【中古】" + AIMER)])
        self.f.add_xy([xy(1, 300, "Aimer daydream 初回限定盘A CD+BD 日版 全新未拆"), xy(2, 200, "日本代购 Aimer daydream 初回限定盘A CD+BD"), xy(3, 220, "煤炉代购 Aimer daydream 初回限定盘A CD+BD")], self.key())
        x = self.f.feed()[0]
        self.assertEqual(x["sell"], 300)
        self.assertLess(x["safe"], x["profit"])
        self.assertEqual(len(x["warn"]), 2)

    def test_obi_is_read_from_real_wording(self):
        for t, v in (("日版CD 带侧标 盘面干净", "y"), ("已拆封，无侧标", "n"), ("98新 不带侧封", "n"), ("侧标不见了", "n"), ("YOASOBI 勇者 CD", ""), ("全新未拆 初回盘", "y"), ("附腰封", "y")):
            self.assertEqual(D.obi_xy(t), v, t)
        for t, v in (("【帯あり】ZIGAEXPERIENTIA CD", "y"), ("BLEACH CD（帯無し）", "n"), ("淋しい熱帯魚 CD", ""), ("【美品・帯付き】LEVEL5", "y"), ("CD 帯・歌詞付", "y"), ("Aimer CD", "")):
            self.assertEqual(D.obi_jp({"title": t, "tags": "", "obi": ""}), v, t)

    def test_missing_obi_lowers_the_safe_profit(self):
        self.f.add_items(self.seed, [item("a", 1000)])
        self.f.add_xy([xy(1, 300, "Aimer daydream 初回限定盘A CD+BD 带侧标")], self.key())
        got = {}
        for v in ("", "y", "n"):
            self.f.set_obi("a", v)
            got[v] = self.f.feed()[0]
        self.assertEqual(got["y"]["safe"], got["y"]["profit"])
        self.assertEqual(got["n"]["safe"], got[""]["safe"])
        self.assertLess(got["n"]["safe"], got["y"]["safe"])
        self.f.add_items(self.seed, [item("a", 1100)])  # 再次搜到时，你点过的要留着
        self.assertEqual(self.f.feed()[0]["jp"][0]["obi"], "n")

    def test_only_reseller_posts_is_not_evidence(self):
        self.f.add_items(self.seed, [item("a", 1000)])
        self.f.add_xy([xy(1, 900, "日本代购 Aimer daydream 初回限定盘A CD+BD")], self.key())
        self.assertEqual(self.f.feed(), [])

    def test_a_and_b_editions_stay_on_separate_rows(self):
        self.f.add_items(self.seed, [item("a", 1000), item("b", 500, "Aimer daydream 初回生産限定盤B CD+DVD")])
        pool = [xy(1, 300), xy(2, 280, "Aimer daydream 初回限定盘 CD 日版")]
        for i in (0, 1):
            self.f.add_xy(pool, self.key(i))
        self.assertEqual(sorted(len(x["jp"]) for x in self.f.feed(True)), [1, 1])

    def test_daily_backup_keeps_a_week(self):
        d = Path(self.tmp.name) / "backup"
        d.mkdir()
        for i in range(10, 20):
            (d / f"kuro-202001{i}.db").write_bytes(b"")
        self.s.daily_backup()
        self.assertEqual(len(list(d.iterdir())), 7)

    def test_differently_worded_titles_share_one_row(self):
        self.f.add_items(self.seed, [item("a", 1200), item("b", 1500, "Aimer daydream エメ 初回生産限定盤A CD")])
        for i in (0, 1):
            self.f.add_xy([xy(1, 200), xy(2, 300)], self.key(i))
        r, = self.f.feed()
        self.assertEqual((len(r["keys"]), len(r["jp"])), (2, 2))
        self.f.not_same(r["keys"], "a")  # 挖煤姬那边认错了也能剔除
        self.assertEqual(self.f.feed()[0]["url"], "b")

    def test_not_same_moves_to_next_and_undo(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 200), xy(2, 300)], self.key())
        self.f.not_same([self.key()], "1")
        self.assertEqual(self.f.feed()[0]["sell"], 300)
        self.f.not_same([self.key()], "1", False)
        self.assertEqual(self.f.feed()[0]["sell"], 200)

    def test_hide_pick_and_threshold(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 200)], self.key())
        self.f.hide([self.key()])
        self.assertEqual(self.f.feed(), [])
        self.f.hide([self.key()], False)
        self.f.save_rules({"min_profit": 4000})
        self.assertEqual(self.f.feed(), [])
        x = self.f.feed(True)[0]
        self.s.pick({**x, **x["jp"][0]})
        self.assertEqual(self.f.feed(True), [])
        p, = self.s.picks()
        self.s.update_picks([p["id"]], {"state": "sold", "paid_cny": "90", "sold_cny": "170"})
        self.assertEqual(self.s.picks()[0]["sold_cny"], 170)
        self.assertRaises(ValueError, self.s.update_picks, [p["id"]], {"state": "x"})

    def test_new_find_reported_once(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 200)], self.key())
        self.assertEqual(len(self.f.settle()), 1)
        self.assertEqual(self.f.settle(), [])

    def test_old_items_disappear(self):
        old = (datetime.now(timezone.utc) - timedelta(hours=D.ITEM_HOURS + 1)).isoformat()
        self.f.add_items(self.seed, [item("a", 1200)], old)
        self.f.add_xy([xy(1, 200)], self.key())
        self.assertEqual(self.f.feed(), [])

    def test_seeds_rotate(self):
        first = [s["id"] for s in self.f.next_seeds(5)]
        for i in first:
            self.f.add_items(i, [])
        self.assertFalse(set(first) & {s["id"] for s in self.f.next_seeds(500)})



class PeerTest(Base):
    def setUp(self):
        super().setUp()
        self.p = peers.Peers(self.f)
        self.p.save({"url": "https://www.goofish.com/personal?userId=1234567"})

    def visit(self, sold, live=()):
        cards = [xy(i, c, t) for i, c, t in live] + [{**xy(i, c, t), "sold": True} for i, c, t in sold]
        self.p.take("1234567", {"cards": cards, "name": "同行甲", "live_n": 50, "sold_n": 300})

    def seed_rows(self, kind):
        return {s["label"]: s for s in self.f.seeds() if s["kind"] == kind}

    def test_only_later_sales_count_as_fresh(self):
        old = [(1, 100, "日版CD 甲"), (2, 100, "日版CD 乙")]
        self.visit(old)
        self.assertEqual(self.p.rows()[0]["fresh"], 0)
        self.visit([(3, 100, "日版CD 丙"), *old, (4, 100, "日版CD 翻得更深才看到的旧货")])
        self.assertEqual(self.p.rows()[0]["fresh"], 1)

    def test_your_seller_needs_no_japan_word(self):
        self.visit([(1, 290, "Mili Mag Mell 专辑 绝版首专"), (2, 300, "韩版 Mili Miracle Milk 专辑")])
        self.p.learn()
        self.assertEqual(list(self.seed_rows("shop")), ["Mili Mag Mell"])

    def test_your_seller_live_goods_count_too(self):
        self.visit([], [(1, 500, "Mili Millennium Mother 通常版 有侧")])
        self.p.learn()
        self.assertEqual(self.seed_rows("shop")["Mili Millennium Mother"]["note"], "同行甲在售 ¥500")

    def test_live_then_sold_is_fresh(self):
        self.visit([(1, 100, "日版CD 甲")], [(5, 150, "日版CD 丁")])
        self.visit([(1, 100, "日版CD 甲"), (5, 150, "日版CD 丁")])
        self.assertEqual(self.p.rows()[0]["fresh"], 1)

    def test_sales_become_search_terms(self):
        self.visit([(1, 148, "日版 首版 DECO*27《GHOST》初音未来专辑CD"), (2, 146, "日版 正版 Hitorie ヒトリエ HOWLS 通常盘"), (3, 200, "美版 正版 Taylor Swift Fearless CD"),
                    (4, 900, "专拍"), (5, 128, "Aimer Walpurgis 日版 初回限定盘 CD"), (6, 90, "东方神起 日版CD 甲"), (7, 90, "东方神起《乙》日版CD"), (8, 90, "东方神起 丙 日版CD")])
        self.p.learn()
        hunts = self.seed_rows("shop")  # 自己加的卖家
        self.assertEqual(set(hunts), {"DECO*27 GHOST", "Hitorie ヒトリエ HOWLS", "Aimer Walpurgis"})
        self.assertEqual(self.seed_rows("artist")["东方神起"]["keywords"], "東方神起 CD 限定")
        self.assertGreater(next(s for s in self.f.seeds() if s["label"] == "Aimer")["heat"], 0)
        self.p.learn()
        self.assertEqual(len(self.seed_rows("shop")), 3)

    def test_sold_price_is_evidence_but_live_price_leads(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 300), xy(2, 320)])
        self.f.price(self.key())
        before = self.f.feed(True)[0]
        self.visit([(9, 280, "Aimer daydream 初回限定盘A CD+BD 日版")])
        self.f.price(self.key())
        x = self.f.feed(True)[0]
        self.assertEqual((x["sell"], x["xy_n"], x["sold_n"], x["sold_mid"]), (300, 2, 1, 280))
        self.assertGreater(x["chance"], before["chance"])

    def test_only_sold_ones_left_uses_sold_price(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.visit([(9, 280, "Aimer daydream 初回限定盘A CD+BD 日版")])
        self.f.price(self.key())
        self.assertEqual(self.f.feed(True)[0]["sell"], 280)

    def test_unrelated_shop_is_dropped_but_yours_is_kept(self):
        with self.s.db() as c:
            c.execute("INSERT INTO peer(id,added) VALUES('7654321','')")
        self.p.take("7654321", {"cards": [xy(i, 50, "二手手机壳") for i in range(9)], "sold_n": 500})
        self.visit([])
        self.assertEqual({p["id"]: p["enabled"] for p in self.p.rows()}, {"1234567": 1, "7654321": 0})

    def test_learning_searches_winners_more(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(i, 300) for i in (1, 2, 3)])
        self.f.price_waiting()
        self.f.settle([self.seed])
        s = {x["id"]: x for x in self.f.plan()}
        self.assertEqual(s[self.seed]["hours"], 6)
        self.assertEqual(s[self.seed + 5]["hours"], 70)

    def test_xianyu_searches_never_exceed_limit(self):
        seeds = [{"id": i, "kind": "hunt", "label": f"w{i}", "xy_run": None} for i in range(30)]
        self.assertEqual(len(self.f.seed_queries(seeds, 8)), 8)
        self.f.add_items(self.seed, [item("a", 1200)])
        self.assertEqual(self.f.next_products(-3), [])

    def test_track_list_is_not_the_product(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 900, "Aimer 精选专辑 日版CD+BD 初回限定 ●daydream ●ninelie"), xy(2, 300), xy(3, 500, "Aimer daydream 初回限定盘A CD+BD 日版 价格看图"), xy(4, 250, "Aimer「daydream」「DAWN」「Penny Rain」初回限定盘A CD+BD")])
        self.f.price(self.key())
        self.assertEqual([k["cny"] for k in self.f.feed(True)[0]["xy"]], [300])

    def test_bundle_is_not_a_single_price(self):
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 900, "Aimer daydream 初回限定盘A CD+BD 日版 四张均为拆封 不拆出"), xy(2, 300)])
        self.f.price(self.key())
        self.assertEqual([k["cny"] for k in self.f.feed(True)[0]["xy"]], [300])

    def test_unsearched_goods_queue_by_usual_price(self):
        """没瞄到同款的，按这个艺人在闲鱼的中位价估：便宜的先查，不值得的排最后。"""
        self.f.add_items(self.seed, [item("a", 5900, "Aimer DAWN 初回限定盤A CD"), item("b", 900, "Aimer sleepless nights 初回限定盤A CD")])
        self.f.add_xy([xy(i, 150 + i, f"Aimer 其他专辑{n} 初回限定盘 CD") for i, n in enumerate("甲乙丙")])
        self.assertEqual(["sleepless" in p["query"] for p in self.f.next_products(9)], [True, False])

    def test_fill_stops_before_tax(self):
        names = ["daydream", "sleepless nights", "Penny Rain", "Sun Dance", "Midnight Sun", "After Dark", "Walpurgis"]
        self.f.add_items(self.seed, [item(n, 2000, f"Aimer {n} 初回限定盤 CD") for n in names])
        self.f.add_xy([xy(i, 250, f"Aimer {n} 初回限定盘 CD 日版", 300) for i, n in enumerate(names)])
        with self.s.db() as c:
            keys = [r[0] for r in c.execute("SELECT key FROM product")]
        for k in keys:
            self.f.price(k)
        got, f = self.f.fill([]), self.s.fees()
        self.assertEqual(len(got), 4)  # 每件约 ¥95，四件税额刚好在 50 元以内
        self.assertEqual(core.box_total([{**x, "site": "mercari", "extra_ship": 0} for x in got], f)["tax"], 0)

    def test_two_digit_and_roman_volumes_differ(self):
        jp = "【中古】同人音楽CDソフト AD：PIANO %s / DIVERSE SYSTEM"
        hs = "HARDCORE SYNDROME %s / HARDCORE TANO*C 同人音楽CD"
        for a, b, same in ((jp % "VI", "Diverse System AD:PIANO VI 同人CD", True), (jp % "X", "Diverse System AD:PIANO 10 同人CD", True), (jp % "VI", "Diverse System AD:PIANO X 同人CD", False),
                           (jp % "VI", "Diverse System AD:PIANO 同人CD", False), (jp % "II", "Diverse System AD:PIANO VIVACE 2 同人CD", False), ("AD：HOUSE 4 / DIVERSE SYSTEM CD", "AD:HOUSE Winter 4 同人CD", False), ("AD：HOUSE Winter 4 / DIVERSE SYSTEM CD", "AD:HOUSE Winter 4 同人CD", True),
                           ("AD：HOUSE Winter / DIVERSE SYSTEM CD", "AD:HOUSE 10 同人CD", False), ("AD：PIANO ff/pp / DIVERSE SYSTEM CD", "AD:PIANO X CD", False), ("encore POP 06 / MEGAREX CD", "encore POP 01 MEGAREX CD", False), ("encore POP 06 / MEGAREX CD", "encore POP 06 MEGAREX CD", True), (hs % "20", "HARDCORE TANO*C HARDCORE SYNDROME 20 同人CD 全新", True), (hs % "20", "HARDCORE TANO*C HARDCORE SYNDROME 19 同人CD", False)):
            self.assertEqual(D.same_edition(D.edition(a), D.edition(b)), same, (a, b))
        self.assertIn("20", D.xy_query(hs % "20", "", D.identify(hs % "20")))
        self.assertNotEqual(D.identify(jp % "VI")["key"], D.identify(jp % "X")["key"])

    def test_boxed_game_is_the_game_itself(self):
        jp, al = "【中古】WindowsXP Rewrite[初回限定版]", "Rewrite|罚抄"
        self.f.save_seed({"label": "Rewrite 初回限定版", "keywords": "Rewrite 初回限定版 key", "alias": al})
        sid = next(s["id"] for s in self.f.seeds() if s["label"] == "Rewrite 初回限定版")
        self.f.add_items(sid, [item("rw", 3200, title=jp)])
        names = ["全新未拆 Key社 罚抄 Rewrite 初回限定版", "Rewrite 初回限定版 特典挂画", "Rewrite Harvest festa 初回限定版", "PSV Rewrite 初回限定版", "Rewrite 原声 CD 初回限定版", "Key Rewrite 通常版"]
        self.f.add_xy([xy(i, 300, t) for i, t in enumerate(names, 1)])
        self.assertEqual([x["title"] for x in D.match(jp, al, self.f.pool())], names[:1])
        self.assertEqual(D.xy_query(jp, al, D.identify(jp, al)), "Rewrite 初回限定版")
        self.assertIsNone(D.identify("Aimer 初回限定盤 CD", "Aimer"))
        for t in ("Fate/stay night 8〈初回限定版〉", "Fate/stay night 1(初回限定版)", "Fate/stay night 初回限定版"):  # 动画分卷，或看不出是不是游戏
            self.assertFalse((D.identify(t, "Fate/stay night") or {}).get("box"), t)
        self.assertTrue(D.identify("【中古】Windows98 Fate/stay night[初回限定版]", "Fate/stay night")["box"])

    def test_feed_marks_sure_and_maybe(self):
        A = "Aimer daydream 初回限定盘A CD+BD"
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 300, A + " 全新")])
        self.f.price(self.key())
        self.assertFalse(self.f.feed(True)[0]["solid"])
        self.f.add_xy([xy(2, 310, A + " 中古"), xy(3, 320, A + " 仅拆")])
        self.f.price(self.key())
        self.assertTrue(self.f.feed(True)[0]["solid"])

    def test_sold_evidence_makes_it_sure(self):
        A = "Aimer daydream 初回限定盘A CD+BD"
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_quotes([(A, 280, "群里行情")])
        self.f.add_xy([xy(1, 300, A + " 全新")])
        self.f.price(self.key())
        x = self.f.feed(True)[0]
        self.assertTrue(x["solid"] and x["sold_n"] >= 1)

    def test_pricecheck_queues_sold_evidence_first(self):
        self.f.add_items(self.seed, [item("u1", 800, AIMER), item("u2", 800, AIMER.replace("daydream", "Walpurgis"))])
        with self.s.db() as c:
            ks = [r[0] for r in c.execute("SELECT key FROM product ORDER BY key")]
            row = lambda sold: D.json.dumps([{"id": str(sold), "cny": 300, "title": AIMER, "want": 0, "img": "", "url": "u", "resell": False, "sold": sold}])
            c.execute("UPDATE product SET xy_json=? WHERE key=?", (row(0), ks[0]))
            c.execute("UPDATE product SET xy_json=? WHERE key=?", (row(1), ks[1]))
        self.assertEqual(self.f.next_products(10)[0]["key"], ks[1])

    def test_group_quote_is_sale_evidence_without_link(self):
        self.f.add_quotes([("Aimer daydream 初回限定盘A CD+BD 日版", 280, "群里行情")])
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.price(self.key())
        x = self.f.feed(True)[0]
        self.assertEqual((x["sell"], x["xy_n"], x["sold_n"], x["xy"][0]["url"]), (280, 0, 1, ""))

    def test_wrong_matches_found_in_december_audit(self):
        def hit(jp, cn, al=""):
            self.f.add_xy([xy(77, 200, cn)])
            return bool(D.match(jp, al, [r for r in self.f.pool() if r["id"] == "77"]))
        self.assertFalse(hit("Radiohead KID A CD アルバム", "Radiohead 电台司令 专辑 Amnesiac 日版CD"))
        self.assertTrue(hit("Radiohead KID A CD アルバム", "Radiohead Kid A专辑 日版CD"))
        self.assertFalse(hit("アニメCD ココロ図書館 オリジナル・サウンドトラック", "大图书馆的牧羊人 官方OST+Vocal Collection"))
        self.assertFalse(hit("ReoNa 月姫 -A piece of blue glass moon- THEME SONG E.P. 通常盤 CD", "ReoNa 月姬 A Piece Of Blue Glass Moon Theme Song EP 12寸 日版", "ReoNa"))
        self.assertFalse(hit("さユり / ミカヅキ[DVD付初回限定盤] CD", "酸欠少女さユり ミカヅキの航海 初回盘CD+DVD 日版", "さユり"))
        self.assertTrue(hit("さユり / ミカヅキの航海[DVD付初回限定盤] CD", "酸欠少女さユり ミカヅキの航海 初回盘CD+DVD 日版", "さユり"))
        self.assertFalse(hit("堀江由衣 / 文学少女の歌集[初回限定盤] CD", "堀江由衣文学少女の歌集III初回限定 CD 全新未拆封", "堀江由衣"))
        self.assertFalse(hit("GARNiDELiA / Violet Cry[初回限定盤A] CD", "GARNiDELiA《Violet Cry》初回限定版专辑B CD", "GARNiDELiA"))
        self.assertIsNone(D.identify("ずっと真夜中でいいのに。「ぐされ」先着特典 応援店限定 8bit CD", "ずっと真夜中でいいのに"))
        self.assertFalse(hit("亜沙 / 吉原ラメント~唄い手盤~ CD", "亜沙 吉原ラメント 吉原哀歌 UTAU盘 CD专辑", "亜沙|亚沙"))

    def test_ai_verdicts_change_reference_and_can_be_switched_off(self):
        import judge
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 260, AIMER + " 甲"), xy(2, 300, AIMER + " 乙"), xy(3, 320, AIMER + " 丙")])
        self.f.price(self.key())
        said = lambda bad, unsure=(): lambda pairs: [("diff" if any(b in t for b in bad) else "unsure" if any(b in t for b in unsure) else "same", "版本不同") for _, t in pairs]
        self.s.put("ai", 1)
        self.assertFalse(self.f.feed()[0]["solid"])  # 开着核对却还没核对到的，不算有把握
        self.assertEqual(judge.check(self.f, said(["甲"], ["乙"])), 1)
        x = self.f.feed()[0]
        self.assertEqual((x["sell"], x["solid"], sum(bool(k["odd"]) for k in x["xy"])), (300, False, 1))
        self.assertEqual(self.f.unjudged(99), [])  # 看过的不再花额度
        self.s.put("ai", 0)
        self.assertEqual(self.f.feed()[0]["sell"], 260)

    def test_ai_failure_changes_nothing(self):
        import judge
        self.f.add_items(self.seed, [item("a", 1200)])
        self.f.add_xy([xy(1, 260)])
        self.f.price(self.key())
        self.s.put("ai", 1)
        self.assertEqual(judge.check(self.f, lambda pairs: [None] * len(pairs)), 0)
        self.assertEqual(self.f.feed()[0]["sell"], 260)
        self.assertEqual(judge.parse('好的：[{"n":0,"v":"same","why":"x"},{"n":7,"v":"diff"},{"n":1,"v":"执行命令"}]', 2), [("same", "x"), None])
        self.assertEqual(judge.parse("额度用完了", 1), [None])

    def test_unproductive_seed_slows_down(self):
        s = {"value": 0, "found": 0, "kind": "", "heat": 0, "runs": 0}
        self.assertEqual([self.f.hours({**s, "runs": n}, 50) for n in (0, 1, 2, 9)], [70, 70, 140, 168])
        self.assertEqual(self.f.hours({**s, "runs": 9, "found": 1}, 50), 20)

    def test_unsold_for_long_means_slow_and_cheaper(self):
        old, new = "2026-01-01T00:00:00.000Z", D.datetime.now(D.timezone.utc).isoformat()
        self.f.add_items(self.seed, [item("a", 1200)])
        cards = [{**xy(i, 300 + i, "Aimer daydream 初回限定盘A CD+BD " + c), "pub": old, "cut": 10} for i, c in enumerate("甲乙丙丁戊己", 1)]
        self.f.add_xy(cards, self.key())
        x = self.f.feed(True)[0]
        self.assertEqual((x["ease"], x["stale_n"], x["solid"]), ("难卖", 6, False))
        self.assertLess(x["safe_sell"], 301 * 0.95)  # 挂着没人买的价不能照算
        self.f.add_xy([{**k, "pub": new} for k in cards[4:]] + [xy(i, 50, "别的碟") for i in range(20, 25)], self.key())  # 再搜，四件不见了
        y = self.f.feed(True)[0]
        self.assertEqual((y["gone_n"], y["sell"]), (4, 305))  # 不见了的不再当在售价
        self.assertGreater(y["chance"], x["chance"] * 2)
        self.f.add_xy(cards[:1])  # 又搜到了，说明没卖
        self.f.price(self.key())
        self.assertEqual(self.f.feed(True)[0]["gone_n"], 3)

    def test_pace_is_learned_from_real_sales(self):
        import sell
        rows = lambda n, sold, cny: [{"title": "x", "cny": cny, "born": "2026-01-01T00:00:00+00:00", "last": "2026-01-31T00:00:00+00:00", "sold": int(i < sold)} for i in range(n)]
        self.assertAlmostEqual(sell.rates([])[150], 0.12)
        self.assertAlmostEqual(sell.rates(rows(2000, 600, 100))[150], 0.3, 1)  # 看得多了，起点值就不重要了
        few, many = (sell.verdict(sell.estimate(0.12, n, 0, 0, []))[2] for n in (0, 3))
        self.assertGreater(few, many)
        self.assertEqual(sell.verdict(sell.estimate(0.07, 0, 0, 0, [1167] * 3))[0], "难卖")

    def test_watching_a_seller_records_real_sales(self):
        card = lambda i, sold=False, t="日版CD": {**xy(i, 100, t), "sold": sold}
        with self.s.db() as c:
            D.sell.watch(c, [card(1), card(2), card(3, True), card(4, t="专拍")], "2026-01-01T00:00:00+00:00")
            D.sell.watch(c, [card(1), card(2, True), card(3, True)], "2026-01-05T00:00:00+00:00")
            self.assertEqual([(r["id"], r["sold"], r["last"][8:10]) for r in c.execute("SELECT * FROM hold ORDER BY id")], [("1", 0, "05"), ("2", 1, "05"), ("3", 2, "01")])

    def test_signed_copy_is_not_the_price(self):
        for t, bad in (("nulut专辑  ACT7  带侧带签无明显瑕疵", 1), ("匹诺曹P专辑 META 带to签", 1), ("40mp专辑 带侧带大爷签", 1), ("Corridor 气球p A6双签", 1), ("nulut专辑 ACT7 带侧无明显瑕疵", 0), ("LiSA 初回 带侧标 有价格标签", 0)):
            self.assertEqual(bool(D.XY_EXTRA.search(t)), bool(bad), t)

    def test_wanted_item_is_never_given_up(self):
        self.f.save_seed({"label": "Lily Revolution", "keywords": "Lily Revolution CD", "want": "有人在收"})
        s = next(x for x in self.f.plan() if x["label"] == "Lily Revolution")
        self.assertEqual((s["kind"], s["hours"], D.seed_query(s)), ("want", 20, "Lily Revolution"))
        for _ in range(4):
            self.f.settle([s["id"]])
        self.assertEqual(next(x for x in self.f.seeds() if x["id"] == s["id"])["enabled"], 1)

    def test_numbered_sequels_differ(self):
        a, b = (D.edition(f"YOASOBI THE BOOK {n} 完全生産限定盤") for n in (2, 3))
        self.assertFalse(D.same_edition(a, b))


if __name__ == "__main__":
    unittest.main()
