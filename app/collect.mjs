// 由 ego-browser 运行：读 data/job.json，用 ego lite 里登录好的账号同时在挖煤姬和闲鱼搜索，边搜边写 data/result.json。
// 只读搜索页和同行主页（在售、已售出两栏）：不点商品、不加购物车、不发消息。遇到登录或验证就停下，把窗口留给用户。
const fs = await import("node:fs/promises");
const dir = new URL("./data/", import.meta.url);
const job = JSON.parse(await fs.readFile(new URL("job.json", dir), "utf8"));
const NAME = "Kuro 采集";
const out = { run: job.run, done: false, rate: null, blocked: {}, results: [] };
let writing = Promise.resolve();
const save = () => (writing = writing.then(async () => {
  await fs.writeFile(new URL("result.tmp", dir), JSON.stringify(out), "utf8");
  await fs.rename(new URL("result.tmp", dir), new URL("result.json", dir));
}).catch(() => {})); // 读写撞上时丢一次中间结果没关系，下次会写全
if (job.mode === "profiles") { // 只问 ego lite 有哪些账号空间，给首次设置用
  out.profiles = (await listProfiles()).profiles;
  out.done = true;
  await save();
  process.exit(0);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const entry = (await listTaskSpaces()).find((s) => s.name === NAME);
const task = !entry ? await createTaskSpace(NAME, job.profile ? { profileId: job.profile } : {}) // 没选过就用 ego lite 的默认账号
  : entry.ownership === "user" ? await claimTaskSpace(NAME)
  : entry.ownership === "agentDelegatedToUser" ? await takeOverTaskSpace(NAME)
  : await useTaskSpace(NAME);

const HOME = { meruki: "https://www.meruki.cn/", xianyu: "https://www.goofish.com/" };

// 挖煤姬只开一次页面，之后在页面里直接要搜索数据，约 1 秒一次。登录信息由网页自己带上，这里不读取也不保存。
// 闲鱼不能这样做：2026-12-25 试过，二十多次就弹滑块验证，所以仍然老老实实开搜索页。
const mall = async ({ keywords, min, max }) => {
  const u = new URL("https://web.meruki.cn/");
  u.search = new URLSearchParams({ n: "Sig.Front.SubSite.AppGlobal.MixSearch", from: "RYM-PC", isNew: 18, language: "zh-CN", keyword: keywords, filter: "", priceMin: min, priceMax: max, onlyInStock: 1, orderBy: "created_desc" });
  const d = await fetch(u, { credentials: "include", signal: AbortSignal.timeout(20000) }).then((r) => r.json());
  if (d.code === 403 || d.code === 401) return { status: "login" };
  if (d.code !== 200 || !d.data) return { status: "error", why: `${d.code} ${d.msg || ""}` };
  const SITE = { 1: "mercari", 2: "rakuma", 3: "market", 5: "paypay", 6: "rakuten" }, odd = new Set();
  const cards = (d.data.items || []).flatMap((i) => {
    const site = SITE[i.Type] || (/bunjang/.test(i.LogoLink + i.ImageUrl) ? "bunjang" : "");
    if (!site) { odd.add(i.Type); return []; }
    return [{ site, url: `https://www.meruki.cn/mall/${site}/detail/${encodeURIComponent(i.Url)}`, title: i.Name.trim(), jpy: i.JPYPrice, img: i.ImageUrl || "", tags: [i.Property, i.Condition].filter(Boolean).join("/") }];
  });
  return { status: cards.length ? "ok" : "empty", cards, why: odd.size ? "不认识的平台 " + [...odd] : "" };
};

const SITES = {
  xianyu: {
    url: (w) => "https://www.goofish.com/search?q=" + encodeURIComponent(w.keywords),
    ready: () => document.querySelector("a[href*='item?id=']") || /没有找到|暂无相关|换个词/.test(document.body.innerText), // 验证框会自己闪一下再消失，等满 20 秒还在才算
    read: () => ({
      login: /立即登录|扫码登录|短信登录/.test(document.body.innerText),
      captcha: /请完成验证|安全验证|访问被拒绝/.test(document.body.innerText) || !!document.querySelector("iframe[src*='punish'], iframe[src*='captcha'], #nc_1_wrapper, .baxia-dialog"),
      cards: [...document.querySelectorAll("a[href*='item?id=']")].map((a) => ({
        id: (a.href.match(/id=(\d+)/) || [])[1],
        title: (a.querySelector("[class*='main-title']")?.textContent || "").trim().slice(0, 200),
        price: (a.querySelector("[class*='price-wrap']")?.textContent || "").replace(/[¥\s]/g, ""),
        desc: (a.querySelector("[class*='price-desc']")?.textContent || "").trim(),
        img: (a.querySelector("img[class*='feeds-image']")?.src || "").replace(/^.*-2-tps-2-2\.png$/, ""), // 2×2 的是占位图
      })),
    }),
  },
};

// 读一个同行主页：昵称、在售和已售出。只滚动几屏；deep 是你自己加的卖家第一次细看，多翻一些，翻不动了就停。
async function peer(page, id, deep = 0) {
  await page.goto("https://www.goofish.com/personal?userId=" + id);
  let status = "ok";
  try { await page.waitForFunction(() => document.querySelector("a[href*='item?id=']") && /已售出/.test(document.body.innerText), undefined, { timeout: 20000 }); } catch { status = "timeout"; }
  const down = async (n) => { // 一屏一次：页面里单次运行最多 15 秒
    for (let i = 0, had = 0, still = 0; i < n && still < 3; i++) {
      const now = await page.evaluate(async () => {
        scrollBy(0, -400); // 停在最底下时，不往回动一点它不会再加载
        await new Promise((r) => setTimeout(r, 150));
        scrollTo(0, document.body.scrollHeight);
        await new Promise((r) => setTimeout(r, 900 + Math.random() * 700));
        return document.querySelectorAll("a[href*='item?id=']").length;
      });
      still = now > had ? 0 : still + 1;
      had = now;
    }
  };
  const head = await page.evaluate(() => {
    const t = document.body.innerText, num = (re) => Number(t.match(re)?.[1] || 0);
    return { name: (document.title.match(/^(.*)_闲鱼/) || [])[1] || "", live_n: num(/在售\s*(\d+)/), sold_n: num(/已售出\s*(\d+)/) };
  });
  let live = [], sold = [];
  const d = await page.evaluate(SITES.xianyu.read);
  if (status === "ok") {
    await down(deep || 3);
    live = (await page.evaluate(SITES.xianyu.read)).cards;
    if (head.sold_n) {
      const first = live[0]?.id;
      await page.evaluate(() => [...document.querySelectorAll("div,span")].filter((x) => /^已售出\s*\d*$/.test((x.innerText || "").trim())).pop()?.click());
      try {
        await page.waitForFunction((id) => { const a = document.querySelector("a[href*='item?id=']"); return a && !a.href.includes("id=" + id); }, first, { timeout: 10000 });
        await down(deep || 4);
        const had = new Set(live.map((c) => c.id));
        sold = (await page.evaluate(SITES.xianyu.read)).cards.filter((c) => !had.has(c.id));
      } catch { status = "timeout"; }
    }
  } else if (d.captcha) status = "captcha";
  else if (d.login) status = "login";
  if (live.length > head.live_n) { sold = [...live.slice(head.live_n), ...sold]; live = live.slice(0, head.live_n); } // 货少的卖家，在售的列完会接着列已售出的
  return { status, ...head, cards: [...live, ...sold.map((c) => ({ ...c, sold: true }))] };
}

async function direct(w, page, first) {
  if (first) await page.goto(HOME.meruki);
  const { why, ...r } = await page.evaluate(mall, w);
  if (why) out.error = "meruki " + why;
  if (!out.rate) out.rate = await page.evaluate(() => Number(document.body.innerText.match(/1 日元 ≈ ([\d.]+) 人民币/)?.[1]) || null);
  if (r.status === "login") await page.goto(HOME.meruki + "login").catch(() => {}); // 留给用户登录
  return { cards: [], ...r };
}

// 闲鱼搜索页自己收到的数据里有上架时间和降价幅度，页面上不全显示。只读这一页已经收到的，不多发请求。
async function extra(page) {
  const out = {};
  try {
    for (const e of (await page.events()) || []) {
      if (!/responseReceived$/.test(e.method) || !/\.pc\.search\/1/.test(e.params?.response?.url || "")) continue;
      const b = (await page.cdp("Network.getResponseBody", { requestId: e.params.requestId })).body;
      for (const x of JSON.parse(b.slice(b.indexOf("{"), b.lastIndexOf("}") + 1)).data.resultList || []) {
        const m = x.data?.item?.main, pub = Number(m?.clickParam?.args?.publishTime), cut = JSON.stringify(m?.exContent?.fishTags || {}).match(/累计降价(\d+)%/);
        if (m?.exContent?.itemId) out[m.exContent.itemId] = { pub: pub > 1e12 ? new Date(pub).toISOString() : "", cut: Number(cut?.[1] || 0) };
      }
    }
  } catch {} // 拿不到就没有，不影响比价
  return out;
}

async function lane(site) {
  const list = [...(job[site] || []), ...(site === "xianyu" ? job.peers || [] : [])];
  if (!list.length) return;
  const page = await task.newPage(); // 初始标签页可能是扩展页，不能控制，所以各开各的
  for (const [i, w] of list.entries()) {
    if (i) await sleep(site === "meruki" ? 2500 + Math.random() * 2500 : 10000 + Math.random() * 8000);
    let status = "ok", cards = [], more = {};
    try {
      if (site === "meruki") { ({ status, cards } = await direct(w, page, !i)); throw null; }
      if (w.peer) { ({ status, cards, ...more } = await peer(page, w.peer, w.deep)); throw null; }
      await page.cdp("Network.enable").catch(() => {});
      await page.events().catch(() => {});
      await page.goto(SITES.xianyu.url(w));
      try { await page.waitForFunction(SITES.xianyu.ready, undefined, { timeout: 20000 }); } catch { status = "timeout"; }
      if (status === "ok") await page.evaluate(async () => { // 图片滚到才加载
        for (let y = 0; y < document.body.scrollHeight; y += 600) { scrollTo(0, y); await new Promise((r) => setTimeout(r, 300)); }
        await new Promise((r) => setTimeout(r, 1000));
      });
      const d = await page.evaluate(SITES.xianyu.read), ex = await extra(page);
      cards = d.cards.map((c) => ({ ...c, ...ex[c.id] }));
      if (cards.length > 60 && !cards.some((c) => ex[c.id])) cards = []; // 没搜到时它会塞一整页推荐，那不是结果
      if (cards.length) status = "ok";
      else if (d.captcha) status = "captcha";
      else if (d.login) status = "login";
      else if (status !== "timeout") status = "empty";
    } catch (e) { if (e) status = "error"; if (e) out.error = String(e.message || e).slice(0, 200); }
    out.results.push({ site, id: w.id, status, cards, ...more });
    if (status === "login" || status === "captcha") { out.blocked[site] = status; await save(); return; }
    await save();
  }
}

if (job.mode === "login") {
  for (const url of [HOME.meruki, SITES.xianyu.url({ keywords: "日版CD" })]) await (await task.newPage()).goto(url);
  out.done = true;
  await save();
  await task.handOff();
} else {
  await Promise.all(["meruki", "xianyu"].map(lane)); // 两个站互不影响，同时搜
  out.done = true;
  await save();
  if (Object.keys(out.blocked).length) await task.handOff();
  else await task.finish({ keep: [] });
}
await writing;
console.log("RUN", out.results.length, JSON.stringify(out.blocked));
