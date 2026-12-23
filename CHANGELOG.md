# Changelog

本文件记录 `deepseek-scout-mcp` 各版本的用户可见变化，遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的结构，版本号遵循 Semantic Versioning。带提交号、时间和失败经验的项目内部日志位于根目录 `7.ChangeLog`；本文件不复述内部施工过程。

## [0.1.9] - 2026-12-24

### Added

- `deepseek_search` 的 `query` 在 Schema 与运行时均约束为 1～10000 个 Unicode 字符且不能全为空白；`ori_question` 增加 10000 字符上限。
- `deepseek_fetch` 的 `url` 增加 1～8192 字符、HTTP/HTTPS scheme、host、用户信息、空白和控制字符的本地校验。
- 两个工具统一经过一个 HTTP 入口：每次尝试设置连接超时 10 秒、读取超时 60 秒；对 408、429、5xx 和传输异常最多尝试 3 次，支持指数退避与 `Retry-After`，上限 30 秒。
- 单元测试、真实 MCP stdio 端到端测试、本地假上游、仓库门禁与 GitHub Actions 测试矩阵。
- 公开的 `__version__ = "0.1.9"`，同步传入 FastMCP 的 serverInfo。

### Changed

- 所有最终 HTTP、结构和传输失败统一转换为 FastMCP `ToolError`，由 MCP 表示 `isError=true`；错误文本含状态码、有界上游摘要、请求 ID 与尝试次数。
- `DEEPSEEK_API_KEY` 读取后去除首尾空白，缺失或全为空白时在发送任何 HTTP 前返回配置错误。
- 只读请求仍原样透传成功 JSON 对象、额外顶层字段和 `date`。
- HTML 非 JSON 错误响应只报告固定说明，不回显正文或原始解码异常。
- README 按 2026-12-23 的官方接口与审计实测重写：安装只指向 fork 的 `9.SRC`，参数范围、依赖、错误、限速与计费、日期差异与当前实现一致；不再包含未经验证的市场宣传数字。
- 项目元数据把仓库、主页和 issue 链接指向 `Rim-World/deepseek-scout-mcp`，保留 `Upstream` 链接。

### Fixed

- 关闭 FastMCP 的启动装饰横幅，修复中文 Windows `cp936` 代码页下 stderr 非合法 UTF-8、MCP 客户端可能无法发现工具的问题。
- 修复缺少 Key 时仍发送 `Authorization: Bearer None` 的问题。
- 修复 HTTP 失败仍以 `isError=false` 成功结果返回、无超时、无限等待或直接抛出 JSON 解码异常的问题。
- 修复源码文档把 `query` 写成 1～128、把 QPS 写成各 5、把日期固定写成 `+00:00` 等过时描述；更正 pydantic 为第三个直接依赖。

### Security

- 完整 API Key 明文不进入工具参数、请求体、服务自写错误文本、stdout 或 stderr 日志；官方 401 自带的掩码/末 4 位消息只以有界上游摘要转述。
- URL 校验错误不回显含 username/password 的原始 URL；上游错误详情截断，不输出完整响应体。
