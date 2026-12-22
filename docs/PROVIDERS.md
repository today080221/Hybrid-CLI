# 安装、替换与验证 Provider

每个实现声明一个名字、支持的站点与操作对，以及一个 `run(request, directory)`。输入统一成 `Request`，正常结果为 `Result`，可预期故障为 `Failure`。无论调用来自命令行、MCP 还是 SDK，路由由同一 `Client` 执行。

## 选择实现

`hybrid.toml` 是默认路由。`hybrid.local.toml` 仅覆盖指定项。每项是一个有序数组，空数组可关闭操作。配置只引用注册过的实现。核心不会从配置中执行任意 Python、Shell 或插件命令。

```toml
[sites.tieba]
read = ["opencli", "dsh-tieba"]
comments = ["dsh-tieba"]

[sites.local]
frames = ["ffmpeg", "reader"]
```

本地解码由 `sites.local` 选择。通常给远程 URL 取帧时先选择该站的下载器，再用本地解码器。已连接的 YouTube 专用 Chrome 可以直接从网页播放器取帧，遇到验证或会话过期时停止。需要本地解码时显式指定下载器或本地解码器。CLI 支持分别指定 `--download-provider` 和 `--provider`。如果明确指定某个 Provider，失败时不会换用其他实现。

抖音使用单独的 `[sites.douyin]` 路由。搜索由 `douyin-search` 读取抖音视频搜索页渲染的卡片。只接受同站作品编号并重建标准链接。无绑定时使用临时访客环境，交互式搜索只使用该网站的专用目录。测试见 [Python](../tests/test_douyin_search.py) 和 [模拟页面](../integrations/node/douyin.test.mjs)。

`douyin-public` 独立提供 `info`、`frames` 和 `storyboard`。仅提供画面且没有 `download` 路由的站点直接处理抽帧和故事板。后者通过 `request.sample(duration)` 取得取帧请求与实际间隔，返回值在 `coverage.effective_interval` 中报告间隔。请求地址由本机归一化。只可获取编号完全匹配的公开条目，逐跳校验媒体地址，避免把临时地址传入子进程、日志、返回值或缓存。测试见 [Douyin](../tests/test_douyin.py)。

知乎的 `[sites.zhihu]` 将搜索、摘要和网页读取拆开。`zhihu-api` 负责 `answers`，只接受知乎开发者平台固定端点并拒绝重定向。`community-chrome` 实现 `answer` 和 `diagnose`，以及单独的 `read` 和 `comments`。人工验证仅限明确请求的专用窗口。不得在访问拒绝后自动切换账号或提供方。测试见 [官方接口与等待任务](../tests/test_zhihu.py) 和 [离线浏览器场景](../integrations/node/zhihu.test.mjs)。

## 最小的第三方或自研实现

下面的测试替身演示如何注入新实现。替换 `run` 中的逻辑即可对接自己的数据源。产物类操作必须把文件写到传入的临时目录，返回绝对路径。读取类操作收到的目录为 None。

```python
from hybrid import Client, Request, Result

class MyTieba:
    name = "my-tieba"
    capabilities = {("tieba", "read")}

    def run(self, request: Request, directory) -> Result:
        return Result(
            data={"title": "Offline example", "author": None, "items": []},
            coverage={"mode": "partial", "returned": 0, "total": None, "complete": False},
        )

client = Client([MyTieba()], {"tieba": {"read": ["my-tieba"]}})
print(client.execute("read", "https://tieba.baidu.com/p/1234567"))
```

要让新实现同时进入 CLI 和 MCP，在 `src/hybrid/core.py` 的 `builtin()` 里注册实例，再修改相应路由。调用方无需知道后端使用 HTTP、子进程或本地 MCP。示例回归见 [替换测试](../tests/test_contract.py) 与 [双后端媒体测试](../tests/test_media.py)。

1. 声明支持的操作。保留上游的 ID、来源和覆盖范围。抽样、缺页或截断必须显式反映在结果里。
2. 将上游异常映射成稳定错误，禁止原样转发命令输出。仅缺少依赖、不可用、响应格式不兼容、能力不支持允许按顺序尝试备用项。
3. 为普通响应、缺少登录、主动拒绝、上游结构变化和跨账号隔离写测试。
4. 更新依赖声明及对应锁文件，在隔离环境通过测试后再升级默认路由。回滚时恢复原声明和锁文件，重新执行安装。

## 依赖来源

| 组件 | 接入方式 | 来源 |
| --- | --- | --- |
| 主要下载器 | 独立 Python 环境 | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| 视频阅读与 B 站登录 | 固定 Git 提交，独立环境 | [Video Reader](https://github.com/Kandecho/Video-Reader/tree/5a93389c0a64ac2e97f3083a1f89beecda214fa4) |
| 视频处理 | 系统可执行文件 | [FFmpeg](https://ffmpeg.org/) |
| Quora | 独立 CLI 的只读参数 | [Quora MCP](https://github.com/cotlet-connect/quora-mcp) |
| 贴吧 | 调用受限的本地 Node 适配器 | [dsh-plugin-tieba](https://github.com/referiw/dsh-plugin-tieba) |
| 知乎、贴吧、Quora 登录阅读 | 专用 Chrome 的已渲染页面，后台不处理人工验证 | [Playwright](https://playwright.dev/docs/api/class-browsertype#browser-type-launch-persistent-context) |
| YouTube 浏览器读取 | 专用 Chrome 目录，仅在用户登录后启用 | [Playwright](https://playwright.dev/docs/api/class-browsertype#browser-type-launch-persistent-context) |
| 浏览器站点补充 | 白名单命令和指定配置 | [OpenCLI](https://github.com/jackwener/OpenCLI) |
| 本地 MCP | Python SDK | [Model Context Protocol](https://github.com/modelcontextprotocol/python-sdk) |

各上游按自己的许可分发。尤其是 Quora 组件采用 Elastic License 2.0。需要转售、托管或再分发前请核查各组件条款。可使用 `python scripts/setup.py --only core ytdlp reader` 只安装视频相关的 Python 环境。
