# 账号、权限与存储

## 基本原则

用 `--profile research` 选择独立的本地配置。每次查询使用同一个别名。未指定时使用 `default`。运行 `hybrid auth status --profile research` 检查本地会话是否存在，`stored_unverified` 仅代表找到文件。请在自己控制的电脑上操作，避免在共享终端登录。

- `.codex/private/accounts/<profile>` 保存登录所需的本地文件。第三方组件可能以明文文件保存会话，限制该目录的操作系统访问权限。
- `.runtime/` 保存执行环境、索引、下载、日志与第三方工作目录。资料可能含个人信息。别名提供逻辑分组，同一操作系统用户仍可读取本地文件。
- 切换实际账号时使用新的别名。不要把旧账号的缓存、Cookie、二维码或配置文件复制到其他账号。
- 删除本地登录文件不会撤销站点上的会话。需要撤销时使用站点的设备管理，同时处理第三方浏览器配置和缓存。
- MCP 对外只提供授权状态查询。登录从 CLI 发起。不要向聊天、Issue、脚本参数、版本库或远程服务粘贴原始凭据。

## Bilibili

```powershell
.\hybrid.cmd auth login bilibili --profile research
.\hybrid.cmd auth poll bilibili --profile research
.\hybrid.cmd auth refresh bilibili --profile research
```

第一步返回本地二维码图片路径与过期时间。自己查看二维码，使用目标账号确认。第二步每次等待最多 15 秒，返回等待状态时可继续轮询。Video Reader 负责维护登录状态。自动续期失效后必须重新授权。部分公开访问可以匿名使用，预览等功能需要登录。

## YouTube

Windows 可从自己提供的短期 Netscape 格式文件导入域名属于 YouTube 的记录。当前版本不自动读取浏览器的账号数据库。登录后也可能遇到验证、地区或可用格式限制。

```powershell
.\hybrid.cmd auth login youtube --file "<本机授权文件路径>" --profile research
.\hybrid.cmd auth logout youtube --profile research
```

导入使用当前 Windows 用户的 DPAPI 加密本地副本，使用时在私有目录内临时解密供 yt-dlp 读取。源文件由你保管。Linux 与 macOS 暂时仅支持匿名 YouTube 请求。不要将此配置当作永久登录。

## 贴吧

可选的扫码登录需要上游适配器依赖的 Chromium Headless Shell。

```powershell
.\setup.ps1 --only node --tieba-browser
.\hybrid.cmd auth login tieba --profile research
.\hybrid.cmd auth status tieba --profile research
```

登录进程无窗口运行，返回本地截图路径。使用本人账号确认后检查状态。窗口最长约 180 秒。网页变化可能导致截图没有可用二维码。读取采用专用会话，每页只请求一次，遇到挑战不会切换出口。上游读取适配器使用自己的浏览器和缓存。仅在受信任的隔离环境启用。

## Quora

使用独立安装的 [Quora MCP](https://github.com/cotlet-connect/quora-mcp) 完成用户授权。将它的 `QUORA_MCP_HOME` 指向仓库下 `.codex/private/accounts/research/quora` 的绝对路径。使用上游 CLI 的 `connect` 在本机连接本人专用的 Quora 会话。Windows 入口为 `.runtime/envs/quora/Scripts/quora-mcp.exe`。Hybrid 调用时强制启用 `--read-only`，只请求搜索和问题读取。查询具体回答时只会在返回的热门回答中匹配完整链接。

## 知乎与 OpenCLI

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
