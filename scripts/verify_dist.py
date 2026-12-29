#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingFlow 发布产物校验器（离线、只读、无第三方依赖）。

检查对象：
  * release\\TradingFlow-portable\\          绿色版目录（必须带 .portable）
  * release\\TradingFlow-installer-src\\     安装源目录（不得带 .portable）
  * release\\TradingFlow-*-win64-portable.zip 便携 zip（无需解压，直接读 zip 条目）
  * release\\TradingFlow-*-source.zip         源码包（含 tradingflow/tests/scripts/docs 等，供二次开发；
                                               顶层 TradingFlow-<version>-source/；不含 release/build/.tools/密钥）

校验内容：
  1. 必需文件/目录完整：exe、_internal、PySide6/Qt 运行库与 qwindows 平台插件、
     config_template、examples、logs、docs、说明文档；
  2. 禁止项：真实密钥/本地凭证 secrets.local.json、*.local.json、.env、.tools、.venv、
     tests、var、data/plugins/用户数据、*.jsonl、*.log、*.pyc、*.sqlite3 等；
     旧 Web 静态资源（web/、_internal/web/）、旧截图（screenshots/、release qa 目录）、
     未使用的 Qt Addons（WebEngine/QtQuick/QtQml/Qt3D/QtCharts 等）、旧版产物指纹
     （如 e95d3def）也一律禁止；
  3. 凭证内容扫描（高置信度通用模式，不写死任何真实 key；可另用 --extra-fragment 或
     环境变量 TRADINGFLOW_VERIFY_FRAGMENTS 检查指定片段，脚本不保存这些片段）；
  4. zip 完整性（CRC 校验、路径穿越、单一顶层目录、.portable 标记）。
  5. 源码包校验（`*-source.zip`）：顶层白名单、必需源码/脚本/文档、无 .venv/.tools/build/dist/release/
     var/data/缓存/日志/密钥；同样做凭证内容扫描与 PNG 截图校验。

退出码：0 = 全部通过；1 = 存在错误；2 = 参数/读取异常。

用法：
    .venv\\Scripts\\python.exe scripts\\verify_dist.py
    .venv\\Scripts\\python.exe scripts\\verify_dist.py release\\TradingFlow-portable release\\TradingFlow-installer-src
    .venv\\Scripts\\python.exe scripts\\verify_dist.py release\\TradingFlow-1.0.0-win64-portable.zip
    .venv\\Scripts\\python.exe scripts\\verify_dist.py --extra-fragment "my_key_prefix"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile
from pathlib import Path

# 统一以 UTF-8 输出中文（避免 Windows 管道/控制台默认 GBK 造成乱码）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / "release"


def _read_version() -> str:
    try:
        text = (ROOT / "tradingflow" / "version.py").read_text(encoding="utf-8")
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "1.0.0"


VERSION = _read_version()

# ---- 必需文件（相对发布根目录，POSIX 风格）----------------------------------
REQUIRED_FILES = [
    "TradingFlow.exe",
    "README.md",
    "QUICKSTART.md",
    "使用说明.txt",
    "RISK_DISCLOSURE.md",
    "LICENSE.txt",
    "assets/tradingflow.png",
    "assets/tradingflow.ico",
    "docs/01-architecture.md",
    "docs/02-modules.md",
    "docs/03-extension-interfaces.md",
    "docs/04-ui-guide.md",
    "docs/05-add-exchange.md",
    "docs/06-add-factor.md",
    "docs/07-packaging.md",
    "config_template/app.json",
    "config_template/exchanges.json",
    "config_template/instruments.json",
    "config_template/live.json",
    "config_template/risk.json",
    "config_template/backtest.json",
    "config_template/exchanges.json",
    "config_template/indicators.json",
    "config_template/data_sources.json",
    "config_template/symbols.json",
    "config_template/ui.json",
    "config_template/favorites.json",
    "config_template/schemes/trend_momentum.json",
    "config_template/schemes/mean_reversion.json",
    "config_template/schemes/liquidity_pulse.json",
    "examples/secrets.local.example.json",
    "examples/schemes/example_ema_rsi.json",
    "examples/schemes/README.md",
    "examples/plugins/exchanges/template_exchange.py",
    "examples/plugins/datasources/template_datasource.py",
    "examples/plugins/datasources/sample_data/BTC-USDT-SWAP_5m.csv",
    "examples/indicators/smart_money_pulse.py",
    "logs/README.md",
    "_internal/config/app.json",
    "_internal/config/data_sources.json",
    "_internal/config/exchanges.json",
    "_internal/config/instruments.json",
    "_internal/config/live.json",
    "_internal/config/ui.json",
    "_internal/config/indicators.json",
    "_internal/config/schemes/liquidity_pulse.json",
    "_internal/docs/01-architecture.md",
    "_internal/docs/07-packaging.md",
    "_internal/examples/plugins/exchanges/template_exchange.py",
    "_internal/examples/plugins/datasources/template_datasource.py",
    "_internal/examples/schemes/example_ema_rsi.json",
    "_internal/examples/indicators/smart_money_pulse.py",
    "_internal/examples/secrets.local.example.json",
"_internal/assets/tradingflow.ico",
"_internal/assets/tradingflow.png",
# v5.1 修复：社区指标库必须随包（否则 _internal 内社区库为空）
"_internal/tradingflow/indicators/community_library.json",
]

# 只允许出现在 logs/ 的文件
LOGS_ALLOWED = {"logs/README.md", "logs/.gitkeep"}

# ---- PySide6 / Qt 运行时（PyInstaller onedir 实际布局：_internal\\PySide6\\...）------
# 不写死单一绝对路径：按 basename / 目录后缀匹配，兼容 PyInstaller 不同小版本的目录布局
# （例如 _internal\PySide6\plugins\platforms\qwindows.dll 或 _internal\PySide6\Qt\plugins\...）。
QT_PLUGIN_BASENAME = "qwindows.dll"
QT_REQUIRED_DLL_BASENAMES = ("qt6core.dll", "qt6gui.dll", "qt6widgets.dll")
# 未使用的 Qt Addons（原生界面只使用 QtCore/QtGui/QtWidgets + QPainter 自绘图表）。
QT_FORBIDDEN_ADDON_PREFIXES = (
    "qt6webengine", "qt6quick", "qt6qml", "qt63d", "qt6charts",
    "qt6datavisualization", "qt6multimedia", "qt6graphs", "qt6pdf",
)

# 旧版（Web 时代）产物/截图/QA 报告指纹：出现即视为旧内容混入（不区分大小写）。
LEGACY_CONTENT_FRAGMENTS = ("e95d3def",)

# 新原生 UI 的文档截图（docs/images/；由 lead 提供，native-docs 的 README 引用）。
EXPECTED_DOC_IMAGES = (
    "01-terminal.png",
    "02-depth-chart.png",
    "03-factor-studio.png",
    "04-backtest-report.png",
    "05-order-confirm.png",
    "06-orderbook.png",
    "07-favorites.png",
    "08-backtest-mode.png",
    "09-settings.png",
    # v2 增强新增截图（全量标的 / 交易所 API / 智能体 API / AI 分析 / 独立回测窗口）
    "10-symbol-browser.png",
    "11-settings-exchange.png",
    "12-settings-ai.png",
    "13-ai-analysis.png",
    "14-popout-backtest.png",
    # v3 图表/指标增强新增截图（指标设置窗口 / 指标叠加 / 未完成 K 线悬停 OHLC）
    "15-indicators-settings.png",
    "16-indicators-chart.png",
    "17-hover-incomplete-ohlc.png",
    # v4 增强新增截图（AI 优化 / 图形化关联 / AI 自定义指标 / 杠杆同步）
    "18-ai-optimize.png",
    "19-graphical-editor.png",
    "20-graphical-editor-nested.png",
    "21-ai-indicator-dialog.png",
    "22-ai-indicator-preview.png",
    "23-custom-indicator-chart.png",
    "24-leverage-ticket.png",
    "25-symbol-browser-leverage.png",
    # v4.1 增强新增截图（AI 生成自定义因子 / 杠杆悬浮选择）
    "26-ai-factor-dialog.png",
    "27-ai-factor-formula-mode.png",
    "28-ai-factor-graph.png",
    "29-leverage-popup.png",
    "30-leverage-popup-error.png",
    # v4.2 增强新增截图（本地因子库 / 图形化多选右键关联 / 回测区间 / 图表回放）
    "31-factor-library.png",
    "32-graph-relation-popup.png",
    "33-graph-relation-result.png",
    "34-backtest-range.png",
    "35-chart-replay.png",
    "36-chart-replay-backtest.png",
    # v4.3 新增截图（回测同步实盘 OKX / 全部历史 K 线）
    "37-backtest-live-sync.png",
    "38-all-history.png",
    "39-all-history-loading.png",
    "40-all-history-replay.png",
    # v4.4 新增截图（大 K 线数量回测 16,000 根）
    "41-backtest-16000.png",
    # v4.6 新增截图（回测年化收益 / 多仓空仓分别盈利）
    "42-annualized-return.png",
    # v5.0 新增截图（自定义指标中心 / Pine SuperTrend / 指标编辑器 / 因子公式编辑 / 因子公式库）
    "43-community-indicators.png",
    "44-pine-supertrend.png",
    "45-indicator-editor.png",
    "46-factor-formula-editor.png",
    "47-factor-formula-library.png",
    # v5.1 新增截图（因子公式编辑页 ↔ 公式库 联动入口）
    "48-factor-edit-link.png",
)

# ---- 源码包（release/TradingFlow-<version>-source.zip）----------------------
# 供用户保留源代码、日后维护与扩展；顶层白名单避免把 .venv/.tools/build/dist/release/var
# 等构建机状态带入；tests/ 在源码包中是必需的（与发行包相反，发行包禁止 tests）。
SOURCE_ALLOWED_TOP = {
    "tradingflow", "main.py", "config", "examples", "tests", "scripts", "packaging",
    "docs", "assets", "requirements.txt", "requirements-runtime.txt",
    "README.md", "QUICKSTART.md", "CHANGELOG.md", "使用说明.txt", "RISK_DISCLOSURE.md",
    ".github", ".gitignore", "SOURCE_MANIFEST.txt",
}
SOURCE_REQUIRED_FILES = [
    "main.py",
    "tradingflow/__init__.py",
    "tradingflow/app.py",
    "tradingflow/version.py",
    "tradingflow/indicators/worker.py",
    "tradingflow/native/__init__.py",
    "tradingflow/native/bridge.py",
    "tradingflow/native/theme.py",
    "tradingflow/native/main_window.py",
    "tradingflow/native/chart.py",
    "tradingflow/native/studio.py",
    "tradingflow/native/backtest_view.py",
    "tradingflow/native/studio_graph.py",
    "tradingflow/native/studio_ai.py",
    "tradingflow/native/ai_indicator_dialog.py",
    "tradingflow/native/risk_settings.py",
    "tradingflow/native/pine_drawings.py",
    "tradingflow/native/pine_indicator_settings.py",
    "tradingflow/native/pine_worker.py",
    "tradingflow/native/strategy_lab.py",
    "tradingflow/native/strategy_lab_panel.py",
    "tradingflow/native/strategy_lab_helpers.py",
    "tradingflow/native/studio_helpers.py",
    "tradingflow/native/studio_cards.py",
    "tradingflow/native/factor_edit_dialog.py",
    "tradingflow/native/chart_math.py",
    "tradingflow/native/chart_drawing_mixin.py",
    "tradingflow/native/chart_toolbar.py",
    "tradingflow/native/main_window_chrome.py",
    "tradingflow/native/main_window_popouts.py",
    "tradingflow/native/backtest_view_helpers.py",
    "tradingflow/native/backtest_equity_curve.py",
    "tradingflow/native/backtest_ai_dialogs.py",
    "tradingflow/native/dialog_common.py",
    "tradingflow/native/settings_dialog.py",
    "tradingflow/native/leverage_popup.py",
    "tradingflow/native/order_panel_helpers.py",
    "tradingflow/native/studio_graph_widgets.py",
    "tradingflow/native/studio_graph_helpers.py",
    "tradingflow/native/dock_strategy_page.py",
    "tradingflow/native/dock_depth_page.py",
    "tradingflow/native/dock_logs_page.py",
    "tradingflow/native/ai_indicator_helpers.py",
    "tradingflow/native/chart_drawings.py",
    "tradingflow/native/drawing_templates.py",
    "tradingflow/native/chart_grid.py",
    "tradingflow/native/chart_window.py",
    "tradingflow/native/chart_fullscreen.py",
    "tradingflow/native/strategy_search.py",
    "tradingflow/native/ai_errors.py",
    "tradingflow/contracts/__init__.py",
    "tradingflow/contracts/strategy.py",
    "tradingflow/services/strategy_service.py",
    "tradingflow/services/strategy_ai.py",
    "tradingflow/services/controller_klines.py",
    "tradingflow/services/controller_market.py",
    "tradingflow/services/controller_helpers.py",
    "tradingflow/services/ai_studio_helpers.py",
    "tradingflow/services/ai_studio_prompts.py",
    "tradingflow/adapters/okx_transport.py",
    "tradingflow/live/engine_helpers.py",
    "tradingflow/live/engine_orders.py",
    "tradingflow/backtest/optimization.py",
    "tradingflow/backtest/portfolio.py",
    "tradingflow/backtest/replay.py",
    "tradingflow/backtest/replay_events.py",
    "tradingflow/backtest/portfolio_metrics.py",
    "tradingflow/risk/schema.py",
    "tradingflow/indicators/pine_full.py",
    "tradingflow/indicators/pine_parser.py",
    "tradingflow/indicators/pine_runtime.py",
    "tradingflow/indicators/pine_engine_parser.py",
    "tradingflow/indicators/pine_stdlib.py",
    "tradingflow/indicators/pine_strategy.py",
    "tradingflow/indicators/pine_presets.py",
    "tradingflow/indicators/custom_formula.py",
    "tradingflow/services/ai_studio.py",
    "tradingflow/factors/library.py",
    "tradingflow/datasources/okx_source.py",
    "config/app.json",
    "config/data_sources.json",
    "config/exchanges.json",
    "config/instruments.json",
    "config/ui.json",
    "config/live.json",
    "config/schemes/liquidity_pulse.json",
    "examples/schemes/example_ema_rsi.json",
    "examples/indicators/smart_money_pulse.py",
    "examples/secrets.local.example.json",
    "tests/test_api.py",
    "tests/test_backtest.py",
    "tests/test_core.py",
    "tests/test_extensions.py",
    "tests/test_hedge_engine.py",
    "tests/test_ai_studio.py",
    "tests/test_strategy_contracts.py",
    "tests/test_strategy_optimization.py",
    "tests/test_strategy_portfolio.py",
    "tests/test_strategy_replay.py",
    "tests/test_strategy_api.py",
    "tests/test_native_strategy_lab.py",
    "tests/test_native_ui_helpers.py",
    "tests/test_replay_events.py",
    "tests/test_portfolio_metrics.py",
    "tests/test_pine_v55_stdlib.py",
    "tests/test_pine_v55_request.py",
    "tests/test_pine_v55_strategy.py",
    "tests/test_chart_drawings.py",
    "tests/test_chart_volume_header.py",
    "tests/test_native_chart_grid.py",
    "tests/test_native_responsive.py",
    "tests/test_native_fullscreen.py",
    "tests/test_backtest_live_sync.py",
    "tests/test_okx_datasource.py",
    "tests/test_formula_factor.py",
    "tests/test_factor_library.py",
    "tests/test_leverage_sync.py",
    "tests/test_logging_buffer.py",
    "tests/test_native_core.py",
    "tests/test_okx.py",
    "tests/test_paper.py",
    "tests/test_risk.py",
    "tests/test_transport_proxy.py",
    "tests/test_chart_math.py",
    "tests/test_chart_drawing_split.py",
    "tests/test_studio_split.py",
    "tests/test_pine_split.py",
    "tests/test_backtest_view_split.py",
    "tests/test_dialogs_split.py",
    "tests/test_okx_transport_split.py",
    "tests/test_order_panel_graph_split.py",
    "tests/test_strategy_lab_ai_split.py",
    "tests/test_controller_split.py",
    "tests/test_main_window_split.py",
    "tests/test_pine_engine_split.py",
    "tests/test_live_engine_split.py",
    "tests/test_dock_tabs_split.py",
    "tests/test_ai_studio_split.py",
    "scripts/build_all.ps1",
    "scripts/build_portable.ps1",
    "scripts/build_installer.ps1",
    "scripts/build_source_zip.py",
    "scripts/verify_dist.py",
    "scripts/smoke_test_dist.py",
    "scripts/smoke_test_dist.ps1",
    "scripts/test_installer.ps1",
    "scripts/dev.ps1",
    "scripts/clean.ps1",
    "scripts/_common.ps1",
    "packaging/tradingflow.spec",
    "packaging/TradingFlow.iss",
    "packaging/version_info.txt",
    "packaging/LICENSE.txt",
    "docs/01-architecture.md",
    "docs/07-packaging.md",
    "docs/images/README.md",
    "assets/tradingflow.ico",
    "assets/tradingflow.png",
    "requirements.txt",
    "requirements-runtime.txt",
    "README.md",
    "QUICKSTART.md",
    "使用说明.txt",
    "RISK_DISCLOSURE.md",
    ".github/workflows/ci.yml",
    ".gitignore",
    "SOURCE_MANIFEST.txt",
    "tradingflow/indicators/pine_engine.py",
    "tradingflow/indicators/community.py",
    "tradingflow/indicators/community_library.json",
    "tradingflow/factors/formula_library.py",
    "tradingflow/klines_cache.py",
    "tests/test_pine_indicators.py",
    "tests/test_pine_full.py",
    "tests/test_order_sizing.py",
    "tests/test_community_indicators.py",
    "tests/test_custom_indicator_v5.py",
    "tests/test_builtin_v5.py",
    "tests/test_factor_formula_library.py",
    "tests/test_factor_community_call.py",
    "tests/test_klines_cache.py",
    "tests/test_kline_cache_integration.py",
    "tests/test_backtest_local_range.py",
    "docs/CUSTOM_INDICATORS_GUIDE.md",
    "tests/test_formula_comparison.py",
    # v5.1 发行整理：v1→v5.1 更新日志、因子/自定义指标快速指引、TakyTokoya 发行签名
    "CHANGELOG.md",
    "docs/CHANGELOG.md",
    "docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md",
    "docs/RELEASE_SIGNATURE.md",
    "docs/TakyTokoya-Release-Signing.cer",
    "scripts/sign_release.ps1",
    "scripts/finalize_release_signature.ps1",
    "scripts/verify_release_signature.ps1",
    "scripts/install_release_certificate.ps1",
]
SOURCE_FORBIDDEN_DIR_NAMES = {
    ".venv", "venv", ".tools", ".git", "var", "data", "build", "dist", "release",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
    "browser-profile", "factor_library", "qa", "screenshots", "htmlcov", ".idea", ".vscode",
}
SOURCE_FORBIDDEN_FILE_NAMES = {
    "secrets.local.json", ".env", ".coverage", "runtime_state.json", "thumbs.db", ".ds_store",
}
SOURCE_FORBIDDEN_SUFFIXES = (
    ".pyc", ".pyo", ".jsonl", ".log", ".sqlite", ".sqlite3", ".db",
    ".tmp", ".bak", ".swp", ".pem", ".key", ".pfx", ".p12",
)

# 任意层级都禁止的目录名（小写）
FORBIDDEN_DIR_NAMES = {
    ".venv", "venv", ".tools", ".git", "tests", "test", "var", "__pycache__",
    ".pytest_cache", "node_modules", "browser-profile", "factor_library",
    ".mypy_cache", ".ruff_cache", ".idea", ".vscode",
    "screenshots", "qa",
}
# 仅发布根目录禁止的目录/文件名（用户数据 / 构建产物）
FORBIDDEN_ROOT_NAMES = {
    "data", "build", "dist", "plugins", "market_data", "exports", "runtime_state.json",
    "web", "screenshots", "qa",
}
# 任意文件名 / 后缀禁止
FORBIDDEN_NAMES = {
    "secrets.local.json", ".env", ".coverage", "runtime_state.json",
    "thumbs.db", ".ds_store", "desktop.ini",
}
FORBIDDEN_SUFFIXES = (
    ".jsonl", ".log", ".pyc", ".pyo", ".sqlite", ".sqlite3", ".db",
    ".tmp", ".bak", ".swp", ".pem", ".key", ".pfx", ".p12",
)
# 允许的后缀例外（避免误伤；如 PEM 不随包）
FORBIDDEN_SUFFIX_ALLOW = {
    # 无：示例 secrets 文件名为 .example.json，不以 .local.json 结尾，不会命中
}

TEXT_EXTS = {
    ".json", ".md", ".txt", ".py", ".ps1", ".iss", ".spec", ".js", ".mjs", ".cjs",
    ".html", ".htm", ".css", ".svg", ".csv", ".yml", ".yaml", ".ini", ".cfg",
    ".toml", ".xml", ".bat", ".cmd", ".sh", ".sql",
}
TEXT_NAMES = {"readme", "license", "notice", "authors", "changelog"}
MAX_TEXT_BYTES = 4 * 1024 * 1024  # 4 MB，超过不做内容扫描（仅在体积清单里）

# ---- 凭证模式：只匹配高置信度“值”，不含任何真实密钥 -------------------------
PLACEHOLDER_HINTS = (
    "your_", "your-", "your ", "placeholder", "example", "changeme", "change_me",
    "replace", "todo", "xxxx", "<", ">", "...", "***", "填入", "填写", "占位",
    "请填", "请在此", "redacted", "dummy", "fake", "test_key", "sample",
    # tests/test_okx.py 中的明确虚构夹具（嵌套配置/文件配置用例），避免误报：
    "nested-", "file-key", "file-secret", "file-pass",
    # tests/test_v2_backend.py 中的明确虚构夹具（OLDKEY-/NEWKEY-/LOOPKEY-/UNSAVEDKEY-...1234567890abcdef）
    "1234567890abcdef",
    # tests/test_factor_library.py 中的明确虚构夹具（敏感字段不得落盘/泄漏用例）
    "secret-api-key", "should-not-leak",
    # tests/test_factor_formula_library.py：敏感字段不得落盘/泄漏用例（api_key=SHOULD_NOT_LOAD）
    "should_not_load", "should-not-load",
)
SECRET_PATTERNS = [
    ("私钥块", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub Token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("Slack Token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("OKX 环境变量赋值", re.compile(
        r"(?i)\bOKX_(?:DEMO_)?API_(?:KEY|SECRET|PASSPHRASE)\s*[=:]\s*[\"']?([A-Za-z0-9+/=_\-]{12,})")),
    ("JSON 凭证字段", re.compile(
        r'(?i)"(?:api_key|api_secret|passphrase|secret_key)"\s*:\s*"([A-Za-z0-9+/=_\-]{12,})"')),
    ("凭证环境变量赋值", re.compile(
        r"(?i)\b(?:API_SECRET|API_KEY|API_PASSPHRASE|PASSPHRASE)\s*=\s*[\"']?([A-Za-z0-9+/=_\-]{16,})")),
    ("凭证字段赋值", re.compile(
        r"(?i)\b(?:api_secret|api_key|passphrase)\s*=\s*[\"']([A-Za-z0-9+/=_\-]{16,})[\"']")),
]


def _looks_placeholder(value: str) -> bool:
    v = (value or "").strip().lower()
    if len(v) < 8:
        return True
    if any(h in v for h in PLACEHOLDER_HINTS):
        return True
    if len(set(v)) < 4:
        return True
    # 纯重复模式（如 0000... / abababab...）
    if len(set(v[i:i + 2] for i in range(0, len(v) - 1, 2))) < 3:
        return True
    return False


def _looks_like_env_name(value: str) -> bool:
    """配置里的凭据“字段”常常是环境变量名（如 OKX_DEMO_API_KEY），不是密钥值。

    仅当值全为大写字母/数字/下划线、长度 ≥6 且含 KEY/SECRET/PASSPHRASE/TOKEN 时视为变量名。
    真实 OKX/交易所密钥通常含小写字母/数字/UUID 连字符，不会全大写；该规则仅用于减少误报。
    """
    text = (value or "").strip()
    if len(text) < 6:
        return False
    if not re.fullmatch(r"[A-Z][A-Z0-9_]+", text):
        return False
    return any(tag in text for tag in ("KEY", "SECRET", "PASSPHRASE", "TOKEN"))


class Report:
    def __init__(self, label: str):
        self.label = label
        self.errors = []
        self.warnings = []
        self.notes = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def note(self, msg: str) -> None:
        self.notes.append(msg)


def _is_forbidden_file(rel: str) -> str:
    """返回禁止原因；空字符串表示允许。"""
    parts = rel.split("/")
    name = parts[-1]
    lower = name.lower()
    if lower in FORBIDDEN_NAMES or lower.startswith(".env"):
        return "禁止的文件（凭证/本地配置/编辑器产物）"
    if lower.endswith(".local.json"):
        return "禁止的本地配置（*.local.json）"
    if lower.endswith(FORBIDDEN_SUFFIXES) and lower not in FORBIDDEN_SUFFIX_ALLOW:
        return "禁止的后缀（日志/缓存/数据库/密钥）"
    if lower == ".portable" and len(parts) > 1:
        return "禁止的 .portable 位置（只允许位于发布根目录）"
    # 旧 Web 静态资源（原生版已移除；web/ 与 _internal/web/ 都不应随包）
    if parts[0].lower() == "web":
        return "旧 Web 静态资源（原生版已移除）"
    if len(parts) >= 3 and parts[0].lower() == "_internal" and parts[1].lower() in ("web", "static"):
        return "旧 Web 静态资源（原生版已移除）"
    if len(parts) == 1 and lower in FORBIDDEN_ROOT_NAMES:
        return "禁止的根目录项（用户数据/构建产物）"
    for part in parts[:-1]:
        if part.lower() in FORBIDDEN_DIR_NAMES:
            return "禁止的目录（开发/测试/用户数据/缓存）"
    return ""


def _scan_text(rel: str, data: bytes, report: Report, fragments, check_legacy: bool = True):
    if len(data) > MAX_TEXT_BYTES:
        report.warn("文件过大未做内容扫描：%s（%d bytes）" % (rel, len(data)))
        return
    text = data.decode("utf-8", errors="ignore")
    for label, rx in SECRET_PATTERNS:
        for m in rx.finditer(text):
            value = m.group(1) if m.lastindex else m.group(0)
            if m.lastindex and (_looks_placeholder(value) or _looks_like_env_name(value)):
                continue
            report.error("疑似真实凭证（%s）出现在 %s（值已隐藏，不打印内容）" % (label, rel))
            break
    for frag in fragments:
        if frag and frag in text:
            report.error("发现指定的敏感片段出现在 %s（值已隐藏）" % rel)
            break
    if check_legacy:
        lower_text = text.lower()
        for frag in LEGACY_CONTENT_FRAGMENTS:
            if frag in lower_text:
                report.error("发现旧版产物指纹/旧截图残留（%s）出现在 %s" % (frag, rel))
                break


def _basename(rel: str) -> str:
    return os.path.basename(rel).lower()


def _check_qt_runtime(file_set, report: Report):
    """原生版运行必需：PySide6 目录、Qt 核心 DLL、qwindows 平台插件；并拦截未用 Addons。"""
    if not any(r.lower().startswith("_internal/pyside6/") for r in file_set):
        report.error("缺少 PySide6 运行时目录：_internal/PySide6/（原生窗口无法启动）")
    if not any(_basename(r) == QT_PLUGIN_BASENAME and "/plugins/platforms/" in r.lower() for r in file_set):
        report.error("缺少 Qt Windows 平台插件 qwindows.dll（应在 _internal/PySide6/.../plugins/platforms/ 下）")
    for name in QT_REQUIRED_DLL_BASENAMES:
        if not any(_basename(r) == name for r in file_set):
            report.error("缺少 Qt 运行库：%s（PySide6 未正确打包）" % name)
    if not any(_basename(r) in ("pyside6.abi3.dll", "pyside6.pyd") for r in file_set):
        report.warn("未找到 pyside6.abi3.dll / pyside6.pyd；请核对 PySide6 绑定库是否完整")
    if not any("/plugins/styles/" in r.lower() and r.lower().endswith(".dll") for r in file_set):
        report.warn("未找到 Qt styles 插件（Windows 原生控件样式可能退化为 Fusion，不影响运行）")
    imageformats = [r for r in file_set if "/plugins/imageformats/" in r.lower()]
    if not imageformats:
        report.warn("未找到 Qt imageformats 插件（PNG/ICO 图标可能无法加载）")
    for rel in sorted(file_set):
        if _basename(rel).startswith(QT_FORBIDDEN_ADDON_PREFIXES):
            report.error("未使用的 Qt Addon 不应打入发行包（体积/旧 Web 遗留）：%s" % rel)


def _check_ui_config(read_bytes, report: Report):
    """打包的 ui.json 必须是新 MT5 原生主题，且不含旧 footprint/orderflow 配置。"""
    rel = "_internal/config/ui.json"
    try:
        ui = json.loads(read_bytes(rel).decode("utf-8-sig"))
    except Exception as exc:
        report.error("读取/解析 %s 失败：%s" % (rel, exc))
        return
    if not isinstance(ui, dict) or not isinstance(ui.get("theme"), dict):
        report.error("%s 缺少 theme 配置（新原生 MT5 主题）" % rel)
        return
    low = json.dumps(ui, ensure_ascii=False).lower()
    for legacy in ("footprint", "orderflow"):
        if legacy in low:
            report.error("%s 仍包含旧版 %s 配置（原生版已移除足迹/orderflow）" % (rel, legacy))
    for key in ("layout", "chart", "depth", "order"):
        if key not in ui:
            report.warn("%s 缺少 %s 配置段（原生界面可能退回默认值）" % (rel, key))
    chart = ui.get("chart") if isinstance(ui.get("chart"), dict) else {}
    if "custom_indicators" not in chart:
        report.error("%s 缺少 chart.custom_indicators（v4 AI 自定义指标列表；默认 []）" % rel)
    elif not isinstance(chart.get("custom_indicators"), list):
        report.error("%s 的 chart.custom_indicators 应为列表" % rel)
    else:
        report.note("UI 自定义指标：chart.custom_indicators=%d 项（%s）" % (
            len(chart.get("custom_indicators") or []), rel))
    if str(chart.get("price_range_mode") or "") != "locked":
        report.warn("%s 的 chart.price_range_mode 期望 locked（当前：%r）" % (rel, chart.get("price_range_mode")))
    name = str((ui.get("theme") or {}).get("name") or "").strip()
    if not name:
        report.warn("%s 的 theme.name 为空" % rel)
    else:
        report.note("UI 主题：%s（%s）" % (name, rel))


def _check_exchange_config(read_bytes, report: Report):
    """v3.2：打包的 exchanges.json 默认 pos_mode / proxy 必须为 auto（持仓模式与代理自适应）。"""
    rel = "_internal/config/exchanges.json"
    try:
        cfg = json.loads(read_bytes(rel).decode("utf-8-sig"))
    except Exception as exc:
        report.error("读取/解析 %s 失败：%s" % (rel, exc))
        return
    okx = ((cfg.get("adapters") or {}).get("okx") or {}) if isinstance(cfg, dict) else {}
    mode = str(okx.get("pos_mode") or "").strip().lower()
    if mode != "auto":
        report.error("%s 的 adapters.okx.pos_mode 应为 auto（支持 net / long_short_mode 自动识别），实际：%r" % (
            rel, mode or None))
    else:
        report.note("OKX 持仓模式：pos_mode=auto（net / long_short_mode 自适应；%s）" % rel)
    proxy = str(okx.get("proxy") or "").strip().lower()
    if proxy != "auto":
        report.error("%s 的 adapters.okx.proxy 应为 auto（显式配置/环境变量/系统代理/本机探测/直连自适应），实际：%r" % (
            rel, proxy or None))
    else:
        report.note("OKX 传输代理：proxy=auto（自动探测/直连；不支持 SOCKS5；%s）" % rel)


def _check_data_sources_config(read_bytes, report: Report):
    """v4.3：打包的 data_sources.json 必须包含内置 OKX 公共行情源（sources.okx.source_id=okx）。"""
    rel = "_internal/config/data_sources.json"
    try:
        ds = json.loads(read_bytes(rel).decode("utf-8-sig"))
    except Exception as exc:
        report.error("读取/解析 %s 失败：%s" % (rel, exc))
        return
    sources = ds.get("sources") if isinstance(ds, dict) else {}
    okx = sources.get("okx") if isinstance(sources, dict) else {}
    sid = str(okx.get("source_id") or "").strip().lower() if isinstance(okx, dict) else ""
    if sid != "okx":
        report.error("%s 缺少内置 OKX 数据源 block：sources.okx.source_id 应为 okx，实际：%r" % (rel, sid or None))
    else:
        report.note("数据源：内置 OKX 公共行情源存在（sources.okx.source_id=okx；%s）" % rel)


def _check_docs_images(file_set, read_bytes, report: Report):
    """新原生 UI 文档截图：源目录存在 docs/images 时，发行包必须完整包含 README + 全部 EXPECTED_DOC_IMAGES。"""
    expected = ["README.md"] + list(EXPECTED_DOC_IMAGES)
    has_any = any(r.startswith("docs/images/") or r.startswith("_internal/docs/images/") for r in file_set)
    source_has = (ROOT / "docs" / "images").is_dir()
    if not has_any and not source_has:
        report.warn("docs/images/ 未随包（若最终交付要求新原生 UI 截图，请由 lead 放入后重建）")
        return
    for name in expected:
        for prefix in ("docs/images/", "_internal/docs/images/"):
            if prefix + name not in file_set:
                report.error("缺少原生 UI 文档截图/说明：%s" % (prefix + name))
    for name in EXPECTED_DOC_IMAGES:
        for prefix in ("docs/images/", "_internal/docs/images/"):
            rel = prefix + name
            if rel not in file_set:
                continue
            try:
                head = read_bytes(rel)[:8]
                if head != b"\x89PNG\r\n\x1a\n":
                    report.error("%s 不是有效 PNG（文件头不匹配，疑为占位/损坏文件）" % rel)
            except Exception as exc:
                report.error("读取 %s 失败：%s" % (rel, exc))


def validate_tree(label: str, kind: str, files, read_bytes, report: Report, fragments):
    """校验一个发布目标。

    files: [(rel, size)]（相对发布根；不含目录项）
    read_bytes: rel -> bytes
    kind: portable | installer | zip-portable
    """
    file_map = {}
    for rel, size in files:
        file_map[rel] = size
    file_set = set(file_map)
    top_dirs = set()
    for rel in file_set:
        if "/" in rel:
            top_dirs.add(rel.split("/", 1)[0])

    # ---------- 必需文件 ----------
    for req in REQUIRED_FILES:
        if req not in file_set:
            report.error("缺少必需文件：%s" % req)
    for req_dir in ("docs", "config_template", "examples", "logs", "assets", "_internal", "_internal/config", "_internal/docs"):
        if req_dir not in top_dirs and not any(r.startswith(req_dir + "/") for r in file_set):
            report.error("缺少必需目录：%s/" % req_dir)

    # ---------- .portable 标记 ----------
    marker_present = ".portable" in file_set
    if kind == "installer":
        if marker_present:
            report.error("安装源目录不得包含 .portable 标记（否则安装版会把数据写进程序目录）")
    else:
        if not marker_present:
            report.error("缺少 .portable 标记（绿色版/便携 zip 应把数据写到 <app>\\data）")

    # ---------- 原生运行时（PySide6 / Qt）与配置抽查 ----------
    _check_qt_runtime(file_set, report)
    if "_internal/config/ui.json" in file_set:
        _check_ui_config(read_bytes, report)
    if "_internal/config/exchanges.json" in file_set:
        _check_exchange_config(read_bytes, report)
    if "_internal/config/data_sources.json" in file_set:
        _check_data_sources_config(read_bytes, report)
    if not any(re.match(r"^_internal/python\d+.*\.dll$", r, re.I) for r in file_set):
        report.warn("_internal 下未找到 python3x.dll；请确认为有效的 PyInstaller onedir 产物")
    exe_size = file_map.get("TradingFlow.exe", 0)
    if exe_size and exe_size < 500_000:
        report.error("TradingFlow.exe 仅 %d bytes，疑似不是完整可执行文件" % exe_size)
    total_size = sum(file_map.values())
    if total_size < 40 * 1024 * 1024:
        report.error("发布包总大小仅 %.2f MB，疑似不完整（含 PySide6/Qt 的绿色版预期 > 80 MB）" % (total_size / 1048576.0))
    elif total_size > 400 * 1024 * 1024:
        report.warn("发布包解压后 %.2f MB 偏大，请检查是否误打入 Qt Addons" % (total_size / 1048576.0))
    if kind == "zip-portable":
        report.note("zip 压缩包大小 %.2f MB，解压后 %.2f MB" % (os.path.getsize(label) / 1048576.0 if os.path.isfile(label) else 0, total_size / 1048576.0))

    # ---------- 日志目录约束 ----------
    log_files = [r for r in file_set if r.startswith("logs/")]
    for rel in log_files:
        if rel not in LOGS_ALLOWED:
            report.error("logs/ 只应包含 README.md / .gitkeep，发现：%s" % rel)

    # ---------- 内部设计文档不应分发（仅警告） ----------
    for internal in ("contracts.md", "ui-brief.md"):
        for prefix in ("docs/", "_internal/docs/"):
            if prefix + internal in file_set:
                report.warn("发现内部文档 %s%s（建议从发行包排除）" % (prefix, internal))

    # ---------- 新原生 UI 文档截图（存在则必须完整） ----------
    _check_docs_images(file_set, read_bytes, report)

    # ---------- 禁止项 ----------
    for rel in sorted(file_set):
        reason = _is_forbidden_file(rel)
        if reason:
            report.error("%s：%s" % (reason, rel))

    # ---------- 内容扫描 ----------
    scanned = 0
    for rel in sorted(file_set):
        ext = os.path.splitext(rel)[1].lower()
        base = os.path.basename(rel).lower()
        if ext not in TEXT_EXTS and base not in TEXT_NAMES:
            continue
        size = file_map.get(rel, 0)
        if size > MAX_TEXT_BYTES:
            report.warn("文件过大未做内容扫描：%s（%d bytes）" % (rel, size))
            continue
        try:
            data = read_bytes(rel)
        except Exception as exc:
            report.error("读取失败：%s（%s）" % (rel, exc))
            continue
        scanned += 1
        _scan_text(rel, data, report, fragments)
    report.note("共 %d 个文件，%.2f MB；内容扫描 %d 个文本文件" % (len(file_set), total_size / 1048576.0, scanned))


def validate_dir(path: Path, report: Report, fragments) -> str:
    if "installer" in path.name.lower():
        kind = "installer"
    else:
        kind = "portable"
    files = []
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames.sort()
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            rel = full.relative_to(path).as_posix()
            try:
                size = full.stat().st_size
            except OSError:
                size = 0
            files.append((rel, size))

    def read_bytes(rel: str) -> bytes:
        return (path / rel).read_bytes()

    validate_tree(str(path), kind, files, read_bytes, report, fragments)
    return kind


def validate_zip(path: Path, report: Report, fragments) -> str:
    try:
        zf = zipfile.ZipFile(path, "r")
    except Exception as exc:
        report.error("无法打开 zip：%s" % exc)
        return "zip-portable"
    with zf:
        bad = zf.testzip()
        if bad is not None:
            report.error("zip CRC 校验失败：%s" % bad)
        raw_names = []
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.endswith("/"):
                continue
            raw_names.append(name)
        # 路径安全检查 + 顶层目录
        roots = set()
        for name in raw_names:
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                report.error("zip 包含绝对路径条目：%s" % name)
            if any(part == ".." for part in name.split("/")):
                report.error("zip 包含路径穿越条目：%s" % name)
            roots.add(name.split("/", 1)[0])
        expected_root = "TradingFlow-portable"
        if roots != {expected_root}:
            report.error("zip 顶层目录应仅为 %s/，实际：%s" % (expected_root, ", ".join(sorted(roots)) or "<空>"))
        prefix = expected_root + "/"
        files = []
        for name in raw_names:
            if not name.startswith(prefix):
                continue
            rel = name[len(prefix):]
            if not rel:
                continue
            files.append((rel, zf.getinfo(name).file_size))

        def read_bytes(rel: str) -> bytes:
            return zf.read(prefix + rel)

        validate_tree(str(path), "zip-portable", files, read_bytes, report, fragments)
    return "zip-portable"


def validate_source_zip(path: Path, report: Report, fragments) -> str:
    """校验源码包（release/TradingFlow-<version>-source.zip）。

    与发行包相反，源码包必须包含 tests/ 与 scripts/；但绝不允许 .venv/.tools/build/dist/
    release/var/data/缓存/日志/密钥进入。默认不做“web/、screenshots/”这类发行包禁用检查，
    但同样做凭证内容扫描、旧指纹扫描（verify_dist.py 自身常量除外）与 PNG 截图校验。
    """
    expected_root = "TradingFlow-%s-source" % VERSION
    try:
        zf = zipfile.ZipFile(path, "r")
    except Exception as exc:
        report.error("无法打开源码 zip：%s" % exc)
        return "source"
    with zf:
        bad = zf.testzip()
        if bad is not None:
            report.error("源码 zip CRC 校验失败：%s" % bad)
        raw_names = []
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.endswith("/"):
                continue
            raw_names.append(name)
        roots = set()
        for name in raw_names:
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                report.error("源码 zip 包含绝对路径条目：%s" % name)
            if any(part == ".." for part in name.split("/")):
                report.error("源码 zip 包含路径穿越条目：%s" % name)
            roots.add(name.split("/", 1)[0])
        if roots != {expected_root}:
            report.error("源码 zip 顶层目录应仅为 %s/，实际：%s" % (
                expected_root, ", ".join(sorted(roots)) or "<空>"))
        prefix = expected_root + "/"
        files = []
        file_set = set()
        for name in raw_names:
            if not name.startswith(prefix):
                continue
            rel = name[len(prefix):]
            if not rel:
                continue
            files.append((rel, zf.getinfo(name).file_size))
            file_set.add(rel)

        # ---------- 必需源码/脚本/文档 ----------
        for req in SOURCE_REQUIRED_FILES:
            if req not in file_set:
                report.error("源码包缺少必需文件：%s" % req)
        for img in ("README.md",) + EXPECTED_DOC_IMAGES:
            rel = "docs/images/" + img
            if rel not in file_set:
                report.error("源码包缺少界面截图/说明：%s" % rel)

        # ---------- 顶层白名单 + 禁止构建产物/缓存/用户数据/密钥 ----------
        reported_top = set()
        for rel in sorted(file_set):
            top = rel.split("/", 1)[0]
            if top not in SOURCE_ALLOWED_TOP and top not in reported_top:
                reported_top.add(top)
                report.error("源码包包含不应分发的顶层项：%s" % top)
            parts = rel.split("/")
            for part in parts[:-1]:
                if part.lower() in SOURCE_FORBIDDEN_DIR_NAMES:
                    report.error("源码包不应包含目录（构建产物/缓存/用户数据）：%s" % rel)
                    break
            low = parts[-1].lower()
            if low in SOURCE_FORBIDDEN_FILE_NAMES or low.startswith(".env") or low.endswith(".local.json"):
                report.error("源码包不应包含文件（密钥/本地配置/缓存）：%s" % rel)
            elif low.endswith(SOURCE_FORBIDDEN_SUFFIXES):
                report.error("源码包不应包含后缀（日志/缓存/数据库/密钥）：%s" % rel)

        # ---------- requirements 固定版本 ----------
        try:
            req_text = zf.read(prefix + "requirements.txt").decode("utf-8", errors="ignore")
            if "PySide6==6.8.3" not in req_text:
                report.error("源码包 requirements.txt 未固定 PySide6==6.8.3")
            rt_text = zf.read(prefix + "requirements-runtime.txt").decode("utf-8", errors="ignore")
            if "PySide6==6.8.3" not in rt_text:
                report.error("源码包 requirements-runtime.txt 未固定 PySide6==6.8.3")
        except Exception as exc:
            report.error("读取源码包 requirements 失败：%s" % exc)

        # ---------- v3.1：OKX 持仓模式自适应（pos_mode=auto） ----------
        try:
            ex_cfg = json.loads(zf.read(prefix + "config/exchanges.json").decode("utf-8-sig"))
            ex_okx = ((ex_cfg.get("adapters") or {}).get("okx") or {}) if isinstance(ex_cfg, dict) else {}
            ex_mode = str(ex_okx.get("pos_mode") or "").strip().lower()
            if ex_mode != "auto":
                report.error("源码包 config/exchanges.json 的 adapters.okx.pos_mode 应为 auto，实际：%r" % (
                    ex_mode or None))
            ex_proxy = str(ex_okx.get("proxy") or "").strip().lower()
            if ex_proxy != "auto":
                report.error("源码包 config/exchanges.json 的 adapters.okx.proxy 应为 auto，实际：%r" % (
                    ex_proxy or None))
        except Exception as exc:
            report.error("读取源码包 config/exchanges.json 失败：%s" % exc)

        # ---------- v4：ui.chart.custom_indicators（AI 自定义指标；默认 []） ----------
        try:
            ui_src = json.loads(zf.read(prefix + "config/ui.json").decode("utf-8-sig"))
            chart_src = ui_src.get("chart") if isinstance(ui_src, dict) else {}
            if not isinstance(chart_src, dict) or "custom_indicators" not in chart_src:
                report.error("源码包 config/ui.json 缺少 chart.custom_indicators")
            elif not isinstance(chart_src.get("custom_indicators"), list):
                report.error("源码包 config/ui.json 的 chart.custom_indicators 应为列表")
        except Exception as exc:
            report.error("读取源码包 config/ui.json 失败：%s" % exc)

        # ---------- v4.3：内置 OKX 公共行情源（config/data_sources.json 的 sources.okx） ----------
        try:
            ds_src = json.loads(zf.read(prefix + "config/data_sources.json").decode("utf-8-sig"))
            ds_sources = ds_src.get("sources") if isinstance(ds_src, dict) else {}
            ds_okx = ds_sources.get("okx") if isinstance(ds_sources, dict) else {}
            ds_sid = str(ds_okx.get("source_id") or "").strip().lower() if isinstance(ds_okx, dict) else ""
            if ds_sid != "okx":
                report.error("源码包 config/data_sources.json 缺少内置 OKX 数据源（sources.okx.source_id 应为 okx）")
        except Exception as exc:
            report.error("读取源码包 config/data_sources.json 失败：%s" % exc)

        # ---------- 内容扫描（凭证/旧指纹） ----------
        scanned = 0
        for rel in sorted(file_set):
            ext = os.path.splitext(rel)[1].lower()
            base = os.path.basename(rel).lower()
            if ext not in TEXT_EXTS and base not in TEXT_NAMES:
                continue
            size = zf.getinfo(prefix + rel).file_size
            if size > MAX_TEXT_BYTES:
                report.warn("文件过大未做内容扫描：%s（%d bytes）" % (rel, size))
                continue
            try:
                data = zf.read(prefix + rel)
            except Exception as exc:
                report.error("读取失败：%s（%s）" % (rel, exc))
                continue
            scanned += 1
            # scripts/verify_dist.py 自身包含旧指纹常量（用于拦截旧内容），源码包中属正常
            _scan_text(rel, data, report, fragments, check_legacy=(rel != "scripts/verify_dist.py"))

        # ---------- 截图 PNG 文件头 ----------
        for img in EXPECTED_DOC_IMAGES:
            rel = "docs/images/" + img
            if rel in file_set:
                try:
                    if zf.read(prefix + rel)[:8] != b"\x89PNG\r\n\x1a\n":
                        report.error("源码包 docs/images/%s 不是有效 PNG" % img)
                except Exception as exc:
                    report.error("读取源码包 docs/images/%s 失败：%s" % (img, exc))

        report.note("源码包：%d 个文件，%.2f MB；内容扫描 %d 个文本文件；顶层目录 %s/" % (
            len(file_set), sum(s for _, s in files) / 1048576.0, scanned, expected_root))
    return "source"


def _auto_targets(version: str):
    out = []
    for p in (
        RELEASE / "TradingFlow-portable",
        RELEASE / "TradingFlow-installer-src",
        RELEASE / ("TradingFlow-%s-win64-portable.zip" % version),
        RELEASE / ("TradingFlow-%s-source.zip" % version),
    ):
        if p.exists():
            out.append(p)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="TradingFlow 发布产物校验器（目录 / 便携 zip / 源码 zip）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="不带参数时自动检查 release/ 下已存在的 portable 目录、installer-src 目录、便携 zip 与源码 zip。",
    )
    parser.add_argument("targets", nargs="*", help="发布目录、便携 zip 或源码 zip 路径")
    parser.add_argument("--extra-fragment", action="append", default=[],
                        help="需确认未泄漏的敏感字符串片段（可重复；不会写入日志/脚本）")
    parser.add_argument("--quiet", action="store_true", help="只输出错误/警告与最终结论")
    args = parser.parse_args(argv)

    targets = [Path(t).resolve() for t in args.targets] if args.targets else _auto_targets(VERSION)
    if not targets:
        print("[verify] 未找到任何发布产物。请先运行 scripts\\build_portable.ps1。", file=sys.stderr)
        return 2

    fragments = [f for f in args.extra_fragment if f]
    env_frags = os.environ.get("TRADINGFLOW_VERIFY_FRAGMENTS", "")
    for chunk in re.split(r"[;,\n]", env_frags):
        chunk = chunk.strip()
        if chunk and chunk not in fragments:
            fragments.append(chunk)
    for frag in fragments:
        if len(frag) < 8:
            print("[verify] 警告：忽略长度小于 8 的检查片段（过短易误报）", file=sys.stderr)
    fragments = [f for f in fragments if len(f) >= 8]

    print("=" * 74)
    print(" TradingFlow 发布校验 · v%s" % VERSION)
    print("=" * 74)
    all_reports = []
    for target in targets:
        report = Report(str(target))
        if not target.exists():
            report.error("路径不存在：%s" % target)
        elif target.is_dir():
            validate_dir(target, report, fragments)
        elif target.suffix.lower() == ".zip":
            if "source" in target.name.lower():
                validate_source_zip(target, report, fragments)
            else:
                validate_zip(target, report, fragments)
        else:
            report.error("不支持的校验对象（需目录或 .zip）：%s" % target)
        all_reports.append(report)

    error_count = 0
    warn_count = 0
    for report in all_reports:
        print("")
        print("── 校验目标：" + report.label)
        for note in report.notes:
            print("   [信息] " + note)
        for warn in report.warnings:
            print("   [警告] " + warn)
            warn_count += 1
        for err in report.errors:
            print("   [错误] " + err)
            error_count += 1
        if not report.errors:
            print("   [通过] 无错误")

    print("")
    print("=" * 74)
    if error_count:
        print(" 校验失败：%d 个错误，%d 个警告。请修复后重新构建。" % (error_count, warn_count))
        print("=" * 74)
        return 1
    print(" 校验通过：%d 个目标，%d 个警告。" % (len(all_reports), warn_count))
    print("=" * 74)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:  # 不应把堆栈当常规输出；打印简洁错误
        print("[verify] 校验器异常：%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        sys.exit(2)
