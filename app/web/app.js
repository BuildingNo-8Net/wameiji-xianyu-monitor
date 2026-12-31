"use strict";
const $ = (id) => document.getElementById(id);
const h = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids.flat().filter((k) => k != null && k !== false)); return n; };
const yen = (n) => Math.round(n).toLocaleString("zh-CN") + " 日元";
const cny = (n) => (n < 0 ? "−¥" : "¥") + Math.abs(Math.round(n * 10) / 10).toLocaleString("zh-CN");
const ago = (s) => { const m = (Date.now() - new Date(s)) / 6e4; return m < 1 ? "刚刚" : m < 60 ? Math.floor(m) + " 分钟前" : m < 1440 ? Math.floor(m / 60) + " 小时前" : Math.floor(m / 1440) + " 天前"; };
const pic = (src, cls) => (src ? h("img", { src, alt: "", loading: "lazy", className: cls || "" }) : h("span", { className: "noimg" }));
const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent), MOBILE = IOS || /Android/i.test(navigator.userAgent);
/* 手机上：闲鱼换成 App 认得的网址，装了闲鱼会直接跳过去；挖煤姬没有公开的商品跳转网址，先弹出几种打开方式 */
const link = ({ goods, ...props }, ...kids) => {
  if (!props.href) return h("span", props, ...kids); // 群里听来的价没有网址
  if (!MOBILE) return h("a", { target: "_blank", rel: "noopener noreferrer", ...props }, ...kids);
  const u = props.href, id = u.match(/goofish\.com\/item\?id=(\d+)/)?.[1], who = u.match(/goofish\.com\/personal\?userId=(\d+)/)?.[1];
  if (id) return h("a", { ...props, href: "https://h5.m.goofish.com/item?id=" + id }, ...kids);
  if (who) return h("a", { ...props, href: "https://pages.goofish.com/sharexy?bft=personal&bfp=" + encodeURIComponent(JSON.stringify({ userId: who })) }, ...kids);
  if (/meruki\.cn\/mall\//.test(u)) return h("a", { ...props, onclick: (e) => { e.preventDefault(); openWays(u, goods || props.title || ""); } }, ...kids);
  return h("a", { target: "_blank", rel: "noopener noreferrer", ...props }, ...kids);
};
async function copyText(t) {
  const n = h("textarea", { value: t, readOnly: true }); $("ways").append(n); n.select(); n.setSelectionRange(0, t.length);
  const ok = document.execCommand("copy"); n.remove(); // 先用当场就能复制完的老办法：下一步马上要跳去 App，等不了
  if (ok) return true;
  try { await navigator.clipboard.writeText(t); return true; } catch { return false; }
}
/* 挖煤姬商品 → 日本原链接。它的 App 能认复制来的这种链接，直接找到那一件；没有原链接的平台返回空 */
function origin(url) {
  const [, site, raw] = url.match(/mall\/(\w+)\/detail\/([^/?]+)/) || [], id = decodeURIComponent(raw || "");
  const text = site !== "rakuma" && /^(?:[0-9a-f]{2}){12,}$/.test(id) ? id.replace(/../g, (x) => String.fromCharCode(parseInt(x, 16))) : id, m = text.match(/mercari\.com\/jp\/items\/(m\d+)/)?.[1] || (site === "mercari" && /^m\d+$/.test(id) ? id : "");
  if (m) return "https://jp.mercari.com/item/" + m;
  if (/^https:\/\//.test(text)) return text;
  return site === "rakuma" ? "https://item.fril.jp/" + id : site === "paypay" && /^z\d+$/.test(id) ? "https://paypayfleamarket.yahoo.co.jp/item/" + id : "";
}
function openWays(url, title) {
  const box = $("ways"), jp = origin(url), what = jp ? "商品链接" : "商品名";
  const done = h("p", { className: "hint", role: "status" }, jp ? "打开 App 后点一下搜索框，它会提示这件商品，点进去就是。没提示就粘贴搜索。" : "这件没有日本原链接，打开 App 后把商品名粘贴到搜索框。");
  const copied = (t) => (ok) => { done.textContent = ok ? `${t}复制好了，到挖煤姬 App 里点一下搜索框，没提示就粘贴。` : "没复制上，长按上面的商品名手动复制。"; };
  box.replaceChildren(...[h("p", { className: "goods", lang: "ja" }, title), done,
    h("a", { className: "btn primary", href: "wameiji://main", onclick: () => { copyText(jp || title); } }, `复制${what}并打开挖煤姬`),
    IOS && h("a", { className: "btn", href: "https://app.meruki.cn/", onclick: () => { copyText(jp || title); } }, "上面打不开时点这个"),
    jp && h("button", { onclick: () => copyText(jp).then(copied("商品链接")) }, "只复制商品链接"),
    h("button", { onclick: () => copyText(title).then(copied("商品名")) }, "只复制商品名"),
    h("button", { className: "quiet", onclick: () => box.close() }, "关闭")].filter(Boolean));
  box.showModal();
}
const STAGES = [["want", "待下单"], ["bought", "已买"], ["listed", "已上架"], ["sold", "已卖出"]];
const VIEWS = ["find", "box", "range", "set"];

let data, ver = "", view = "find", cur = null, stage = "want", dirty = new Set(), undo = null, picked = new Set();

/* ---------- 数据 ---------- */
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "X-Kuro": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  if (r.status === 401) { location.reload(); throw new Error("登录过期了"); }
  let j;
  try { j = await r.json(); } catch { throw new Error("连不上家里的电脑"); }
  if (!r.ok) throw new Error(j.error || "操作失败");
  return j;
}
async function load() {
  try {
    const j = await api("/api/state?v=" + ver);
    if (j.same) return;
    if (data && data.app !== j.app) return location.reload(); // 程序更新过，换成新页面
    const first = !data;
    data = j; ver = j.v; render();
    if (first && phone.matches && view === "find" && data.feed.length > 1 && !localStorage.swiped) { localStorage.swiped = 1; toast("在商品上左右滑，换下一款"); }
  } catch (e) { say(e instanceof TypeError ? "连不上家里的电脑，看看 Kuro 还开着没有" : e.message, "error"); }
}
async function act(path, body, done, back) {
  try {
    const r = await api(path, body);
    await load();
    if (done) toast(done, back);
    return r;
  } catch (e) { toast(e.message); await load(); return null; }
}
let toastTimer;
function toast(text, back) {
  undo = back || null;
  $("toast").firstElementChild.textContent = text;
  $("toast").lastElementChild.hidden = !back;
  $("toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("on"), back ? 7000 : 4000);
}
function doUndo() { const u = undo; if (!u) return; undo = null; $("toast").classList.remove("on"); u(); }

/* ---------- 看板娘：说当前最该做的一件事 ---------- */
function say(text, cls = "", label, fn) {
  $("kuroSay").textContent = text; $("kuroSay").className = cls;
  $("kuroDo").hidden = !label; $("kuroDo").textContent = label || ""; $("kuroDo").onclick = fn || null;
}
function kuro() {
  const s = data.state, n = data.feed.length, want = data.box.n;
  if (s.running) return say(s.total ? `${s.message}，${s.done}/${s.total}` : s.message);
  if (s.level === "error") return say(s.message, "error", /登录|验证/.test(s.message) ? "打开登录页" : null, () => act("/api/open-login", {}, "正在电脑上打开"));
  const next = s.next ? `下一轮 ${clock(s.next)}。` : data.rules.on ? "" : "自动找货关着。";
  if (!s.finished) return say("还没找过货。" + next, "", "现在找一轮", () => $("check").click());
  if (want && view === "box") return say(`这一箱 ${want} 件，预计赚 ${cny(data.box.profit)}。`);
  say(`${ago(s.finished)}找过一轮，现在有 ${n} 款有利润。${data.waiting ? `还有 ${data.waiting} 款排队比价。` : ""}${next}`);
}
const clock = (t) => { const d = new Date(t * 1000), hm = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }); return d.toDateString() === new Date().toDateString() ? hm : "明天 " + hm; };

/* ---------- 发现：左边列表，右边看一款；两边都从便宜到贵列出全部在售 ---------- */
const query = () => $("q").value.trim().toLowerCase();
const pct = (n) => Math.round(n * 100) + "%";
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const EASE = "cubic-bezier(.22,.8,.26,1)";
const play = (n, frames, ms = 260, delay = 0) => { if (n && !calm.matches) n.animate(frames, { duration: ms, delay, easing: EASE, fill: "backwards" }); };
let use = {}; // 你点过的价格：{ jp: 链接, xy: 编号 }，默认两边最便宜的
function rows() {
  const q = query(), k = $("sort").value, by = k === "new" ? (a, b) => b.first_seen.localeCompare(a.first_seen) : (a, b) => b[k] - a[k];
  return data.feed.filter((x) => !q || (x.label + x.jp.map((i) => i.title).join() + x.xy.map((i) => i.title).join()).toLowerCase().includes(q)).sort((a, b) => (!!b.solid - !!a.solid) || by(a, b));
}
const phone = matchMedia("(max-width: 820px)");
let part = "jp"; // 手机上一次只列一边的在售
function asList(on) { // 手机：小图条和整页列表来回切
  document.querySelector(".split").classList.toggle("list", on);
  $("asList").textContent = on ? "逐个看" : "看列表"; $("asList").setAttribute("aria-pressed", on);
}
function toTop() { // 手机：换一款后回到这款的开头
  const y = document.querySelector(".queue").getBoundingClientRect().top;
  if (phone.matches && y < 0) scrollTo({ top: scrollY + y - 8, behavior: calm.matches ? "auto" : "smooth" });
}
function choose(key) { if (cur !== key) { cur = key; use = {}; } asList(false); renderFind(); toTop(); }
function renderFind() {
  const list = rows();
  let i = list.findIndex((x) => x.key === cur);
  if (i < 0) { i = Math.min(renderFind.at || 0, list.length - 1); use = {}; }
  cur = list[i]?.key ?? null; renderFind.at = Math.max(0, i);
  $("findN").textContent = list.length ? `${i + 1} / ${list.length}` : "";
  const box = $("queue"), top = box.scrollTop, left = box.scrollLeft, was = new Map([...box.children].map((n) => [n.dataset.key, n.getBoundingClientRect()]));
  const card = (x) => {
    const b = h("button", { className: "q" + (x.key === cur ? " on" : ""), title: x.title, onclick: () => choose(x.key) }, pic(x.jp[0].img),
      h("span", {}, h("span", { className: "t", lang: "ja" }, clean(x.title)), h("small", {}, `${yen(x.jpy)} → ${cny(x.sell)}${x.boxed ? " · 已放 " + x.boxed + " 件" : ` · 约 ${x.wait} 个月${fresh(x) ? " · 新" : ""}`}`)),
      h("strong", {}, "+" + cny(x.profit), h("small", {}, pct(x.margin))));
    b.dataset.key = x.key;
    b.setAttribute("role", "option"); b.setAttribute("aria-selected", x.key === cur);
    return b;
  };
  const solidN = list.filter((x) => x.solid).length, tier = (name, n, hint, cls) => h("div", { className: "tier" + cls }, h("b", {}, name), h("small", {}, n + " 件 · " + hint)), kids = [];
  list.forEach((x, i) => {
    if (i === 0 && solidN) kids.push(tier("有把握", solidN, "有卖出依据，或闲鱼 3 件以上在售", ""));
    if (i === solidN && solidN < list.length) kids.push(tier("待核实", list.length - solidN, "依据少或者难卖，先别急着买", " maybe"));
    kids.push(card(x));
  });
  box.replaceChildren(...kids);
  box.scrollTop = top; box.scrollLeft = left;
  box.querySelector(".on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  if (was.size) for (const n of box.children) {
    const a = was.get(n.dataset.key), z = n.getBoundingClientRect();
    if (!a) play(n, [{ opacity: 0, transform: "scale(.96)" }, {}]);
    else if (Math.abs(a.top - z.top) > 1 || Math.abs(a.left - z.left) > 1) play(n, [{ transform: `translate(${a.left - z.left}px,${a.top - z.top}px)` }, {}]);
  }
  renderDetail(list[i]);
}
const fresh = (x) => Date.now() - new Date(x.first_seen) < 864e5;
const clean = (t) => t.replace(/^(【[^】]*】|\s|アニメ系CD|邦楽CD|ゲームミュージックCD)+/, "") || t;
const now = () => data.feed.find((x) => x.key === cur);
function pair(x) {
  const jp = x.jp.find((i) => i.url === use.jp) || x.jp[0], xy = x.xy.find((i) => i.id === use.xy) || x.xy.find((i) => i.id === x.xy_id) || x.xy[0];
  const gain = (net) => net - jp.landed * (1 + x.risk);
  return { jp, xy, profit: gain(xy.net), margin: gain(xy.net) / jp.landed, mid: gain(x.mid_net) };
}
function renderDetail(x) {
  const box = $("detail");
  if (!x) return box.replaceChildren(h("div", { className: "empty" }, h("p", {}, query() ? "没有符合搜索的商品。" : data.state.running ? "正在找，找到有利润的会直接出现在这里。" : "暂时没有达到利润要求的商品。可以在「设置」里放低要求，或在「找货范围」里加词。")));
  const p = pair(x), same = renderDetail.key === x.key, old = same ? renderDetail.last : null, dots = same ? [...box.querySelectorAll(".strip .on")].map((n) => n.getBoundingClientRect().left) : [];
  const scroll = same ? [...box.querySelectorAll(".links")].map((n) => n.scrollTop) : [];
  renderDetail.key = x.key;
  renderDetail.last = p;
  const seg = h("div", { className: "seg m" }, ...[["jp", `挖煤姬 ${x.jp.length} 件`], ["xy", `闲鱼 ${x.xy.length} 件`]].map(([k, t]) => h("button", { ariaPressed: part === k, onclick: () => { part = k; renderDetail(x); } }, t)));
  box.dataset.part = part;
  const xyGood = x.xy.filter((i) => !i.odd), refSold = p.xy.sold;
  const OBI = { y: "有侧封", n: "无侧封" };
  const obi = h("p", { className: "obi" }, "侧封", ...["y", "n"].map((v) => h("button", { ariaPressed: p.jp.obi === v, title: "看过商品图后点一下，利润会按有没有侧封重算；再点一次撤销", onclick: () => { cur = x.key; act("/api/obi", { url: p.jp.url, v: p.jp.obi_set && p.jp.obi === v ? "" : v }); } }, v === "y" ? "有" : "没有")), h("small", {}, p.jp.obi_set ? "你确认过" : p.jp.obi ? "按标题判断" : "标题没写，看图后点"));
  const hero = (i, url, tag, price, sub) => [link({ className: "hero", href: url, title: "打开原商品", goods: i.title }, pic(i.img), h("i", {}, tag)), link({ className: "name", href: url, goods: i.title }, i.title), h("p", { className: "price" }, price, h("small", {}, sub))];
  const row = (i, o) => h("li", { className: (o.on ? "on" : "") + (o.odd ? " odd" : "") },
    h("button", { className: "tag", title: "用这个价算利润", ariaPressed: o.on, onclick: () => { use = { ...use, ...o.use }; renderDetail(x); } }, o.price),
    link({ href: o.url, title: i.title }, pic(i.img), h("span", {}, h("span", { className: "t" }, clean(i.title)), h("small", {}, o.sub))),
    h("button", { className: "no", title: "不是同款，以后不拿它比", ariaLabel: "不是同款", onclick: () => notSame(x, o.id) }, "×"));
  box.replaceChildren(
    h("div", { className: "compare" },
      h("div", { className: "side jpside" }, h("h3", {}, "挖煤姬", h("small", {}, `${x.jp_n} 件在售`)),
        ...hero(p.jp, p.jp.url, p.jp === x.jp[0] ? "最便宜" : "你选的", yen(p.jp.jpy), ` ≈ ${cny(p.jp.cny)} · ${p.jp.site_name}`), obi,
        strip(x.jp.map((i) => ({ v: i.jpy, on: i === p.jp })), yen),
        h("ul", { className: "links" }, ...x.jp.map((i) => row(i, { on: i === p.jp, url: i.url, id: i.url, use: { jp: i.url }, price: i.jpy.toLocaleString("zh-CN"), sub: [i.site_name, OBI[i.obi], i.tags, ago(i.last_seen) + "还在"].filter(Boolean).join(" · ") })))),
      h("div", { className: "gain" },
        h("div", { className: "big" }, h("span", {}, "毛利"), h("b", { className: p.profit < 0 ? "minus" : "" }, cny(Math.round(p.profit)))),
        h("div", { className: "big rate" }, h("span", {}, "利润率"), h("b", { className: p.profit < 0 ? "minus" : "" }, pct(p.margin))),
        h("button", { className: "m quiet more", ariaExpanded: box.classList.contains("cost"), onclick: (e) => e.target.setAttribute("aria-expanded", box.classList.toggle("cost")) }, "成本明细"),
        h("dl", {}, ...[["挖煤姬买价", cny(p.jp.cny)], ["运费、手续费和税", cny(Math.round(p.jp.landed - p.jp.cny))], ["到手成本", cny(Math.round(p.jp.landed)), 1], [p.xy.id.startsWith("qq-") ? "群里行情价" : refSold ? "同行卖出价" : "闲鱼挂价", cny(p.xy.cny)], ["折价扣费后到手", cny(Math.round(p.xy.net)), 1], ["风险预留", cny(Math.round(p.jp.landed * x.risk))]].map(([k, v, b]) => h("div", { className: b ? "sum1" : "" }, h("dt", {}, k), h("dd", {}, v)))),
        proof(x),
        xyGood.length > 2 ? h("p", { className: "mid" }, `按闲鱼中位价 ${cny(x.mid)} 卖`, h("b", {}, `赚 ${cny(Math.round(p.mid))}`)) : h("p", { className: "mid warn" }, `闲鱼只有 ${xyGood.length} 件可参考，价格别太当真`)), seg,
      h("div", { className: "side cnside" }, h("h3", {}, "闲鱼", h("small", {}, `${x.xy_n} 件在售 · ${ago(x.xy_at)}查`)),
        ...hero(p.xy, p.xy.url, p.xy.id.startsWith("qq-") ? "群里行情" : refSold ? "已卖出" : p.xy.id === x.xy_id ? "最便宜" : "你选的", cny(p.xy.cny), p.xy.want ? ` ${p.xy.want} 人想要` : ""), h("p", { className: "obi" }, "侧封", h("small", {}, OBI[p.xy.obi]?.replace("侧封", "") || "没写")),
        strip(x.xy.map((i) => ({ v: i.cny, on: i === p.xy, odd: i.odd })), cny),
        h("ul", { className: "links" }, ...x.xy.map((i) => row(i, { on: i === p.xy, odd: i.odd, url: i.url, id: i.id, use: { xy: i.id }, price: cny(i.cny), sub: [i.sold && (i.id.startsWith("qq-") ? "群里行情" : i.sold > 1 ? "同行刚卖出" : "同行已卖出"), i.odd && (i.odd === "代购" ? "代购帖，不参考" : i.gone ? "已经搜不到，多半卖了或下架" : i.odd.startsWith("AI") ? i.odd : "低得不正常，不参考"), OBI[i.obi], i.want && i.want + " 人想要", i.pub && !i.sold && !i.gone && `挂了 ${Math.floor((Date.now() - new Date(i.pub)) / 864e5)} 天`, i.cut > 0 && `降过 ${i.cut}%`].filter(Boolean).join(" · ") }))))),
    h("div", { className: "acts" }, h("button", { className: "skip", onclick: () => hide(x) }, "不要这款", h("kbd", {}, "X")),
      h("button", { className: "primary", onclick: () => take(x) }, `放进箱子 · ${yen(p.jp.jpy)}`, h("kbd", {}, "B"))));
  [...box.querySelectorAll(".links")].forEach((n, i) => { n.scrollTop = scroll[i] || 0; });
  if (!same) { // 换一款：图和数字轻轻推上来，不挡操作
    box.querySelectorAll(".hero img").forEach((n) => play(n, [{ opacity: 0, transform: "scale(.97)" }, {}], 300));
    box.querySelectorAll(".name,.price,.big,.gain dl").forEach((n) => play(n, [{ opacity: 0, transform: "translateY(6px)" }, {}], 240));
  } else if (old && (old.jp !== p.jp || old.xy !== p.xy)) { // 换一个价：点滑过去，数字滚过去
    box.querySelectorAll(".strip .on").forEach((n, i) => { const d = dots[i] - n.getBoundingClientRect().left; if (d) play(n, [{ transform: `translateX(${d}px) scale(1.4)` }, { transform: "scale(1.4)" }], 320); });
    roll(box.querySelector(".big b"), old.profit, p.profit, (v) => cny(Math.round(v)));
    roll(box.querySelector(".rate b"), old.margin, p.margin, pct);
  }
}
/* 数字从旧值滚到新值 */
function roll(n, a, b, fmt) {
  if (calm.matches || a === b) return;
  const t0 = performance.now(), step = (t) => { const k = Math.min(1, (t - t0) / 320), e = 1 - (1 - k) ** 3; n.textContent = fmt(a + (b - a) * e); if (k < 1 && n.isConnected) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
/* 好不好卖：只摆看得见的依据 */
function proof(x) {
  const why = [x.sold_new && `同行刚卖出 ${x.sold_new} 件`, x.sold_n - x.sold_new > 0 && `同行卖出过 ${x.sold_n - x.sold_new} 件，中位 ${cny(x.sold_mid)}`, x.gone_n && `${x.gone_n} 件搜不到了，多半卖了或下架`, `${x.xy_n} 件同款在售`, x.age != null && `在售的一般挂了 ${x.age} 天`, x.stale_n && `${x.stale_n} 件挂了两个月以上`, !x.facts && "同款没有成交依据，按同价位的一般水平估"].filter(Boolean);
  const t = x.ease, c = { 好卖: "hi", 一般: "mi" }[t] || "lo";
  return h("div", { className: "proof " + c }, h("b", {}, `${t} · 大约 ${x.wait} 个月`), h("span", { className: "meter", title: "三个月内卖掉的可能。按同行真实成交、价位、同款卖出和挂了多久估的" }, h("i", { style: `width:${Math.round(Math.min(1, x.chance / 0.6) * 100)}%` })), h("small", {}, `三个月内卖掉的可能约 ${Math.round(x.chance * 100)}%。${why.join("，")}`), x.warn?.length ? h("p", { className: "caution" }, ...x.warn.map((w) => h("span", {}, w)), h("b", {}, `稳妥算 ${x.safe < 0 ? "亏" : "赚"} ${cny(Math.abs(x.safe))}`)) : null);
}
/* 价格分布：一个点是一件在售，一眼看出大致行情 */
function strip(list, fmt) {
  if (list.length < 2) return h("div", { className: "strip one" }, h("small", {}, "只有这一件在售"));
  const v = list.map((i) => i.v), lo = Math.min(...v), hi = Math.max(...v), at = (n) => (hi > lo ? ((n - lo) / (hi - lo)) * 100 : 50);
  return h("div", { className: "strip" }, h("div", {}, ...list.map((i) => h("i", { className: (i.on ? "on" : "") + (i.odd ? " odd" : ""), style: `left:${at(i.v)}%`, title: fmt(i.v) }))), h("small", {}, fmt(lo)), h("small", {}, fmt(hi)));
}
function next(x) { const l = rows(), i = l.findIndex((k) => k.key === x.key); cur = (l[i + 1] || l[i - 1] || x).key; use = {}; toTop(); }
function take(x) {
  if (!x) return;
  const p = pair(x), keep = use; next(x);
  act("/api/pick", { url: p.jp.url, xy: p.xy.id }, "放进箱子了", () => { cur = x.key; use = keep; act("/api/unpick", { url: p.jp.url }); });
}
function hide(x) { if (x) { next(x); act("/api/hide", { keys: x.keys }, "以后不再推荐这一款", () => { cur = x.key; act("/api/hide", { keys: x.keys, on: false }); }); } }
function notSame(x, id) { if (x) act("/api/not-same", { keys: x.keys, id }, "记住了，以后不拿它比", () => { cur = x.key; act("/api/not-same", { keys: x.keys, id, on: false }); }); }
function move(d) { const l = rows(); if (l.length) choose(l[Math.max(0, Math.min(l.length - 1, l.findIndex((x) => x.key === cur) + d))].key); }
/* 手机：在商品上左右滑，换上一款下一款。竖着滑还是滚页面 */
{
  const box = $("detail"); let from = null, dx = 0;
  const put = (v) => { const n = box.querySelector(".compare"); if (n) n.style.transform = v ? `translateX(${v}px)` : ""; };
  const edge = () => { const l = rows(), i = l.findIndex((x) => x.key === cur); return dx < 0 ? i >= l.length - 1 : i <= 0; };
  box.addEventListener("pointerdown", (e) => { from = phone.matches && e.pointerType === "touch" && e.isPrimary && e.clientX > 24 && e.clientX < innerWidth - 24 ? { x: e.clientX, id: e.pointerId } : null; dx = 0; });
  box.addEventListener("pointermove", (e) => { if (from?.id !== e.pointerId) return; dx = e.clientX - from.x; put(Math.abs(dx) < 10 ? 0 : edge() ? dx / 5 : dx); });
  const end = (e) => {
    if (from?.id !== e.pointerId) return;
    const go = e.type === "pointerup" && Math.abs(dx) > 70 && !edge(), d = dx < 0 ? 1 : -1, n = box.querySelector(".compare");
    from = null;
    if (go) { move(d); play(box.querySelector(".compare"), [{ transform: `translateX(${d * 60}px)`, opacity: 0 }, {}], 260); }
    else if (n) { put(0); play(n, [{ transform: `translateX(${edge() ? dx / 5 : dx}px)` }, {}], 220); }
  };
  box.addEventListener("pointerup", end); box.addEventListener("pointercancel", end);
}

/* ---------- 装箱 ---------- */
const numCell = (value, save, label, ph) => h("input", { type: "number", inputMode: "decimal", step: "any", min: 0, value: value ?? "", placeholder: ph ?? "", ariaLabel: label, onchange: (e) => save(e.target.value) });
const cell = (t, n) => { const d = h("td", { className: "num cell" }, n); d.dataset.t = t; return d; };
function renderBox() {
  const q = query(), all = data.picks, rows = all.filter((p) => p.state === stage && (!q || (p.name + p.title).toLowerCase().includes(q)));
  picked = new Set([...picked].filter((id) => rows.some((p) => p.id === id)));
  $("stages").replaceChildren(...STAGES.map(([k, t]) => h("button", { className: k === stage ? "on" : "", onclick: () => { stage = k; picked.clear(); renderBox(); } }, `${t} ${all.filter((p) => p.state === k).length || ""}`)));
  const sel = picked.size ? [...picked] : rows.map((p) => p.id), b = data.box, i = STAGES.findIndex((s) => s[0] === stage);
  const add = (k) => rows.reduce((n, p) => n + (p[k] || 0), 0);
  const stat = (t, v, hot) => h("div", { className: hot ? "hot" : "" }, h("span", {}, t), h("b", {}, v));
  const full = rows.filter((p) => p.sold_cny != null && p.paid_cny != null);
  const stats = stage === "want" ? [stat("整箱估计赚", cny(b.profit), 1), stat("件数", b.n), stat("商品价", yen(b.jpy)), stat("总重", (b.weight / 1000).toFixed(2) + " kg"), stat("运费和加固", cny(b.ship)), stat("税", b.tax ? cny(b.tax) : "免"), stat("到手总成本", cny(b.cost))]
    : stage === "sold" ? [stat("实际赚", full.length ? cny(full.reduce((n, p) => n + p.sold_cny - p.paid_cny, 0)) : "—", 1), stat("当时估计", cny(full.reduce((n, p) => n + p.profit, 0))), stat("算进来的", `${full.length} / ${rows.length} 件`)]
      : [stat("估计赚", cny(add("profit")), 1), stat("件数", rows.length), stat("实付合计", cny(add("paid_cny")))];
  const to = (state, t) => { const ids = sel; act("/api/picks", { ids, state }, `${ids.length} 件改为${t}`, () => act("/api/picks", { ids, state: stage })); picked.clear(); };
  const next = STAGES[i + 1], prev = STAGES[i - 1], what = picked.size ? `选中的 ${picked.size} 件` : "全部";
  $("boxSum").replaceChildren(rows.length ? h("div", { className: "card sum" }, ...stats, h("div", { className: "batch" },
    stage === "want" ? h("button", { title: "从机会最好的往下拿，到要交税或运费跳档为止", onclick: fill }, "帮我配满") : null,
    stage === "want" ? h("button", { onclick: () => copy(rows.filter((p) => sel.includes(p.id))) }, "复制链接") : null,
    prev && picked.size ? h("button", { onclick: () => to(...prev) }, "退回" + prev[1]) : null,
    next ? h("button", { className: "primary", onclick: () => to(...next) }, `${what}标为${next[1]}`) : null),
    stage === "want" && b.tips?.length ? h("p", { className: "tips" }, ...b.tips.map((t) => h("span", {}, t)), h("small", {}, "这箱各走法的运费：" + b.routes.map((r) => `${r.name} ${cny(r.cny)}`).join("，"))) : null) : "");
  const put = (p, k) => (v) => act("/api/picks", { ids: [p.id], [k]: v });
  $("boxList").replaceChildren(!rows.length ? h("div", { className: "card empty" }, h("p", {}, q ? "没有符合筛选的商品。" : stage === "want" ? "箱子还是空的。在发现页把商品放进来，或者让 Kuro 先配一箱，你再删改。" : "这里还没有商品。"), !q && stage === "want" && data.feed.length ? h("button", { className: "primary", onclick: fill }, "帮我配一箱") : null) :
    h("div", { className: "card scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, h("input", { type: "checkbox", ariaLabel: "全选", checked: picked.size === rows.length, onchange: (e) => { picked = new Set(e.target.checked ? rows.map((p) => p.id) : []); renderBox(); } })), h("th"), h("th", {}, "商品"),
        h("th", { className: "num" }, "日元价"), h("th", { className: "num" }, "估重 g"), h("th", { className: "num" }, "卖价 ¥"),
        stage === "want" ? null : h("th", { className: "num" }, "实付成本 ¥"), stage === "sold" ? h("th", { className: "num" }, "实收 ¥") : null, h("th", { className: "num" }, "赚"), h("th"))),
      h("tbody", {}, ...rows.map((p) => {
        const real = p.sold_cny != null && p.paid_cny != null;
        return h("tr", { className: "item" }, h("td", {}, h("input", { type: "checkbox", ariaLabel: "选中 " + p.name, checked: picked.has(p.id), onchange: (e) => { e.target.checked ? picked.add(p.id) : picked.delete(p.id); renderBox(); } })),
          h("td", {}, pic(p.img)), h("td", { className: "what" }, link({ href: p.url, goods: p.title || p.name }, p.name), h("small", {}, `${p.site_name} · ${p.title}`)),
          cell("日元价", numCell(p.jpy, put(p, "jpy"), "日元价")), cell("估重 g", numCell(p.weight_g, put(p, "weight_g"), "估重")), cell("卖价 ¥", numCell(p.sell, put(p, "sell"), "卖价")),
          stage === "want" ? null : cell("实付 ¥", numCell(p.paid_cny, put(p, "paid_cny"), "实付成本", "估 " + p.cost)),
          stage === "sold" ? cell("实收 ¥", numCell(p.sold_cny, put(p, "sold_cny"), "实收", "填实收")) : null,
          h("td", { className: "num won" }, h("b", {}, cny(real ? p.sold_cny - p.paid_cny : p.profit)), h("small", {}, real ? "实际" : "估计")),
          h("td", {}, h("button", { className: "quiet", onclick: () => { if (stage === "want" || confirm(`从记录里删除「${p.name}」？删除后不能恢复。`)) act("/api/unpick", { ids: [p.id] }, stage === "want" ? "拿出箱子了" : "删除了", stage === "want" ? () => act("/api/pick", { url: p.url }) : null); } }, stage === "want" ? "拿出" : "删除")));
      })))));
}
async function fill() {
  try {
    const r = await api("/api/fill", {});
    await load();
    toast(`放进了 ${r.urls.length} 件，卖价按稳妥的填。下单前逐件看图`, () => act("/api/unpick", { urls: r.urls }));
  } catch (e) { toast(e.message); }
}
async function copy(rows) {
  const text = rows.map((p) => `${p.name}\t${p.jpy} 日元\t${p.url}`).join("\n");
  try { await navigator.clipboard.writeText(text); toast(`复制了 ${rows.length} 条链接`); } catch { toast("浏览器不让复制，请逐个点开"); }
}

/* ---------- 找货范围 ---------- */
const often = (n) => (n < 24 ? `${n} 小时` : n < 30 ? "每天" : n < 48 ? "一天半" : "三天");
const opened = new Set(); // 手机上点开看详情的行
const fold = (id) => ({ onclick: (e) => { if (!phone.matches || e.target.closest("a")) return; opened.has(id) ? opened.delete(id) : opened.add(id); e.currentTarget.parentNode.classList.toggle("open"); } });
const line = (id, on) => "line" + (on ? "" : " off") + (opened.has(id) ? " open" : "");
$("rangeTabs").onclick = (e) => { const b = e.target.closest("button"); if (b) rangePart(b.dataset.part); };
function rangePart(k) {
  document.querySelector("[data-page=range]").dataset.show = k;
  for (const b of $("rangeTabs").children) b.classList.toggle("on", b.dataset.part === k);
}
rangePart("peer");
function renderPeers() {
  const on = data.peers.filter((p) => p.enabled), wait = on.filter((p) => !p.runs && p.auto).length, l = data.peers.filter((p) => p.runs || !p.auto && p.enabled);
  $("peerN").textContent = `看着 ${on.length - wait} 家${wait ? `，还有 ${wait} 家排队等着看` : ""}`;
  $("peers").replaceChildren(...l.map((p) => h("tr", { className: line("p" + p.id, p.enabled) },
    h("td", {}, h("input", { type: "checkbox", checked: !!p.enabled, ariaLabel: "看 " + (p.name || p.id), onchange: (e) => act("/api/peer", { id: p.id, enabled: e.target.checked }) })),
    h("td", { className: "what", ...fold("p" + p.id) }, link({ href: "https://www.goofish.com/personal?userId=" + p.id }, p.name || "还没看过"), p.note ? h("small", {}, p.note) : null),
    cell("在售", p.runs ? p.live_n : "—"), cell("已售出", p.runs ? p.sold_n : "—"), cell("新卖出", p.runs > 1 ? h("b", {}, p.fresh) : "—"),
    h("td", { className: "sold" }, ...p.top.map((t) => h("small", {}, h("b", {}, cny(t.cny)), " " + clean(t.title)))), cell("上次看", p.last_run ? ago(p.last_run) : "排队中"),
    h("td", {}, h("button", { className: "quiet", onclick: () => act("/api/peer/delete", { id: p.id }, "不再看这家", () => act("/api/peer", { id: p.id, enabled: true })) }, "不看了")))));
}
$("peerForm").onsubmit = async (e) => { e.preventDefault(); if (await act("/api/peer", Object.fromEntries(new FormData(e.target)), "加好了，下一轮就去看")) e.target.reset(); };
const wide = (t, n) => { const d = h("td", { className: "wide" }, n); d.dataset.t = t; return d; };
function renderRange() {
  renderPeers();
  const q = query(), l = data.seeds.filter((s) => !q || (s.label + s.keywords + s.alias).toLowerCase().includes(q));
  const box = (s, k, label) => h("input", { value: s[k], ariaLabel: label, onchange: (e) => act("/api/seed", { id: s.id, [k]: e.target.value }, "已保存", () => act("/api/seed", { id: s.id, [k]: s[k] })) });
  $("rangeN").textContent = `开着 ${data.seeds.filter((s) => s.enabled).length} 个`;
  $("seeds").replaceChildren(...l.map((s) => h("tr", { className: line("s" + s.id, s.enabled) },
    h("td", {}, h("input", { type: "checkbox", checked: !!s.enabled, ariaLabel: "搜索 " + s.label, onchange: (e) => act("/api/seed", { id: s.id, enabled: e.target.checked }) })),
    h("td", { className: "what", ...fold("s" + s.id) }, s.label, s.kind ? h("small", {}, s.note) : s.heat >= 3 ? h("small", {}, "同行卖得多") : null), wide("日文搜索词", box(s, "keywords", "日文搜索词")), wide("必须有的名字", box(s, "alias", "必须有的名字")), cell("有利润的", s.found || "—"), cell("多久搜", s.enabled ? often(s.hours) : "停了"), cell("上次搜", s.last_run ? ago(s.last_run) : "还没搜"),
    h("td", {}, h("button", { className: "quiet", onclick: () => act("/api/seed/delete", { id: s.id }, "删除了", () => act("/api/seed", { label: s.label, keywords: s.keywords, alias: s.alias })) }, "删除")))));
}
$("seedForm").onsubmit = async (e) => { e.preventDefault(); if (await act("/api/seed", Object.fromEntries(new FormData(e.target)), "加好了，下一轮先搜它")) e.target.reset(); };

/* ---------- 设置 ---------- */
function renderSet() {
  $("sites").replaceChildren(...[["meruki", "挖煤姬"], ["xianyu", "闲鱼"]].map(([k, t]) => {
    const s = data.sites[k];
    return h("div", { className: "siteline" }, t, h("span", { className: !s ? "" : s.status === "ok" ? "ok" : "bad" }, !s ? "还没查过" : (s.status === "ok" ? "正常" : s.status === "login" ? "需要登录" : "需要验证") + " · " + ago(s.at)));
  }));
  if (!dirty.has("ruleForm")) for (const el of $("ruleForm").elements) if (el.name) el.type === "checkbox" ? (el.checked = !!data.rules[el.name]) : (el.value = el.name === "min_margin" ? Math.round(data.rules.min_margin * 100) : data.rules[el.name]);
  $("autoHint").textContent = data.state.next ? `下一轮 ${clock(data.state.next)}。` : data.rules.on ? "处理完登录或验证，点「现在找一轮」就会恢复自动。" : "自动找货关着。";
  $("startup").checked = data.startup; $("aiRow").hidden = !data.ai.can; $("ai").checked = data.ai.on;
  $("site").replaceChildren(data.url ? link({ href: data.url }, data.url.replace("https://", "")) : "现在只能在这台电脑上打开，不用密码。想在手机上看，照项目说明里的「公网访问」配置一次。");
  $("pwForm").hidden = $("pwHint").hidden = !data.url;
  $("logout").hidden = !data.public; $("quit").hidden = data.public;
  if (!dirty.has("feeForm")) $("fees").replaceChildren(...data.fees.map((f) => h("label", {}, h("span", {}, f.label), f.options ? h("select", { name: f.key }, ...f.options.map((t, i) => h("option", { value: i, selected: i === f.value }, t))) : h("input", { name: f.key, type: "number", step: "any", min: 0, value: f.value, required: true }), h("small", { className: "hint" }, f.note))));
}
for (const id of ["feeForm", "ruleForm"]) $(id).oninput = (e) => { if (e.target.name) dirty.add(id); };
$("feeForm").onsubmit = (e) => { e.preventDefault(); dirty.delete("feeForm"); act("/api/fees", Object.fromEntries(new FormData(e.target)), "费用保存了，利润已重算"); };
$("ruleForm").onsubmit = (e) => { e.preventDefault(); dirty.delete("ruleForm"); const d = Object.fromEntries(new FormData(e.target)); act("/api/rules", { ...d, on: d.on ? 1 : 0, min_margin: d.min_margin / 100 }, "已保存"); };
$("ai").onchange = (e) => act("/api/ai", { on: e.target.checked }, e.target.checked ? "下一轮开始核对" : "不再核对");
$("startup").onchange = (e) => act("/api/startup", { on: e.target.checked }, e.target.checked ? "开机后会自动启动" : "不再开机启动");
$("openLogin").onclick = () => act("/api/open-login", {}, "正在电脑上打开");
$("pwForm").onsubmit = async (e) => { e.preventDefault(); if (await act("/api/password", { password: e.target.password.value }, "密码改好了")) e.target.reset(); };
$("logout").onclick = async () => { await api("/api/logout", {}).catch(() => {}); location.reload(); };
$("quit").onclick = async () => { if (confirm("退出后不再自动找货，网站只能看上次的结果。确定退出？")) { await api("/api/quit", {}).catch(() => {}); say("Kuro 已退出，双击桌面的 Kuro 图标再打开。"); } };

/* ---------- 第一次用 ---------- */
function renderStart() {
  const on = !data.setup.ready && !data.public;
  document.body.classList.toggle("first", on); $("start").hidden = !on;
  if (!on) return false;
  const ego = data.setup.ego;
  $("egoState").textContent = ego ? "已装好" : "还没找到，装好后这里会自己变"; $("egoState").className = ego ? "ok" : "";
  $("s1").classList.toggle("done", ego); $("s1").querySelector("a").hidden = ego;
  for (const id of ["findProfiles", "startLogin", "startGo"]) $(id).disabled = !ego;
  if (data.state.level === "error") say(data.state.message, "error"); else say(ego ? "ego lite 装好了，登录完就能开工。" : "先装 ego lite，我要借它看网页。");
  return true;
}
$("findProfiles").onclick = async (e) => {
  e.target.disabled = true; e.target.textContent = "正在读取…";
  try {
    const r = await api("/api/profiles");
    $("profile").replaceChildren(...r.profiles.map((p) => h("option", { value: p.id, selected: r.now ? p.id === r.now : p.default }, p.name + (p.default ? "（默认）" : ""))));
    await act("/api/profile", { id: $("profile").value }, "读到了，选好就行");
  } catch (x) { toast(x.message); }
  e.target.disabled = false; e.target.textContent = "重新读取";
};
$("profile").onchange = (e) => act("/api/profile", { id: e.target.value }, "选好了");
$("startLogin").onclick = () => act("/api/open-login", {}, "正在打开 ego lite");
$("startGo").onclick = async () => { if (await act("/api/ready", {})) act("/api/check", {}, "开始找第一轮"); };

/* ---------- 总渲染与导航 ---------- */
function render() {
  if (!data) return;
  const s = data.state, a = document.activeElement, typing = a?.matches?.("td input:not([type=checkbox])"); // 正在表格里填数时不重画
  $("check").disabled = s.running; $("check").textContent = s.running ? "正在找…" : "现在找一轮";
  $("bar").hidden = !s.running || !s.total; $("bar").firstElementChild.style.width = (s.total ? (s.done / s.total) * 100 : 0) + "%";
  $("nFind").textContent = data.feed.length || ""; $("nBox").textContent = data.box.n || "";
  $("nSet").textContent = Object.values(data.sites).some((x) => x.status !== "ok") ? "!" : "";
  document.title = (data.feed.length ? `(${data.feed.length}) ` : "") + "AI 闲鱼猎手 · Kuro";
  kuro();
  if (renderStart() || typing) return;
  ({ find: renderFind, box: renderBox, range: renderRange, set: renderSet })[view]();
}
function go(v) {
  const same = view === v && go.at === v;
  view = VIEWS.includes(v) ? v : "find"; document.body.dataset.view = view;
  if (location.hash.slice(1) !== view) history.replaceState(null, "", "#" + view);
  for (const b of $("nav").querySelectorAll("button")) { b.classList.toggle("on", b.dataset.view === view); b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false"); }
  for (const p of document.querySelectorAll("[data-page]")) p.hidden = p.dataset.page !== view;
  document.activeElement?.blur?.();
  render(); slide();
  if (go.at && go.at !== view) play(document.querySelector(`[data-page=${view}]`), [{ opacity: 0, transform: "translateY(8px)" }, {}], 260);
  if (phone.matches && go.at) scrollTo({ top: 0, behavior: same && !calm.matches ? "smooth" : "auto" });
  go.at = view;
}
function slide() { // 导航底色滑到当前这一项
  const b = $("nav").querySelector(".on"), i = $("pill");
  Object.assign(i.style, { width: b.offsetWidth + "px", height: b.offsetHeight + "px", transform: `translate(${b.offsetLeft}px,${b.offsetTop}px)` });
}
addEventListener("resize", slide);
document.fonts?.ready.then(slide);
$("nav").onclick = (e) => { const b = e.target.closest("button"); if (b) go(b.dataset.view); };
$("asList").onclick = () => { asList(!document.querySelector(".split").classList.contains("list")); renderFind(); };
$("check").onclick = () => act("/api/check", {});
$("sort").onchange = () => { cur = null; use = {}; renderFind.at = 0; localStorage.order = $("sort").value; renderFind(); };
$("q").oninput = render;
$("q").onkeydown = (e) => { if (e.key === "Escape") { $("q").value = ""; render(); } if (e.key === "Escape" || e.key === "Enter") $("q").blur(); };
$("toast").lastElementChild.onclick = doUndo;
addEventListener("keydown", (e) => {
  if (e.isComposing || e.altKey || !data) return;
  const typing = e.target.matches("input:not([type=checkbox]),select");
  if ((e.ctrlKey || e.metaKey) && e.key === "z" && !typing) { e.preventDefault(); return doUndo(); }
  if (typing || e.ctrlKey || e.metaKey) return;
  const k = e.key.toLowerCase();
  if (k === "/") { e.preventDefault(); return $("q").focus(); }
  if (VIEWS[k - 1]) return go(VIEWS[k - 1]);
  if (k === "z") return doUndo();
  if (view !== "find") return;
  const f = { j: () => move(1), arrowdown: () => move(1), k: () => move(-1), arrowup: () => move(-1), x: () => hide(now()), b: () => take(now()), n: () => now() && notSame(now(), pair(now()).xy.id), o: () => open2("jp"), p: () => open2("xy") }[k];
  if (f && !(e.repeat && "xbopn".includes(k))) { e.preventDefault(); f(); }
});
const open2 = (k) => { const x = now(); if (x) window.open(pair(x)[k].url, "_blank", "noopener,noreferrer"); };
addEventListener("hashchange", () => go(location.hash.slice(1)));
$("sort").value = localStorage.order || "score"; if (!$("sort").value) $("sort").value = "score";
(async function loop() {
  if (!document.hidden || !data) await load();
  setTimeout(loop, data?.state.running ? 2500 : 8000);
})();
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
go(location.hash.slice(1));
