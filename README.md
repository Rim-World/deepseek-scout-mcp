# DeepSeek Scout MCP

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![MCP](https://img.shields.io/badge/MCP-stdio-2f6feb)

把 [DeepSeek 的网页搜索与网页抓取接口](https://api-docs.deepseek.com/zh-cn/guides/search) 封装成本地 stdio MCP 工具，让支持 MCP 的客户端获得两项能力：`deepseek_search` 搜索公开网页，`deepseek_fetch` 抓取单个网页并返回 Markdown。

本仓库是 [`Rim-World/deepseek-scout-mcp`](https://github.com/Rim-World/deepseek-scout-mcp)，来源是 [`weigu77/deepseek-scout-mcp`](https://github.com/weigu77/deepseek-scout-mcp) 的 fork。仓库根就是可安装源码根，当前版本 **0.1.10**。原始上游提交历史和本分支的逐次改动直接保留在 Git 历史中，用户可见变化见 [CHANGELOG.md](CHANGELOG.md)。

> **发布范围**：0.1.10 只存在于本 fork 的源码、标签与本地构建产物，没有发布到 PyPI。2026-12-23 查询时，上游 PyPI 最新仍是 **0.1.7**；`uvx deepseek-scout-mcp@latest` 或 `pip install deepseek-scout-mcp` 得到的是上游包，不含本仓库的修复。不要把这几种安装方式当作本分支的安装方法。

## 环境要求

- Python `>=3.12`。本机已在 Python 3.14.7 上分别用 `uv.lock` 锁定的 FastMCP 4.1.0 / httpx2 2.13.1 与较新的 FastMCP 4.2.11 / httpx2 2.18.1 运行完整测试套件。GitHub Actions 使用锁文件，在 Ubuntu 与 Windows 上分别用 Python 3.12、3.14 运行同一套测试。
- 核心运行时依赖只有 `fastmcp>=4.1.0`、`pydantic>=2`、`httpx2>=2.13.1`；开发测试另需 pytest。
- 一个 DeepSeek 官方 API Key。正常搜索与抓取按官方成功请求计费，封装不包含模型推理调用。

## 从 fork 安装与运行

克隆 fork 后，仓库根就是 Python 项目根：

```bash
git clone https://github.com/Rim-World/deepseek-scout-mcp.git
cd deepseek-scout-mcp
uv sync
uv run deepseek-scout-mcp
```

也可以用 pip 安装当前 fork 的源码，入口相同：

```bash
python -m venv .venv
# Windows 激活：.venv\Scripts\activate
# Linux/macOS 激活：source .venv/bin/activate
pip install -e .
python -m deepseek_scout_mcp
```

服务只通过 stdin/stdout 使用 MCP，不监听端口。运行时由 MCP 客户端拉起，手工启动会等待协议输入。

### MCP 客户端配置

下面示例假设 `uv` 在客户端可见，并把占位路径替换为本仓库的绝对路径：

```json
{
  "mcpServers": {
    "deepseek-scout": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "<ABSOLUTE_PATH_TO_REPO>",
        "deepseek-scout-mcp"
      ],
      "env": {
        "DEEPSEEK_API_KEY": "<YOUR_DEEPSEEK_API_KEY>"
      }
    }
  }
}
```

Windows 路径写在 JSON 中时要转义反斜杠，也可以使用正斜杠。客户端的 GUI 进程找不到 `uv` 时，把 `command` 改成 `uv` 可执行文件的绝对路径。API Key 只在 [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) 创建，不要放进参数、代码或提交记录。

没有设置 `DEEPSEEK_API_KEY` 时，服务仍能完成 initialize 与 `tools/list`；调用任一工具会返回 `isError=true` 和配置提示，并且不会发送 HTTP 请求，也不会发出 `Bearer None`。

## 工具

`tools/list` 只包含下面两个工具。它们都没有 API Key 参数；Key 只从服务进程的环境变量读取并去除首尾空白。

### `deepseek_search`

按关键词搜索网页，返回上游的结构化 JSON 对象。

| 参数 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `query` | string | 是 | — | 1～10000 个 Unicode 字符，不能全为空白；支持下方搜索语法，原样转发，不裁剪正常查询词 |
| `count` | integer | 否 | `10` | 1～50 |
| `ori_question` | string \| null | 否 | `null` | 触发搜索的原始问题，最多 10000 字符；空字符串或 `null` 不进入上游请求 |
| `localization` | string | 否 | `""` | 用于优先返回本地化结果的 IP 地址；空字符串不进入上游请求，非空原样转发，本地不判断 IP 格式 |
| `need_content` | boolean | 否 | `false` | 是否在每条结果中返回网页正文 `content` |

返回对象的 `results` 是结果数组，正常无匹配时为 `[]`，属于成功结果而不是错误。每条结果包含以下由上游定义的字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `rerank_score` | number | 排序分数，官方范围 0～3；大于等于 1.5 为优质结果 |
| `title` | string | 标题 |
| `url` | string | 结果链接 |
| `snippet` | string | 短摘要 |
| `summary` | string | 长摘要 |
| `content` | string | 网页正文；`need_content=false` 或正文缺失时为空字符串 |
| `site_name` | string \| null | 站点名称，缺失为 `null` |
| `site_icon` | string \| null | 站点图标 URL，缺失为 `null` |
| `date` | string \| null | 发布时间，见下方日期说明 |
| `authority` | integer | 网页权威性 0～4，`-1` 表示未知；大于等于 3 为极权威 |

**日期字段的当前事实**：官方文档在 2026-12-23 写的是「统一为 UTC 的 RFC 3339 格式」。同一审计日通过官方 Search API 取得的 50 条样本却全部是日粒度的 `00:00:00+08:00`，例如 `2026-04-24T00:00:00+08:00`；MCP 样本还出现过 `null`。0.1.10 原样透传该字段，不转换成 UTC，也不重新计算日期。调用方不得假定固定时区偏移或小时级精度；需要严格时效判断时要结合原文页面核实。

官方 Search 当前响应还在顶层带有 `type: "text"`。封装同样原样返回该额外字段，调用方读取 `results` 即可。参数范围与官方文档对应：[网页搜索与抓取指南](https://api-docs.deepseek.com/zh-cn/guides/search)、[Search API Reference](https://api-docs.deepseek.com/zh-cn/api/search)。

### `deepseek_fetch`

抓取单个网页并返回 Markdown，不把 URL 转发之外的任何参数发送给上游。

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `url` | string | 是 | 1～8192 字符；含 host 的绝对 HTTP/HTTPS URL；不能携带 username/password、空白或控制字符。本地先校验，原字符串发到上游 |

返回 `title`（缺失时为空字符串）与 `content`（Markdown 正文）。结果受目标站点可用性和访问策略影响；403、404 等不可重试错误由上游决定，封装不会绕过。详见 [Fetch API Reference](https://api-docs.deepseek.com/zh-cn/api/fetch)。

## 搜索语法

`query` 中的操作符原样传给 DeepSeek 搜索服务，可以在一条 query 中组合。以下来自 2026-12-23 的官方指南：

| 操作符 | 示例 | 作用 |
| --- | --- | --- |
| `site:` | `DeepSeek site:github.com` | 限定站点；多个站点写成 `site:github.com OR site:huggingface.co` |
| `-site:` | `DeepSeek -site:example.com` | 排除站点 |
| `-` | `DeepSeek -广告` | 排除含指定关键词的网页 |
| `-"..."` | `DeepSeek -"release notes"` | 排除含指定短语的网页 |
| `"..."` | `DeepSeek "精确短语"` | 精确匹配短语 |
| `lang:` | `DeepSeek lang:zh,en` | 限定语言，多个用逗号分隔 |
| `after:` | `DeepSeek after:2025` 或 `after:2025-01-01` | 限定发布日期之后 |
| `before:` | `DeepSeek before:2026` 或 `before:2026-06-01` | 限定发布日期之前 |

## 错误处理、超时与重试

所有最终失败都作为 MCP 工具错误返回：结果含 `isError=true`，文本说明错误，不再把错误 JSON 当作成功的 `structuredContent`。成功的 2xx 响应若是合法 JSON 对象，则原样返回，不删除未知字段、不转换 `date`、不把空结果判错。

常规 HTTP 状态错误消息包含 HTTP 状态码、从上游 `error.message` / `error.type` / `error.code` 提取的有界摘要（总详情上限 300 字符）、可用的请求 ID 和 `attempt N/3`。响应超限或无法解码的分支使用更具体的 HTTP 状态与上限/解码说明，不保证带尝试序号。非 JSON 错误体只显示「response body is not valid JSON」，不回显 HTML 或原始响应体；2xx 但不是合法 JSON 对象时同样变为 `ToolError`。最终错误由 FastMCP 作为 `isError=true` 返回，不向客户端泄漏原始解码堆栈。

FastMCP 以 `strict_input_validation=True` 创建。`count` 不接受布尔值或数字字符串，`need_content` 不接受 0/1；类型错误在发送 HTTP 前返回 `isError=true`。

工具以异步流式 HTTP 读取响应。每次 HTTP 尝试的连接超时是 **10 秒**，相邻读取等待超时是 **60 秒**，写入与连接池等待各 **10 秒**。这些是单次网络操作的超时；一次工具调用还有独立的 **120 秒总时限**，覆盖全部尝试、响应读取和退避等待：

- 每次工具调用最多发出 **3 次 HTTP 尝试**。退避等待也计入 120 秒。剩余时间不够等待或发出下一次尝试时，服务返回说明总时限的 `ToolError`，不再重试。
- 可重试情况只有 HTTP `408`、`429`、`500～599`，以及确认未发出 HTTP 请求的连接建立失败（`ConnectError`、`ConnectTimeout`）。实际尝试次数还受总时限约束。
- `3xx` 响应不跟随 `Location` 重定向、不重试，只发送 1 次请求。`400`、`401`、`402`、`403`、`404`、`413` 和其他不可重试状态同样只发送 1 次请求。
- 没有可用 `Retry-After` 时，第一次连接失败后等待 1.0 秒，第二次失败后等待 2.0 秒；无法解析的 `Retry-After` 同样使用该指数退避。HTTP 响应提供合法 `Retry-After`（非负秒数或 HTTP-date）且不超过 30.0 秒时按其等待；大于 30.0 秒时不再重试。`Retry-After: 0` 会立即重试。
- **模糊失败不自动重发**：读超时、写超时、连接中断和协议中断不能证明上游没有处理请求。服务对 `ReadTimeout`、`ReadError`、`WriteTimeout`、`WriteError`、`RemoteProtocolError` 直接返回说明「结果未确认」的 `ToolError`，对该次失败不再重试；如果此前没有尝试，则全程只发出 1 次请求。这样避免把可能已成功的计费请求再次提交。API 没有幂等键；对费用敏感或结果可能变化的高价值查询，实际费用以平台账单为准。
- 上游响应正文上限为 **16 MiB（16,777,216 字节）**。服务用 64 KiB 分块读取，并在 HTTP 状态行之后检查声明的 `Content-Length`。原始下载流在进入 gzip 等解码器之前逐块计数，越过上限就立即抛错并关闭底层流；因此即使无 `Content-Length`、解码输出为空或正文尾部含未消费的 gzip 数据，也不会继续下载到自然结束。已产出的解码字节还必须在扩展缓冲前通过 16 MiB 检查。超限后不解析超大 JSON、不重试，并返回 `ToolError`。
- 取消通知或客户端关闭 stdin 会取消正在等待的异步 HTTP 操作并关闭连接；它不会开始后续重试。已经完整到达上游的请求仍可能由上游处理或计费。

上游当前错误码含义（2026-12-23 官方指南）：

| 状态码 | 含义 | 0.1.10 行为 |
| --- | --- | --- |
| 400 | 请求头或请求体不合法 | 不重试，工具错误 |
| 401 | API Key 缺失或无效；本地缺 Key 通常先被拦截 | 不重试，工具错误 |
| 402 | 账号余额不足 | 不重试，工具错误 |
| 403 | Fetch 被安全策略拒绝 | 不重试，工具错误 |
| 404 | Fetch 未取得可用内容 | 不重试，工具错误 |
| 408 | 读取请求体超时 | 有界重试 |
| 413 | 请求体超过大小限制 | 不重试，工具错误 |
| 429 | 超过账号或目标域限速 | 按 Retry-After 或退避有界重试 |
| 500～599 | 服务端错误或下游超时 | 有界重试 |

## 限流、并发与计费

本进程对两个 MCP 工具实施共享的全局限流。默认值是任意滚动 **60 秒内最多 100 次 `tools/call`**：

- `deepseek_search` 与 `deepseek_fetch` 共用同一额度，不是每个工具各 100 次。额度在工具调用进入时占用；被限流拒绝的调用不占额度。`initialize`、`tools/list` 与 `ping` 不受这个工具调用限流影响。
- 拒绝立即返回 `isError=true` 的 `ToolError`，说明可重试的等待时间。服务不排队、不阻塞等待额度。时间窗口到期后，新调用可以继续。
- 本进程最多同时执行 **8 次在途 HTTP 尝试**。达到上限时，新尝试立即返回并发上限错误，不排队；连接或响应结束、超时、取消后释放名额。重试前不占名额。
- 限流与并发上限的作用域是**单个服务器进程**。每个由客户端拉起的 stdio 进程有自己的额度；多个进程或多个账号共享同一个上游账号时不会互相协调。每次获准进入的调用最多产生 3 次 HTTP 尝试，所以准入额度乘 3 对应长期平均每分钟最多 300 次上游尝试。重试不单独计入每个 60 秒准入窗口，跨窗口重试可以让某些略长于 1 分钟的区间超过 300 次，因此 300 是长期平均上界，不是任意 60 秒的硬上限；总时限、在途上限与模糊失败不重试继续约束这些尝试。

以下为 2026-12-23 的官方说明，是上游账号规则，不是本封装自动实现的额度：

- 每账号 Search 与 Fetch 分别独立限速：**Search 100 QPS、Fetch 25 QPS**；Fetch 还按目标域名有限速。QPS 按账号计算，与使用哪个 Key 无关，单位是每秒。本封装选择更严格的每分钟总量来限制每次工具调用；多个进程共享账号额度时仍可能收到 429。
- 单价为每 1000 次成功请求 5 元，Search 与 Fetch 相同。只有 HTTP 200 且产生结果才计费：Search 的 `results` 非空，Fetch 返回正文。官方说明请求失败、搜索无结果、超时不计费；`count` 不影响单价。
- 封装只调用这两个只读 API，没有额外 LLM 调用。实际账单以平台为准。

## 安全与数据流

- **仅 stdio**：`run()` 调用 `mcp.run(transport="stdio", show_banner=False)`，不打开本地端口，也不启动 HTTP 服务。关闭启动横幅是因为它在中文 Windows cp936 下可能向 stderr 写非法 UTF-8 字节并破坏握手。
- **Key 只在环境**：每次 `_request_json` 调用时，服务从 `DEEPSEEK_API_KEY` 读取完整明文并去首尾空白以构造该次调用的请求头；同一次调用的重试复用该请求头。Key 不进入工具 Schema、请求体、服务自写 stdout 或 stderr 日志，也不由本服务写入返回错误。官方 401 响应自带的 `error.message` 可能包含该服务生成的掩码或末尾 4 位（不含完整 Key）；本服务只转述截断后的上游错误摘要，日志只记录重试状态码、异常类名、等待秒数和尝试序号。无论返回或日志都不得出现完整凭据。
- **固定出站目标**：只向 `https://api.deepseek.com` 的 `/v1/tools/search` 与 `/v1/tools/fetch` 发送 HTTPS POST，并不跟随重定向。基础 URL 不能被工具参数或环境改写；测试通过只在测试进程中运行的替身改内存常量，不改变生产入口。
- **URL 由官方抓取**：`deepseek_fetch` 在本机只做语法校验，然后把 URL 交给 DeepSeek API；本进程不访问目标 URL。因此本封装没有将任意 URL 传给本机内网的能力，但 URL 本身会发送给 DeepSeek。
- **无持久化**：不写数据库、缓存或配置文件，进程退出不保留业务数据。重试只在一次工具调用内发生。
- **数据去向**：`query`、`ori_question`、`localization`、待抓 URL 会发送给 DeepSeek 服务端，适用其公开条款和隐私政策；不要提交敏感内容进行搜索或抓取。
- **依赖**：直接运行时依赖 `fastmcp`、`pydantic`、`httpx2`；没有新增重试库或遥测。pytest 只在开发依赖组，不进入运行时导入。

## 本地测试与治理

测试位于本仓库 `tests/`：单元测试验证参数、Key、状态码、保守重试规则、总时限预算、错误摘要及滑动窗口算法；端到端测试启动真实 MCP stdio 子进程和仅本机回环的假上游，验证握手、Schema、严格类型校验、成功路径、失败映射、`PYTHONIOENCODING=cp936` 的 stderr 字节、取消与 stdin 断连后停止重试、慢滴流总时限、压缩与非压缩响应上限、全局限流及并发拒绝。自动化套件不访问真实 DeepSeek API，也不读取项目外 Key 文件。

```bash
uv sync
uv run pytest -q
```

## 许可与来源

原项目作者 `weigu77`，MIT 许可，许可证见 [LICENSE](LICENSE)。本 fork 保留原 Git 历史和作者署名；问题追踪与版本发布以本 fork 为准。
