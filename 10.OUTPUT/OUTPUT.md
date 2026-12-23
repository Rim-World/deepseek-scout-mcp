# OUTPUT 登记

更新时间：2026-12-23 23:23

本目录只保留最近三个版本的最终构建产物。目前只有一个版本 `0.1.9`；由 `9.SRC` 的 Hatchling 配置构建，构建命令为在项目根目录执行 `uv build --directory 9.SRC --out-dir 10.OUTPUT/0.1.9`。`10.OUTPUT/0.1.9/.gitignore` 只允许本文件、自身与 wheel/sdist 进入 Git，其他临时输出不跟踪。

## 0.1.9

| 名称 | 放入时间 | 版本号 | 大小（KB） | SHA-256 | 说明 |
| --- | --- | --- | --- | --- | --- |
| deepseek_scout_mcp-0.1.9-py3-none-any.whl | 2026-12-23 23:19 | 0.1.9 | 13.72 | `d0b6b908e79f911f949c2e8b1a88d6b3b24a8b0963555ce584380b83dcbd0ca3` | 纯 Python wheel；包含 `deepseek_scout_mcp` 四个源码文件、METADATA、entry_points、许可证与 RECORD |
| deepseek_scout_mcp-0.1.9.tar.gz | 2026-12-23 23:19 | 0.1.9 | 109.65 | `042fe7b3dfa1a5bec39da5bab9e74a0051ee25468f551977de8eb92d75c5b8b6` | sdist；含源码、测试、README、CHANGELOG、许可证、pyproject、锁文件与打包元数据 |

## 已验证的安装与运行

- 在项目外临时虚拟环境中离线安装该 wheel，解析并安装全部运行时依赖成功；`importlib.metadata.version("deepseek-scout-mcp")` 与 `deepseek_scout_mcp.__version__` 都是 `0.1.9`，导入路径位于该独立虚拟环境的 `site-packages`，不指向源码目录。
- 该 wheel 安装目录中的 `server.py` 与构建源 `9.SRC/src/deepseek_scout_mcp/server.py` SHA-256 同为 `44bca1b82156d9804dbdf774c52ee00488e11d7b2d898399d2d280a8b5cec5f8`。通过轮子安装后的 `deepseek-scout-mcp.exe` 控制台入口完成一次真实 Search 调用，结果见 `8.TEST/0.1.9/wheel-smoke.log`。
- wheel 没有打包测试或 docs；它们只存在于源码与仓库，不膨胀运行时安装。
