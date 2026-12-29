"""TradingFlow 启动入口。

默认启动 **PySide6 原生桌面界面**（单进程、独立 exe，不依赖浏览器 / Web 页面）；
``--no-open``（或 ``--api``）为无界面模式，仅启动本地自动化 API（便于脚本/测试/外部集成）。

典型用法::

    python main.py                       # 原生桌面窗口
    python main.py --no-open --port 8765 # 无界面本地 API（自动化/调试）
    python main.py --indicator-worker <script>   # 由 main.py 最先处理，不启动服务

约定
====
* ``--indicator-worker`` 必须在导入应用/启动服务器之前处理（main.py 已提前分派；此处兜底）。
* 无控制台（PyInstaller windowed）时顶层异常写入 ``<data_dir>/logs/fatal.log`` 并弹出 MessageBox。
* 原生窗口关闭后自动停止 LiveEngine / 后台线程并退出进程。
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, List, Optional

from .version import APP_NAME, APP_TAGLINE, __version__


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradingflow",
        description="%s · %s — 本地量化研究与受控交易终端（原生桌面版）" % (APP_NAME, APP_TAGLINE),
        add_help=True,
    )
    parser.add_argument("--host", default=None, help="API 模式绑定地址（默认 127.0.0.1；桌面模式不使用）")
    parser.add_argument("--port", type=int, default=None, help="API 模式端口（默认 app.json port=8765；0 表示随机）；桌面模式不使用")
    parser.add_argument("--no-open", action="store_true", help="无界面模式：不启动原生窗口，仅提供本地自动化 API")
    parser.add_argument("--api", action="store_true", help="同 --no-open：仅启动本地自动化 API")
    parser.add_argument("--data-dir", default=None, help="数据目录（配置、日志、方案、回测结果、插件）")
    parser.add_argument("--portable", action="store_true", help="便携模式：数据目录位于程序旁 data/")
    parser.add_argument("--debug", action="store_true", help="启用 DEBUG 级别日志")
    parser.add_argument("--version", action="version", version="%s %s" % (APP_NAME, __version__))
    parser.add_argument("--indicator-worker", dest="indicator_worker", default=None, metavar="SCRIPT", help=argparse.SUPPRESS)
    return parser


def run_indicator_worker(script: str) -> int:
    """外部指标 Python worker 分派（不导入应用/不启动界面或服务器）。"""
    try:
        from .indicators.worker import run_indicator_worker as _run
    except Exception as exc:  # pragma: no cover - 仅在安装损坏时
        sys.stderr.write("无法加载指标 worker：%s\n" % exc)
        return 1
    try:
        result = _run(script)
    except SystemExit:
        raise
    except Exception as exc:  # worker 不应把异常抛到 stdout（协议是 JSONL）
        sys.stderr.write("指标 worker 异常：%s\n" % exc)
        return 1
    if isinstance(result, int):
        return int(result)
    return 0


def _write_fatal(paths: Any, exc: BaseException, logger: Any = None) -> None:
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        logs_dir = Path(paths.logs_dir)
        logs_dir.mkdir(parents=True, exist_ok=True)
        with (logs_dir / "fatal.log").open("a", encoding="utf-8") as fh:
            fh.write("\n[%s] %s\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), APP_NAME, text))
    except Exception:
        pass
    if logger is not None:
        try:
            logger.error("errors", "程序顶层异常", {"error_type": type(exc).__name__, "error": str(exc)[:500]})
        except Exception:
            pass


def _show_fatal_messagebox(message: str) -> None:
    """无控制台的 Windows 打包版：用 MessageBox 告知用户；测试/源码模式不弹窗。"""
    try:
        if getattr(sys, "frozen", False) and os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, "%s · 启动失败" % APP_NAME, 0x10)
    except Exception:
        pass


def _configure_stdio() -> None:
    """无控制台/编码异常时保证 print 不抛异常。"""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None:
            try:
                stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
            except Exception:
                pass


def _run_native(controller: Any, paths: Any, logger: Any) -> int:
    """启动 PySide6 原生桌面窗口（阻塞直到窗口关闭）。"""
    from PySide6.QtWidgets import QApplication

    from .native.bridge import NativeBridge
    from .native.main_window import MainWindow
    from .native.theme import apply_app_theme

    app = QApplication.instance() or QApplication([sys.argv[0] if sys.argv else "TradingFlow"])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName("%s · %s" % (APP_NAME, APP_TAGLINE))
    app.setOrganizationName("TradingFlow")
    try:
        ui = controller.get_ui().get("ui") or {}
    except Exception:
        ui = {}
    apply_app_theme(app, ui)

    bridge = NativeBridge(controller)
    window = MainWindow(bridge)
    window.show()
    try:
        logger.info("system", "原生桌面界面已启动", {"version": __version__, "data_dir": str(paths.data_dir)})
    except Exception:
        pass
    try:
        return int(app.exec() or 0)
    finally:
        try:
            window.shutdown()
        except Exception:
            pass


def _run_api(controller: Any, paths: Any, logger: Any, app_cfg: dict, args: argparse.Namespace) -> int:
    """无界面模式：仅启动本地自动化 API（供测试/脚本/外部集成；非产品 UI）。"""
    from .api import bind_server_with_fallback, shutdown_server, start_server_thread

    stop_event = threading.Event()
    host = args.host if args.host is not None else str(app_cfg.get("host") or "127.0.0.1")
    port = args.port if args.port is not None else int(app_cfg.get("port") or 8765)
    try:
        server = bind_server_with_fallback(controller, host=host, port=port)
    except OSError as exc:
        logger.error("errors", "端口绑定失败", {"host": host, "port": port, "error": str(exc)})
        sys.stderr.write("无法绑定 %s:%s：%s\n" % (host, port, exc))
        return 2
    url = server.base_url

    def _on_shutdown() -> None:
        stop_event.set()
        shutdown_server(server)

    controller.set_shutdown_callback(_on_shutdown)
    start_server_thread(server)

    def _on_signal(signum: int, frame: object) -> None:
        try:
            logger.info("system", "收到退出信号，正在优雅停止", {"signal": int(signum)})
        except Exception:
            pass
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except Exception:
                pass

    try:
        print("%s v%s 无界面 API 模式已启动：%s" % (APP_NAME, __version__, url), flush=True)
        print("TRADINGFLOW_URL=%s" % url, flush=True)
        print("数据目录：%s" % paths.data_dir, flush=True)
    except Exception:
        pass

    try:
        while not stop_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        stop_event.set()
        try:
            logger.info("system", "收到 KeyboardInterrupt，正在优雅停止", {})
        except Exception:
            pass
    finally:
        shutdown_server(server)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)

    # 兜底：--indicator-worker 不启动应用（main.py 已经提前处理；直接调用 tradingflow.app.main 时也安全）
    if args.indicator_worker is not None:
        if not args.indicator_worker:
            sys.stderr.write("--indicator-worker 需要脚本路径\n")
            return 2
        return run_indicator_worker(args.indicator_worker)

    # 延迟导入：worker 路径不应加载应用/界面模块
    from .config import ConfigStore
    from .logging import StructuredLogger
    from .paths import bootstrap_runtime, resolve_paths
    from .services.controller import AppController

    paths = None
    logger = None
    controller = None
    exit_code = 0
    try:
        paths = resolve_paths(args.data_dir, portable=args.portable)
        bootstrap_runtime(paths)
        config = ConfigStore(paths.config_dir)
        app_cfg = config.app() or {}
        level = "DEBUG" if args.debug else str(app_cfg.get("log_level") or "INFO").upper()
        logger = StructuredLogger(
            paths.logs_dir,
            level=level,
            max_bytes=int(app_cfg.get("log_max_bytes") or 4 * 1024 * 1024),
            backup_count=int(app_cfg.get("log_backup_count") or 2),
        )

        headless = bool(args.no_open or args.api)
        controller = AppController(paths, config=config, logger=logger, ui_mode=not headless)
        controller.start()

        if headless:
            exit_code = _run_api(controller, paths, logger, app_cfg, args)
        else:
            exit_code = _run_native(controller, paths, logger)
    except SystemExit:
        raise
    except Exception as exc:
        exit_code = 1
        if paths is not None:
            _write_fatal(paths, exc, logger)
        else:
            try:
                sys.stderr.write("启动失败：%s\n" % exc)
            except Exception:
                pass
        _show_fatal_messagebox(
            "程序启动失败。\n\n%s\n\n详细信息已写入日志：%s"
            % (str(exc)[:300], (str(paths.logs_dir) if paths is not None else "logs"))
        )
    finally:
        if controller is not None:
            try:
                controller.shutdown()
            except Exception:
                pass
        if logger is not None:
            try:
                logger.info("system", "TradingFlow 已停止", {"version": __version__})
            except Exception:
                pass
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
