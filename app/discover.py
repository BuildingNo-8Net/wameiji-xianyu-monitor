"""自动发现：从选品范围里挑词去挖煤姬搜 → 拆出是哪件商品 → 去闲鱼找同版 → 算毛利。全程只靠规则，不用 AI。"""
import functools
import itertools
import json
import random
import re
import statistics
import unicodedata
from datetime import datetime, timedelta, timezone

import core
import sell
import peers
from seeds import SEEDS

ITEM_HOURS = 72     # 挖煤姬商品多久没再看到就不展示
STALE_DAYS = 60     # 在售挂了这么久还没卖掉，算卖得慢
STALE_CUT = 0.9     # 在售的全挂了这么久、又没有卖出记录：这个价没人买，按九折估（经验值）
AGAIN_DAYS = 3      # 达标的隔几天重新比价：价钱会变，也能看出哪几件不见了
XY_DAYS = 5         # 闲鱼行情多久算旧
POOL_DAYS = 10      # 闲鱼卡片留多久用来比对
USED_CUT = 0.8      # 对方全新未拆、我们是二手时，按对方价的八折估（经验值）
OBI_CUT = 0.85      # 没侧封按有侧封的八五折估：2026-12-26 拿 26 款闲鱼在售比过，没写侧封的中位价是写了带侧封的 0.87
MIN_COVER = 0.7     # 商品名里的词，要有七成出现在闲鱼标题里

SCHEMA = """
CREATE TABLE IF NOT EXISTS seed(
  id INTEGER PRIMARY KEY, label TEXT NOT NULL, keywords TEXT NOT NULL UNIQUE, alias TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
  last_run TEXT, found INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS product(
  key TEXT PRIMARY KEY, seed_id INTEGER, title TEXT, query TEXT, weight_g REAL, xy_at TEXT, xy_json TEXT, hidden INTEGER NOT NULL DEFAULT 0, alerted INTEGER NOT NULL DEFAULT 0, added TEXT);
CREATE TABLE IF NOT EXISTS item(
  url TEXT PRIMARY KEY, key TEXT NOT NULL, site TEXT, title TEXT, img TEXT, tags TEXT, jpy INTEGER, first_seen TEXT, last_seen TEXT);
CREATE INDEX IF NOT EXISTS item_key ON item(key);
CREATE TABLE IF NOT EXISTS nomatch(key TEXT, id TEXT, PRIMARY KEY(key,id));
CREATE TABLE IF NOT EXISTS aimatch(key TEXT, id TEXT, v TEXT, why TEXT, title TEXT, at TEXT, PRIMARY KEY(key,id));
CREATE TABLE IF NOT EXISTS xycard(id TEXT PRIMARY KEY, title TEXT, cny REAL, want INTEGER, img TEXT, seen TEXT);
"""
ADDED = {  # 后来加的列，旧数据库启动时补上
    "seed": {"kind": "TEXT NOT NULL DEFAULT ''", "heat": "REAL NOT NULL DEFAULT 0", "value": "REAL NOT NULL DEFAULT 0", "runs": "INTEGER NOT NULL DEFAULT 0", "note": "TEXT NOT NULL DEFAULT ''", "xy_run": "TEXT"},
    "item": {"obi": "TEXT NOT NULL DEFAULT ''"},
    "xycard": {"seller": "TEXT NOT NULL DEFAULT ''", "sold": "INTEGER NOT NULL DEFAULT 0", "sold_at": "TEXT", "pub": "TEXT NOT NULL DEFAULT ''", "cut": "INTEGER NOT NULL DEFAULT 0", "gone": "TEXT NOT NULL DEFAULT ''", "q": "TEXT NOT NULL DEFAULT ''"},
}

# 日文汉字、繁体 → 简体，只收商品标题里常见的
_MAP = ("臓脏 歓欢 懲惩 産产 組组 購购 極极 盤盘 選选 樂乐 楽乐 劇剧 場场 廣广 広广 東东 國国 國国 圖图 図图 畫画 書书 專专 専专 輯辑 録录 錄录 聲声 續续 続续 戰战 戦战 殺杀 滅灭 靈灵 霊灵 鐵铁 鉄铁 銀银 錬炼 練练 術术 "
        "塵尘 時时 間间 閒闲 開开 関关 關关 閉闭 門门 闇暗 陽阳 陰阴 雲云 電电 風风 飛飞 馬马 魚鱼 鳥鸟 鳴鸣 龍龙 竜龙 龜龟 亀龟 黒黑 點点 点点 絕绝 絶绝 結结 終终 緣缘 縁缘 線线 紅红 級级 "
        "純纯 細细 紙纸 緋绯 綺绮 総总 總总 織织 繪绘 絵绘 罰罚 羅罗 義义 習习 聖圣 聞闻 聴听 聽听 腦脑 脳脑 臨临 興兴 舊旧 莊庄 華华 葉叶 蒼苍 蓮莲 薔蔷 藝艺 芸艺 藥药 薬药 處处 処处 蟲虫 衛卫 "
        "見见 覚觉 覺觉 観观 觀观 親亲 訪访 許许 話话 語语 誰谁 調调 談谈 請请 論论 謎谜 證证 証证 譜谱 護护 讀读 読读 変变 變变 貓猫 負负 財财 貴贵 買买 賣卖 売卖 質质 賢贤 車车 軌轨 軍军 "
        "転转 轉转 軽轻 輕轻 輝辉 輪轮 農农 辺边 邊边 連连 進进 運运 過过 達达 違违 遙遥 遠远 遺遗 還还 郷乡 鄉乡 醫医 釋释 釈释 鈴铃 銃铳 鋼钢 鎖锁 鏡镜 鐘钟 長长 陳陈 陸陆 階阶 際际 隊队 "
        "隨随 難难 離离 雙双 双双 雛雏 雜杂 雑杂 靜静 静静 響响 頂顶 項项 順顺 預预 頭头 題题 顏颜 顔颜 願愿 類类 顕显 顯显 飯饭 館馆 騎骑 騒骚 験验 驗验 髪发 發发 発发 鬥斗 闘斗 鮮鲜 鷹鹰 麗丽 "
        "麥麦 黃黄 齊齐 斉齐 齋斋 齒齿 歯齿 麼么 並并 亂乱 乱乱 傳传 伝传 傷伤 價价 価价 個个 億亿 優优 兒儿 児儿 內内 両两 兩两 冊册 凜凛 凍冻 別别 剣剑 劍剑 創创 動动 勝胜 勞劳 労劳 勢势 匯汇 "
        "區区 区区 協协 単单 單单 厳严 嚴严 參参 参参 員员 問问 啓启 喚唤 團团 団团 園园 円圆 圓圆 執执 報报 塔塔 壓压 圧压 壞坏 壊坏 壽寿 夢梦 奪夺 奬奖 奨奖 奧奥 孫孙 學学 寶宝 宝宝 実实 實实 "
        "寫写 写写 審审 將将 尋寻 對对 対对 導导 層层 島岛 嵐岚 幣币 帥帅 師师 帯带 帶带 帰归 歸归 幹干 幾几 庫库 廃废 廢废 廳厅 張张 強强 弾弹 彈弹 徴征 従从 從从 復复 徳德 惡恶 悪恶 悲悲 惱恼 愛爱 "
        "態态 慶庆 憂忧 憶忆 應应 応应 懐怀 懷怀 戀恋 戯戏 戲戏 戸户 掛挂 換换 揺摇 搖摇 損损 擊击 撃击 擔担 拡扩 擴扩 攝摄 摂摄 敵敌 數数 数数 斷断 断断 暁晓 曉晓 曆历 歴历 歷历 會会 栄荣 榮荣 構构 "
        "槍枪 様样 樣样 標标 権权 權权 橋桥 機机 檢检 検检 櫻樱 桜樱 歡欢 歓欢 歲岁 歳岁 殘残 残残 殼壳 殻壳 毎每 氣气 気气 決决 沢泽 澤泽 況况 淚泪 涙泪 淨净 浄净 淺浅 浅浅 減减 測测 湊凑 満满 滿满 溫温 "
        "温温 滝泷 瀧泷 漢汉 潔洁 潮潮 濱滨 浜滨 瀬濑 災灾 為为 爲为 無无 焼烧 燒烧 熱热 燈灯 営营 營营 爭争 争争 牆墙 狀状 状状 狼狼 獅狮 獨独 独独 獣兽 獸兽 獻献 献献 現现 環环 異异 畳叠 當当 当当 "
        "療疗 盜盗 監监 眞真 瞬瞬 礎础 禮礼 禍祸 禪禅 稱称 称称 種种 積积 穏稳 窓窗 竊窃 筆笔 節节 範范 築筑 簡简 籠笼 粋粋 経经 經经 緊紧 網网 編编 縦纵 縮缩 繋系 継继 繼继 纏缠 巻卷 卷卷 沈沉 黙默 "
        "幻幻 朧胧 鬱郁 蝕蚀 詩诗 記记 誌志 訳译 譯译 詞词 誕诞 認认 誓誓 課课 諾诺 識识 議议 貞贞 貫贯 賀贺 賞赏 贈赠 週周 遊游 鄭郑 酔醉 醸酿 針针 錯错 鍵键 鎮镇 閃闪 閣阁 雖虽 霧雾 韓韩 頁页 額额 顧顾 飾饰 養养 馴驯 駅驿 駆驱 鬪斗 鮎鲇 鶴鹤 鷲鹫 齢龄 栞栞")
PAIRS = [(p[0], p[1]) for p in _MAP.split()]
SIMP = str.maketrans(dict(PAIRS))

# 不指明是哪件商品的词：分类、版本、成色、店铺套话。匹配同款时不看
NOISE = re.compile(
    r"ミュージック|初回|完全|期间|数量|受注|购入者|生产|限定|通常|豪华|特装|仕様|特典|国内盘|日本盘|输入盘|正规|プレミアム|スペシャル|ボックス|动画盘|アニメ盘|アニメ系|アニメ|邦乐|洋乐|同人音乐|同人|アーティスト|ソフト|サントラ|オリジナル|サウンドトラック|サウンド|トラック"
    r"|アナログ|レコード|ヴァイナル|重量盘|枚组|ミニ|アルバム|シングル|ブルーレイ|ディスク|付き|付|带あり|带无し|带|ステッカー|シール|カード|グッズ|新品|未开封|未使用|美品|极美|中古品?|非常に良い|良い|即决|值引き?|送料无料|匿名|廃盘|废盘|レア|希少"
    r"|メール便|最短|翌日|配达|配送|对应|宅配便|出荷|ソニーミュージック|アニプレックス|オープニング|エンディング|テーマ|主题歌|剧中歌|剧场版|盘|版|用|ゲーム|プレイステーション|ニンテンドー|任天堂|スイッチ|以外|以上|全\d+曲"
    r"|(?<![a-z])(?:original|soundtracks?|ost|album|single|maxi|ep|\d?cd|\d?dvd|\d?blu-?\s?ray|\d?bd|\d?lp|vinyl|discs?|disk|box|sony|music|marketing|op|ed|tv|feat|the|and|for|of|by|with|type|ver|version|edition|limited|playstation|nintendo|deluxe|goods|switch|ps\s?[2345]|ps ?vita|psv|psp|vita|pc|win(?:dows)?(?:\s?(?:xp|vista|me|95|98|2000|7|8|10|11)(?:[/・]\s?(?:xp|vista|7|8|10|11))*)?|dvd-rom|amazon|anime|new|sme|smr|japan|cd-rom)(?![a-z])", re.I)
MAKER = {"key", "visual", "visualarts", "visualart's", "ビジュアルアーツ", "type", "moon", "typemoon", "minori", "innocent", "grey", "innocentgrey", "purple", "software", "august", "オーガスト", "ゆずソフト", "ゆず", "yuzusoft", "枕", "ケロq", "ケロ", "leaf", "リーフ", "アクアプラス", "パープルソフトウェア", "パープル", "アダルト", "美少女", "18禁"}  # 游戏厂牌，不算另一件商品的名字
WEAK = {"best", "selection", "collection", "greatest", "hits", "complete", "live", "tour", "love", "ii", "iii", "1st", "2nd", "3rd", "4th", "5th", "anniversary", "theme", "song", "songs", "ベスト", "ベストアルバム"}  # 单靠这些认不出是哪张
JP_BAD = re.compile(r"バッジ|ぬいぐるみ|アクリル|アクスタ|タペストリー|ポスター|ブロマイド|キーホルダー|フィギュア|tシャツ|パズル|くじ|ランチョン|クリアファイル|ストラップ|トレカ|カードのみ|ピンズ|ネックレス|オルゴール|楽器|譜|韓国盤|韓国版|輸入盤|海賊"
                    r"|点セット|枚セット|本セット|巻セット|セット\b|全巻|まとめ|パンフレット|雑誌|ケースのみ|空ケース|プロモ|見本盤|サンプル|先着特典|特典\s*[^\s」』]{0,6}カード|応援店|購入特典|予約特典|訳あり|傷あり|難あり|レンタル|特典(cd|dvd|のみ|小冊子|ディスク)|(店舗|連動)特典|のみ|(ディスク|cd|盤|本体|ソフト)(は?なし|無し|無$|欠)|特典ドラマ|単品|特典映像|ゲーム限定|リージョン|レプリカ|サイン|直筆|盤特典\s*$|トレーディングカード|キャラカード|【中古】ポストカード|タワーレコード冊子|(?:コースター|フライ[アヤ]ー|pp袋|メガジャケ)(?!付)", re.I)
FORMAT = re.compile(r"cd|dvd|blu-?\s?ray|盤|\blp\b|レコード|アナログ|vinyl|ソフト|限定版|通常版|サントラ|サウンドトラック|soundtrack|画集|アルバム|ps[2345v]|vita|switch", re.I)
KIND = {  # 标题里出现就必须两边一致，否则不是同一件
    "lp": re.compile(r"(?<![a-z])\d?lp(?![a-z])|(?<!\d)(?:7|10|12)\s?(?:寸|\"|″|吋|インチ)|レコード|アナログ|vinyl|ヴァイナル|黑胶|黒胶|胶盘|彩胶", re.I),
    "ost": re.compile(r"サントラ|サウンド・?トラック|soundtrack|(?<![a-z])ost(?![a-z])|原声|原聲", re.I),
    "book": re.compile(r"画集|设定集|設定資料|アートブック|art ?book|写真集|楽譜|乐谱|小説|小说|漫画", re.I),
    "drama": re.compile(r"ドラマ ?cd|广播剧|廣播劇", re.I),
    "live": re.compile(r"(?<![a-z])(tour|live|concert)(?![a-z])|ライブ|ライヴ|ツアー|演唱会|演出", re.I),
    "game": re.compile(r"ps[2345]|vita|psv|(?<![a-z])psp(?![a-z])|dreamcast|ドリームキャスト|switch|(?<![a-z])ns(?![a-z])|3ds|pcゲーム|游戏|遊戲", re.I),
}
VIDEO = re.compile(r"blu-?\s?ray|(?<![a-z])(?:bd|dvd)(?![a-z])|ブルーレイ|蓝光", re.I)
AUDIO = re.compile(r"cd|付|专辑|アルバム|album|single|シングル|单曲|主题曲|主题歌|盘[a-d]|初回[a-d]", re.I)
PLATFORM = re.compile(r"ps[2345]|vita|psv|(?<![a-z])psp(?![a-z])|dreamcast|ドリームキャスト|switch|(?<![a-z])ns(?![a-z])|3ds", re.I)
LIMITED = re.compile(r"限定|初回|特装|豪華|豪华|プレミアム版|数量限|[映影]像盘|アートブック盘", re.I)
LETTER = re.compile(r"(?:盤|盘|版|限定|初回|版专辑|type)[\s\-]*([a-d])(?![a-z]|-\d)|(?<![a-z])([a-d])[\s\-]*(?:盤|盘|版|type)", re.I)
VARIANT = re.compile(r"live盘|deluxe|强盘", re.I)  # 同一张专辑的不同限定款
NUM = re.compile(r"(?<![a-z])(?!(?:ps|cd|dvd|lp|bd|vol|no|disc|lv|type|season|blu-ray|ed|op|ver|part|disk|碟|图|盒|侧|箱|卷|第|全|约|共|出|剩|发)\s?\d)(?:[a-z]+|[ぁ-んァ-ヶー一-鿿])\s?([2-9])(?=\s|$|[\[(（【《》」』/])", re.I)  # THE BOOK 2、THE BOOK 3 是两张
VOL = re.compile(r"(?:vol\.?|第|disc)\s*(\d+)", re.I)
BIG = re.compile(r"[a-z]{2,}\s(?<!\bcd\s)(?<!\bdvd\s)(?<!\blp\s)(?<!\bvol\s)(?<!\bno\s)([1-9]\d|0[1-9])(?=\s|$|[\[(（【《》」』/])", re.I)  # HARDCORE SYNDROME 19、20 是两张
ROMAN = {"II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
ROMAN_AT = re.compile(r"(?<=[A-Za-z])\s(II|III|IV|VI|VII|VIII|IX|XI|XII|[VX](?!\s+(?!(?:CD|LP|DVD|OST)\b)[A-Za-z]))(?![A-Za-z0-9])")  # AD:PIANO VI、AD:PIANO X 是两张
RESELL = re.compile(r"代购|代購|代拍|日淘|煤炉|预定|预订|预售|海淘|[【\[(（]\s*[预予][约約]")
SOLD_BAD = re.compile(r"补差|补款|补拍|定金|尾款|运费|出票")  # 已售出里这些不是真实卖价
LISTED = re.compile(r"[●■◆]|收录|收錄|曲目")  # 后面是曲名清单，不是商品名
MANY = re.compile(r"价格如下|价格看图|价格见图|看图报价|看图问价|标价无效|全套\s*\d{3,}")  # 一个帖子卖好几张，不知道标的是哪张
QUOTED = re.compile(r"[「《『]([^」》』]{2,30})[」》』]")  # 开头连着三个书名号，也是一帖多张
XY_EXTRA = re.compile(r"周边|原画卡|大卡片|方卡|抽选券|应募券|小卡|卡贴|自制侧[标封]|侧[标封]\s*[单出]|是侧[标封]不|仅有侧|只有|不含|空壳|歌词本|单卖|拆卖|签名|签绘|亲签|[带有附][^侧，,。\s]{0,8}(?<!标)签(?!收)|(?<![a-z])to\s*签|双签|鞋带|t恤|冰箱贴|明信片\s*[\d(（共]|台版|港版|引进版|国版|美版|韩版|复刻|仿|烧录|刻录|非原版", re.I)


BEST = re.compile(r"精选[集辑]|greatest ?hits|all ?time ?best|best ?album|ベスト(?:アルバム|盘)", re.I)
BESTISH = re.compile(r"best|ベスト|精选|hits|selection|collection|コレクション", re.I)
SUFFIX = re.compile(r"([a-z]{3,})-([a-z])(?![a-z])")  # DIVA-F、DIVA-X 是两张
UNOPENED = re.compile(r"未拆|未开封|全新")
OPENED = re.compile(r"仅拆|已拆|拆封过|[几近]乎?全新|\d成新|中古|二手")
TAKE = re.compile(r"arrange|アレンジ|remix|リミックス|piano|ピアノ|vocal|カラオケ|karaoke|instrumental", re.I)
RULES_V = 14         # 改了配对规则就加一：启动时把已经配好的重新核对一遍


@functools.lru_cache(60000)
def simp(s):
    return unicodedata.normalize("NFKC", s or "").replace("−", "-").lower().translate(SIMP)


@functools.lru_cache(60000)
def flat(s):
    return re.sub(r"[\W_]", "", simp(s))


def alias_list(alias):
    return [flat(a) for a in re.split(r"[|｜]", alias or "") if flat(a)]


def has_alias(alias, title):
    """标题里有没有这个艺人。短的英文名要整词匹配：Ado 不是 Hadou，LiSA 不是 Melissa。"""
    s, f = simp(title), flat(title)
    for a in re.split(r"[|｜]", alias or ""):
        a = a.strip()
        if a and (re.search(rf"(?<![a-z]){re.escape(simp(a))}(?![a-z])", s) if a.isascii() and len(a) < 6 else flat(a) in f):
            return True
    return False


def unopened(t):
    s = simp(t)
    return bool(UNOPENED.search(s)) and not OPENED.search(s)


OBI_XY = re.compile(r"侧[标標封条]|側標|腰封|(?<![a-z])obi(?![a-z])|(?<!熱)(?<!携)帯", re.I)
OBI_XY_NO = re.compile(r"(?:无|無|没有?|缺|不带|不含|少|丢)\s*(?:了|原装|日版)?\s*(?:侧[标標封条]|腰封|obi|帯)|(?:侧[标標封条]|腰封)\s*(?:缺|无|没|丢|不见|遗失)|帯\s*(?:なし|無|欠)", re.I)
OBI_JP = re.compile(r"帯び?\s*(?:付|つき|あり|有|完備|[、・,/&+]|特典)|[・、&+]\s*帯(?![a-zぁ-ん一-鿿])")
OBI_JP_NO = re.compile(r"帯\s*(?:は|が)?\s*(?:なし|無|欠|ない|ありません)")


def obi_xy(t):
    """闲鱼这件有没有侧封：y 有、n 没有、空 没写。全新未拆的当作有。"""
    t = unicodedata.normalize("NFKC", t)
    return "n" if OBI_XY_NO.search(t) else "y" if OBI_XY.search(t) or unopened(t) else ""


def obi_jp(i):
    """挖煤姬这件有没有侧封。你看过图点选的最准，其次看标题。"""
    if i.get("obi"):
        return i["obi"]
    t = unicodedata.normalize("NFKC", i["title"])
    return "n" if OBI_JP_NO.search(t) else "y" if OBI_JP.search(t) or re.search("新品|未開封", t + (i["tags"] or "")) else ""


def used_jp(i):
    """挖煤姬这件明确是拆过的二手。"""
    return not re.search("新品|未开封|未使用", simp(i["title"]) + (i["tags"] or "")) and ("【中古" in i["title"] or bool(re.search("二手|损伤|污渍", i["tags"] or "")))


def other_title(s, ws, artist):
    """标题前面反复出现另一个名字，我们要找的名字只在后面带过一次：那是收了这首歌的另一张专辑。"""
    at = [s.find(w) for w in ws if w in s]
    if not at:
        return False
    mine = max(s.count(w) for w in ws)
    head = NOISE.sub("|", s[:min(at)])
    return any(len(w := m.strip()) >= 6 and not any(a in flat(w) or flat(w) in a for a in artist) and s.count(w) > mine for m in re.findall(r"[a-z][a-z ]+[a-z]|[ぁ-んァ-ヶー]{4,}", head))


def words(title, alias=()):
    """标题 → 能认出是哪件商品的词，去掉艺人名和套话。"""
    t = unicodedata.normalize("NFKC", title).replace("−", "-")
    t = re.sub(r"【[^】]*】|《中古》|\[(?:中古|cd|dvd)[^\]]*\]", lambda m: " " if NOISE.search(m[0]) else m[0], t, flags=re.I)
    t = re.sub(r"[~～〜].*$", " ", t) if re.search(r"/", t) else t   # “艺人 / 标题 ～动画片头曲” 后半截是说明
    t = re.sub(r"\b[A-Z]{3,5}[-\s]?\d{3,6}(?:[-~/]\d+)?\b", " ", t)       # 品番另算
    t = simp(t)
    for a in alias:   # 艺人名连空格一起去掉
        t = re.sub(r"[\W_]*".join(map(re.escape, a)), " ", t)
    t = NOISE.sub(" ", t)
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9']*|[ぁ-んァ-ヶー一-鿿々]+", t):
        w = w.strip("'")
        if re.fullmatch(r"\d+", w) or len(re.findall(r"\d", w)) > 1 and not re.fullmatch(r"\d+(st|nd|rd|th)", w):  # 店铺编号、年份
            continue
        if len(w) < 2 and not re.match(r"[一-鿿]", w) or re.fullmatch(r"[ぁ-ん]{1,2}", w):
            continue
        if w not in out:
            out.append(w)
    return out


def named(s):
    """[IRIS OUT盤] [限定盤(JANE DOE)] 这类拿曲名区分的款式：同一个名字在标题里出现两次，其中一次紧挨着“盘”。"""
    f, out = re.sub(r"[\W_]", "", s), set()
    near = [f[max(0, m.start() - 20):m.start()] for m in re.finditer("盘", f)]
    for t in near:
        w = next((t[k:] for k in range(len(t) - 3) if f.count(t[k:]) > 1), "")
        out.add(w)
    out |= {w for m in re.findall(r"盘\s*[(（]([^()（）]{3,20})[)）]", s) if f.count(w := re.sub(r"[\W_]", "", m)) > 1}
    return {w for w in out if len(w) > 3 and not re.search("限定|通常|初回|生产", w)}


def serial(t):
    """标题里的第几张：两位数的、罗马数字的，以及所有能当编号看的数字（拿来核对，不拿来认）。"""
    t = unicodedata.normalize("NFKC", t)
    loose = {str(ROMAN[x]) for x in re.findall(r"(?:XI{0,2}|IX|VI{0,3}|IV|I{2,3})(?![A-Za-z0-9])", t)}
    who = {}  # 编号前面那个英文词：AD:HOUSE 4 和 AD:HOUSE Winter 4、PIANO II 和 PIANO VIVACE 2 是两张
    for w, n in re.findall(r"([A-Za-z]{3,})\s?(II|III|IV|VI|VII|VIII|IX|XI|XII|V|X|0?[1-9]\d?)(?![A-Za-z0-9.])", t):
        who.setdefault(str(ROMAN.get(n) or int(n)), set()).add(w.lower())
    return {"big": {str(int(n)) for n in BIG.findall(t)}, "rom": {str(ROMAN[x]) for x in ROMAN_AT.findall(t) + re.findall(r"(?<=[ぁ-んァ-ヶ一-鿿])\s?(III|II|IV|VIII|VII|VI|IX)(?![A-Za-z0-9])", t)}, "all": loose | {str(int(n)) for n in re.findall(r"(?<!\d)0?[1-9]\d?(?!\d)", t)}, "who": who, "txt": t.lower()}


def edition(t):
    s = simp(t)
    m = LETTER.search(s)
    cls = "完全" if "完全" in s else "期间" if "期间" in s or "动画盘" in s or "アニメ盘" in s else "初回" if "初回" in s else ""
    kind = {k for k, r in KIND.items() if r.search(s)}
    if "ost" in kind:
        kind.discard("game")  # “游戏原声”是 CD
    if AUDIO.search(s):
        kind.discard("book")  # CD 附带的画册、设定集
    if VIDEO.search(s) and not AUDIO.search(s) and "game" not in kind:
        kind.add("video")
    return {**serial(t), "limited": bool(LIMITED.search(s)) and "通常" not in s, "cls": cls, "letter": (m[1] or m[2]) if m else "", "vol": VOL.findall(s), "num": set(NUM.findall(s)), "sfx": dict(SUFFIX.findall(s)), "named": named(s), "variant": {v.lower() for v in VARIANT.findall(s)},
            "kind": kind, "plat": {{"psv": "vita", "ns": "switch"}.get(p, p) for p in PLATFORM.findall(s)}}


def same_edition(a, b):
    """a=日本商品，b=闲鱼标题。宁可漏，不认错：认错版本会把利润算高。"""
    if a["limited"] != b["limited"] or a["kind"] != b["kind"]:
        return False
    if a["letter"] != b["letter"] and (a["letter"] and b["letter"] or a["cls"] != "完全" and b["letter"]):
        return False
    if a["cls"] and b["cls"] and a["cls"] != b["cls"] or a["plat"] and not a["plat"] & b["plat"]:
        return False
    if a["num"] | a["rom"] != b["num"] | b["rom"] and (a["num"] != b["num"] or a["rom"] - b["all"] or b["rom"] - a["all"]):
        return False
    if any(n in b["who"] and not w & b["who"][n] for n, w in a["who"].items() if n in a["num"] | a["rom"] | a["big"]):
        return False
    if any(n not in a["all"] and any(re.search(rf"(?<![a-z]){x}(?![a-z])", a["txt"]) for x in w) for n, w in b["who"].items() if n in b["big"]):
        return False  # AD:HOUSE 10 不是 AD:HOUSE Winter
    if a["big"] - b["all"]:  # 只查日本这边的：闲鱼标题里的两位数常常是价钱或成色
        return False
    if any(b["sfx"].get(k, v) != v for k, v in a["sfx"].items()):
        return False
    if a["named"] and b["named"] and not a["named"] & b["named"]:
        return False
    return a["vol"] == b["vol"] and a["variant"] == b["variant"]


def bone(s):
    """只留汉字骨架：魔法使いの夜 和 魔法使之夜、月と花束 和 月与花束 会变得一样。"""
    return re.sub(r"[ぁ-んァ-ヶー之的与和]", "", s)


@functools.lru_cache(20000)
def parts(w):
    """一个词 → 去掉标点的样子、汉字骨架（够三个汉字才用）、分量。"""
    b = bone(w) if max(map(len, re.findall(r"[ぁ-んァ-ヶー]+", w)), default=0) < 3 else ""  # ココロ図書館 去掉假名只剩“图书馆”，会配到别的图书馆
    return re.sub(r"\W", "", w), b if len(re.findall(r"[一-鿿]", b)) >= 3 else "", min(len(w), 8)


bones = functools.lru_cache(20000)(bone)


def cover(ws, title_flat, title=""):
    ps = [(w, *parts(w)) for w in ws]
    total = sum(p[3] for p in ps)
    whole = lambda w: not title or not w.isascii() or len(w) > 3 or re.search(rf"(?<![a-z0-9]){re.escape(w)}", title)  # sid 不能配到 inside
    return sum(n for w, f, b, n in ps if (f in title_flat or b and b in bones(title_flat)) and whole(w)) / total if total else 0


def back(title):
    """闲鱼标题里日本卖家也会写的词，和被截断的最后半个词。"""
    t = unicodedata.normalize("NFKC", title.rstrip())
    m = len(title) >= 28 and re.search(r"([A-Za-z0-9]+|[ぁ-んァ-ヶー一-鿿々]+)$", t)
    tail = flat(m[1]) if m and (m[1].isascii() or re.search(r"[ぁ-んァ-ヶ]", m[1])) else ""
    return [w for w in map(flat, peers.tokens(title)) if len(w) > 1], tail


def reverse(d, al, jp_flat, jp_simp, r):
    """同行主页的标题只给三十来字，商品名常被截断，按日文词覆盖率算会漏掉。
    反过来看：闲鱼标题里的假名、英文词（连同被截断的半个）日本标题全都有，也是同一张。"""
    ws, tail = r["back"]
    if not ws or tail not in jp_flat or not all(w in jp_flat for w in ws):
        return False
    own = [w for w in ws if w not in WEAK and not any(w in a or a in w for a in al)]
    size = sum(len(w) * (1 if w.isascii() else 2) for w in own)
    if al and size < 5 or not al and (size < 9 or len(own) + bool(tail) < 3 and not any(re.search(r"[ぁ-んァ-ヶ]", w) for w in own)):
        return False
    s = simp(r["title"])
    if not peers.MUSIC.search(s) or peers.OTHER.search(s) or {m.lower() for m in TAKE.findall(jp_simp)} != {m.lower() for m in TAKE.findall(s)}:
        return False
    a, b = ({("bd" if m[0].lower() in "b蓝ブ" else "dvd") for m in VIDEO.findall(x)} for x in (jp_simp, s))
    if a and b and not a & b or "通常" in s and a or "通常" in jp_simp and b:
        return False
    return cover(d["words"], r["flat"]) >= (0.4 if al else 0.5)


def boxed(title, ws):
    """去掉作品名和厂牌就不剩别的词，又是限定版或原声：那就是这部游戏的限定盒子或原声碟本身，不是别的周边。"""
    s, ed = simp(title), edition(title)
    if not all(w in MAKER for w in ws):
        return False
    pc = ed["plat"] or ws or re.search(r"windows|(?<![a-z])win ?(?:xp|vista|\d)|(?<![a-z])pc(?![a-z])|dvd-?rom|美少女ゲーム", s)
    if ed["kind"] != {"ost"} and (not pc or re.search(r"(?<!ps)(?<!\d)\d{1,2}\s*[〈<(\[【]", s)):  # “Fate/stay night 8〈初回限定版〉”是动画第 8 卷
        return False
    return ed["kind"] == {"ost"} or ed["limited"] and not ed["kind"] - {"game"} and not AUDIO.search(NOISE_PC.sub("", s))


NOISE_PC = re.compile(r"(?:cd|dvd)-?rom|付き?")
BOX_XY = re.compile(r"挂画|色纸|水晶|吧唧|立牌|文件夹|抱枕|特典|宣传册|手套|门票|(?<![a-z])(?:cd|dvd|ost)(?!-?rom)(?![a-z])|歌曲|角色歌|广播剧|贴纸|海报|鼠标垫", re.I)


def match_box(d, alias, pool):
    """游戏盒子：闲鱼标题里除了作品名、厂牌和套话，不能再有别的英文或日文名字。"""
    al, a, ost = alias_list(alias), {**d["ed"], "kind": set()}, d["ed"]["kind"] == {"ost"}
    for r in pool:
        s = simp(r["title"])
        if not has_alias(alias, r["title"]) or (r["ed"]["kind"] != {"ost"} if ost else r["ed"]["kind"] - {"game"}) or d["ed"]["plat"] != {{"psv": "vita", "ns": "switch"}.get(p, p) for p in r["ed"]["plat"]} or not ost and BOX_XY.search(s) or not same_edition(a, {**r["ed"], "kind": set()}):
            continue
        left = [w for w in words(r["title"], al) if w not in MAKER]
        if not any(w.isascii() and len(w) > 2 or re.search(r"[ぁ-んァ-ヶ]{3}", w) for w in left) and sum(map(len, left)) <= 14:
            yield r


def identify(title, alias=""):
    """拆不出具体是哪件商品时返回 None。"""
    if not title or core.BAD.search(title) or JP_BAD.search(title) or not FORMAT.search(title):
        return None
    al = alias_list(alias)
    has_artist = has_alias(alias, title)
    if al and not has_artist:
        return None
    ws = words(title, al)
    if al and boxed(title, ws):
        return {**ident(title, al, []), "box": True}
    size = sum(len(w) * (1 if w.isascii() else 2) for w in ws)
    if all(w in WEAK for w in ws) or len(ws) > 14 or size < (4 if has_artist else 8) or not has_artist and len(ws) < 2 and size < 12:
        return None
    return ident(title, al, ws)


def ident(title, al, ws):
    ed = edition(title)
    tag = ("限" if ed["limited"] else "") + ed["cls"] + ed["letter"] + "".join(sorted(ed["kind"] | ed["plat"])) + "v".join(ed["vol"]) + "".join("#" + n for n in sorted(ed["num"] | ed["big"] | ed["rom"])) + "".join(sorted(ed["named"] | ed["variant"])) + "".join(f"-{v}" for v in sorted(ed["sfx"].values()))
    return {"words": ws, "ed": ed, "key": f"{al[0] if al else ''}|{''.join(sorted(ws))}|{tag}"}


def xy_query(title, alias, ident):
    name = re.split(r"[|｜]", alias)[0].strip() if alias else ""
    ed = ident["ed"]
    if ident.get("box"):
        return " ".join([name, *sorted(ed["plat"]), *sorted(ed["num"] | ed["rom"]), "原声 CD" if "ost" in ed["kind"] else "初回限定版" if ed["cls"] == "初回" else "限定版"])
    tail = ("黑胶" if "lp" in ed["kind"] else "") + (" " + sorted(ed["plat"])[0] if ed["plat"] else "") + (" 限定" if ed["limited"] else "")
    return " ".join([name, *ident["words"][:5], *sorted(ed["num"] | ed["big"] | (ed["rom"] if not {w.upper() for w in ident["words"][:5]} & ROMAN.keys() else set())), tail]).strip()[:60]


def seed_query(seed):
    """去闲鱼先搜一次艺人：一页 30 件，能同时给很多商品定价，也知道闲鱼上到底有人卖什么。"""
    if seed["kind"] in ("hunt", "want", "shop"):
        return seed["label"]
    name, k = re.split(r"[|｜]", seed["alias"])[0].strip(), seed["keywords"]
    tail = "黑胶" if re.search("レコード|アナログ", k) else "限定版 游戏" if re.search("PS4|Vita|Switch", k, re.I) else "日版 限定 CD" if "限定" in k else "日版 CD"
    return f"{name} {tail}" if name else ""


def weight(title, ed):
    s = simp(title)
    if ed["limited"] and re.search(r"windows|pc(?:ゲーム|ソフト)|dvd-rom", s):
        return 1000  # 电脑游戏的大盒子，按常见重量估
    if "book" in ed["kind"]:
        return 900
    if "lp" in ed["kind"]:
        return 450
    if "game" in ed["kind"]:
        return 600 if ed["limited"] else 120
    if re.search(r"box|ボックス|フォトブック|特装|豪华", s):
        return 450
    return 180 if ed["limited"] else 130


class Finder:
    def __init__(self, store):
        self.s = store
        self._cards = {}
        with store.db() as c:
            c.executescript(SCHEMA + sell.SCHEMA)
            for t, cols in ADDED.items():
                have = {r[1] for r in c.execute(f"PRAGMA table_info({t})")}
                for name, kind in cols.items():
                    if name not in have:
                        c.execute(f"ALTER TABLE {t} ADD COLUMN {name} {kind}")
                        if name == "seller":
                            c.executemany("UPDATE xycard SET seller=? WHERE id=?", [(peers.seller_of(r[1]), r[0]) for r in c.execute("SELECT id,img FROM xycard").fetchall()])
            if not c.execute("SELECT 1 FROM seed LIMIT 1").fetchone():
                c.executemany("INSERT OR IGNORE INTO seed(label,keywords,alias) VALUES(?,?,?)", SEEDS)

    def rules(self):
        return {"on": 1, "every": 120, "start": 9, "end": 24, "min_profit": 30, "min_margin": 0.3, "min_jpy": 300, "max_jpy": 6000, **self.s.get("rules", {})}

    def save_rules(self, d):
        r = self.rules()
        limits = {"on": (0, 1), "every": (60, 1440), "start": (0, 23), "end": (1, 24), "min_profit": (0, 5000), "min_margin": (0, 10), "min_jpy": (100, 100000), "max_jpy": (300, 300000)}
        for k, (lo, hi) in limits.items():
            if k in d:
                try:
                    v = float(d[k])
                except (TypeError, ValueError):
                    raise ValueError("这里要填数字")
                if not lo <= v <= hi:
                    raise ValueError(f"数值要在 {lo} 到 {hi} 之间")
                r[k] = v if k == "min_margin" else int(v)
        if r["start"] >= r["end"] or r["min_jpy"] >= r["max_jpy"]:
            raise ValueError("起点要小于终点")
        self.s.put("rules", r)

    # ----- 选品范围 -----
    def seeds(self):
        with self.s.db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM seed ORDER BY enabled DESC, value DESC, found DESC, heat DESC, id")]

    def save_seed(self, d):
        with self.s.db() as c:
            if d.get("id"):
                for k in ("label", "keywords", "alias"):
                    if k in d and (str(d[k]).strip() or k == "alias"):
                        c.execute(f"UPDATE seed SET {k}=? WHERE id=?", (str(d[k]).strip()[:200], int(d["id"])))
                if "enabled" in d:
                    c.execute("UPDATE seed SET enabled=? WHERE id=?", (int(bool(d["enabled"])), int(d["id"])))
            else:
                kw = str(d.get("keywords", "")).strip()[:200]
                if not kw:
                    raise ValueError("日文搜索词不能为空")
                want = str(d.get("want", "")).strip()[:80]  # 有人在求购的单品：不会因为几次没找到就停
                c.execute("INSERT INTO seed(label,keywords,alias,kind,note) VALUES(?,?,?,?,?) ON CONFLICT(keywords) DO UPDATE SET enabled=1, kind=CASE WHEN excluded.kind<>'' THEN excluded.kind ELSE kind END, note=CASE WHEN excluded.note<>'' THEN excluded.note ELSE note END",
                          (str(d.get("label") or kw).strip()[:60], kw, str(d.get("alias", "")).strip()[:200], "want" if want else "", want))

    def delete_seed(self, i):
        with self.s.db() as c:
            c.execute("DELETE FROM seed WHERE id=?", (int(i),))

    def hours(self, s, top):
        """多久搜一次：赚得最多的四分之一每 6 小时，出过利润的每天，同行卖得好的一天半，其余三天。
        搜过两次以上还没成绩的，间隔翻倍，最多翻四倍、最长七天；一有成绩就恢复。"""
        slow = min(4, max(1, s["runs"])) if s["value"] <= 1 and not s["found"] else 1
        return min(168, slow * self.pace(s, top))

    def pace(self, s, top):
        return 6 if s["value"] and s["value"] >= top else 20 if s["value"] > 1 or s["found"] else 20 if s["kind"] in ("hunt", "want") else 46 if s["kind"] == "shop" else 34 if s["heat"] >= 3 else 70

    def plan(self):
        """给页面看的范围表：附上多久搜一次。"""
        l = self.seeds()
        good = sorted((s["value"] for s in l if s["enabled"] and s["value"] > 1), reverse=True)
        top = good[len(good) // 4] if good else 1e9
        return [{**s, "hours": self.hours(s, top)} for s in l]

    def next_seeds(self, n):
        """一半名额给已经证明能赚的，一半去试新的；试新的时候，同行卖得好的排前面。"""
        t, l = datetime.now(timezone.utc), [s for s in self.plan() if s["enabled"]]
        random.shuffle(l)
        late = lambda s: (t - datetime.fromisoformat(s["last_run"])).total_seconds() / 3600 / s["hours"]
        due = [s for s in l if s["last_run"] and late(s) >= 1]
        known = sorted((s for s in due if s["value"] > 1), key=lambda s: -s["value"] * min(late(s), 3))
        new = sorted((s for s in l if not s["last_run"]), key=lambda s: -s["heat"])
        hunts, wide = [s for s in new if s["kind"] in ("hunt", "want", "shop")], [s for s in new if s["kind"] not in ("hunt", "want", "shop")]
        rest = sorted((s for s in due if s["value"] <= 1), key=lambda s: -late(s) - s["heat"] / 5)
        out = known[:n // 2]
        fresh = [s for pair in itertools.zip_longest(wide, hunts) for s in pair if s]  # 艺人和单品轮着来
        for s in fresh + rest + known[n // 2:]:
            if len(out) < n:
                out.append(s)
        return out

    def seed_queries(self, seeds, limit=8):
        """去闲鱼按艺人或单品先搜一次；同一个词 20 小时内不重复，一轮最多 limit 次。"""
        t = datetime.now(timezone.utc)
        out = [(s, q) for s in seeds if (q := seed_query(s)) and (not s["xy_run"] or datetime.fromisoformat(s["xy_run"]) < t - timedelta(hours=20))]
        out = list({q: (s, q) for s, q in out}.values())[:limit]
        with self.s.db() as c:
            c.executemany("UPDATE seed SET xy_run=? WHERE id=?", [(core.now(), s["id"]) for s, _ in out])
        return [{"id": f"seed:{s['id']}", "keywords": q} for s, q in out]

    def next_products(self, n):
        """排队去闲鱼查价的商品：已经瞄到闲鱼有人卖、估算能赚的最先；没瞄到的，按这个艺人在闲鱼的中位价估一下，值得查的排前面。每个范围一轮最多 3 件。"""
        old, soon = ((datetime.now(timezone.utc) - timedelta(days=d)).isoformat() for d in (XY_DAYS, AGAIN_DAYS))
        live = (datetime.now(timezone.utc) - timedelta(hours=ITEM_HOURS)).isoformat()
        with self.s.db() as c:
            rows = [dict(r) for r in c.execute(
                "SELECT p.*, count(*) n, min(i.jpy) lo, i.site FROM product p JOIN item i ON i.key=p.key WHERE p.hidden=0 AND i.last_seen>? AND (p.xy_at IS NULL OR p.xy_at<?) GROUP BY p.key", (live, soon))]
        again = [x["key"] for x in sorted(self.feed(), key=lambda x: x["xy_at"]) if x["xy_at"] < soon][:4]  # 达标的先复查，一轮最多 4 件
        rows = [p for p in rows if not p["xy_at"] or p["xy_at"] < old or p["key"] in again]
        f, usual = self.s.fees(), self.usual({p["seed_id"] for p in rows})
        for p in rows:
            seen = json.loads(p["xy_json"] or "[]")
            gain = lambda cny: core.profit(p["lo"], p["site"], {"xy_price": cny, "weight_g": p["weight_g"], "extra_ship": 0, "title": p["title"]}, f)
            p["guess"] = gain(reference(seen)["cny"]) if seen else 0
            mid = usual.get((p["seed_id"], "|限" in p["key"]))
            p["hope"] = gain(mid) if mid else 0
            p["again"] = p["key"] in again
            p["sold"] = any(k.get("sold") for k in seen)  # 已经瞄到有人卖掉过：比价名额先给它
        enough = self.rules()["min_profit"]
        rows.sort(key=lambda p: (not p["again"], p["guess"] < enough, not p["sold"], -max(0, p["guess"]), p["xy_at"] is not None, -p["hope"], -(2 * ("|限" in p["key"]) + min(p["n"], 3)), p["added"]))
        out, per, seen = [], {}, set()
        for p in rows:
            if not p["again"] and (p["guess"] < 0 or json.loads(p["xy_json"] or "[]") and p["guess"] < enough / 2):  # 闲鱼已有同版，但卖不出利润，不值得专门去搜
                continue
            if per.get(p["seed_id"], 0) < 3 and p["query"] not in seen:
                per[p["seed_id"]] = per.get(p["seed_id"], 0) + 1
                seen.add(p["query"])
                out.append(p)
        return out[:max(0, n)]

    def usual(self, ids):
        """每个艺人在闲鱼的中位价，限定和普通分开；不到 3 件不算。"""
        pool, out, done = self.pool(), {}, {}
        for s in self.seeds():
            if s["id"] not in ids or not s["alias"]:
                continue
            if s["alias"] not in done:
                l = [r for r in pool if has_alias(s["alias"], r["title"]) and not RESELL.search(r["title"])]
                done[s["alias"]] = {k: [r["cny"] for r in l if r["ed"]["limited"] == k] for k in (True, False)}
            out.update({(s["id"], k): statistics.median(v) for k, v in done[s["alias"]].items() if len(v) >= 3})
        return out

    def fill(self, picks):
        """帮你配一箱：从机会最好的往下拿，拿到再放就要交税、运费跳档或合单收费为止。返回要放进去的商品。"""
        f, out = self.s.fees(), []
        duty = sum(core.goods_cny(p["jpy"], p["site"], f) * core.tax_rate(p["title"]) for p in picks)
        g, n = sum(p["weight_g"] for p in picks) + f["tare_g"], len(picks)
        for x in self.feed():
            one = core.goods_cny(x["jpy"], x["jp"][0]["site"], f) * core.tax_rate(x["title"])
            if x["safe"] > 0 and x["ease"] != "难卖" and n < core.FREE_MERGE and duty + one <= core.TAX_FREE and g + x["weight_g"] <= 2000:
                out.append(x)
                duty, g, n = duty + one, g + x["weight_g"], n + 1
        return out

    def waiting(self):
        with self.s.db() as c:
            return c.execute("SELECT count(*) FROM product WHERE xy_at IS NULL AND hidden=0").fetchone()[0]

    # ----- 收结果 -----
    def add_items(self, seed_id, cards, at=None):
        at = at or core.now()
        r = self.rules()
        with self.s.db() as c:
            seed = c.execute("SELECT * FROM seed WHERE id=?", (seed_id,)).fetchone()
            if not seed:
                return
            c.execute("UPDATE seed SET last_run=? WHERE id=?", (at, seed_id))
            for x in cards:
                jpy = int(x.get("jpy") or 0)
                if x["site"] in core.AUCTION or not r["min_jpy"] <= jpy <= r["max_jpy"]:
                    continue
                d = identify(x["title"], seed["alias"])
                if not d:
                    continue
                c.execute("INSERT OR IGNORE INTO product(key,seed_id,title,query,weight_g,added) VALUES(?,?,?,?,?,?)",
                             (d["key"], seed_id, x["title"], xy_query(x["title"], seed["alias"], d), weight(x["title"], d["ed"]), at))
                c.execute("INSERT INTO item(url,key,site,title,img,tags,jpy,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET jpy=excluded.jpy,title=excluded.title,img=excluded.img,tags=excluded.tags,key=excluded.key,last_seen=excluded.last_seen",
                          (x["url"], d["key"], x["site"], x["title"], x.get("img"), x.get("tags"), jpy, at, at))

    def add_xy(self, cards, key=None, seller=None):
        at = core.now()
        with self.s.db() as c:
            for x in cards:
                m = re.match(r"([\d.]+)(万)?", str(x.get("price") or "").replace(",", ""))
                try:
                    cny = float(m[1]) * (10000 if m[2] else 1)
                except (TypeError, ValueError):
                    continue
                if x.get("id") and 5 <= cny <= 20000:
                    want = re.search(r"(\d+)人想要", x.get("desc") or "")
                    c.execute("INSERT INTO xycard(id,title,cny,want,img,seen,seller) VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=CASE WHEN length(excluded.title)>length(title) OR substr(title,1,12)<>substr(excluded.title,1,12) THEN excluded.title ELSE title END,seller=CASE WHEN excluded.seller<>'' THEN excluded.seller ELSE seller END,cny=excluded.cny,want=max(want,excluded.want),img=CASE WHEN excluded.img<>'' THEN excluded.img ELSE img END,seen=excluded.seen",
                              (x["id"], x["title"], cny, int(want[1]) if want else 0, x.get("img"), at, seller or peers.seller_of(x.get("img"))))
            ids = [str(x["id"]) for x in cards if x.get("id")]
            c.executemany("UPDATE xycard SET pub=CASE WHEN ?<>'' THEN ? ELSE pub END, cut=? WHERE id=?", [(x.get("pub") or "", x.get("pub") or "", int(x.get("cut") or 0), str(x["id"])) for x in cards if x.get("id") and "pub" in x])
            if not seller:
                c.executemany("UPDATE xycard SET gone='' WHERE id=?", [(i,) for i in ids])
            if key and len(ids) >= 5:  # 同一个词上次搜得到、这次没有了：多半卖了或下架
                old = [r[0] for r in c.execute("SELECT id FROM xycard WHERE q=? AND sold=0 AND gone=''", (key,))]
                c.executemany("UPDATE xycard SET gone=? WHERE id=?", [(at, i) for i in old if i not in set(ids)])
                c.executemany("UPDATE xycard SET q=? WHERE id=?", [(key, i) for i in ids])
        if key:
            self.price(key)

    def add_quotes(self, rows):
        """群里听来的价：[(名字, 元, 说明)]。当“卖掉过”的依据用，不当在售价；90 天后过期。"""
        at = core.now()
        with self.s.db() as c:
            for name, cny, note in rows:
                c.execute("INSERT INTO xycard(id,title,cny,want,img,seen,sold,sold_at) VALUES(?,?,?,0,'',?,1,?) ON CONFLICT(id) DO UPDATE SET cny=excluded.cny,seen=excluded.seen,title=excluded.title",
                          ("qq-" + flat(name), f"{name} CD（{note}）" if not re.search("cd|限定版|画集", name, re.I) else f"{name}（{note}）", float(cny), at, at))

    def pool(self):
        since = (datetime.now(timezone.utc) - timedelta(days=POOL_DAYS)).isoformat()
        with self.s.db() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM xycard WHERE seen>? OR sold>0", (since,))]
        for r in rows:
            f = self._cards.get(r["id"])
            if not f or f[0] != r["title"]:
                t = r["title"]
                both = "通常" in t and re.search("限定|初回", t)  # 两种版本写在一起，不知道标的是哪个的价
                many = MANY.search(t) or len({x.strip().lower() for x in QUOTED.findall(LISTED.split(t)[0][:60])}) > 2 or not RESELL.search(t) and len(re.findall("通常[盘盤]", t)) > 1
                cut = LISTED.search(t, 10)
                bad = both or many or core.BAD_XY.search(t) or XY_EXTRA.search(t) or r["sold"] and SOLD_BAD.search(t) or (core.XY_ACC.search(t) and not core.XY_FMT.search(t))
                f = self._cards[r["id"]] = (t, None if bad else flat(t[:cut.start()] if cut else t), edition(t), back(t))
            r["flat"], r["ed"], r["back"] = f[1:]
        return [r for r in rows if r["flat"]]

    def price(self, key, need=0, pool=None):
        """在闲鱼卡片里找同版，存下来。need>0：不够这么多件就只当线索，专门搜过才展示。"""
        with self.s.db() as c:
            no = {x[0] for x in c.execute("SELECT id FROM nomatch WHERE key=?", (key,))}
            p = c.execute("SELECT p.*, s.alias FROM product p LEFT JOIN seed s ON s.id=p.seed_id WHERE key=?", (key,)).fetchone()
        rows = match(p["title"], p["alias"] or "", [x for x in (pool or self.pool()) if x["id"] not in no]) if p else []
        if p and 0 < len(rows) < need:
            with self.s.db() as c:
                c.execute("UPDATE product SET xy_json=? WHERE key=?", (json.dumps(rows, ensure_ascii=False), key))
        elif p and len(rows) >= need:
            with self.s.db() as c:
                c.execute("UPDATE product SET xy_at=?, xy_json=? WHERE key=?", (core.now(), json.dumps(rows, ensure_ascii=False), key))

    def not_same(self, keys, xid, on=True):
        """你说这件不是同款：记住，以后不拿它比。xid 是闲鱼编号或挖煤姬链接。"""
        with self.s.db() as c:
            c.executemany("INSERT OR IGNORE INTO nomatch VALUES(?,?)" if on else "DELETE FROM nomatch WHERE key=? AND id=?", [(k, xid) for k in keys])
        for k in keys:
            self.price(k)

    def price_waiting(self):
        """闲鱼卡片池变大后，还没查价的商品可能已经能配上。"""
        with self.s.db() as c:
            keys = [r[0] for r in c.execute("SELECT key FROM product WHERE xy_at IS NULL AND hidden=0")]
        pool = self.pool()
        for k in keys:
            self.price(k, 3, pool)

    def usual_pace(self):
        """→ 查一般水平的函数：(价钱, 艺人别名) → 每月卖掉的比例。"""
        with self.s.db() as c:
            rows = [dict(r) for r in c.execute("SELECT title,cny,born,last,sold FROM hold")]
        by, seen = sell.rates(rows), {}

        def usual(cny, alias):
            if alias not in seen:
                seen[alias] = sell.pull(rows, lambda t: has_alias(alias, t)) if alias else 1.0
            return sell.at_price(by, cny) * seen[alias]
        return usual

    def unjudged(self, limit):
        """快要展示、AI 还没看过的配对：先看当参考价的那件，再看同款里便宜的几件和卖掉过的。标题变了重新看。"""
        with self.s.db() as c:
            done = {(r[0], r[1]): r[2] for r in c.execute("SELECT key,id,title FROM aimatch")}
        out = []
        for x in self.feed():
            cards = sorted((k for k in x["xy"] if not k["odd"] and not str(k["id"]).startswith("qq-")), key=lambda k: (k["id"] != x["xy_id"], not k["sold"], k["cny"]))[:6]
            out += [(n, (key, k["id"], x["title"], k["title"])) for n, k in enumerate(cards) for key in x["keys"] if done.get((key, k["id"])) != k["title"]]
        return [p for _, p in sorted(out, key=lambda o: o[0])][:max(0, limit)]  # 每款的参考价那件都先看到，再看其余的

    def save_judged(self, rows):
        with self.s.db() as c:
            c.executemany("INSERT OR REPLACE INTO aimatch(key,id,v,why,title,at) VALUES(?,?,?,?,?,?)", [(k, i, v, w, t, core.now()) for k, i, v, w, t in rows])

    def recheck(self):
        """配对规则更新后，把以前配好的重新核对一遍，不用再去闲鱼搜。"""
        if self.s.get("rules_v") == RULES_V:
            return
        pool = self.pool()
        with self.s.db() as c:
            for i in c.execute("SELECT i.url,i.key,i.title,p.seed_id,p.added,s.alias FROM item i JOIN product p ON p.key=i.key LEFT JOIN seed s ON s.id=p.seed_id").fetchall():
                d = identify(i["title"], i["alias"] or "")
                if not d:
                    c.execute("DELETE FROM item WHERE url=?", (i["url"],))
                elif d["key"] != i["key"]:
                    c.execute("INSERT OR IGNORE INTO product(key,seed_id,title,query,weight_g,added) VALUES(?,?,?,?,?,?)", (d["key"], i["seed_id"], i["title"], xy_query(i["title"], i["alias"] or "", d), weight(i["title"], d["ed"]), i["added"]))
                    c.execute("INSERT OR IGNORE INTO nomatch SELECT ?,id FROM nomatch WHERE key=?", (d["key"], i["key"]))
                    c.execute("UPDATE product SET hidden=max(hidden,(SELECT hidden FROM product WHERE key=?)), alerted=max(alerted,(SELECT alerted FROM product WHERE key=?)) WHERE key=?", (i["key"], i["key"], d["key"]))
                    c.execute("UPDATE item SET key=? WHERE url=?", (d["key"], i["url"]))
                else:
                    c.execute("UPDATE product SET query=? WHERE key=? AND title=?", (xy_query(i["title"], i["alias"] or "", d), i["key"], i["title"]))
            no = {tuple(r) for r in c.execute("SELECT key,id FROM nomatch")}
            for p in c.execute("SELECT p.key,p.title,p.xy_json,s.alias FROM product p LEFT JOIN seed s ON s.id=p.seed_id WHERE p.xy_json<>'[]'").fetchall():
                c.execute("UPDATE product SET xy_json=? WHERE key=?", (json.dumps(match(p["title"], p["alias"] or "", [x for x in pool if (p["key"], x["id"]) not in no]), ensure_ascii=False), p["key"]))
        self.s.put("rules_v", RULES_V)
        self.price_waiting()

    def set_obi(self, url, v):
        """你看过商品图后点的：y 有侧封、n 没有、空 撤销。"""
        if v not in ("", "y", "n"):
            raise ValueError("侧封只能选有或没有")
        with self.s.db() as c:
            c.execute("UPDATE item SET obi=? WHERE url=?", (v, url))

    def hide(self, keys, on=True):
        with self.s.db() as c:
            c.executemany("UPDATE product SET hidden=? WHERE key=?", [(int(on), k) for k in keys])

    # ----- 给页面 -----
    def feed(self, all_rows=False):
        """一款商品一行：两边各列出全部在售，都从便宜到贵。主价取两边最便宜的。"""
        f, r = self.s.fees(), self.rules()
        live = (datetime.now(timezone.utc) - timedelta(hours=ITEM_HOURS)).isoformat()
        with self.s.db() as c:
            picked = {x[0] for x in c.execute("SELECT url FROM pick")}
            imgs = dict(c.execute("SELECT id,img FROM xycard"))
            no = {(x[0], x[1]) for x in c.execute("SELECT key,id FROM nomatch")}
            ai = {(x[0], x[1]): (x[2], x[3]) for x in c.execute("SELECT key,id,v,why FROM aimatch")} if self.s.get("ai") else {}
            rows = [dict(x) for x in c.execute("SELECT i.*, p.xy_json, p.xy_at, p.weight_g, p.seed_id, p.title ptitle, p.alerted, s.label, s.alias FROM item i JOIN product p ON p.key=i.key "
                                               "LEFT JOIN seed s ON s.id=p.seed_id WHERE p.hidden=0 AND p.xy_at IS NOT NULL AND p.xy_json<>'[]' AND i.last_seen>? ORDER BY i.jpy", (live,))]
        groups, by_key, empty, usual = [], {}, set(), self.usual_pace()
        for x in rows:
            if (x["key"], x["url"]) in no or x["key"] in empty:
                continue
            g = by_key.get(x["key"])
            if not g:
                xs, wrong = [], []
                for k in json.loads(x["xy_json"]):
                    v = ai.get((x["key"], k["id"]), ("", ""))
                    (wrong if v[0] == "diff" else xs).append({**k, "ai": v[0], "why": v[1]})
                if not xs:  # 全被认出不是同款
                    empty.add(x["key"])
                    continue
                ref, d = reference(xs)["id"], identify(x["ptitle"], x["alias"] or "")
                good = {k["id"] for k in xs if not odd(k, xs)}
                ws, name, letter = (set(d["words"]), d["ed"]["named"], d["ed"]["letter"]) if d else (set(), set(), "")
                # 卖家标题写法不同会拆成几款：配到同一张闲鱼卡、商品名也有重合，就并成一行
                g = next((g for g in groups if (g["ref"] == ref or good & g["good"]) and g["words"] & ws and (g["named"] == name or not g["named"] or not name) and (g["letter"] == letter or not g["letter"] or not letter)), None)
                if not g:
                    g = {"ref": ref, "good": set(), "words": ws, "named": set(), "letter": "", "keys": [], "items": [], "xy": {}, "wrong": {}, "first": x, "alerted": 1}
                    groups.append(g)
                g["keys"].append(x["key"])
                g["named"] |= name
                g["letter"] = g["letter"] or letter
                g["good"] |= good
                g["alerted"] &= x["alerted"]
                g["xy"].update({k["id"]: k for k in xs})
                g["wrong"].update({k["id"]: k for k in wrong})
                by_key[x["key"]] = g
            g["items"].append(x)
        out = []
        for g in groups:
            x, items = g["first"], [i for i in g["items"] if i["url"] not in picked]
            if not items:
                continue
            w = {"weight_g": x["weight_g"], "extra_ship": 0, "title": x["ptitle"]}
            xs = sorted(g["xy"].values(), key=lambda k: k["cny"])
            ref, mid = reference(xs), median(xs)
            net = lambda cny: core.net_revenue({**w, "xy_price": cny}, f)
            jp = sorted(({"url": i["url"], "title": i["title"], "img": i["img"], "site": i["site"], "site_name": core.SITE.get(i["site"], i["site"]), "tags": i["tags"], "jpy": i["jpy"], "cny": round(i["jpy"] * f["rate"]),
                          "landed": round(core.landed_cost(i["jpy"], i["site"], w, f), 1), "first_seen": i["first_seen"], "last_seen": i["last_seen"], "obi": obi_jp(i), "obi_set": bool(i["obi"])} for i in items), key=lambda i: i["landed"])
            cost, gain = jp[0]["landed"], net(ref["cny"]) - jp[0]["landed"] * (1 + f["risk"])
            sure = [k for k in xs if not odd(k, xs)]
            sold, on = [k for k in sure if k.get("sold")], [k for k in sure if not k.get("sold")]
            new_n, want = sum(k["sold"] == 2 for k in sold), sum(k["want"] for k in on)
            one = lambda l: len({k["title"][:30] for k in l})  # 同一家店重复挂的只算一件
            gone_n = one([k for k in xs if k.get("gone") and not k["resell"]])
            ages = [age(k["pub"]) for k in on if k.get("pub")]
            stale = sum(a >= STALE_DAYS for a in ages)
            warn, safe = [], ref["cny"]
            if ref.get("ai") == "unsure":
                warn.append("AI 看不准是不是同一版，买前自己对一下")
            if unopened(ref["title"]) and used_jp(jp[0]):
                safe *= USED_CUT
                warn.append("闲鱼这件是全新未拆，你买到的是二手，多半卖不到这个价")
            ob, theirs = jp[0]["obi"], obi_xy(ref["title"])
            if theirs != "n" and (ob == "n" or not ob and theirs == "y" and not warn):
                bare = [k["cny"] for k in sure if not k.get("sold") and obi_xy(k["title"]) == "n"]
                safe = min([safe * OBI_CUT] + (bare if ob == "n" else []))
                warn.append("挖煤姬这件没有侧封，要卖得便宜些" if ob == "n" else "闲鱼这件带侧封，挖煤姬没写有没有")
            if ob != "y" and (y := next((i for i in jp if i["obi"] == "y" and i["jpy"] <= jp[0]["jpy"] * 1.5), None)):
                warn.append(f"{y['jpy']:,} 日元那件带侧封")
            less = [k["cny"] for k in xs if k["resell"] and not k.get("sold") and ref["cny"] * 0.4 <= k["cny"] < ref["cny"] * 0.9]
            if len(less) > 1:
                warn.append(f"有 {len(less)} 个代购帖更便宜，最低 ¥{min(less):g}")
            safe = min([safe] + ([statistics.median(k["cny"] for k in sold)] if sold else []))
            if ages and stale == len(ages) and not sold:
                safe *= STALE_CUT
                warn.append(f"在售的都挂了两个月以上，这个价没人买，按再便宜一成估")
            real = [k for k in sold if not str(k["id"]).startswith("qq-")]  # 群里喊的价不是成交
            facts = (new_n, one(real) - new_n, gone_n, [age(k["pub"]) for k in on if k.get("pub") and not k["resell"] and k["cny"] <= safe * 1.3])
            ease, p, wait = sell.verdict(sell.estimate(usual(safe, x["alias"] or ""), *facts))
            low = net(safe) - cost * (1 + f["risk"])  # 稳妥的算法：全新价打折，同行实际卖得更低就按低的算
            out.append({"key": g["keys"][0], "keys": g["keys"], "label": x["label"] or "", "seed_id": x["seed_id"], "alerted": g["alerted"], "weight_g": x["weight_g"], "xy_at": x["xy_at"], "risk": f["risk"],
                        "url": jp[0]["url"], "title": jp[0]["title"], "jpy": jp[0]["jpy"], "sell": ref["cny"], "profit": round(gain), "margin": round(gain / cost, 2), "safe": round(low), "safe_sell": round(safe), "warn": warn, "score": round(max(0, low) * p, 1), "chance": round(p, 2), "ease": ease, "gone_n": gone_n, "stale_n": stale, "age": round(statistics.median(ages)) if ages else None, "wait": round(wait), "facts": bool(real or gone_n or facts[3]), "sold_n": len(sold), "solid": ease != "难卖" and bool(sold or one(on) >= 3) and (not self.s.get("ai") or ref.get("ai") == "same" or str(ref["id"]).startswith("qq-")), "sold_new": new_n, "sold_mid": statistics.median(k["cny"] for k in sold) if sold else None,
                        "mid": mid, "mid_net": round(net(mid), 1), "xy_id": ref["id"], "want": sum(k["want"] for k in xs), "boxed": len(g["items"]) - len(items),
                        "first_seen": max(i["first_seen"] for i in jp), "jp": jp[:15], "jp_n": len(jp), "xy_n": sum(not k.get("sold") and not k.get("gone") for k in xs),
                        "xy": [{**k, "img": imgs.get(k["id"]) or k["img"], "net": round(net(k["cny"]), 1), "odd": odd(k, xs), "obi": obi_xy(k["title"])} for k in xs[:25]]
                        + [{**k, "img": imgs.get(k["id"]) or k["img"], "net": round(net(k["cny"]), 1), "odd": "AI 说不是同一张：" + k["why"], "obi": ""} for i, k in g["wrong"].items() if i not in g["xy"]][:6]})
        ok = [x for x in out if all_rows or any(not k["resell"] for k in x["xy"]) and x["profit"] >= r["min_profit"] and x["margin"] >= r["min_margin"]]
        return sorted(ok, key=lambda x: -x["score"])

    def settle(self, ran=()):
        """一轮结束：记下每个范围出了多少赚钱货，返回第一次出现的。"""
        rows = self.feed()
        fresh = [x for x in rows if not x["alerted"]]
        with self.s.db() as c:
            c.execute("UPDATE seed SET found=0")
            got = {}
            for x in rows:
                c.execute("UPDATE seed SET found=found+1 WHERE id=?", (x["seed_id"],))
                got[x["seed_id"]] = got.get(x["seed_id"], 0) + x["score"]
            for i in ran:  # 这轮搜过的范围记一次成绩：新成绩占四成，旧成绩占六成
                c.execute("UPDATE seed SET value=round(CASE WHEN runs=0 THEN ? ELSE value*0.6+?*0.4 END,1), runs=runs+1 WHERE id=?", (got.get(i, 0), got.get(i, 0), i))
            c.execute("UPDATE seed SET enabled=0, note=note||'；搜了 '||runs||' 次没利润，自动停' WHERE kind NOT IN ('','want','shop') AND enabled=1 AND runs>=CASE kind WHEN 'hunt' THEN 2 ELSE 3 END AND value<1 AND found=0")
            c.executemany("UPDATE product SET alerted=1 WHERE key=?", [(k,) for x in fresh for k in x["keys"]])
            old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
            c.execute("DELETE FROM item WHERE last_seen<?", (old,))
            c.execute("DELETE FROM xycard WHERE sold=0 AND seen<?", (old,))
            c.execute("DELETE FROM xycard WHERE seen<?", ((datetime.now(timezone.utc) - timedelta(days=peers.SOLD_DAYS)).isoformat(),))
            c.execute("DELETE FROM product WHERE hidden=0 AND added<? AND key NOT IN (SELECT key FROM item)", (old,))
        return fresh


SINGER = re.compile(r"唄い手盘|歌い手盘|utau盘|ボカロ盘|vocaloid盘|初音ミク盘|アーティスト盘|アニメ盘|动画盘", re.I)


def found(r):
    return {"id": r["id"], "cny": r["cny"], "title": r["title"][:120], "want": r["want"], "img": r["img"] or "", "url": "" if str(r["id"]).startswith("qq-") else f"https://www.goofish.com/item?id={r['id']}",
            "resell": bool(RESELL.search(r["title"])), "sold": r.get("sold", 0), "pub": r.get("pub") or "", "cut": r.get("cut") or 0, "gone": r.get("gone") or ""}


def match(title, alias, pool):
    d = identify(title, alias)
    if not d:
        return []
    if d.get("box"):
        return sorted((found(r) for r in match_box(d, alias, pool)), key=lambda x: x["cny"])
    whole = not alias_list(alias) and len(d["words"]) <= 3  # 不知道艺人、词又少：Radiohead KID A 只对上 Radiohead 不算
    al, out, strong = alias_list(alias), [], [w for w in d["words"] if w not in WEAK]
    size = sum(len(w) * (1 if w.isascii() else 2) for w in d["words"])
    jp_flat, jp_simp = flat(title), simp(title)
    ps = [parts(w) for w in d["words"]]
    must = [(f, b) for f, b, n in ps if n > (1 - MIN_COVER + 1e-9) * sum(p[2] for p in ps)]  # 缺了这个词就不可能够七成，先用它筛掉绝大多数
    discs = VIDEO.search(jp_simp) and "通常" not in jp_simp
    for r in pool:
        if d["ed"]["limited"] != r["ed"]["limited"]:
            continue
        # 商品名不长时只看标题开头：精选集会在后面列一串曲名，那不是同一张
        short = r["title"] if len(r["title"]) <= 40 else ""
        rev = short and reverse(d, al, jp_flat, jp_simp, r) and same_edition(d["ed"], r["ed"]) and (not al or has_alias(alias, r["title"]))
        if not rev and (not all(f in r["flat"] or b and b in bones(r["flat"]) for f, b in must) or cover(d["words"], r["flat"][:60] if size < 24 else r["flat"]) < MIN_COVER or not same_edition(d["ed"], r["ed"])):
            continue
        s = simp(r["title"])
        if discs and "通常" in s and not VIDEO.search(s):
            continue  # 带蓝光或 DVD 的是限定款，不是通常盘
        if (b := BEST.search(s)) and not BESTISH.search(simp(title)) and not any(w in s[:b.start()] for w in strong):
            continue  # 精选集里收了这首
        if whole and not rev and cover(d["words"], r["flat"], simp(r["title"])) < 1:
            continue
        if any(re.search(re.escape(w) + r"の[一-鿿ァ-ヶ]{2}", simp(r["title"])) and not re.search(re.escape(w) + "の", jp_simp) for w in d["words"] if re.fullmatch(r"[ぁ-んァ-ヶー]{3,}", w)):
            continue  # 单曲 ミカヅキ 和专辑 ミカヅキの航海
        v = [SINGER.findall(x) for x in (jp_simp, simp(r["title"]))]
        if any(v) and v[0] != v[1]:
            continue  # 唄い手盤 和 UTAU盘 是两张
        if not rev and (other_title(s, d["words"], al) or cover(strong, r["flat"], s if all(len(w) < 4 for w in strong) else "") < MIN_COVER):
            continue
        if not rev and al and not has_alias(alias, r["title"]) and (size < 12 or cover(d["words"], r["flat"]) < 0.9):
            continue  # 商品名太短又没写艺人，认不准
        out.append(found(r))
    return sorted(out, key=lambda x: x["cny"])


def age(pub):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(pub.replace("Z", "+00:00"))).days


def own_sale(rows):
    return [r for r in rows if not r["resell"]] or rows


def median(rows):
    return statistics.median(r["cny"] for r in own_sale(rows))


def odd(r, rows):
    """不能当卖价的：代购帖，或不到中位价四成的（多半只是小卡、缺件）。"""
    return "已经搜不到" if r.get("gone") else "代购" if r["resell"] and own_sale(rows) is not rows else "价格过低" if r["cny"] < median(rows) * 0.4 else ""


def reference(rows):
    """当卖价的闲鱼卡：在售里最便宜的一件，跳过代购帖和低得不正常的；没人在卖就用同行卖掉的价。"""
    ok = [r for r in rows if not odd(r, rows)]
    return min([r for r in ok if not r.get("sold")] or ok, key=lambda r: r["cny"])
