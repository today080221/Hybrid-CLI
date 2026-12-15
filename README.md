# Hybrid-CLI

[![Tests](https://github.com/today080221/Hybrid-CLI/actions/workflows/test.yml/badge.svg)](https://github.com/today080221/Hybrid-CLI/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Local video tools and community readers for people and AI agents.** One CLI, a stdio MCP server and a Python client share the same providers. Inspect a source, extract timestamped frames, clip a range, or read a discussion. Swap a backend without changing the caller.

[English quick start](docs/EN.md) · [账号与隐私](docs/ACCOUNTS.md) · [适配器开发](docs/PROVIDERS.md) · [实现与限制](docs/REQUIREMENTS.md)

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

以下链接和编号用作占位。请替换为可以合法访问和处理的资料。

```powershell
.\hybrid.cmd info "https://www.bilibili.com/video/<BV号>/?p=2"
.\hybrid.cmd download "<视频链接>" --quality 720p --video-only --save
.\hybrid.cmd video frames "<视频链接>" --at 00:24,01:46,01:56 --width 1280
.\hybrid.cmd video subtitles "<视频链接>" --language auto
.\hybrid.cmd comments "<视频链接>" --limit 10
.\hybrid.cmd read "https://tieba.baidu.com/p/<帖子编号>" --full --images
.\hybrid.cmd search "游戏场景布光" --sites bilibili,youtube,zhihu
.\hybrid.cmd library
```

| 来源 | 可用操作 | 注意事项 |
| --- | --- | --- |
| 本地媒体 | 元信息、抽帧、区间截取、已有文字字幕 | FFmpeg 默认处理，Video Reader 可替换取帧和截片 |
| Bilibili | BV、分 P、短链、搜索、评论、预览、下载、字幕 | 预览依赖独立扫码登录。公开访问可能被要求验证 |
| YouTube | 视频、短链、搜索、下载、字幕、评论 | 依赖平台当前允许的格式与登录状态，评论走可选 OpenCLI |
| 知乎 | 搜索、问题、回答、回答评论 | 搜索可对接已有 MCP 调用脚本，其余需要 OpenCLI |
| Quora | 问题搜索、热门回答 | 自备会话，最多请求前 20 条回答 |
| 贴吧 | 搜索、按楼层读取、楼中楼与配图 | 支持全读请求和抽样。需检查缺页及楼中楼截断 |

`--quality` 表示高度上限。下载、截片默认保留可用音轨，视觉任务可显式使用 `--video-only`。命令不会启动播放器。字幕仅来自已有轨道。未配置云端模型，安装和读取均不需要模型 API Key。

### 大任务和缓存

```powershell
.\hybrid.cmd video frames "<视频链接>" --at 45,60 --background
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
