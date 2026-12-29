#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingFlow 源码包生成器（仅标准库）。

生成 ``release/TradingFlow-<version>-source.zip``（顶层目录 ``TradingFlow-<version>-source/``）：
面向“保留源代码，以便日后维护和拓展功能性”。包含完整可运行/可测试/可重建的源码与文档：

  tradingflow/  main.py  config/  examples/  tests/  scripts/  packaging/  docs/  assets/
  requirements.txt  requirements-runtime.txt  README.md  QUICKSTART.md  使用说明.txt
  RISK_DISCLOSURE.md  .github/  .gitignore  以及包内 SOURCE_MANIFEST.txt

明确排除（避免把构建机状态/用户数据/密钥带入源码包）：
  .venv/ .tools/ build/ dist/ release/ var/ data/ factor_library/ browser-profile/ qa/ screenshots/
  __pycache__/ *.pyc/pyo .pytest_cache/ *.jsonl/*.log 用户数据 secrets.local.json *.local.json .env*
  （examples/secrets.local.example.json 是示例模板，会保留）

用法：
    .venv\\Scripts\\python.exe scripts\\build_source_zip.py
    .venv\\Scripts\\python.exe scripts\\build_source_zip.py --release-name v5.5
    .venv\\Scripts\\python.exe scripts\\build_source_zip.py --output D:\\Temp\\src.zip
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# 统一以 UTF-8 输出中文（避免 Windows 管道/控制台默认 GBK 造成乱码）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_ROOT = Path(__file__).resolve().parent.parent

# 允许进入源码包的顶层条目（白名单；release/build/dist/.venv/.tools/var 等不会进包）
SOURCE_INCLUDE = [
    "tradingflow",
    "main.py",
    "config",
    "examples",
    "tests",
    "scripts",
    "packaging",
    "docs",
    "assets",
    "requirements.txt",
    "requirements-runtime.txt",
    "README.md",
    "QUICKSTART.md",
    "CHANGELOG.md",
    "使用说明.txt",
    "RISK_DISCLOSURE.md",
    ".github",
    ".gitignore",
]

# 任意层级都排除的目录名（小写比较）
EXCLUDED_DIR_NAMES = {
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode",
    "node_modules", ".git", ".venv", "venv", ".tools", "build", "dist", "release",
    "var", "data", "browser-profile", "factor_library", "qa", "screenshots", "htmlcov",
}
# 任意层级都排除的文件名（小写比较）；secrets.local.example.json 不在其中（保留示例）
EXCLUDED_FILE_NAMES = {
    "secrets.local.json", ".env", ".env.local", ".coverage", "runtime_state.json",
    "thumbs.db", ".ds_store", "desktop.ini",
}
EXCLUDED_SUFFIXES = (
    ".pyc", ".pyo", ".log", ".jsonl", ".tmp", ".bak", ".swp",
    ".sqlite", ".sqlite3", ".db", ".pem", ".key", ".pfx", ".p12",
)


def _read_version(root: Path) -> str:
    try:
        text = (root / "tradingflow" / "version.py").read_text(encoding="utf-8")
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "1.0.0"


def _read_release_name(root: Path) -> str:
    try:
        text = (root / "tradingflow" / "version.py").read_text(encoding="utf-8")
        m = re.search(r'RELEASE_NAME\s*=\s*"([^"]+)"', text)
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


def _excluded(rel: str) -> bool:
    """rel 为 POSIX 相对路径；返回 True 表示不应进源码包。"""
    parts = rel.split("/")
    for part in parts[:-1]:
        pl = part.lower()
        if pl in EXCLUDED_DIR_NAMES or pl.endswith(".tmpdir"):
            return True
    name = parts[-1]
    nl = name.lower()
    if nl in EXCLUDED_FILE_NAMES or nl.startswith(".env"):
        return True
    if nl.endswith(".local.json"):
        return True
    if nl.endswith(EXCLUDED_SUFFIXES):
        return True
    if ".tmpdir" in nl or name.startswith(".~"):
        return True
    return False


def _collect(root: Path):
    """按白名单收集源码文件，返回 [(绝对路径, POSIX 相对路径)]（按相对路径排序）。"""
    out = []
    missing = []
    for item in SOURCE_INCLUDE:
        p = root / item
        if not p.exists():
            missing.append(item)
            continue
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            if not _excluded(rel):
                out.append((p, rel))
            continue
        for f in sorted(p.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(root).as_posix()
            if _excluded(rel):
                continue
            out.append((f, rel))
    if missing:
        raise SystemExit("[source] 缺少源码包必需顶层条目：%s" % ", ".join(missing))
    out.sort(key=lambda x: x[1])
    return out


def _manifest(version: str, entries, generated_utc: str, release_name: str = "") -> str:
    lines = [
        "TradingFlow v%s%s — 源码包清单（SOURCE MANIFEST）" % (version, (" / " + release_name) if release_name else ""),
        "生成时间(UTC): %s" % generated_utc,
        "文件数(不含本清单): %d" % len(entries),
        "",
        "本源码包包含完整的可运行 / 可测试 / 可重建工程：",
        "  tradingflow/  main.py  config/（默认模板）  examples/  tests/  scripts/",
        "  packaging/（PyInstaller spec、Inno Setup 脚本、版本资源、许可）  docs/  assets/",
        "  requirements.txt  requirements-runtime.txt  README.md  QUICKSTART.md  使用说明.txt",
        "  RISK_DISCLOSURE.md  .github/  .gitignore",
        "",
        "不包含：.venv/ .tools/ build/ dist/ release/ var/ 用户数据 / 密钥 / 日志 / 缓存",
        "（__pycache__、*.pyc、.pytest_cache、*.jsonl、*.log 等）；不含任何真实凭证。",
        "注意：config/ 只是默认模板；首次运行会复制到数据目录（源码默认 var/）。",
        "",
        "快速开始（Windows 10/11 x64，Python 3.9+）：",
        "  python -m venv .venv",
        "  .venv\\Scripts\\python.exe -m pip install -r requirements.txt",
        "  .venv\\Scripts\\python.exe main.py          # 原生 PySide6 窗口（默认数据目录 var\\）",
        "  .venv\\Scripts\\python.exe -m pytest -q     # 离线测试套件",
        "  powershell -ExecutionPolicy Bypass -File scripts\\dev.ps1   # 源码启动（-Headless 为 API 模式）",
        "",
        "重建发布产物（需本机已装 PyInstaller / PySide6；Inno Setup 6.7.4 可选，见 docs\\07-packaging.md）：",
        "  scripts\\build_all.ps1   # pytest → PyInstaller → 绿色版/安装源/zip → Inno → verify → SHA256 → 源码包",
        "",
        "文件清单（按路径排序；另含本 SOURCE_MANIFEST.txt）：",
    ]
    lines += ["  " + rel for _, rel in entries]
    lines.append("")
    return "\n".join(lines)


def _audit(names, prefix: str):
    """自检：返回违规条目列表（空 = 通过）。"""
    problems = []
    allowed_top = set(SOURCE_INCLUDE) | {"SOURCE_MANIFEST.txt"}
    for name in names:
        if not name.startswith(prefix + "/"):
            problems.append("outside-prefix: " + name)
            continue
        rel = name[len(prefix) + 1:]
        if not rel:
            continue
        parts = rel.split("/")
        if parts[0] not in allowed_top:
            problems.append("unexpected-top-level: " + rel)
        for part in parts[:-1]:
            if part.lower() in EXCLUDED_DIR_NAMES:
                problems.append("excluded-dir: " + rel)
        nl = parts[-1].lower()
        if nl in EXCLUDED_FILE_NAMES or nl.startswith(".env") or nl.endswith(".local.json"):
            problems.append("excluded-file: " + rel)
        if nl.endswith(EXCLUDED_SUFFIXES):
            problems.append("excluded-suffix: " + rel)
        if nl.startswith("tradingflowquant.exe"):
            problems.append("binary-exe: " + rel)
    return problems


def build(root: Path, output: Path, quiet: bool = False, release_name: str = "") -> int:
    version = _read_version(root)
    entries = _collect(root)
    prefix = "TradingFlow-%s%s-source" % (version, ("-" + release_name) if release_name else "")
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = _manifest(version, entries, generated_utc, release_name)

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        info = zipfile.ZipInfo(prefix + "/SOURCE_MANIFEST.txt", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        zf.writestr(info, manifest.encode("utf-8"))
        for path, rel in entries:
            zf.write(path, prefix + "/" + rel)

    # -------- 自检（不通过则删除输出并返回非零） --------
    problems = []
    with zipfile.ZipFile(output, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            problems.append("CRC 校验失败：" + str(bad))
        names = [n for n in zf.namelist() if not n.endswith("/")]
        if any(n.startswith("/") or re.match(r"^[A-Za-z]:", n) or ".." in n.split("/") for n in names):
            problems.append("存在绝对路径或路径穿越条目")
        problems += _audit(names, prefix)
        # 必需文件抽查
        for req in (
            "main.py", "tradingflow/app.py", "tradingflow/native/main_window.py", "tradingflow/native/chart.py",
            "tradingflow/native/studio.py", "tradingflow/native/backtest_view.py",
            "scripts/build_all.ps1", "scripts/verify_dist.py", "scripts/build_source_zip.py",
            "packaging/tradingflow.spec", "packaging/TradingFlow.iss",
            "docs/07-packaging.md", "docs/images/README.md",
            "tests/test_api.py", "config/ui.json", "examples/schemes/example_ema_rsi.json",
            "requirements.txt", "requirements-runtime.txt",
            "README.md", "QUICKSTART.md", "使用说明.txt", "RISK_DISCLOSURE.md",
            "CHANGELOG.md", "docs/CHANGELOG.md", "docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md",
            "docs/RELEASE_SIGNATURE.md", "docs/TakyTokoya-Release-Signing.cer",
            "scripts/sign_release.ps1", "scripts/finalize_release_signature.ps1",
            "scripts/verify_release_signature.ps1", "scripts/install_release_certificate.ps1",
            ".github/workflows/ci.yml", ".gitignore", "SOURCE_MANIFEST.txt",
        ):
            if prefix + "/" + req not in names:
                problems.append("缺少必需文件：" + req)
    if problems:
        try:
            output.unlink()
        except OSError:
            pass
        print("[source] 源码包自检失败（已删除输出）：", file=sys.stderr)
        for p in problems[:40]:
            print("   - " + p, file=sys.stderr)
        return 1

    size = output.stat().st_size
    sha = hashlib.sha256(output.read_bytes()).hexdigest()
    if not quiet:
        print("[source] 源码包：%s" % output)
        print("[source] 顶层目录：%s/；%d 个文件（另含 SOURCE_MANIFEST.txt）；%.2f MB" % (
            prefix, len(entries), size / 1048576.0))
        print("[source] SHA256：%s" % sha)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 TradingFlow 源码包（release\\TradingFlow-<version>-source.zip）")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="项目根目录（默认脚本所在工程的根）")
    parser.add_argument("--output", default="", help="输出 zip 路径（默认 <root>\\release\\TradingFlow-<version>-source.zip）")
    parser.add_argument("--release-name", default="", help="发行迭代名（如 v5.5），写入包名与 SOURCE_MANIFEST")
    parser.add_argument("--quiet", action="store_true", help="只输出错误")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    version = _read_version(root)
    release_name = str(args.release_name or _read_release_name(root)).strip()
    suffix = ("-" + release_name) if release_name else ""
    default_name = "TradingFlow-%s%s-source.zip" % (version, suffix)
    output = Path(args.output).resolve() if args.output else (root / "release" / default_name)
    return build(root, output, quiet=args.quiet, release_name=release_name)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except SystemExit:
        raise
    except Exception as exc:
        print("[source] 生成失败：%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        sys.exit(1)
