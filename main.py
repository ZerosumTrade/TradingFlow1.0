#!/usr/bin/env python3
"""TradingFlow 启动入口。

**重要**：``--indicator-worker SCRIPT`` 必须在导入应用 / 启动原生窗口或 API 之前处理——
外部指标 Python worker 由本入口启动子进程：``[sys.executable, main.py, "--indicator-worker", script]``。
该路径只导入 ``tradingflow.indicators.worker``，不加载应用、配置、界面，也不产生任何 stdout 杂讯
（JSONL 协议独占 stdout）。

其余参数转发给 ``tradingflow.app.main``：默认启动 PySide6 原生桌面窗口；
``--no-open`` / ``--api`` 启动无界面本地自动化 API（--host/--port/--data-dir/--portable/--debug）。
"""
from __future__ import annotations

import sys
from typing import List, Optional, Tuple


def _extract_worker(argv: List[str]) -> Tuple[str, bool]:
    """从 argv 中识别 --indicator-worker（支持 ``--indicator-worker SCRIPT`` 与 ``--indicator-worker=SCRIPT``）。"""
    for idx, arg in enumerate(argv):
        if arg == "--indicator-worker":
            return (argv[idx + 1] if idx + 1 < len(argv) else ""), True
        if arg.startswith("--indicator-worker="):
            return arg.split("=", 1)[1], True
    return "", False


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    script, is_worker = _extract_worker(args)
    if is_worker:
        if not script:
            sys.stderr.write("--indicator-worker 需要脚本路径\n")
            return 2
        from tradingflow.indicators.worker import run_indicator_worker

        try:
            result = run_indicator_worker(script)
        except SystemExit:
            raise
        except Exception as exc:  # 子进程协议：异常写 stderr，不污染 stdout
            sys.stderr.write("indicator worker failed: %s\n" % exc)
            return 1
        if isinstance(result, int):
            return int(result)
        return 0

    from tradingflow.app import main as app_main

    return app_main(args)


if __name__ == "__main__":
    # v5.2 性能：SMC/Pine 评估在独立子进程运行（multiprocessing spawn）；
    # 打包为 exe 后必须调用 freeze_support()，子进程才能正确以 --multiprocessing-fork 启动。
    try:
        import multiprocessing
        multiprocessing.freeze_support()
    except Exception:
        pass
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
