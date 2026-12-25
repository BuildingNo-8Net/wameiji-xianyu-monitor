const HOME = "http://127.0.0.1:8791";
let down = 0; // 刚发现电脑没连上时，半分钟内直接用云端那份，不再每次干等

export default {
  async fetch(req, env) {
    const u = new URL(req.url);
    if (u.pathname === "/api/export") return Response.json({ error: "not found" }, { status: 404 }); // 只给下面的定时同步用
    const read = req.method === "GET" || req.method === "HEAD";
    if (!read || Date.now() > down) {
      const headers = new Headers(req.headers);
      headers.set("X-Client-IP", req.headers.get("CF-Connecting-IP") || "?"); // 家里那端按它限制猜密码次数
      try {
        const r = await env.HOME.fetch(`${HOME}${u.pathname}${u.search}`, { method: req.method, headers, body: read ? undefined : await req.arrayBuffer(), redirect: "manual", signal: AbortSignal.timeout(read ? 10000 : 20000) });
        if (r.status < 500) { down = 0; return r; }
      } catch (e) { console.log("home unreachable", String(e)); }
      down = Date.now() + 30000;
    }
    return offline(req, env, u);
  },

  // 每 5 分钟从家里取一份最新结果，电脑关了就用它。家里没开就保留上一份。
  async scheduled(_, env) {
    const old = await env.COPY.getWithMetadata("state", "json");
    const r = await env.HOME.fetch(`${HOME}/api/export?web=${old.metadata?.web || ""}`, { headers: { "X-Kuro-Sync": env.SYNC }, signal: AbortSignal.timeout(20000) });
    if (!r.ok) return console.log("sync skipped", r.status);
    const { files, web, ...copy } = await r.json(), v = await sha(JSON.stringify(copy));
    if (files) await env.COPY.put("files", JSON.stringify(files));
    if (files || v !== old.metadata?.v) await env.COPY.put("state", JSON.stringify(copy), { metadata: { v, web } });
  },
};

const sha = async (s) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("");
const OPEN = ["/style.css", "/kuro.webp", "/kuro-chibi.webp", "/icon.png"]; // 不含任何数据
const SAFE = { "Cache-Control": "no-store", "X-Robots-Tag": "noindex", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" };

// 电脑没连上：登录过的设备可以看上次的结果，不能改；没登录的看不到任何数据。
async function offline(req, env, u) {
  const file = async (name) => {
    const f = (await env.COPY.get("files", { type: "json", cacheTtl: 300 }))?.[name];
    return f ? new Response(Uint8Array.from(atob(f[1]), (c) => c.charCodeAt(0)), { headers: { ...SAFE, "Content-Type": f[0] } }) : new Response("", { status: 503, headers: SAFE });
  };
  const no = (error, status = 503) => Response.json({ error }, { status, headers: SAFE });
  if (req.method !== "GET") return no("家里的电脑没连上，现在只能看，不能改");
  if (OPEN.includes(u.pathname)) return file(u.pathname);
  const copy = await env.COPY.getWithMetadata("state", "json");
  const token = (req.headers.get("Cookie") || "").match(/(?:^|;\s*)kuro=([\w-]+)/)?.[1];
  const ok = copy.value && token && (copy.value.sessions[await sha(token)] || 0) > Date.now() / 1000;
  if (u.pathname === "/") return ok ? file("/index.html") : new Response(OFFLINE, { status: 503, headers: { ...SAFE, "Content-Type": "text/html; charset=utf-8" } });
  if (!ok) return no("家里的电脑没连上，Kuro 可能没开");
  if (u.pathname === "/app.js") return file("/app.js");
  if (u.pathname !== "/api/state") return no("not found", 404);
  const v = "off" + copy.metadata.v, s = copy.value.state;
  if (u.searchParams.get("v") === v) return Response.json({ same: true }, { headers: SAFE });
  const at = s.state.finished ? new Date(s.state.finished).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
  s.state = { ...s.state, running: false, next: null, level: "error", message: `家里的电脑没开，这是 ${at} 找到的结果，只能看，不能改。` };
  return Response.json({ v, ...s }, { headers: SAFE });
}
const OFFLINE = `<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Kuro 没开</title>
<style>body{margin:0;min-height:100vh;display:grid;place-content:center;justify-items:center;gap:14px;padding:24px;text-align:center;color:#17213f;font:16px/1.7 "Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;background:linear-gradient(135deg,#eaf3ff,#fff3f7)}img{width:220px}h1{font-size:24px;margin:0}p{margin:0;color:#5f6d94;max-width:26em}button{font:inherit;font-weight:700;color:#fff;border:0;border-radius:14px;padding:11px 24px;background:linear-gradient(135deg,#4a86ea,#c04a6a)}</style>
<img src="/offline.webp" alt=""><h1>家里的电脑没连上</h1><p>在最近 30 天登录过的手机或电脑上，可以直接看上次的结果。要在这台设备上登录，先打开电脑，双击桌面的 Kuro 图标，等半分钟再刷新。</p><button onclick="location.reload()">刷新</button></html>`;
