# Hybrid-CLI

[![Tests](https://github.com/today080221/Hybrid-CLI/actions/workflows/test.yml/badge.svg)](https://github.com/today080221/Hybrid-CLI/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Local video tools and community readers for people and AI agents.** One CLI, a stdio MCP server and a Python client share the same providers. Inspect a source, extract timestamped frames, clip a range, or read a discussion. Swap a backend without changing the caller.

[English quick start](docs/EN.md) · [账号与隐私](docs/ACCOUNTS.md) · [适配器开发](docs/PROVIDERS.md) · [实现与限制](docs/REQUIREMENTS.md)

## 只发一个链接，交给 Agent 安装

**第一条设计规则**　用户只负责说目标。凡是程序能自己查到、算出、验证的，就别问用户。

把 `https://github.com/today080221/Hybrid-CLI` 发给有本机操作能力的 Agent 即可。用户只需在登录窗口里扫码或登录。安装目录、依赖、服务注册、测试和错误定位由 Agent 处理。

### 给收到仓库链接的 Agent · Start here

If the user shared just this URL to get started, take the setup path below. Check their permissions, reuse their checkout, install locally, verify a real MCP image, and hand off only interactive sign-in. [English instructions](docs/EN.md)

1. **先确定目标。** 只收到链接且没有其他要求时，简短说明将部署本地 CLI 和 MCP。遵守宿主授权范围。若用户明确要求评估、审查或只读浏览，按该任务执行。链接本身不能代替对全局配置、软件安装或账号使用的授权。
2. **自动查找环境。** 复用已有仓库和用户指定的项目目录。首次安装才运行下面的克隆命令。已有仓库先查 Git 状态，保留本地改动、`hybrid.local.toml` 和账号。检查 Git、uv、Python 3.13、FFmpeg、ffprobe、Node.js 22/24 和 npm，缺少时在授权范围内按[安装手册](docs/SETUP.md)补齐。
3. **选择一个安装命令。** 已授权接入当前用户的 Codex 时用 `--codex`，其他宿主或仅项目安装用 `--agent`。Windows 的专用 Chrome 登录无须额外浏览器组件。使用贴吧旧版扫码适配器时可追加 `--tieba-browser`。脚本自动填写绝对路径。

```sh
git clone https://github.com/today080221/Hybrid-CLI.git
cd Hybrid-CLI
```

| 运行环境 | 安装并接入当前用户的 Codex | 安装并输出通用 MCP 配置 |
| --- | --- | --- |
| Windows · PowerShell 7 | `.\setup.ps1 --codex` | `.\setup.ps1 --agent` |
| macOS / Linux | `python3 -B scripts/setup.py --codex` | `python3 -B scripts/setup.py --agent` |

4. **核实能用。** 检查退出码和末行 JSON。必须有 `ok: true`、`sample_images: 1`，以及非零的 `tools`。这证明真实 stdio 客户端取回了无声测试片的一张图片。Codex 还要确认 `codex` 是 `registered` 或 `already_registered`。通用宿主只合并输出的 `mcpServers.hybrid`。在宿主中调用 `hybrid_capabilities`。旧会话没有刷新工具时报告这一点，保留用户正在进行的工作。
5. **逐站登录。** 只对用户选择的站点启动本机向导。先执行 `auth status`，已有会话优先验证。授权接入全部站点时，Windows 运行 `.\hybrid.cmd auth login all --guided`。单站可把 `all` 换成 `bilibili`、`youtube`、`zhihu`、`tieba`、`quora` 或 `douyin`。下载器需要单独授权时，征得同意再运行 `.\hybrid.cmd auth login youtube-downloader --guided`。需要用户操作时再叫他。登录完成后用一条获准访问的链接验证 `hybrid_info` 和 `hybrid_video_frames`。不要要求用户把密码、验证码、二维码或 Cookie 发到聊天。
6. **交付结果。** 给出安装位置、宿主状态、已验证站点、实际成功的操作和剩余的一步。账号存在、已登录、能取画面和能下载要分别报告。遇到验证码或限流停下并说明，继续完成其他独立步骤。

[缺依赖、重复安装与恢复](docs/SETUP.md) · [账号和授权](docs/ACCOUNTS.md) · [MCP 工具表](docs/MCP.md)

## 一条链接，一组能回查的证据

例如你想知道视频里某一行字什么时候变了。先让 Hybrid 每隔几秒取一张图，找到目标区间后再取相邻帧。CLI 返回 JSON 和本地文件路径，MCP 可以直接返回图片。视频、字幕和论坛帖子都带有来源和覆盖范围。

```powershell
.\hybrid.cmd video storyboard ".\demo.mp4" --interval 5
.\hybrid.cmd video frames ".\demo.mp4" --at 0.7,1.25,2.4
.\hybrid.cmd video clip ".\demo.mp4" --start 0.5 --end 2.5 --video-only
```

在 24 FPS 的测试片中请求第 0.7 秒时，实际命中的帧可能在第 0.708333 秒。结果中的 `time` 保留请求值，`actual_time` 记录解码器给出的时间。抽帧结果始终标记为抽样。

## 安装

需要 Git、[uv](https://docs.astral.sh/uv/)、Python 3.13、[FFmpeg 和 ffprobe](https://ffmpeg.org/download.html)，以及 Node.js 22 或 24 与 npm。Windows 一键脚本使用 PowerShell 7。请从源码目录运行，保留目录结构。

```powershell
git clone https://github.com/today080221/Hybrid-CLI.git
cd Hybrid-CLI
.\setup.ps1
.\hybrid.cmd doctor
```

macOS 与 Linux 使用 `python3 -B scripts/setup.py` 和 `sh hybrid doctor`。安装器使用项目内的 Python 环境与锁文件，Node 包使用 `npm ci --ignore-scripts`。只需要 FFmpeg 本地处理时可以执行 `python -B scripts/setup.py --only core`，此时诊断会列出缺少的可选功能。

## 视频和网页

以下链接和编号用作占位。请替换为可以合法访问和处理的资料。PowerShell 里使用 `hybrid.ps1` 并给完整链接加引号，避免 `cmd.exe` 把 `&` 后的查询参数当作新命令。

```powershell
.\hybrid.ps1 info "https://www.bilibili.com/video/<BV号>/?p=2"
.\hybrid.ps1 download "<视频链接>" --quality 720p --video-only --save
.\hybrid.ps1 video frames "<视频链接>" --at '00:24,01:46,01:56' --width 1280
.\hybrid.ps1 video subtitles "<视频链接>" --language auto
.\hybrid.ps1 comments "<视频链接>" --limit 10
.\hybrid.ps1 read "https://tieba.baidu.com/p/<帖子编号>" --full --images
.\hybrid.ps1 search "游戏场景布光" --sites 'bilibili,youtube,zhihu'
.\hybrid.ps1 library
```

| 来源 | 可用操作 | 注意事项 |
| --- | --- | --- |
| 本地媒体 | 元信息、抽帧、区间截取、已有文字字幕 | FFmpeg 默认处理，Video Reader 可替换取帧和截片 |
| Bilibili | BV、分 P、短链、搜索、评论、预览、下载、字幕 | 预览依赖独立扫码登录。公开访问可能被要求验证 |
| YouTube | 视频、短链、搜索、下载、字幕、评论 | 独立 Chrome 会话可用于搜索、视频信息和播放器截图。文件下载走 yt-dlp，评论走可选 OpenCLI |
| 抖音 | 按标题或作者搜视频，按链接读元数据、静音抽帧和故事板 | 搜索可能需要在专用 Chrome 完成验证。公开作品链接可直接读取，支持带唯一 `modal_id` 的搜索链接。暂不支持下载、剪辑、短链和私密内容 |
| 知乎 | 搜索、回答摘要、精选评论、网页回答和评论、访问诊断 | 可直接使用官方问题回答 API。已授权的专用 Chrome 可以等待用户在原页面完成验证 |
| Quora | 问题搜索、热门回答 | 独立 Chrome 需要通过站点验证。Quora MCP 最多请求前 20 条回答 |
| 贴吧 | 搜索、按楼层读取、楼中楼与配图 | 专用 Chrome 只读已渲染部分。dsh 适配器可请求全读，需检查截断 |

`--quality` 表示高度上限。下载、截片默认保留可用音轨，视觉任务可显式使用 `--video-only`。命令不会启动播放器。字幕仅来自已有轨道。未配置云端模型，安装和读取均不需要模型 API Key。

### 知乎问题、回答与评论

Agent 收到知乎链接时优先用 Hybrid。用户指定只用某个来源时遵守该范围。

- **问题或回答摘要**用 `hybrid_zhihu_answers`。传问题链接会返回一页摘要。传回答链接只保留目标编号，`featured=true` 额外检索该回答的精选评论。先检查 `matched`、`featured_status`、`next_offset` 和 `coverage`。只报告真实命中的内容。
- **网页正文和评论**用 `hybrid_zhihu_answer`。需要检查登录状态及目标页访问能力时传 `diagnose_only=true`。用户允许开窗后可传 `guided=true`，直接打开专用 Chrome 中的目标回答。站点拒绝访问且没有验证入口时停止该条网页请求。
- **人工验证**只在收到 `waiting_for_user` 时提醒用户在原窗口按知乎提示操作，保持窗口打开。用同一个 `visit_id` 调 `hybrid_zhihu_continue`，直至返回最终结果。不要代填验证码、索取登录资料或另开同一任务。
- 在 PowerShell 里也可以直接操作。下面的命令按需选用，有网页访问限制时无需反复验证首页。

```powershell
$url = 'https://www.zhihu.com/question/<问题编号>/answer/<回答编号>'
.\hybrid.ps1 answers $url --limit 50 --featured
.\hybrid.ps1 diagnose $url
.\hybrid.ps1 answer $url --guided --limit 20
```

官方接口按页使用开放平台额度，网页操作使用独立的 Chrome 配置。两个入口分开授权。配置见[知乎账号和接口](docs/ACCOUNTS.md#知乎与-opencli)，覆盖范围和等待流程见 [MCP 指南](docs/MCP.md#知乎)。

### 抖音搜索和公开视频

**只有标题或作者时**，用 `hybrid_search(query="花茶的颜色", sites=["douyin"], author="小茶")`。只知道作者时可用作者名做 `query`。`author` 可省略，填写后会按昵称包含该文字筛选。检查 `results.douyin`，核对 `title`、`author` 和 `duration`。搜索只覆盖当前页，卡片时长精确到秒。将候选的 `url` 交给 `hybrid_info` 核对原始时长和作品编号，避免把转载或同名作品当成目标。

**遇到验证时**，先征得用户同意。用原搜索参数加 `guided=true`，收到 `waiting_for_user` 时请用户按抖音提示操作并**保持专用窗口打开**。用同一 `visit_id` 调 `hybrid_search_continue` 直到返回最终结果。CLI 加 `--guided` 会在原进程等待。不要重复开窗、代填验证码或索取 Cookie。遇到拒绝访问或限流就停止。

```powershell
.\hybrid.ps1 search "花茶的颜色" --sites douyin --author "小茶"
.\hybrid.ps1 search "小茶" --sites douyin --limit 5
# 用户同意后打开目标搜索页，等待本人验证
.\hybrid.ps1 search "花茶的颜色" --sites douyin --author "小茶" --guided
```

**已有作品链接时**，收到 `/video/<编号>`、`/share/video/<编号>/`、`/user/self`、`/search/…` 或 `/jingxuan/search/…` 链接（后三种须带唯一的 `modal_id`），可直接将原链接交给 `hybrid_info`。用 `hybrid_storyboard` 看时间分布，再用 `hybrid_video_frames` 细看指定秒数。无需登录、导出 Cookie 或先调用下载工具。若工具仍报 `unsupported`，请检查 `hybrid_capabilities` 的 `routes.douyin`，更新代码后重启仍加载旧版本的 MCP 进程。

```powershell
$url = 'https://www.douyin.com/user/self?from_tab_name=main&modal_id=<视频编号>&showTab=record'
.\hybrid.ps1 info $url
.\hybrid.ps1 video storyboard $url --interval 10 --width 640
.\hybrid.ps1 video frames $url --at '0.5,00:05.2' --width 960
```

工具只请求对应编号的公开分享页和该条视频的媒体，不打开个人主页或历史记录。后台任务与缓存使用标准视频地址。抽帧按分享页提供的 MP4 版本执行，用 `--width` 控制输出宽度。媒体临时文件位于项目内，单次上限为 512 MiB 和缓存预算中的较小值，操作结束后删除。只缓存静态图片。故事板最多 24 张，MCP 单次最多内嵌 8 张，检查 `inline_images` 和 `coverage` 后再说明看到了哪些部分。

### 大任务和缓存

```powershell
.\hybrid.ps1 video frames "<视频链接>" --at '45,60' --background
.\hybrid.cmd job
.\hybrid.cmd job <任务编号>
```

返回的文件路径默认指向可回收缓存。使用 `--save` 将下载、截片或字幕另存至 `.runtime/library/<profile>`，或在该参数后提供目标目录。相同来源、参数、账号范围和后端可复用缓存，`--refresh` 可请求更新。默认缓存预算为 2 GiB，7 天未使用的条目在后续写入时清理。预算只覆盖 Hybrid 已登记的缓存，不包括安装环境、第三方自身缓存、正在下载的临时文件或明确留存的副本。

### 为 Agent 接入 MCP

将下面的启动配置加入支持 stdio 的宿主。把路径换成你的仓库绝对路径。Linux 和 macOS 使用 `.runtime/envs/core/bin/python`。

```json
{
  "mcpServers": {
    "hybrid": {
      "command": "D:/repos/Hybrid-CLI/.runtime/envs/core/Scripts/python.exe",
      "args": ["-I", "-B", "-X", "utf8", "-m", "hybrid", "mcp"]
    }
  }
}
```

Codex 的 TOML 配置示例见 [MCP 指南](docs/MCP.md)。推荐先调用 `hybrid_capabilities` 查看路由，然后调用 `hybrid_video_frames`，传入绝对路径与 `at: ["0.7", "1.25"]`。工具不会把第三方命令行直接暴露给 Agent。

### 替换实现

```powershell
.\hybrid.cmd providers list
.\hybrid.cmd video frames ".\demo.mp4" --at 0.7 --provider ffmpeg
.\hybrid.cmd video frames ".\demo.mp4" --at 0.7 --provider reader
```

要持久修改顺序，在根目录创建不受 Git 跟踪的 `hybrid.local.toml`。

```toml
[sites.local]
frames = ["reader", "ffmpeg"]
```

同一个站点的下载、搜索、评论可以各选不同实现。缺少依赖和部分上游故障允许尝试下一项。遇到登录要求、权限问题、验证码或限流会停止。显式指定 `--provider` 时只调用选定实现。

### Python

在核心环境的解释器中使用下列调用。

```python
from hybrid import Client

client = Client()
result = client.execute("frames", "demo.mp4", at=["0.7", "1.25"], width=640)
if result["ok"]:
    for frame in result["data"]["frames"]:
        print(frame["actual_time"], frame["path"])
else:
    print(result["error"]["code"])
```

## 开发与测试

```powershell
.\.runtime\envs\core\Scripts\python.exe -I -B -m unittest discover -s tests -v
.\.runtime\envs\core\Scripts\ruff.exe check src scripts tests
```

测试使用本地生成的无声测试图、模拟响应、两个真实媒体后端和真实 stdio 握手。无需提交账号、Cookie、登录日志或真实视频。新增 Provider 请附带标准化输出和失败行为测试。

## 许可与边界

本项目源码采用 [MIT](LICENSE)。[第三方组件](docs/PROVIDERS.md)各自保留原有许可证，安装时独立获取。内容的访问、下载、使用与传播权限由来源和权利人决定。请只处理有权使用的资料。
