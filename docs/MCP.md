# MCP 与命令行

优先用 `setup.ps1 --codex` 或 `python3 -B scripts/setup.py --codex` 自动注册。只需生成通用宿主配置时改用 `--agent`。完整流程见[安装手册](SETUP.md)。

手工接入时使用项目安装生成的解释器，直接启动进程，避免包装脚本向标准输出写入多余文本。配置里的路径要替换成实际的绝对路径。

```toml
[mcp_servers.hybrid]
command = 'D:\repos\Hybrid-CLI\.runtime\envs\core\Scripts\python.exe'
args = ["-I", "-B", "-X", "utf8", "-m", "hybrid", "mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 180
```

通过客户端的工具列表确认加载成功。首次接入可先检查本地媒体，无需登录。

| MCP 工具 | CLI | 说明 |
| --- | --- | --- |
| hybrid_capabilities | providers list、doctor | 本地依赖和路由 |
| hybrid_auth | auth status / verify | 默认只读本机状态。`verify` 可指定 `bilibili`、`youtube`、`youtube-downloader`、`zhihu`、`tieba`、`quora` 做授权验证 |
| hybrid_read | read | 读取帖子、问题或视频信息 |
| hybrid_search | search | 多站结果分别报告 |
| hybrid_comments | comments | 分页及覆盖情况 |
| hybrid_info | info | 元数据 |
| hybrid_video_open | download、info | 返回可用媒体路径，远端默认只取画面 |
| hybrid_video_frames | video frames | 指定时间点 |
| hybrid_video_clip | video clip | 返回区间 MP4，默认不带声音 |
| hybrid_storyboard | video storyboard | 均匀抽样，最多 24 个点 |
| hybrid_transcript | video subtitles | 现有字幕轨道 |
| hybrid_library | library | 按来源、操作或后端查询缓存 |
| hybrid_job | job | 查看长任务状态和结果 |

抖音的 `douyin-public` 提供 `hybrid_info`、`hybrid_read`、`hybrid_video_frames` 和 `hybrid_storyboard`。把视频页、分享页或带唯一 `modal_id` 的 `/user/self` 链接直接放入 `source`。只在本机提取编号，所有返回值中的 `source` 都使用标准 `/video/` 地址。不要先调 `hybrid_video_open` 或启动登录。元数据的 `duration` 单位是秒，`width` 和 `height` 来自分享页，实际可取的画面尺寸可能更小。取帧使用 `width` 控制图片宽度，沿用公开分享页的媒体版本。若验证失败或平台拒绝访问，停止该项请求。

YouTube 的专用 Chrome 会话用于检索、元数据和画面抽样。`player_time` 是播放器位置，`actual_time` 是浏览器能提供的帧时间，缺失时为 `null`。文件下载、音视频截片和字幕走独立的下载器。浏览器连接成功并不保证下载成功。

MCP 的 `at` 使用字符串列表，例如 `["0.70", "00:02.5"]`。每次最多返回 8 张内嵌图片，另有字节预算。超出后可以从结果中的路径读取文件，或分批重新请求。按 `inline_images` 和 `coverage` 核对实际交付范围。

长任务可传 `background=true`，然后用相同的 `profile` 和返回的 `job_id` 调用 `hybrid_job`。工作进程完成一项任务后退出。运行中的任务无法跨系统重启继续，重启后请重新提交未完成任务。作业记录中可能包含本地路径和媒体元数据。

命令默认输出单条 JSON。退出码 0 表示成功，2 表示输入、配置或操作错误。多站搜索返回 `results` 和 `all_succeeded`，只要有一个站点成功，顶层 `ok` 即为真。具体结果需逐站检查。
