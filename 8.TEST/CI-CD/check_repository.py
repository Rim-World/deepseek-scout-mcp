#!/usr/bin/env python3
"""Local and CI gate for structure, versions, links, secrets, and source boundaries."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_VERSION = "0.1.9"
ERRORS: list[str] = []
CHECKS = 0
# GitHub Actions checks a fresh clone, which intentionally lacks ignored local material.
CI_MODE = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
BINARY_SUFFIXES = {
    ".whl",
    ".gz",
    ".zip",
    ".png",
    ".ico",
    ".jpg",
    ".jpeg",
    ".gif",
    ".exe",
    ".dll",
}

REQUIRED = [
    ".gitattributes",
    ".gitignore",
    ".github/workflows/ci.yml",
    "AGENTS.md",
    "README.md",
    "1.PRD/PRD.md",
    "1.PRD/001-项目目标与需求.md",
    "2.PLANS/PLANS.md",
    "2.PLANS/001-G-0.1.9仓库体系与可靠性整改.md",
    "3.DOCS/DOCS.md",
    "3.DOCS/001-R-0.1.8原始版本审阅与实测报告.md",
    "4.ADR/ADR.md",
    "4.ADR/001-源码迁入9.SRC并保留fork历史.md",
    "4.ADR/002-HTTP调用统一走有界重试与ToolError.md",
    "4.ADR/003-保持stdio并禁用FastMCP启动横幅.md",
    "4.ADR/004-仅通过GitHub-fork交付0.1.9.md",
    "4.ADR/005-日期字段原样透传.md",
    "4.ADR/006-不跟随重定向并补全终止尝试的Retry-After说明.md",
    "5.SDD/SDD.md",
    "5.SDD/001-总体设计.md",
    "5.SDD/002-工具服务组件.md",
    "6.SPEC/SPEC.md",
    "6.SPEC/001-对外接口与运行规范.md",
    "7.ChangeLog/ChangeLog.md",
    "7.ChangeLog/001-版本日志.md",
    "8.TEST/TEST.md",
    "8.TEST/CI-CD/check_repository.py",
    "9.SRC/.gitignore",
    "9.SRC/.python-version",
    "9.SRC/CHANGELOG.md",
    "9.SRC/LICENSE",
    "9.SRC/README.md",
    "9.SRC/pyproject.toml",
    "9.SRC/src/deepseek_scout_mcp/__init__.py",
    "9.SRC/src/deepseek_scout_mcp/__main__.py",
    "9.SRC/src/deepseek_scout_mcp/main.py",
    "9.SRC/src/deepseek_scout_mcp/server.py",
    "9.SRC/tests/conftest.py",
    "9.SRC/tests/mcp_harness.py",
    "9.SRC/tests/_mcp_child.py",
    "9.SRC/tests/test_server_unit.py",
    "9.SRC/tests/test_stdio_e2e.py",
    "9.SRC/uv.lock",
    "10.OUTPUT/OUTPUT.md",
    "TOOLS/TOOLS.md",
]


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        ERRORS.append(message)


def git_candidates() -> list[str]:
    command = [
        "git",
        "-C",
        str(ROOT),
        "-c",
        "core.quotepath=false",
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "-z",
    ]
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return sorted(item for item in result.stdout.decode("utf-8").split("\0") if item)


def strip_fenced_blocks(markdown: str) -> str:
    kept: list[str] = []
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            kept.append("")
            continue
        kept.append("" if fenced else line)
    return "\n".join(kept)


def check_structure(candidates: set[str]) -> None:
    for relative in REQUIRED:
        check(relative in candidates, f"required file is missing from git candidates: {relative}")
        path = ROOT / relative
        check(path.exists() and path.stat().st_size > 0, f"required file is empty or absent on disk: {relative}")

    if not CI_MODE:
        for local_dir in ("1.PRD/用户prompt", "PRIVACY", "TMP"):
            check((ROOT / local_dir).is_dir(), f"local ignored directory is missing: {local_dir}")
        prompt = ROOT / "1.PRD/用户prompt/0001.md"
        check(prompt.is_file() and prompt.stat().st_size > 0, "current prompt snapshot 0001.md is missing")

    for forbidden in ("1.PRD/用户prompt/", "PRIVACY/", "TMP/"):
        leaked = sorted(item for item in candidates if item.startswith(forbidden))
        check(not leaked, f"ignored local material would enter git: {leaked}")
    raw = sorted(item for item in candidates if "/raw/" in item or item.endswith(".raw.log"))
    check(not raw, f"raw test artifacts would enter git: {raw}")

    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for required_rule in ("/1.PRD/用户prompt/", "/PRIVACY/", "/TMP/", "**/raw/", "*.raw.log", ".env"):
        check(required_rule in ignore, f".gitignore lacks required rule: {required_rule}")

    outputs = ROOT / "10.OUTPUT" / EXPECTED_VERSION
    wheels = sorted(outputs.glob("*.whl"))
    sdists = sorted(outputs.glob("*.tar.gz"))
    check(len(wheels) == 1, f"expected one wheel in 10.OUTPUT/{EXPECTED_VERSION}")
    check(len(sdists) == 1, f"expected one sdist in 10.OUTPUT/{EXPECTED_VERSION}")
    for artifact in wheels + sdists:
        check(EXPECTED_VERSION in artifact.name, f"artifact filename lacks version {EXPECTED_VERSION}: {artifact.name}")
        check(str(PurePosixPath(artifact.relative_to(ROOT))) in candidates, f"artifact is not tracked/candidate: {artifact.name}")
    evidence = ROOT / "8.TEST" / EXPECTED_VERSION
    logs = [
        path
        for path in evidence.glob("*.log")
        if path.is_file() and path.stat().st_size > 0
    ]
    check(len(logs) >= 2, "expected at least two non-empty sanitized test evidence logs")


def find_server_version(tree: ast.Module) -> str | None:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    return None


def dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def check_code_contract() -> None:
    pyproject = tomllib.loads((ROOT / "9.SRC/pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    check(project["name"] == "deepseek-scout-mcp", "project name drifted")
    check(project["version"] == EXPECTED_VERSION, "pyproject version drifted")
    check(project["requires-python"] == ">=3.12", "requires-python drifted from >=3.12")
    dependencies = project.get("dependencies", [])
    for required in ("fastmcp>=4.1.0", "pydantic>=2", "requests>=2.31.0"):
        check(required in dependencies, f"direct dependency missing: {required}")
    check(project.get("scripts", {}).get("deepseek-scout-mcp") == "deepseek_scout_mcp:run", "console entry point drifted")

    server_path = ROOT / "9.SRC/src/deepseek_scout_mcp/server.py"
    tree = ast.parse(server_path.read_text(encoding="utf-8"), filename=str(server_path))
    runtime_version = find_server_version(tree)
    check(runtime_version == EXPECTED_VERSION, f"runtime __version__ is {runtime_version!r}")

    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    request_calls: list[tuple[str, str]] = []
    for name, function in functions.items():
        for node in ast.walk(function):
            if isinstance(node, ast.Call):
                target = dotted_name(node.func)
                if target.startswith("requests."):
                    request_calls.append((name, target))
    check(len(request_calls) == 1, f"expected exactly one requests call in source, got {request_calls}")
    check(
        all(function == "_request_json" and target == "requests.post" for function, target in request_calls),
        f"HTTP call escaped _request_json: {request_calls}",
    )
    check("_request_json" in functions, "_request_json function is missing")

    all_targets = {
        dotted_name(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    for forbidden_call in ("requests.get", "requests.request", "requests.put", "requests.delete", "urlopen"):
        check(forbidden_call not in all_targets, f"forbidden outbound call found: {forbidden_call}")

    run_node = functions.get("run")
    check(run_node is not None, "run() is missing")
    run_calls = [
        node
        for node in ast.walk(run_node)
        if isinstance(node, ast.Call) and dotted_name(node.func) == "mcp.run"
    ] if run_node else []
    check(len(run_calls) == 1, "run() must call mcp.run exactly once")
    if run_calls:
        keywords = {keyword.arg: ast.literal_eval(keyword.value) for keyword in run_calls[0].keywords if keyword.arg}
        check(keywords.get("transport") == "stdio", "run() no longer uses stdio")
        check(keywords.get("show_banner") is False, "run() no longer disables the FastMCP banner")

    imports = {
        alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(name=node.module or "")])
    }
    for forbidden_import in ("sqlite3", "shelve", "pickle", "http", "flask", "fastapi"):
        check(forbidden_import not in imports, f"forbidden module import in server.py: {forbidden_import}")

    init_tree = ast.parse((ROOT / "9.SRC/src/deepseek_scout_mcp/__init__.py").read_text(encoding="utf-8"))
    exported = {
        alias.name
        for node in init_tree.body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    check({"run", "__version__"} <= exported, "__init__.py must export run and __version__")

    lock = (ROOT / "9.SRC/uv.lock").read_text(encoding="utf-8")
    check('name = "deepseek-scout-mcp"\nversion = "0.1.9"' in lock, "uv.lock does not pin deepseek-scout-mcp 0.1.9")
    check('name = "pytest"' in lock, "uv.lock lacks development test dependency pytest")


def check_markdown_links(markdown_paths: list[Path]) -> None:
    link_pattern = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    for path in markdown_paths:
        text = strip_fenced_blocks(path.read_text(encoding="utf-8"))
        for match in link_pattern.finditer(text):
            raw_target = match.group(1).strip()
            if raw_target.startswith("<") and ">" in raw_target:
                raw_target = raw_target[1 : raw_target.index(">")]
            else:
                raw_target = raw_target.split(" ", 1)[0]
            if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target_path = raw_target.split("#", 1)[0]
            if not target_path:
                continue
            resolved = (ROOT / target_path.lstrip("/")) if target_path.startswith("/") else (path.parent / target_path)
            resolved = resolved.resolve()
            check(
                resolved.exists(),
                f"broken local Markdown link in {path.relative_to(ROOT)}: {raw_target}",
            )


def check_docs(candidates: list[str]) -> None:
    source_readme = (ROOT / "9.SRC/README.md").read_text(encoding="utf-8")
    for expected_text in (
        "0.1.9",
        "1～10000",
        "8192",
        "10 秒",
        "60 秒",
        "100 QPS",
        "25 QPS",
        "isError=true",
        "Retry-After",
        "+08:00",
        "0.1.7",
    ):
        check(expected_text in source_readme, f"source README lacks current fact: {expected_text}")
    for stale_text in ("1～128", "各 **5 QPS**", "各 5 QPS", "运行时依赖只有 `fastmcp` 与 `requests`"):
        check(stale_text not in source_readme, f"source README contains stale claim: {stale_text}")
    check("show_banner=False" in source_readme, "source README does not document disabled banner")
    check("pydantic" in source_readme and "requests" in source_readme, "source README dependency list incomplete")
    check("官方文档" in source_readme and "UTC" in source_readme, "source README misses official date statement")

    changelog = (ROOT / "9.SRC/CHANGELOG.md").read_text(encoding="utf-8")
    check(f"## [{EXPECTED_VERSION}]" in changelog, "source CHANGELOG lacks current version section")
    internal_log = (ROOT / "7.ChangeLog/001-版本日志.md").read_text(encoding="utf-8")
    check(EXPECTED_VERSION in internal_log, "internal version log lacks current version")

    spec_text = (ROOT / "6.SPEC/001-对外接口与运行规范.md").read_text(encoding="utf-8")
    clause_ids = re.findall(r"^- \*\*(SP-\d{3})\*\*", spec_text, flags=re.MULTILINE)
    expected_ids = [f"SP-{number:03d}" for number in range(1, 36)]
    check(clause_ids == expected_ids, f"SPEC clause sequence drifted: {clause_ids}")
    check("已验证" in (ROOT / "6.SPEC/SPEC.md").read_text(encoding="utf-8"), "SPEC trace has no verified status")

    prd_text = (ROOT / "1.PRD/001-项目目标与需求.md").read_text(encoding="utf-8")
    requirement_ids = re.findall(r"^### (RQ-\d{3}) ", prd_text, flags=re.MULTILINE)
    check(requirement_ids == [f"RQ-{number:03d}" for number in range(1, 13)], "PRD requirement sequence drifted")
    check("已验收" in prd_text, "PRD has no accepted requirement")

    markdown_paths = sorted(
        ROOT / item
        for item in candidates
        if item.lower().endswith(".md") and (ROOT / item).exists()
    )
    check_markdown_links(markdown_paths)


def check_secrets(candidates: list[str]) -> None:
    patterns: list[tuple[str, re.Pattern[str]]] = [
        ("windows-user-path", re.compile(r"(?i)\b[A-Z]:[\\/]Users[\\/][^\\/\s\"'<>|]+")),
        ("posix-home-path", re.compile(r"(?<![A-Za-z0-9])/(?:Users|home)/[^/\s\"'<>]+")),
        ("private-key-block", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
        ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})\b")),
        ("short-lived-api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ]
    forbidden_names = {".env", "api_key.txt", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
    for item in candidates:
        pure = PurePosixPath(item)
        path = ROOT / item
        if pure.name in forbidden_names or pure.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}:
            check(False, f"forbidden credential-like filename is a git candidate: {item}")
        if pure.suffix.lower() in BINARY_SUFFIXES or not path.exists():
            continue
        raw = path.read_bytes()
        check(b"\x00" not in raw, f"unexpected binary file in git candidates: {item}")
        if b"\x00" in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            check(False, f"text candidate is not valid UTF-8: {item}")
            continue
        for label, pattern in patterns:
            check(pattern.search(text) is None, f"{label} pattern found in git candidate: {item}")


def main() -> int:
    candidates = git_candidates()
    candidate_set = set(candidates)
    check_structure(candidate_set)

    project_roots = [item for item in candidates if PurePosixPath(item).name == "pyproject.toml"]
    check(project_roots == ["9.SRC/pyproject.toml"], f"source is not unique: pyproject paths {project_roots}")
    servers = [item for item in candidates if item.endswith("/deepseek_scout_mcp/server.py")]
    check(servers == ["9.SRC/src/deepseek_scout_mcp/server.py"], f"server.py is not unique: {servers}")
    check(not any(item.startswith("src/") for item in candidates), "legacy root src/ reappeared")
    check(not any(item in {"pyproject.toml", "uv.lock"} for item in candidates), "legacy root packaging files reappeared")

    check_code_contract()
    check_docs(candidates)
    check_secrets(candidates)

    if ERRORS:
        print(f"FAILED: {len(ERRORS)} problem(s) after {CHECKS} checks")
        for error in ERRORS:
            print(f"- {error}")
        return 1
    mode = "CI fresh-clone" if CI_MODE else "local complete"
    print(f"PASS: {CHECKS} repository checks passed ({mode} mode)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
