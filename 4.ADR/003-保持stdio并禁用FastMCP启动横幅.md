# 保持 stdio 并禁用 FastMCP 启动横幅

状态：已接受

日期：2026-12-23

项目版本：0.1.9-dev（基于 0.1.8）

相关文件：`9.SRC/src/deepseek_scout_mcp/server.py`、`9.SRC/tests/test_stdio_e2e.py`、`3.DOCS/001-R-0.1.8原始版本审阅与实测报告.md`

## 背景

原实现调用 `mcp.run(transport="stdio")`，FastMCP 默认向 stderr 输出带 Unicode 装饰的启动横幅。GitHub issue #1 报告中文 Windows 的 cp936 环境下 Codex 因 stderr 非合法 UTF-8 而握手失败。审计在 FastMCP 4.2.11 上强制 `PYTHONIOENCODING=cp936` 复现了 41 个 UTF-8 替换字符；设置 `FASTMCP_SHOW_SERVER_BANNER=false` 可消除（原报告 P1）。

## 决策

继续只使用 stdio 传输，并在 `run()` 调用 FastMCP 时显式传入 `show_banner=False`，由服务自己关闭面向终端的装饰横幅。

## 备选方案

- 只在 README 要求用户设置 `FASTMCP_SHOW_SERVER_BANNER=false`：否决。默认配置仍会损坏，把库的兼容成本转给用户。
- 要求设置 `PYTHONUTF8=1`：否决。改变整个进程的编码行为，不能保证每个客户端都注入该变量。
- 改为 HTTP/SSE 服务并开放本地端口：否决。扩大安全边界，也偏离 MCP 客户端拉起本地子进程的使用方式。

## 后果

- 服务不输出横幅；FastMCP 普通 stderr 日志为 ASCII，在 cp936 下可被客户端按 UTF-8 解码。
- 保留 stdio 单进程模型，不监听端口，不需要新增配置项。
- 依赖 FastMCP 的 `show_banner` 参数；依赖下限必须支持该参数，升级时回归测试 cp936 场景。
