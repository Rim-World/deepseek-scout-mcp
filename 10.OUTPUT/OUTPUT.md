# OUTPUT 登记

更新时间：2026-12-24 00:02

本目录只保留最近三个版本的最终构建产物。目前只有一个版本 `0.1.9`；由 `9.SRC` 的 Hatchling 配置构建，构建命令为在项目根目录执行 `uv build --directory 9.SRC --out-dir 10.OUTPUT/0.1.9`。`10.OUTPUT/0.1.9/.gitignore` 只允许本文件、自身与 wheel/sdist 进入 Git，其他临时输出不跟踪。

## 0.1.9

| 名称 | 放入时间 | 版本号 | 大小（KB） | SHA-256 | 说明 |
| --- | --- | --- | --- | --- | --- |
| deepseek_scout_mcp-0.1.9-py3-none-any.whl | 2026-12-24 00:01（最终重建） | 0.1.9 | 14.36 | `b36abdbf0f476a682fd27d9a74a3d044a2792afe18fe27b916b6f61ebc87dfa3` | 纯 Python wheel；包含 `deepseek_scout_mcp` 四个源码文件、METADATA、entry_points、许可证与 RECORD |
| deepseek_scout_mcp-0.1.9.tar.gz | 2026-12-24 00:01（最终重建） | 0.1.9 | 110.49 | `361122accf37d1fba59225840e043e4bae424c697e0394a1e9225e4cef720354` | sdist；含源码、测试、README、CHANGELOG、许可证、pyproject、锁文件与打包元数据 |

## 已验证的安装与运行

- 在项目内被忽略的 `TMP/0.1.9/wheel-venv` 独立临时虚拟环境中（由标准库 `venv` 新建，离线安装构建出的 wheel 及其依赖）安装成功；`importlib.metadata.version("deepseek-scout-mcp")` 与 `deepseek_scout_mcp.__version__` 都是 `0.1.9`，导入路径位于该环境的 `site-packages`，不指向源码目录。
- 最终重建的 wheel 已重新离线安装。其中 `server.py` 与构建源 `9.SRC/src/deepseek_scout_mcp/server.py` 字节一致，SHA-256 同为 `1b001bcd9ce2e8341813d85933e12eb4813bdc1ce1c40a759f66296014f76c40`；METADATA 包含最终 README 的计费风险、Key 边界、重定向与 FastMCP 4.1.0 说明。
- `8.TEST/0.1.9/wheel-smoke-v2.log` 的真实 Search 是在独立安装上一构建（wheel SHA-256 `cbc0f0ba...`）时执行；随后为独立审阅建议更新了 README、CHANGELOG 和测试，服务器源码字节未变，重新构建得到本表最终 wheel 并重新离线安装，确认 `server.py` 哈希相同与 METADATA 更新，未为纯文档重建再次计费。历史轮日志保留在 `8.TEST/0.1.9` 并标注为历史，不与最终产物混淆。大小按 1024 字节为 1 KB 记录到两位小数。
- wheel 没有打包测试或 docs；它们只存在于源码与仓库，不膨胀运行时安装。
