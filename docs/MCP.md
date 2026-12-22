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
| hybrid_auth | auth status / verify | 默认只读本机状态。`verify` 可指定 `bilibili`、`youtube`、`youtube-downloader`、`zhihu`、`tieba`、`quora`、`douyin` 做授权验证 |
| hybrid_read | read | 读取帖子、问题或视频信息 |
| hybrid_search | search | 多站结果分别报告。单独搜索抖音时可用 `author`、`guided` |
| hybrid_search_continue | search --guided 自动等待 | 接续同一抖音搜索窗口 |
| hybrid_comments | comments | 分页及覆盖情况 |
| hybrid_zhihu_answers | answers | 官方 API 分页摘要。具体回答可选精选评论 |
| hybrid_zhihu_answer | answer、diagnose | 专用 Chrome 在同页读正文和已显示的评论，或只返回访问诊断 |
| hybrid_zhihu_continue | CLI 自动等待 | 查询原有的人工验证任务，保留同一窗口 |
| hybrid_info | info | 元数据 |
| hybrid_video_open | download、info | 返回可用媒体路径，远端默认只取画面 |
| hybrid_video_frames | video frames | 指定时间点 |
| hybrid_video_clip | video clip | 返回区间 MP4，默认不带声音 |
| hybrid_storyboard | video storyboard | 均匀抽样，最多 24 个点 |
| hybrid_transcript | video subtitles | 现有字幕轨道 |
| hybrid_library | library | 按来源、操作或后端查询缓存 |
| hybrid_job | job | 查看长任务状态和结果 |

## 知乎

1. `hybrid_zhihu_answers(source, limit=20, offset=0, max_pages=1, featured=false)` 使用默认账号的官方授权。传问题 URL 可列一页，传回答 URL 会按精确编号筛选，匹配即停。每页 1 至 50 条，每次最多 5 页。空页仍可有下一页，只按 `coverage.next_offset` 继续。未命中只说明已查页未找到，`is_end` 由平台提供。[问题回答 API](https://developer.zhihu.com/docs?key=question_answers) 的 `Summary` 是摘要或截取文本。
2. 对回答指定 `featured=true` 时，从同一官方接口命中的公开摘要中取开头最多 20 字符，向[知乎搜索 API](https://developer.zhihu.com/docs?key=zhihu_search) 发起一次搜索，仅接受问答路径完全匹配的返回项。核对 `featured_status`、`reported_comments`、`featured_comments` 和 `comments_returned`。搜索摘录放在 `search_excerpt`。未提供精选评论时不要推断没有评论。
3. `hybrid_zhihu_answer(source, limit=10, guided=false, diagnose_only=false)` 默认在后台访问指定回答。诊断模式会另外检查首页登录标志，检查回答及评论后只返回状态。检查成功的 `data.diagnostics` 或失败的 `diagnostics`，分别核对首页、初始和最终 HTTP 状态、跳转、目标命中、验证提示、正文截断、评论入口及实际返回数。网页正文最多 60000 字符，每条评论最多 6000 字符。只读取站点已显示的内容，不保证全部评论或楼中楼。
4. `guided=true` 需要用户授权打开专用 Chrome。`waiting_for_user` 时请用户自行完成网站提示，保留原窗口。验证限时约 5 分钟，窗口关闭会取消。用 `hybrid_zhihu_continue(visit_id, profile, wait_seconds=10)` 查询同一 MCP 进程里的进度，每次等待 0 至 45 秒。收到 `running`、`resumed` 时继续查询，无 `visit_id` 时为最终结果。任务只在内存中保存，领取后清除，未领取的结果在完成约 5 分钟后过期。若收到 `forbidden` 或 `rate_limited` 则停止网页读取。
5. CLI 的 `answer --guided`、`read --guided`、`comments --guided` 和 `diagnose --guided` 在同一进程等待。人工操作提示写到标准错误，最终 JSON 写到标准输出。旧宿主工具列表缺失新接口时，可直接用 CLI，随后重新加载 MCP 服务。

## 抖音检索

1. 用 `hybrid_search(query="标题关键词", sites=["douyin"], author="作者名", limit=10)`。也可直接以作者名作为查询词。`author` 只在本机筛选昵称，忽略大小写、空格和标点。只支持 `page=1`，最多检查 50 张已渲染的视频卡片。多站并发搜索时省略 `author` 和 `guided`。
2. 读取 `results.douyin.data.items` 的 `aweme_id`（字符串）、`url`、`title`、`author`、`duration`（卡片显示的秒数）。`coverage` 中 `cards`、`usable`、`matched`、`returned` 分别计数已采集、可用、通过作者筛选和最终返回的卡片。检查标题和作者后再用 `hybrid_info` 核对。空结果只表示本页未命中。
3. 收到 `challenge` 或 `login_required` 时，经用户同意，以原参数加 `guided=true` 打开专用窗口。收到 `waiting_for_user` 后提醒用户自行操作并保留窗口。用原 `profile` 和 `visit_id` 在同一个 MCP 进程调用 `hybrid_search_continue(visit_id, wait_seconds=10)`，每次等待 0 至 45 秒。仍有 `visit_id` 就继续查询，最终按第 2 步读取。人工验证约 5 分钟超时，关闭窗口取消。遇到拒绝访问、限流或跳转到其他内容时停止。

## 视频

抖音的 `douyin-public` 提供 `hybrid_info`、`hybrid_read`、`hybrid_video_frames` 和 `hybrid_storyboard`。把视频页、分享页或带唯一 `modal_id` 的 `/user/self`、`/search/…` 或 `/jingxuan/search/…` 链接直接放入 `source`。只在本机提取编号，所有返回值中的 `source` 都使用标准 `/video/` 地址。不要先调 `hybrid_video_open` 或启动登录。元数据的 `duration` 单位是秒，`width` 和 `height` 来自分享页，实际可取的画面尺寸可能更小。取帧使用 `width` 控制图片宽度，沿用公开分享页的媒体版本。若验证失败或平台拒绝访问，停止该项请求。

YouTube 的专用 Chrome 会话用于检索、元数据和画面抽样。`player_time` 是播放器位置，`actual_time` 是浏览器能提供的帧时间，缺失时为 `null`。文件下载、音视频截片和字幕走独立的下载器。浏览器连接成功并不保证下载成功。

MCP 的 `at` 使用字符串列表，例如 `["0.70", "00:02.5"]`。每次最多返回 8 张内嵌图片，另有字节预算。超出后可以从结果中的路径读取文件，或分批重新请求。按 `inline_images` 和 `coverage` 核对实际交付范围。

长任务可传 `background=true`，然后用相同的 `profile` 和返回的 `job_id` 调用 `hybrid_job`。工作进程完成一项任务后退出。运行中的任务无法跨系统重启继续，重启后请重新提交未完成任务。作业记录中可能包含本地路径和媒体元数据。

命令默认输出单条 JSON。退出码 0 表示成功，2 表示输入、配置或操作错误。多站搜索返回 `results` 和 `all_succeeded`，只要有一个站点成功，顶层 `ok` 即为真。具体结果需逐站检查。
