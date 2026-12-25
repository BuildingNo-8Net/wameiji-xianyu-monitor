# 公网访问（可选）

用自己的 Cloudflare 账号，得到一个带密码的 `https://你的名字.pages.dev`。电脑关了也能看上次的结果，只是不能改。

这部分比安装麻烦，可以把这一页交给 agent 做，登录 Cloudflare 那一步由你来。要用到 Cloudflare 的 Workers、Pages、KV、Tunnel 和 Workers VPC；用量和收费以你账号里显示的为准。

**密码一定要长。** 网址是公开的，任何人都能打开登录页。建议 12 位以上，不要用生日或纯数字。

## 步骤

安装包里没有 `cloud` 文件夹，先下载本仓库的源码。下面的「Kuro 目录」指装好的 Kuro，默认是 `%LOCALAPPDATA%\Programs\Kuro`。

1. 装 [Node.js](https://nodejs.org/)，然后安装并登录 wrangler：

   ```powershell
   npm install -g wrangler
   wrangler login
   ```

2. 在源码的 `cloud` 里，把两个 `wrangler.example.jsonc` 各复制一份，改名 `wrangler.jsonc`。

3. 建隧道，记下输出的隧道 ID：

   ```powershell
   wrangler tunnel create kuro
   ```

4. 让 Worker 能经隧道找到这台电脑，记下输出的服务 ID：

   ```powershell
   wrangler vpc service create kuro-home --type http --tunnel-id 隧道ID --ipv4 127.0.0.1 --http-port 8791
   ```

5. 建一个存结果的地方，记下输出的 ID：

   ```powershell
   wrangler kv namespace create kuro-copy
   ```

6. 把第 4、5 步的 ID 填进 `cloud/gate/wrangler.jsonc`，在 `cloud/site/wrangler.jsonc` 里填你想要的网址名字。

7. 在 Kuro 目录的 `app\data` 里建两个文本文件：`tunnel.txt` 写隧道 ID；`sync.txt` 写一串 40 位以上的随机字符。

8. 部署。`wrangler secret put` 会问你要值，粘贴 `sync.txt` 里那一串：

   ```powershell
   cd cloud\gate
   wrangler deploy
   wrangler secret put SYNC
   cd ..\site
   wrangler pages project create 你的名字 --production-branch main
   wrangler pages deploy --branch main
   ```

9. 在 Kuro 目录设密码和网址，然后重启：

   ```powershell
   .\kuro.cmd password
   .\kuro.cmd url https://你的名字.pages.dev
   .\kuro.cmd stop
   .\kuro.cmd start
   ```

等半分钟打开网址，应该看到登录页。

## 说明

- 每 5 分钟往云端存一份结果。存的是找货结果、箱子、设置和登录设备的指纹，不含密码，也不含挖煤姬和闲鱼的登录信息。
- 电脑关着时，只有 30 天内登录过的设备能看。
- 猜错密码会限速：同一来源 15 分钟 5 次，全站每小时 40 次。
- 不想用了：删掉 `tunnel.txt` 并重启 Kuro，再到 Cloudflare 后台删除对应的 Pages、Worker、KV 和隧道。
