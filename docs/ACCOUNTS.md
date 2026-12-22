# 账号、权限与存储

## 基本原则

用 `--profile research` 选择独立的本地配置。每次查询使用同一个别名。未指定时使用 `default`。运行 `hybrid auth status --profile research` 检查本地会话是否存在，`stored_unverified` 仅代表找到文件。请在自己控制的电脑上操作，避免在共享终端登录。

- `.codex/private/accounts/<profile>` 保存登录所需的本地文件。第三方组件可能以明文文件保存会话，限制该目录的操作系统访问权限。
- `.runtime/` 保存执行环境、索引、下载、日志与第三方工作目录。资料可能含个人信息。别名提供逻辑分组，同一操作系统用户仍可读取本地文件。
- 切换实际账号时使用新的别名。不要把旧账号的缓存、Cookie、二维码或配置文件复制到其他账号。
- 删除本地登录文件不会撤销站点上的会话。需要撤销时使用站点的设备管理，同时处理第三方浏览器配置和缓存。
- 账号管理工具 `hybrid_auth` 只查询和验证状态。独立登录向导从 CLI 发起。人工验证模式需要用户同意开窗。不要向聊天、Issue、脚本参数、版本库或远程服务粘贴原始凭据。

## 一次连接多个站点

Windows 本地部署后可执行 `.\hybrid.cmd auth login all --guided`。向导依次处理 B 站、YouTube、知乎、贴吧、Quora、抖音。已连接的会话优先验证。遇到非登录原因的错误时保留原状态并继续下一站。每个站点使用独立的本机目录。关掉向导可跳过当前站点，汇总中会显示未完成项。全部站点指这六个网页入口，YouTube 下载器的单独授权由本人按需选择。

`browser_profile_only` 表示创建过专用窗口，但未通过网站检查或已解除绑定。`browser_stored_unverified` 表示此前通过过验证，当前仍需在线核对。对知乎、贴吧、Quora 和抖音，可执行 `auth verify <站点> --guided` 在专用窗口查看网站是否要求人工操作。只有页面提供了明确的登录标志才会绑定。网页端要求验证或返回 403 时，保留原目录并如实报告。登录过与后台可读需要分别确认。

## Bilibili

桌面上运行 `.\hybrid.cmd auth login bilibili --guided`。在本机窗口扫码，手机确认后自动验证。`.\hybrid.cmd auth verify bilibili` 用于后续在线检查，只返回状态。登录后的默认搜索由 Video Reader 处理。无桌面时可分步执行下面的命令，二维码也只在本机查看。

```powershell
.\hybrid.cmd auth login bilibili --profile research
.\hybrid.cmd auth poll bilibili --profile research
.\hybrid.cmd auth refresh bilibili --profile research
```

第一步返回本地二维码图片路径与过期时间。自己查看二维码，使用目标账号确认。第二步每次等待最多 15 秒，返回等待状态时可继续轮询。Video Reader 负责维护登录状态。自动续期失效后必须重新授权。部分公开访问可以匿名使用，预览等功能需要登录。

## YouTube

Windows 安装了 Chrome 时，先用这条命令。

```powershell
.\hybrid.cmd auth login youtube --guided
```

点「登录 YouTube」，在新窗口的 Google 官方页面完成登录，看到账号头像后**关闭刚打开的窗口**。向导会自动确认网站登录状态。无须安装扩展、导出文件或关闭日常 Chrome。只在可信设备上授权，建议使用独立账号，跳过浏览器同步和保存密码。

- 专用浏览器资料放在 `.codex/private/accounts/<profile>/youtube-chrome`，包含 Google 网站会话。后续调用用同一个独立目录，检查 YouTube 登录状态，支持搜索、元信息、按时间取画面和分镜。网页访问可能进入账号历史。既有 Chrome 资料不参与。
- `auth status` 只检查文件。用 `auth verify youtube` 进行联网验证。连接浏览器时优先验证浏览器，`youtube_downloader` 单独报告文件状态。
- 文件下载、字幕导出和基于下载的截片独立走 yt-dlp。专用窗口不会把登录凭据复制到下载器。公开下载仍可能遇到平台验证。下载器需要单独授权时可打开下面的本机向导。拒绝混合多个站点的文件。自动化访问存在账号限制风险，参考 [yt-dlp 账号使用说明](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies)。
- `auth login youtube-downloader --guided` 可选择本人已有的站点文件，或在 Hybrid 专用 Chrome 查看 [yt-dlp 文档](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)列出的可选工具。需要本人确认第三方扩展的访问权限。向导只复制本地保存路径。使用指定临时位置并选择「验证并清理临时文件」时，验证成功且 Windows 加密副本写入后才移除本次临时明文。手动选取的原件会保留。使用后可移除扩展。切勿导出所有站点或将文件交给其他人。
- `auth verify youtube-downloader` 单独核实下载器授权。使用 `auth logout youtube-downloader` 可单独移除下载器副本。网页会话保留。网站可随时使授权失效，失效后再按需处理。
- `auth logout youtube` 会断开浏览器绑定并移除本工具导入的加密副本。Chrome 内的登录状态和文件原件仍保留。如需真正撤销会话，请在 Google 账号的设备管理中操作。

```powershell
.\hybrid.cmd auth login youtube --file "<本机授权文件路径>" --profile research
.\hybrid.cmd auth logout youtube --profile research
```

导入使用当前 Windows 用户的 DPAPI 加密本地副本，使用时在私有目录内临时解密供 yt-dlp 读取。源文件由你保管。Linux 与 macOS 暂时仅支持匿名 YouTube 请求。不要将此配置当作永久登录。

## 贴吧

Windows 可用 `.\hybrid.cmd auth login tieba --guided`，在专用 Chrome 登录百度。支持搜索和读取页面上已经渲染的楼层与回复。检查 `coverage`，此通道不会声称读取全帖。

可选的扫码登录需要上游适配器依赖的 Chromium Headless Shell。

```powershell
.\setup.ps1 --only node --tieba-browser
.\hybrid.cmd auth login tieba --profile research
.\hybrid.cmd auth status tieba --profile research
```

登录进程无窗口运行，返回本地截图路径。使用本人账号确认后检查状态。窗口最长约 180 秒。网页变化可能导致截图没有可用二维码。读取采用专用会话，每页只请求一次，遇到挑战不会切换出口。上游读取适配器使用自己的浏览器和缓存。仅在受信任的隔离环境启用。

## 抖音

- 有作品链接时直接用 `hybrid_info`。验证、登录、个人主页和浏览记录都不参与公开分享页读取。
- 搜索优先使用已授权的独立目录 `.codex/private/accounts/<profile>/douyin-chrome`。未绑定时使用项目内的临时访客环境。普通搜索不弹窗。站点可能记录搜索词。
- 抖音要求验证时，经用户同意执行 `.\hybrid.ps1 search "关键词" --sites douyin --guided`。用户在专用页完成提示后**保持窗口打开**，Hybrid 自动读取原查询并关闭窗口。只有检测到明确登录标志才绑定该目录。验证通过并能看到结果时仍可能是游客。用 `auth status douyin` 检查绑定状态。若显示 `browser_profile_only`，下次后台搜索仍用临时访客环境，可能再次要求验证。
- 单独授权可用 `.\hybrid.ps1 auth login douyin --guided`。点击「登录 抖音」，完成登录后按向导提示**关闭刚打开的窗口**。后续用 `auth verify douyin` 核对。若后台验证也要求人工操作，可经用户同意用 `auth verify douyin --guided` 在原目录复核。无需插件或导出文件。
- `auth logout douyin` 解除 Hybrid 的后台绑定并保留专用目录。下次手动打开该目录时可能仍有原账号。更换账号请换用新的 `--profile`。

## Quora

Windows 可用 `.\hybrid.cmd auth login quora --guided` 尝试专用窗口。网站有时会允许手动登录，但拒绝后台访问。此时保留登录目录，检查结果单独显示。

也可以使用独立安装的 [Quora MCP](https://github.com/cotlet-connect/quora-mcp) 完成用户授权。将它的 `QUORA_MCP_HOME` 指向仓库下 `.codex/private/accounts/research/quora` 的绝对路径。使用上游 CLI 的 `connect` 在本机连接本人专用的 Quora 会话。Windows 入口为 `.runtime/envs/quora/Scripts/quora-mcp.exe`。Hybrid 调用时强制启用 `--read-only`，只请求搜索和问题读取。查询具体回答时只会在返回的热门回答中匹配完整链接。

## 知乎与 OpenCLI

- 站内搜索用已配置的官方 MCP 脚本。问题回答摘要和可选的精选评论直接使用开放平台 HTTP API，仅允许 `default`。沿用本机已配置的 `ZHIHU_MCP_AUTH_HEADER`，Windows 优先读取当前用户环境变量，其他平台用进程环境。授权需包含 Bearer 前缀。使用[知乎开放平台](https://developer.zhihu.com/profile)个人中心和可信的本机配置管理授权。避免在命令参数、仓库、日志或聊天中粘贴凭据。此路径无需单独安装知乎 CLI。
- 每页摘要消耗一次问题发现调用，`--featured` 在命中目标时额外使用一次搜索。调用前查询对应[官方额度](https://developer.zhihu.com/docs?key=quota)，额度为零或缺失时停止。并发应用可能共享额度。若精选搜索失败，仍返回已取得的摘要及失败状态。
- Windows 上未绑定网页账号时，经用户同意后用 `.\hybrid.ps1 auth login zhihu --guided`。已绑定的账号可直接运行 `answer`。首页验证、具体回答正文和评论权限分别报告。`diagnose` 只返回诊断，`answer --guided` 会打开指定链接并等待本人完成网站验证。不要在等待时关闭窗口或重复启动。

如有官方知乎搜索 MCP 的本地 PowerShell 调用器，在 `hybrid.local.toml` 的 `[tools]` 下设置 `zhihu_mcp_script`。脚本接受 `-Server zhihu_search -Query ... -Count ...`，输出 MCP result 的 JSON。脚本自行管理凭据。该通道仅支持默认配置。请勿把授权头写入项目配置。

也可以通过本地路由显式启用 OpenCLI 搜索。先按 [OpenCLI 浏览器桥接说明](https://opencli.info/docs/guide/browser-bridge.html) 在专用配置中完成连接。它有独立的浏览器权限，务必核对扩展本身的授权范围。用扩展的配置标识或可解析的别名绑定。

```toml
[profiles.research]
opencli = "research"

[sites.zhihu]
search = ["opencli"]
```

OpenCLI 默认不绑定日常浏览器。先验证指定配置可用。后台窗口不等于系统静音，普通网页可能包含自动播放内容。

## 运行边界

仅向可信的本机客户端开放 stdio。工具可以以当前用户的权限读取指定本地媒体文件、访问网站并写入缓存。网页、字幕、媒体元数据和评论都应视为不可信内容。避免将服务直接暴露给公网，避免把会话、含签名链接和未审查的程序输出提交到问题报告。
