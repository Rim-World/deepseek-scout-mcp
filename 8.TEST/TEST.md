# TEST 登记

更新时间：2026-12-24 00:06

本目录只保存测试工具、测试数据与验证工件；集成进源码的 `9.SRC/tests` 不在此逐文件登记。根 `.gitignore` 排除 `**/raw/`，因此含本机临时路径的原始日志只留在本地，标注为「可上传」的文件是去掉本机路径后的完整副本或脱敏摘要。测试不读取项目外 Key 文件；真实官方调用的限量实测由本地脚本单独执行。

## 门禁工具（CI-CD）

| 文件 | 用途 |
| --- | --- |
| `CI-CD/check_repository.py` | 本地手动与 GitHub Actions 运行的结构、唯一源码树、版本、AST 网络边界、Markdown 本地链接、文档事实、敏感信息扫描与产物登记门禁；不随版本清理。本地模式额外核对被忽略的本地目录与 prompt 快照；检测到 `GITHUB_ACTIONS=true` 时只用全新克隆可复现的内容检查，不把应忽略目录缺失误判为失败 |

运行：在项目根目录执行 `python 8.TEST/CI-CD/check_repository.py`。

## 集成测试（不登记）

`9.SRC/tests` 的 `test_server_unit.py` 覆盖参数、Key、状态码、超时参数、`allow_redirects=False`、退避、Retry-After（含最后一次尝试才超限）、错误摘要和成功透传。`test_stdio_e2e.py` 用真实 MCP stdio 子进程与本机回环假上游覆盖握手、Schema、成功路径、缺 Key、非法参数、上游错误、重试、真实302不跟随、非 JSON、cp936 stderr 和实际读取超时。`mcp_harness.py` 与 `_mcp_child.py` 是这些测试的本地工具，不进入发布 wheel。

## 0.1.9

| 文件名 | 创建时间 | 是否清理 | 文件大小（KB） | 用途 | 引用和复用（是/否） |
| --- | --- | --- | --- | --- | --- |
| baseline-0.1.8-red.log | 2026-12-23 23:19 | 否 | 105.25 | 0.1.8 原始行为上的完整失败测试日志脱敏副本；68 failed、12 passed、退出码 1，证明测试先于修复且原始行为失败 | 是 |
| final-pytest.log | 2026-12-23 23:19 | 否 | 0.54 | 历史：首次修复后、重定向防线增加前的完整 pytest 摘要；80 passed、退出码 0，对应提交 063f926 阶段 | 是 |
| live-smoke.log | 2026-12-23 23:21 | 否 | 1.42 | 历史：通过已安装控制台入口的真实官方调用摘要；2 次成功（搜索、抓取）和 1 次 401 映射验证，无 Key 明文与原始外部正文 | 是 |
| wheel-smoke.log | 2026-12-23 23:22 | 否 | 0.88 | 历史：首次 wheel 构建的控制台入口真实 Search 成功；该构建早于重定向修复，最终 wheel 证据见 `wheel-smoke-v2.log` | 是 |
| final-gates.log | 2026-12-23 23:24 | 否 | 0.18 | 历史：首次门禁完整输出；494 项检查通过、退出码 0 | 是 |
| final-gates-v2.log | 2026-12-23 23:27 | 否 | 0.20 | 历史：提交号回填与文档补充后的重跑；522 项检查通过、退出码 0 | 是 |
| final-gates-v3.log | 2026-12-24 00:05 | 否 | 0.58 | 最终验收树门禁：本地完整模式596项、CI可复现模式592项均通过、退出码0；计数绑定本候选文件集与链接树 | 是 |
| ci-run-063f926.log | 2026-12-23 23:32 | 否 | 0.74 | 历史：GitHub Actions run 51369601548；revision 063f926 上 Python 3.12/3.14 × Ubuntu/Windows 与 Repository gate 全部成功、各源码 job 为80 passed | 是 |
| ci-run-d3468f2.log | 2026-12-23 23:52 | 否 | 0.99 | 最终代码 GitHub Actions run 51373741388；提交 d3468f2 上锁定依赖 fastmcp4.1.0/mcp2.3.0/pydantic2.14.1，4 个源码 job 各 82 passed，Repository gate CI 模式 554 项通过 | 是 |
| final-pytest-v2.log | 2026-12-23 23:46 | 否 | 0.66 | 历史：d3468f2 冻结代码（重定向不跟随与末次 Retry-After 上限）的完整 pytest 摘要脱敏副本；82 passed in 38.50s、退出码 0 | 是 |
| final-pytest-v3.log | 2026-12-24 00:01 | 否 | 0.64 | 最终验收树（另含审阅建议的回环 Location 测试、计量说明与 ADR 留痕）的 pytest 摘要；82 passed in 33.05s、退出码 0 | 是 |
| live-smoke-v2.log | 2026-12-23 23:48 | 否 | 1.45 | 最终代码通过可编辑安装控制台入口的真实官方调用摘要；Search、Fetch 成功，真实401映射正确，无 Key 或原始外部正文 | 是 |
| wheel-smoke-v2.log | 2026-12-23 23:47 | 否 | 0.92 | 最终重建 wheel 在独立 wheel-venv 中安装后的控制台真实 Search 成功；安装 server.py 与源码 SHA-256 同为 `1b001b...`，stderr合法UTF-8 | 是 |
| `raw/baseline-0.1.8-red-first-run.log` | 2026-12-23 23:07 | 否 | 104.63 | 首次红测原始日志；含本机路径未脱敏，被 .gitignore 排除，仅本地保留 | 否 |
| `raw/baseline-0.1.8-red-v2.log` | 2026-12-23 23:08 | 否 | 105.26 | 修正测试对象身份断言后的第二次红测原始日志；含本机解释器路径，仅本地保留 | 否 |
| `raw/final-pytest-raw.log` | 2026-12-23 23:18 | 否 | 0.39 | 历史首次修复的原始完整日志，含项目外临时解释器路径，仅本地保留 | 否 |
| `raw/final-pytest-v2-raw.log` | 2026-12-23 23:46 | 否 | 0.44 | 最终代码的原始完整日志，含项目外临时解释器路径，仅本地保留 | 否 |
| `raw/final-pytest-v3-raw.log` | 2026-12-24 00:00 | 否 | 0.47 | 最终验收树的原始完整日志，含项目外临时解释器路径，仅本地保留 | 否 |

文件大小按 1024 字节为 1 KB 的 KiB 值记录到两位小数。原始测试输出与脱敏副本的区别只有本机临时路径被替换成 `<REPO>`、`<AUDIT_VENV_PY>`、`<AUDIT_TEMP>` 等占位符，以及顶部增加脱敏说明。原始日志没有被删除；脱敏副本可由原始文件复核。
