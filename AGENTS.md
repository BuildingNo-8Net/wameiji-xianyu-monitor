# 给 agent 的说明

Kuro 是一个跑在 Windows 上的自动选品工具：每天去挖煤姬找日版 CD、去闲鱼比同版价格，把有利润的摆出来。它自己按时运行，不需要 agent；agent 的用处是帮用户安装、配置、查结果和排错。

## 帮用户装到新电脑

1. 装 Kuro：运行 `Kuro-Setup-*.exe`（静默安装加 `/VERYSILENT`），默认装在 `%LOCALAPPDATA%\Programs\Kuro`。从源码运行则需要 Python 3.11 以上，没有别的依赖。
2. 在安装目录运行 `.\kuro.cmd doctor`，照输出里的 `todo` 一步步做，做完再运行一次，直到 `ok` 为 `true`。
3. ego lite 要用户自己安装并走完首次引导：https://lite.ego.app
4. `.\kuro.cmd profiles` 看有几个账号空间。多于一个就问用户用哪个，再运行 `.\kuro.cmd profile 编号`。
5. `.\kuro.cmd login` 打开登录页，**请用户自己登录**挖煤姬和闲鱼，等用户说好了再继续。
6. `.\kuro.cmd ready`，再 `.\kuro.cmd run --wait` 找第一轮，要十来分钟。

用户有旧电脑的备份时，在第 2 步之前先 `.\kuro.cmd stop`，再 `.\kuro.cmd restore 备份文件`。

## 命令

`.\kuro.cmd` 不带参数会列出全部命令，输出都是 JSON。常用：`status`、`list 10`、`run`、`add 名称 日文搜索词 别名`、`backup 文件`。

## 不能做的事

- 不替用户输入密码，不读取、不导出 ego lite 里的登录信息。
- 出现滑块或安全验证时停下，请用户处理。不绕过、不伪装浏览器、不加快搜索频率（闲鱼每轮最多 20 次是有意限制的）。
- 不下单、不付款、不联系卖家、不发布商品。
- `app/data/` 里是用户的记录和密码指纹，不上传、不提交、不贴到聊天里。
- 利润是按估算的运费和手续费算的，向用户转述时要说明是估算。

## 改代码

- 只用标准库；`app/server.py` 是页面接口和定时，`discover.py` 是配对和比价，`collect.mjs` 是在 ego lite 里读网页，`web/` 是页面。
- 改完在 `app` 里运行 `python -m unittest test_core test_server`。
- 改了 `web/` 刷新就生效；改了 `.py` 要 `kuro stop` 再 `kuro start`。正在找货时别重启。
- 打安装包：`python packaging/build.py`。
