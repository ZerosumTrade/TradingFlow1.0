"""原生行情图：MT5 Light 白底 K 线 + 实时深度图（QPainter 自绘）。

设计要点
========
* 本模块只负责绘制与交互。K 线 / 盘口通过 ``NativeBridge`` 在后台线程加载
  （``run_async``），主线程只落地数据与 ``update()``；旧请求用递增序号丢弃，
  定时轮询带 in-flight 防重入。
* 视图连续：``bar_spacing`` 与 ``candle_width_ratio`` 始终是浮点数，滚轮使用指数
  缩放，不设档位、不量化；左键拖拽同时平移 X（时间）和 Y（价格偏移）。
* 所有颜色、字体均来自 ``theme.palette(ui)`` / ``theme.font`` 与 ui.json 的
  ``chart`` / ``depth`` 配置；不依赖 QSS、不加载任何 Web 资源。
* K 线、成交量、MA、最新价、回测买卖标记、十字光标与订单簿深度图；V5.5 增加
  可持久化绘图对象、图形模板与多品种叠加（共享时间轴）。
"""
from __future__ import annotations

import bisect
import copy
import math
import os
import time
from bisect import bisect_left
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
try:  # v5.2.1 GPU 实验：QOpenGLWidget + QPainter；导入失败/未启用时完全走原 QWidget raster
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
except Exception:  # pragma: no cover
    QOpenGLWidget = None  # type: ignore[assignment]
_CHART_GPU = (
    QOpenGLWidget is not None
    and str(os.environ.get("TRADINGFLOW_CHART_GPU", "0")).strip().lower()
    in ("1", "true", "yes", "on", "gl", "gpu", "opengl")
)
_ChartBase = QOpenGLWidget if _CHART_GPU else QWidget

from ..timeframes import TF_MS
from . import theme
from .bridge import run_async, shutdown_async
from .chart_drawings import (
    FIB_LEVELS,
    Drawing,
    DrawingPoint,
    DrawingStore,
    DrawingStyle,
    SymbolOverlay,
    create_drawing,
    drawing_handle_hits,
    drawing_hit_test,
    normalize_drawings,
    normalize_overlay_mode,
    normalize_overlays,
    series_values,
)
from .drawing_templates import (
    DrawingTemplate,
    builtin_templates,
    delete_template,
    find_template,
    normalize_templates,
    save_template,
)

# 绘图 / 品种叠加方法拆至 chart_drawing_mixin；此处回导 mixin，保持 chart.ChartDrawingMixin 可访问。
from .chart_drawing_mixin import ChartDrawingMixin

# 纯工具函数与指标序列已拆至 chart_math；此处回导，保持 chart._clamp 等旧访问路径。
from .chart_math import (
    _add_months,
    _adx_series,
    _ao_series,
    _atr_series,
    _boll_series,
    _cci_series,
    _clamp,
    _custom_value_decimals,
    _data_status,
    _decimals_for_step,
    _ema_optional,
    _ema_series,
    _fmt_clock,
    _fmt_full_time,
    _fmt_num,
    _fmt_pct,
    _fmt_qty_value,
    _fmt_signed_num,
    _fmt_tick_time,
    _fmt_volume,
    _kdj_series,
    _local_midnight_ms,
    _macd_series,
    _mfi_series,
    _nice_ticks,
    _obv_series,
    _pine_hex6,
    _pine_is_extended_item,
    _roc_series,
    _rsi_series,
    _series_at,
    _tail_n,
    _ticks_for_step,
    _to_float,
    _to_int,
    _trix_series,
    _williams_r_series,
)

try:  # v4：自定义指标公式引擎（缺失/损坏时图表仍可用，自定义指标静默跳过）
    from ..indicators.custom_formula import (
        validate_custom_indicator as _validate_custom_indicator,
        normalize_custom_indicator as _normalize_custom_indicator,
        evaluate_custom_indicator as _evaluate_custom_indicator,
        validate_formula_expr as _validate_formula_expr,
        default_formula_color as _default_formula_color,
    )
    from ..indicators import pine_engine as _pine_engine
except Exception:  # pragma: no cover - 仅防御导入环境异常
    _validate_custom_indicator = None
    _normalize_custom_indicator = None
    _evaluate_custom_indicator = None
    _validate_formula_expr = None
    _default_formula_color = None
    _pine_engine = None

_DAY_MS = 86_400_000
_HOUR_MS = 3_600_000
_MIN_MS = 60_000

# 内置缺省与 config/ui.json 对齐；ui_config 传入后会按 section 深合并。
_DEFAULT_UI: Dict[str, Any] = {
    "chart": {
        "default_timeframe": "15m",
        "history_bars": 420,
        "backtest_chart_bars": 600,
        "bar_spacing": 10.5,
        "min_bar_spacing": 3.5,
        "max_bar_spacing": 40.0,
        "candle_width_ratio": 0.66,
        "min_candle_width_ratio": 0.10,
        "max_candle_width_ratio": 0.98,
        "wheel_zoom_sensitivity": 0.0016,
        "shift_wheel_width_sensitivity": 0.0014,
        "price_zoom": 1.0,
    "min_price_zoom": 0.10,
        "max_price_zoom": 4.0,
        "price_wheel_sensitivity": 0.0016,
        "price_range_mode": "locked",
        "right_padding_bars": 4.0,
        "show_volume": True,
        "volume_height_ratio": 0.18,
        "volume_overlay": False,
        "header_collapsed": False,
        "drawing_toolbar_collapsed": False,
        "fullscreen_reminder": True,
        "drawing_snap_enabled": False,
        "drawing_snap_anchor": "close",
        "show_ma": True,
        "ma_periods": [5, 10, 20],
        "show_ema": False,
        "ema_periods": [12, 26],
        "show_boll": False,
        "boll_period": 20,
        "boll_mult": 2.0,
        "custom_indicators": [],
        "sub_indicator": "macd",
        "rsi_period": 14,
        "macd_fast": 12,
        "macd_slow": 26,
        "macd_signal": 9,
        "kdj_period": 9,
        "kdj_k_period": 3,
        "kdj_d_period": 3,
        "atr_period": 14,
        "show_grid": True,
        "grid_dash": [4, 4],
        "show_last_price_line": True,
        "show_trade_markers": True,
        "show_signal_markers": True,
        "drawings": [],
        "drawing_templates": [],
        "symbol_overlays": [],
        "drawing_tool": "select",
        "drawing_toolbar_visible": True,
        "default_drawing_style": {},
    },
    "depth": {
        "default_levels": 50,
        "refresh_ms": 800,
        "orderbook_depth": 16,
        "trades_limit": 30,
        "bid_color": "#199C61",
        "ask_color": "#D94A4F",
        "bid_fill": "#DFF2E8",
        "ask_fill": "#FCE3E3",
    },
}


# _merge_ui 依赖本模块的 _DEFAULT_UI，故与默认配置一起保留在 chart.py。
def _merge_ui(ui: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"theme": {}}
    out["chart"] = copy.deepcopy(_DEFAULT_UI["chart"])
    out["depth"] = copy.deepcopy(_DEFAULT_UI["depth"])
    if isinstance(ui, dict):
        for section in ("theme", "chart", "depth"):
            val = ui.get(section)
            if isinstance(val, dict):
                out[section].update(copy.deepcopy(val))
        for key, val in ui.items():
            if key not in out:
                out[key] = val
    return out


# 自定义指标 formula.color 非法或缺失时的兜底色板（与浅色 theme 对比度较好）
_CUSTOM_FALLBACK_COLORS: Tuple[str, ...] = (
    "#7C3AED", "#0EA5E9", "#DB2777", "#B45309",
    "#047857", "#4338CA", "#BE185D", "#0369A1",
)

# v4.2 倒放（逆序回放）参数：1× 每 600ms 回退一根；最快 4×=150ms；至少保留 12 根（数据不足时=全部）
_REPLAY_BASE_MS = 600
_REPLAY_MIN_BARS = 12
_REPLAY_SPEEDS: Tuple[float, ...] = (0.5, 1.0, 2.0, 4.0)
# v5.2：回放时自动向前多取一段「预热 K 线」，仅用于指标演算、不显示也不计入回放进度；
# 这样回放到历史区间时，MA/EMA/BOLL/MACD/RSI/KDJ/ATR 仍基于足够长的过去数据即时演算。
_REPLAY_WARMUP_BARS = 300
_REPLAY_WARMUP_SKIP_BARS = 5000
_MAX_KLINE_LIMIT = 300000
_ALL_HISTORY_TIMEOUT_MS = 900000  # 全部历史首次读取 OKX 全量可能需 4–8 分钟；留余量到 15 分钟，超时则退出并显示错误


# v5.0 新增内置副图规格（标准默认参数；无参数控件）。decimals="auto" 在重算时按量级缓存。
_SIMPLE_SUB_SPECS: Dict[str, Dict[str, Any]] = {
    "cci": {"title": "CCI", "args": "20", "fixed": None, "refs": (-100.0, 100.0), "zero": True, "color_idx": 0, "decimals": "auto"},
    "williams_r": {"title": "Williams %R", "args": "14", "fixed": (-100.0, 0.0), "refs": (-20.0, -80.0), "zero": False, "color_idx": 1, "decimals": 1},
    "roc": {"title": "ROC", "args": "12", "fixed": None, "refs": (), "zero": True, "color_idx": 2, "decimals": "auto"},
    "mfi": {"title": "MFI", "args": "14", "fixed": (0.0, 100.0), "refs": (20.0, 80.0), "zero": False, "color_idx": 0, "decimals": 1},
    "obv": {"title": "OBV", "args": "", "fixed": None, "refs": (), "zero": False, "color_idx": 1, "decimals": 0},
    "adx": {"title": "ADX", "args": "14", "fixed": (0.0, 100.0), "refs": (25.0,), "zero": False, "color_idx": 2, "decimals": 1},
    "trix": {"title": "TRIX", "args": "12", "fixed": None, "refs": (), "zero": True, "color_idx": 0, "decimals": "auto"},
    "ao": {"title": "AO", "args": "5,34", "fixed": None, "refs": (), "zero": True, "color_idx": 1, "decimals": "auto"},
}
_SIMPLE_SUB_KINDS: Tuple[str, ...] = tuple(_SIMPLE_SUB_SPECS.keys())
_ALL_SUB_KINDS: Tuple[str, ...] = ("macd", "rsi", "kdj", "atr") + _SIMPLE_SUB_KINDS


class _LazySubMap(dict):
    """v5.2.1：只常算当前副图；旧测试/QA 直接索引其它 kind 时按需补算并缓存。"""

    def __init__(self, ensure_fn: Any):
        super().__init__()
        self._ensure_fn = ensure_fn

    def __getitem__(self, key: Any) -> Any:
        if not dict.__contains__(self, key):
            try:
                self._ensure_fn(key)
            except Exception:
                pass
        return dict.__getitem__(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        if not dict.__contains__(self, key):
            try:
                self._ensure_fn(key)
            except Exception:
                pass
        return dict.get(self, key, default)

    def __contains__(self, key: object) -> bool:
        if not dict.__contains__(self, key):
            try:
                self._ensure_fn(key)
            except Exception:
                pass
        return dict.__contains__(self, key)


# ---------------------------------------------------------------------------
# v5.2 性能：完整 Pine 评估放入 QThreadPool（不阻塞 UI）；纯函数，可在工作线程调用。
# ---------------------------------------------------------------------------
PINE_LIVE_INTRABAR_REFRESH_S = 8.0   # 盘中当前 K 线变动时，SMC/Pine 低频率后台刷新（新 bar/收盘仍立即刷新）
PINE_EVAL_CACHE_KEEP = 6             # 每个指标保留最近若干数据快照的绘图结果（切换回放/退出可即时复用）


def _eval_pine_full_job(item: Dict[str, Any], bars: List[Dict[str, Any]]) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """完整 Pine 评估工作函数（线程池）：与旧 `_custom_resolve` 相同语义，绝不访问 Qt/UI。

    返回 ``(normalized_spec, result)``；失败返回 None。结果含 ``__pine_drawings__`` / ``__pine_meta__``。
    """
    if _pine_engine is None:
        return None
    try:
        ok_p, _errs_p = _pine_engine.validate_pine(item)
    except Exception:
        ok_p = False
    if not ok_p:
        return None
    try:
        spec_p = _pine_engine.normalize_pine_indicator(item)
        if not isinstance(spec_p, dict):
            return None
        inputs_p = spec_p.get("inputs") or []
        n_in = len(inputs_p)
        iv_raw = spec_p.get("input_values")
        iv = list(iv_raw) if isinstance(iv_raw, (list, tuple)) else []
        if len(iv) < n_in:
            iv = iv + [None] * (n_in - len(iv))
        elif len(iv) > n_in:
            iv = iv[:n_in]
        if not any(v is not None for v in iv):
            try:
                from ..indicators.pine_presets import pine_preset_for, preset_input_values
                _ps = pine_preset_for(inputs_p)
                if _ps is not None:
                    iv = preset_input_values(inputs_p, _ps)
            except Exception:
                pass
        color_candles = bool(spec_p.get("color_candles"))
        tbg_idx: Optional[int] = None
        for _ii, _inp in enumerate(inputs_p):
            _ttl = str(_inp.get("title") or "").strip().lower()
            if _inp.get("type") == "bool" and "trend background" in _ttl:
                tbg_idx = _ii
                break
        _tbg_val = False
        if tbg_idx is not None and tbg_idx < n_in:
            _v = iv[tbg_idx] if tbg_idx < len(iv) else None
            _tbg_val = bool(_v) if _v is not None else bool(inputs_p[tbg_idx].get("default", False))
        injected_bg = False
        if color_candles and tbg_idx is not None and not _tbg_val:
            iv[tbg_idx] = True
            injected_bg = True
        _custom_cols: List[str] = []
        for _ii, _inp in enumerate(inputs_p):
            if str(_inp.get("type") or "") != "color":
                continue
            _v = iv[_ii] if _ii < len(iv) else None
            _hx = _pine_hex6(_v)
            _dhx = _pine_hex6(_inp.get("default"))
            if _hx and _hx != _dhx:
                _custom_cols.append(_hx)
        arts_fn = getattr(_pine_engine, "evaluate_pine_artifacts", None)
        if callable(arts_fn):
            arts = arts_fn(spec_p, bars, input_values=(iv if any(v is not None for v in iv) else None))
        else:
            arts = {"series": _pine_engine.evaluate_pine_indicator(spec_p, bars, input_values=(iv if any(v is not None for v in iv) else None)), "drawings": {}}
        if not isinstance(arts, dict):
            return None
        result_p = arts.get("series")
        result_p = dict(result_p) if isinstance(result_p, dict) else {}
        drawings_p = arts.get("drawings")
        drawings_p = drawings_p if isinstance(drawings_p, dict) else {}
        draw_nonempty = any(bool(drawings_p.get(k)) for k in ("labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"))
        if result_p or draw_nonempty or spec_p.get("formulas"):
            result_p["__pine_drawings__"] = drawings_p
            result_p["__pine_meta__"] = {
                "input_values": iv,
                "color_candles": color_candles,
                "suppress_bgcolor": bool(injected_bg),
                "custom_colors": _custom_cols,
            }
            return spec_p, result_p
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# MarketChart
# ---------------------------------------------------------------------------
class MarketChart(ChartDrawingMixin, _ChartBase):
    """MT5 Light 风格行情图：K 线（滚轮连续缩放 / XY 拖拽 / 十字光标 / 回测标记）+ 深度图。"""

    errorOccurred = Signal(str)
    dataUpdated = Signal(dict)
    crosshairChanged = Signal(dict)
    replayStateChanged = Signal(bool)
    allHistoryStateChanged = Signal(bool)
    customIndicatorsChanged = Signal(dict)
    drawingsChanged = Signal(dict)
    overlaysChanged = Signal(dict)

    def __init__(self, bridge: Any, ui_config: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._bridge = bridge
        if ui_config is None and bridge is not None and callable(getattr(bridge, "get_ui", None)):
            try:
                got = bridge.get_ui()
                if isinstance(got, dict) and got:
                    ui_config = got
            except Exception:
                ui_config = None
        self._ui: Dict[str, Any] = _merge_ui(ui_config if isinstance(ui_config, dict) else None)
        self._pal: Dict[str, Any] = {}
        self._colors: Dict[str, QColor] = {}
        self._alpha_cache: Dict[Tuple[str, int], QColor] = {}
        self._fonts: Dict[str, Any] = {}
        self._fm: Dict[str, QFontMetricsF] = {}
        self._ma_colors: List[QColor] = []
        self._install_theme()

        chart_cfg = self._chart_cfg()
        # ---- v5.5 用户绘图 / 模板 / 品种叠加（全部 JSON 可序列化）----
        self._drawing_store = DrawingStore(chart_cfg.get("drawings"))
        self._drawing_templates = normalize_templates(chart_cfg.get("drawing_templates"))
        overlay_raw = chart_cfg.get("symbol_overlays", chart_cfg.get("overlays"))
        self._overlay_specs = normalize_overlays(overlay_raw)
        self._overlay_data: Dict[str, Dict[str, Any]] = {}
        self._overlay_seq = 0
        self._overlay_revision = 0
        self._drawing_tool = "select"
        configured_tool = str(chart_cfg.get("drawing_tool") or "select").strip().lower()
        self._drawing_tool = configured_tool if configured_tool in ("select", "trend", "horizontal", "rectangle", "ellipse", "fib", "text", "eraser") else "select"
        self._drawing_default_style = DrawingStyle.from_dict(chart_cfg.get("default_drawing_style"))
        self._drawing_gesture: Optional[Dict[str, Any]] = None
        self._drawing_hover_id: Optional[str] = None
        self._drawing_base_hidden_id: Optional[str] = None
        self._drawing_toolbar_visible = bool(chart_cfg.get("drawing_toolbar_visible", True))
        self._drawing_toolbar_collapsed = bool(chart_cfg.get("drawing_toolbar_collapsed", False))
        self._drawing_toolbar: Optional[QFrame] = None
        self._drawing_collapse_button: Optional[QToolButton] = None
        self._drawing_tool_buttons: Dict[str, QToolButton] = {}
        self._drawing_delete_button: Optional[QToolButton] = None
        self._drawing_aux_buttons: List[QToolButton] = []
        self._drawing_toolbar_compact: Optional[bool] = None
        self._drawing_snap_button: Optional[QToolButton] = None
        self._drawing_snap_anchor_combo: Optional[QComboBox] = None
        self._drawing_press: Optional[Dict[str, Any]] = None
        self._drawing_long_press_timer = QTimer(self)
        self._drawing_long_press_timer.setSingleShot(True)
        self._drawing_long_press_timer.setInterval(450)
        self._drawing_long_press_timer.timeout.connect(self._on_drawing_long_press)
        self._drawing_dialog: Any = None
        self._symbol: str = ""
        self._meta: Dict[str, Any] = {}
        self._timeframe: str = str(chart_cfg.get("default_timeframe") or "15m")
        self._mode: str = "live"
        self._depth_mode: bool = False
        self._started: bool = False
        self._stopped: bool = False

        # ---- K 线数据状态 ----
        self._klines: List[Dict[str, float]] = []
        self._bar_times: List[int] = []
        self._klines_key: Optional[Tuple[str, str, str]] = None
        self._klines_sig: Any = None
        self._kline_meta: Dict[str, Any] = {}
        self._kline_error: str = ""
        self._kline_loaded: bool = False
        self._kline_busy: bool = False
        self._kline_seq: int = 0
        self._kline_active_seq: int = -1
        self._ma: Dict[int, List[Optional[float]]] = {}
        self._ema: Dict[int, List[Optional[float]]] = {}
        self._boll: Dict[str, Any] = {}
        self._sub: Dict[str, Any] = {}
        # v4 自定义指标：解析后的 overlay/oscillator 组 + 评估缓存（paint 内不重复计算）
        self._custom_overlays: List[Dict[str, Any]] = []
        self._custom_oscillators: List[Dict[str, Any]] = []
        # v5.2 Pine 完整绘图输出（labels/boxes/lines/tables/bgcolor/plotshapes）；随 K 线/配置重算
        self._custom_pine_drawings: List[Dict[str, Any]] = []
        # v5.2 设置窗口：K线实体染色（应用级）逐 bar 颜色；与 _custom_pine_drawings 同生命周期
        self._pine_candle_tints: List[Optional[QColor]] = []
        # 右侧价格轴上的 Pine 价位阈值同色标签（paint 时由当前 drawings 计算，供测试/诊断）
        self._pine_axis_tags: List[Dict[str, Any]] = []
        # v5.2 SMC/Pine 仪表盘「指标设置」按钮（独立设置窗口入口；随 Pine 顶部表格定位）
        self._pine_settings_buttons: List[QPushButton] = []
        self._pine_settings_dialog: Any = None
        # v5.2 性能：完整 Pine 评估异步化 + 数据快照缓存（避免 2s+ 评估阻塞 UI 线程）
        self._pine_eval_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._pine_eval_pending: Dict[str, Any] = {}
        self._pine_eval_sched_ts: Dict[str, float] = {}
        # 子进程评估（避免 Python GIL 拖慢 120fps UI；失败则回退线程池）
        self._pine_proc: Any = None
        self._pine_proc_conn: Any = None
        self._pine_proc_pending: Dict[int, Dict[str, Any]] = {}
        self._pine_proc_starting: bool = False
        self._pine_proc_listener: Any = None
        self._pine_proc_started_at: float = 0.0
        self._pine_proc_start_seq: int = 0
        self._pine_proc_deferred: List[Dict[str, Any]] = []
        self._pine_proc_auth_token: str = ""
        self._pine_proc_auth_buf: bytearray = bytearray()
        self._pine_proc_authenticated: bool = False
        self._pine_proc_seq: int = 0
        self._pine_proc_disabled: bool = False
        self._pine_proc_timer = QTimer(self)
        self._pine_proc_timer.setInterval(25)
        self._pine_proc_timer.timeout.connect(self._poll_pine_proc)
        # v5.2 120fps：非悬停底图缓存（十字光标移动只重绘图例/副图 header/十字线与标签）
        self._base_cache_pixmap: Any = None
        self._base_cache_key: Any = None
        self._ui_hash_cache: Any = None
        self._markers_hash_cache: Any = None
        # v5.2.1：指标懒计算（只算当前副图；snapshot/直接索引时按需补齐并缓存）
        self._ind_ctx_cache: Any = None
        self._ind_full_ready: bool = False
        self._ind_full_sig: Any = None
        # v5.2.1：平移拖拽快速预览（复用底图按位移 blit；松手后全量重建）；live payload 拖拽期间延迟
        self._drag_preview_ready: bool = False
        self._drag_preview_active: bool = False
        self._drag_base_ro: float = 0.0
        self._drag_base_shift: float = 0.0
        self._drag_base_spacing: float = 0.0
        self._drag_base_anchor: float = 0.0
        self._drag_base_zoom: float = 1.0
        self._drag_base_ratio: float = 0.0
        self._drag_pending_payload: Any = None
        self._drag_pending_key: Any = None
        self._drag_pending_seq: int = -1
        self._drag_pending_error: Any = None
        self._drag_layout: Any = None
        self._custom_cache_key: Any = None
        self._custom_eval_count: int = 0

        # ---- 深度数据状态 ----
        self._depth_data: Optional[Dict[str, Any]] = None
        self._depth_key: Optional[Tuple[str, str]] = None
        self._depth_sig_cache: Any = None
        self._depth_error: str = ""
        self._depth_loaded: bool = False
        self._depth_busy: bool = False
        self._depth_seq: int = 0
        self._depth_active_seq: int = -1
        self._depth_flash_until: float = 0.0

        # ---- 回测标记 ----
        self._markers: List[Dict[str, Any]] = []
        self._markers_tf: Optional[str] = None

        # ---- 价格精度 ----
        self._price_prec: int = 2
        self._prec_auto: bool = True
        self._apply_meta_precision()

        # ---- 视图状态（连续浮点，不做量化）----
        self._spacing: float = _clamp(_to_float(chart_cfg.get("bar_spacing"), 10.5) or 10.5, *self._spacing_bounds())
        self._candle_ratio: float = _clamp(
            _to_float(chart_cfg.get("candle_width_ratio"), 0.66) or 0.66, *self._ratio_bounds()
        )
        self._right_offset: float = 0.0
        self._price_shift_px: float = 0.0
        # 价格轴滚轮纵向缩放：1.0=默认高度；>1 放大 K 线高度（可见价格区间收窄）。
        # 单独使用 _price_anchor_px 记录缩放的竖向锚定，不污染用户拖拽的 price_shift_px。
        self._price_anchor_px: float = 0.0
        self._price_zoom: float = _clamp(
            _to_float(chart_cfg.get("price_zoom"), 1.0) or 1.0, *self._price_zoom_bounds()
        )
        # price_range_mode=locked：加载/切标的周期模式/reset 时按默认可见窗口算出的固定基准
        self._locked_range: Optional[Tuple[float, float]] = None
        self._locked_range_key: Any = None
        self._locked_seen_ts: Optional[int] = None

        # ---- 交互状态 ----
        self._hover_pos: Optional[QPointF] = None
        self._dragging: bool = False
        self._drag_last: Optional[QPointF] = None
        self._drag_min_ro: float = 0.0

        # ---- 瞬时提示 / 错误节流 ----
        self._hud_text: str = ""
        self._hud_until: float = 0.0
        self._last_err_emit: Dict[str, Tuple[str, float]] = {"kline": ("", 0.0), "depth": ("", 0.0)}
        self._paint_error: str = ""

        # ---- v4.2 倒放回放（只切片显示，不改数据源/bar/回测引擎）----
        self._replay_active: bool = False
        self._replay_paused: bool = False
        self._replay_speed: float = 1.0
        self._replay_full: Optional[List[Dict[str, Any]]] = None
        self._replay_total: int = 0
        self._replay_visible: int = 0
        self._replay_saved: Dict[str, Any] = {}
        self._replay_pending_payload: Any = None
        self._replay_pending_key: Any = None
        self._replay_pending_error: str = ""
        self._replay_pending_seq: int = -1
        self._replay_warmup: List[Dict[str, Any]] = []
        self._replay_warmup_sig: Any = ()
        self._replay_scrub_dragging: bool = False
        self._replay_scrub_was_playing: bool = False
        self._replay_warmup_seq: int = 0
        self._replay_warmup_key: Tuple[str, str, str] = ("", "", "")

        # ---- v4.3 全部历史（limit="all"；不受 2000/300000 显示限制）----
        self._all_history_mode: bool = False
        self._all_history_loading: bool = False
        self._all_history_loaded: bool = False
        self._all_history_count: int = 0
        self._all_history_start_ms: Optional[int] = None
        self._all_history_seq: int = -1
        self._all_history_text: str = ""
        self._all_history_timeout_ms: int = _ALL_HISTORY_TIMEOUT_MS

        self._init_timers()
        self._build_replay_overlay()
        self._build_all_history_badge()

        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setMinimumSize(400, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._build_drawing_toolbar()

        # 兼容独立使用：若事件循环开始前主窗口没有调用 set_symbol，则默认首载 BTC/USDT 永续。
        # 主窗口在构造后立即 set_symbol 时 _started 已为 True，不会重复请求。
        QTimer.singleShot(0, self._auto_start)

    # ------------------------------------------------------------------ 配置 / 主题
    def _chart_cfg(self) -> Dict[str, Any]:
        val = self._ui.get("chart")
        return val if isinstance(val, dict) else {}

    def _depth_cfg(self) -> Dict[str, Any]:
        val = self._ui.get("depth")
        return val if isinstance(val, dict) else {}

    def _spacing_bounds(self) -> Tuple[float, float]:
        chart = self._chart_cfg()
        lo = _to_float(chart.get("min_bar_spacing"), 3.5)
        hi = _to_float(chart.get("max_bar_spacing"), 40.0)
        lo = max(0.5, lo if lo is not None else 3.5)
        hi = max(lo + 0.1, hi if hi is not None else 40.0)
        return lo, hi

    def _ratio_bounds(self) -> Tuple[float, float]:
        chart = self._chart_cfg()
        lo = _to_float(chart.get("min_candle_width_ratio"), 0.10)
        hi = _to_float(chart.get("max_candle_width_ratio"), 0.98)
        lo = _clamp(lo if lo is not None else 0.10, 0.01, 1.0)
        hi = _clamp(hi if hi is not None else 0.98, lo, 1.0)
        return lo, hi

    def _right_padding(self) -> float:
        return _clamp(_to_float(self._chart_cfg().get("right_padding_bars"), 4.0) or 4.0, 0.0, 60.0)

    def _zoom_sens(self) -> float:
        v = _to_float(self._chart_cfg().get("wheel_zoom_sensitivity"), 0.0016)
        return v if (v is not None and v > 0) else 0.0016

    def _shift_sens(self) -> float:
        v = _to_float(self._chart_cfg().get("shift_wheel_width_sensitivity"), 0.0014)
        return v if (v is not None and v > 0) else 0.0014

    def _price_zoom_bounds(self) -> Tuple[float, float]:
        """价格轴滚轮纵向缩放（K 线高度）的连续比例范围。"""
        chart = self._chart_cfg()
        # v5.2：K线高度缩放最小值 = 10%（0.10），最大 400%
        _raw_lo = _to_float(chart.get("min_price_zoom"), 0.10)
        # 旧配置里默认 0.35（35%）迁移为新的 10% 下限
        try:
            if _raw_lo is not None and abs(float(_raw_lo) - 0.35) < 1e-9:
                _raw_lo = 0.10
        except Exception:
            pass
        lo = _raw_lo
        hi = _to_float(chart.get("max_price_zoom"), 4.0)
        lo = _clamp(lo if lo is not None else 0.10, 0.10, 20.0)
        hi = _clamp(hi if hi is not None else 4.0, lo, 20.0)
        return lo, hi

    def _price_zoom_sens(self) -> float:
        v = _to_float(self._chart_cfg().get("price_wheel_sensitivity"), 0.0016)
        return v if (v is not None and v > 0) else 0.0016

    def _kline_interval_ms(self) -> int:
        v = _to_float(self._chart_cfg().get("refresh_ms"), 1200)
        return int(_clamp(v if v is not None else 1200.0, 300.0, 10000.0))

    def _depth_interval_ms(self) -> int:
        v = _to_float(self._depth_cfg().get("refresh_ms"), 800)
        return int(_clamp(v if v is not None else 800.0, 150.0, 60000.0))

    def _depth_levels(self) -> int:
        # 主图深度图默认档位 = ui.depth.default_levels（50）；orderbook_depth 是底部「深度盘口」
        # 面板的档数，仅在 default_levels 缺失时作为回退。范围 1–50（bridge/OKX 上限）。
        cfg = self._depth_cfg()
        v = _to_float(cfg.get("default_levels"), None)
        if v is None:
            v = _to_float(cfg.get("orderbook_depth"), 50)
        return int(_clamp(v if v is not None else 50, 1.0, 50.0))

    def _ma_periods(self) -> List[int]:
        raw = self._chart_cfg().get("ma_periods")
        out: List[int] = []
        if isinstance(raw, (list, tuple)):
            for item in raw:
                try:
                    p = int(item)
                except (TypeError, ValueError):
                    continue
                if p > 0 and p not in out:
                    out.append(p)
        if not out:
            out = [5, 10, 20]
        return out[:8]

    def _ema_periods(self) -> List[int]:
        raw = self._chart_cfg().get("ema_periods")
        out: List[int] = []
        if isinstance(raw, (list, tuple)):
            for item in raw:
                try:
                    p = int(item)
                except (TypeError, ValueError):
                    continue
                if p > 0 and p not in out:
                    out.append(p)
        if not out:
            out = [12, 26]
        return out[:6]

    def _boll_period(self) -> int:
        v = _to_float(self._chart_cfg().get("boll_period"), 20)
        return int(_clamp(v if v is not None else 20, 2.0, 200.0))

    def _boll_mult(self) -> float:
        v = _to_float(self._chart_cfg().get("boll_mult"), 2.0)
        if v is None or not math.isfinite(v) or v <= 0:
            return 2.0
        return float(_clamp(v, 0.1, 10.0))

    def _sub_indicator(self) -> str:
        raw = str(self._chart_cfg().get("sub_indicator") or "macd").strip().lower()
        if raw in ("macd", "rsi", "kdj", "atr", "none") or raw in _SIMPLE_SUB_KINDS:
            return raw
        return "macd"

    def _rsi_period(self) -> int:
        v = _to_float(self._chart_cfg().get("rsi_period"), 14)
        return int(_clamp(v if v is not None else 14, 2.0, 200.0))

    def _macd_params(self) -> Tuple[int, int, int]:
        cfg = self._chart_cfg()
        fast = int(_clamp(_to_float(cfg.get("macd_fast"), 12) or 12, 1.0, 200.0))
        slow = int(_clamp(_to_float(cfg.get("macd_slow"), 26) or 26, 1.0, 300.0))
        signal = int(_clamp(_to_float(cfg.get("macd_signal"), 9) or 9, 1.0, 200.0))
        if fast >= slow:
            fast, slow = 12, 26
        return fast, slow, signal

    def _kdj_params(self) -> Tuple[int, int, int]:
        cfg = self._chart_cfg()
        n = int(_clamp(_to_float(cfg.get("kdj_period"), 9) or 9, 2.0, 200.0))
        kp = int(_clamp(_to_float(cfg.get("kdj_k_period"), 3) or 3, 1.0, 50.0))
        dp = int(_clamp(_to_float(cfg.get("kdj_d_period"), 3) or 3, 1.0, 50.0))
        return n, kp, dp

    def _atr_period(self) -> int:
        v = _to_float(self._chart_cfg().get("atr_period"), 14)
        return int(_clamp(v if v is not None else 14, 2.0, 200.0))

    def _price_range_mode(self) -> str:
        raw = str(self._chart_cfg().get("price_range_mode") or "locked").strip().lower()
        if raw in ("locked", "all", "visible"):
            return raw
        return "locked"

    def _install_theme(self) -> None:
        ui = self._ui
        self._pal = theme.palette(ui)
        self._colors = {}
        self._alpha_cache = {}
        self._fonts = {
            "symbol": theme.font(13, bold=True, ui=ui),
            "title": theme.font(14, bold=True, ui=ui),
            "tf": theme.font(11, bold=True, mono=True, ui=ui),
            "badge": theme.font(10, bold=True, ui=ui),
            "ui11": theme.font(11, ui=ui),
            "ui10": theme.font(10, ui=ui),
            "ui10b": theme.font(10, bold=True, ui=ui),
            "ui9": theme.font(9, ui=ui),
            "mono11": theme.font(11, mono=True, ui=ui),
            "mono11b": theme.font(11, bold=True, mono=True, ui=ui),
            "mono10": theme.font(10, mono=True, ui=ui),
            "mono10b": theme.font(10, bold=True, mono=True, ui=ui),
            "mono9": theme.font(9, mono=True, ui=ui),
            "state": theme.font(13, bold=True, ui=ui),
            "state_sub": theme.font(11, ui=ui),
            "hud": theme.font(11, bold=True, ui=ui),
        }
        self._fm = {key: QFontMetricsF(font) for key, font in self._fonts.items()}
        cols: List[QColor] = []
        raw = self._pal.get("ma_colors")
        if isinstance(raw, (list, tuple)):
            for item in raw:
                c = QColor(str(item))
                if c.isValid():
                    cols.append(c)
        if not cols:
            cols = [self._c("accent"), self._c("warning"), self._c("down")]
        self._ma_colors = cols

    def _c(self, key: str, alpha: Optional[int] = None) -> QColor:
        """从主题色板取色（可带 alpha）；全部绘制色都经由这里。"""
        base = self._colors.get(key)
        if base is None:
            raw = self._pal.get(key)
            base = QColor(str(raw)) if raw is not None else QColor()
            if not base.isValid():
                base = QColor(str(self._pal.get("text") or "#000000"))
            self._colors[key] = base
        if alpha is None:
            return base
        a = int(max(0, min(255, alpha)))
        cache_key = (key, a)
        out = self._alpha_cache.get(cache_key)
        if out is None:
            out = QColor(base)
            out.setAlpha(a)
            self._alpha_cache[cache_key] = out
        return out

    def _dc(self, key: str, fallback: str = "text", alpha: Optional[int] = None) -> QColor:
        """深度图颜色：优先 ui.depth.*；缺失时回退到主题色。"""
        raw = self._depth_cfg().get(key)
        c: Optional[QColor] = None
        if isinstance(raw, str) and raw.strip():
            probe = QColor(raw)
            if probe.isValid():
                c = probe
        if c is None:
            c = QColor(self._c(fallback))
        if alpha is not None:
            c.setAlpha(int(max(0, min(255, alpha))))
        return c

    def _ma_color(self, idx: int) -> QColor:
        if not self._ma_colors:
            return self._c("accent")
        return self._ma_colors[idx % len(self._ma_colors)]

    def _ema_color(self, idx: int) -> QColor:
        """EMA 颜色：复用 ma_colors 并错开一位，与 MA 曲线可区分（图例文字也标注 EMA）。"""
        if not self._ma_colors:
            return self._c("accent")
        return self._ma_colors[(idx + 1) % len(self._ma_colors)]

    def _boll_color(self) -> QColor:
        return self._c("text_secondary")

    def _init_timers(self) -> None:
        self._kline_timer = QTimer(self)
        self._kline_timer.setInterval(self._kline_interval_ms())
        self._kline_timer.timeout.connect(self._on_kline_tick)

        self._depth_timer = QTimer(self)
        self._depth_timer.setInterval(self._depth_interval_ms())
        self._depth_timer.timeout.connect(self._on_depth_tick)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(60)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._replay_timer = QTimer(self)
        self._replay_timer.setInterval(self._replay_interval_ms())
        self._replay_timer.timeout.connect(self._on_replay_tick)

        self._all_history_timeout_timer = QTimer(self)
        self._all_history_timeout_timer.setSingleShot(True)
        self._all_history_timeout_timer.setInterval(_ALL_HISTORY_TIMEOUT_MS)
        self._all_history_timeout_timer.timeout.connect(self._on_all_history_timeout)

        # V5.5：叠加行情独立轮询，避免悬停/平移触发额外请求。
        self._overlay_timer = QTimer(self)
        self._overlay_timer.setInterval(2000)
        self._overlay_timer.timeout.connect(self._on_overlay_tick)

    # ------------------------------------------------------------------ 公共接口
    def set_symbol(self, symbol: str, meta: Optional[dict] = None) -> None:
        """切换标的并立即加载（保留当前模式 / 深度开关 / 标记列表）。"""
        self._revive()
        if self._replay_active:
            self._exit_replay(apply_pending=False, show_hud=False)
        if self._all_history_mode:
            self._deactivate_all_history(emit=True, reload=False)
        sym = str(symbol or "").strip()
        old_sym = self._symbol
        if meta is not None and isinstance(meta, dict):
            self._meta = dict(meta)
        elif sym != old_sym:
            self._meta = {}
        self._symbol = sym
        self._apply_meta_precision()
        self._reset_view_state()
        self._clear_hover()
        self._hud_text = ""
        self._started = True
        self._clear_klines()
        self._clear_depth()
        if sym:
            self._load_active()
        else:
            self._apply_timer_plan()
        self.update()

    def set_timeframe(self, timeframe: str) -> None:
        """切换周期并加载；深度视图下只更新状态，切回 K 线时加载新周期。"""
        self._revive()
        if self._replay_active:
            self._exit_replay(apply_pending=False, show_hud=False)
        if self._all_history_mode:
            self._deactivate_all_history(emit=True, reload=False)
        tf = str(timeframe or "").strip()
        if not tf:
            return
        self._timeframe = tf
        self._reset_view_state()
        self._clear_hover()
        self._hud_text = ""
        if self._depth_mode:
            if self._klines and self._klines_key != (self._symbol, self._timeframe, self._mode):
                self._clear_klines()
            self.update()
            return
        self._started = True if self._symbol else self._started
        self._clear_klines()
        if self._symbol:
            self._load_active()
        else:
            self._apply_timer_plan()
        self.update()

    def set_mode(self, mode: str) -> None:
        """切换 live / backtest（主窗口应先切换 controller 模式，再调用这里）。"""
        self._revive()
        if self._replay_active:
            self._exit_replay(apply_pending=False, show_hud=False)
        if self._all_history_mode:
            self._deactivate_all_history(emit=True, reload=False)
        m = str(mode or "").strip().lower()
        if m not in ("live", "backtest"):
            m = "backtest" if "back" in m else "live"
        self._mode = m
        self._reset_view_state()
        self._clear_hover()
        self._hud_text = ""
        self._started = True if self._symbol else self._started
        self._clear_klines()
        self._clear_depth()
        if self._symbol:
            self._load_active()
        else:
            self._apply_timer_plan()
        self.update()

    def set_markers(self, markers: list, timeframe: Optional[str] = None) -> None:
        """保存回测标记；仅在当前 symbol + timeframe 匹配时绘制。

        过滤规则：marker 自带 ``symbol`` 时必须等于当前 symbol；周期取传入的
        ``timeframe`` 或 marker 自带的 ``timeframe``，有值时须等于当前周期。
        """
        arr: List[Dict[str, Any]] = []
        if isinstance(markers, (list, tuple)):
            for item in markers:
                if isinstance(item, dict):
                    arr.append(dict(item))
        self._markers = arr
        self._markers_tf = str(timeframe) if timeframe is not None and str(timeframe) else None
        self.update()

    def set_depth_mode(self, enabled: bool) -> None:
        """True=实时深度图；False=K 线。切换时自动按当前 symbol 拉取对应数据。"""
        self._revive()
        enabled = bool(enabled)
        if enabled and self._replay_active:
            self._exit_replay(apply_pending=False, show_hud=False)
        if enabled and self._all_history_mode:
            # 深度图不可用全部历史：退出、emit False，并清 K 线以便切回时按普通 limit 重拉
            self._deactivate_all_history(emit=True, reload=False, clear_klines=True)
        if enabled == self._depth_mode:
            self.update()
            return
        self._depth_mode = enabled
        self._clear_hover()
        self._hud_text = ""
        self._dragging = False
        self._drag_last = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if enabled:
            self._kline_timer.stop()
            key = (self._symbol, self._mode)
            if self._depth_data is None or self._depth_key != key:
                self._clear_depth()
            if self._symbol:
                self._request_depth(force=True)
        else:
            self._depth_timer.stop()
            key = (self._symbol, self._timeframe, self._mode)
            have = bool(self._klines) and self._klines_key == key
            if not have:
                self._clear_klines()
            if self._symbol:
                if self._mode == "live" or not have:
                    self._request_klines(force=True)
        self._apply_timer_plan()
        self.update()

    def is_depth_mode(self) -> bool:
        return bool(self._depth_mode)

    # ------------------------------------------------------------------ v4.2 倒放回放（公共 API）
    @property
    def replay_active(self) -> bool:
        """倒放回放是否处于激活状态（暂停/到最早仍为 True）。"""
        return bool(self._replay_active)

    @property
    def replay_progress(self) -> Tuple[int, int]:
        """(当前显示根数, 总根数)；未激活时两者均=当前完整 K 线数。"""
        if self._replay_active:
            return (int(self._replay_visible), int(self._replay_total))
        n = len(self._klines)
        return (n, n)

    @property
    def replay_speed(self) -> float:
        return float(self._replay_speed)

    @property
    def replay_paused(self) -> bool:
        return bool(self._replay_paused)

    def _replay_normalize_speed(self, speed: Any) -> float:
        try:
            v = float(speed)
        except (TypeError, ValueError):
            return float(self._replay_speed or 1.0)
        if not math.isfinite(v) or v <= 0:
            return float(self._replay_speed or 1.0)
        # 吸附到 0.5×/1×/2×/4×；返回生效值
        return float(min(_REPLAY_SPEEDS, key=lambda s: abs(s - v)))

    def _replay_interval_ms(self) -> int:
        sp = float(self._replay_speed or 1.0)
        return max(30, int(round(_REPLAY_BASE_MS / max(0.25, sp))))

    def _replay_min(self) -> int:
        if self._replay_total <= 0:
            return 0
        return max(1, min(_REPLAY_MIN_BARS, int(self._replay_total)))

    def _sig_for_bars(self, bars: Sequence[Dict[str, Any]]) -> Any:
        return tuple(
            (
                b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"],
                b.get("confirm"), b.get("complete"),
            )
            for b in bars
        )

    def start_reverse_replay(self, *, speed: float = 1.0) -> bool:
        """从最新 K 线开始逆序回放（只切片显示：不改数据源/不写 bar/不影响回测/下单）。"""
        if self._replay_active:
            self.set_replay_speed(speed)
            return True
        if self._depth_mode or not self._klines:
            return False
        self._cancel_drawing_gesture(update=False)
        eff = self._replay_normalize_speed(speed)
        full = [dict(b) for b in self._klines]
        total = len(full)
        if total <= 0:
            return False
        self._replay_speed = eff
        self._replay_full = full
        self._replay_total = total
        self._replay_visible = total
        self._replay_saved = {
            "spacing": self._spacing,
            "candle_ratio": self._candle_ratio,
            "right_offset": self._right_offset,
            "price_shift_px": self._price_shift_px,
            "price_anchor_px": self._price_anchor_px,
            "price_zoom": self._price_zoom,
            "locked_range": self._locked_range,
            "locked_range_key": self._locked_range_key,
            "locked_seen_ts": self._locked_seen_ts,
            "klines_sig": self._klines_sig,
            "klines_key": self._klines_key,
        }
        self._replay_pending_payload = None
        self._replay_pending_key = None
        self._replay_pending_error = ""
        self._replay_pending_seq = -1
        self._replay_warmup = []
        self._replay_warmup_sig = ()
        self._replay_warmup_key = (str(self._symbol or ""), str(self._timeframe or ""), str(self._mode or ""))
        self._replay_warmup_seq += 1
        self._replay_active = True
        self._replay_paused = False
        # 回放起点：最新 K 线对齐右边界、纵向默认适配；spacing/ratio 保留，退出时恢复全部原视窗。
        self._right_offset = 0.0
        self._price_shift_px = 0.0
        self._price_anchor_px = 0.0
        self._price_zoom = 1.0
        self._klines = full
        self._bar_times = [int(b["time"]) for b in self._klines]
        self._klines_sig = self._sig_for_bars(self._klines)
        self._clear_hover()
        self._recompute_indicators()
        self._clamp_view()
        self._update_replay_overlay()
        if self._replay_visible <= self._replay_min():
            self._replay_paused = True
            self._replay_timer.stop()
            self._show_hud("已到最早", 1.3)
        else:
            self._replay_timer.start(self._replay_interval_ms())
            self._show_hud("倒放开始 · 从最新 K 线回退", 1.3)
        try:
            self.replayStateChanged.emit(True)
        except Exception:
            pass
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        try:
            self._request_replay_warmup()
        except Exception:
            pass
        self.update()
        return True

    def _exit_replay(self, apply_pending: bool = True, show_hud: bool = True) -> None:
        """内部退出：恢复全量数据/指标/锁定区间/开启前视窗与回测标记；可选应用期间收到的最新行情。"""
        if not self._replay_active:
            return
        saved = self._replay_saved or {}
        full = self._replay_full
        pending = self._replay_pending_payload
        pending_key = self._replay_pending_key
        pending_seq = self._replay_pending_seq
        self._replay_active = False
        self._replay_paused = False
        self._replay_scrub_dragging = False
        try:
            self._replay_timer.stop()
        except Exception:
            pass
        self._replay_full = None
        self._replay_pending_payload = None
        self._replay_pending_key = None
        self._replay_pending_seq = -1
        self._replay_total = 0
        self._replay_visible = 0
        self._replay_saved = {}
        self._replay_warmup = []
        self._replay_warmup_sig = ()
        self._replay_warmup_seq += 1
        self._replay_warmup_key = ("", "", "")
        if full is not None:
            self._klines = [dict(b) for b in full]
            self._bar_times = [int(b["time"]) for b in self._klines]
            self._klines_sig = saved.get("klines_sig")
            self._klines_key = saved.get("klines_key", self._klines_key)
        for attr in ("spacing", "candle_ratio", "right_offset", "price_shift_px", "price_anchor_px", "price_zoom"):
            if attr in saved:
                setattr(self, "_" + attr, saved[attr])
        self._locked_range = saved.get("locked_range", self._locked_range)
        self._locked_range_key = saved.get("locked_range_key", self._locked_range_key)
        self._locked_seen_ts = saved.get("locked_seen_ts", self._locked_seen_ts)
        self._recompute_indicators()
        self._clamp_view()
        self._clear_hover()
        # 倒放期间 live/Paper 的响应只记下、不打断快照；退出时落地最后一笔（未发出数据/不改数据源）
        if (
            apply_pending
            and pending is not None
            and pending_key == (self._symbol, self._timeframe, self._mode)
            and not self._depth_mode
        ):
            try:
                self._on_kline_ok(pending_seq if pending_seq >= 0 else self._kline_active_seq, pending, _force=True)
            except Exception as exc:
                self._replay_pending_error = "%s: %s" % (type(exc).__name__, exc)
        self._update_replay_overlay()
        if show_hud:
            self._show_hud("倒放已退出 · 恢复全部 K 线", 1.3)
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        self.update()
        try:
            self.replayStateChanged.emit(False)
        except Exception:
            pass

    def stop_replay(self) -> None:
        """退出倒放：恢复完整 K 线、指标、回测标记与开启前视窗（并落地期间最新行情）。"""
        if self._replay_active:
            self._exit_replay(apply_pending=True, show_hud=True)

    def toggle_reverse_replay(self) -> bool:
        """切换倒放；返回切换后是否 active（供主窗 toolbar 按钮调用）。"""
        if self._replay_active:
            self.stop_replay()
        else:
            self.start_reverse_replay()
        return bool(self._replay_active)

    def pause_replay(self) -> None:
        if not self._replay_active or self._replay_paused:
            return
        self._replay_paused = True
        self._replay_timer.stop()
        if (self._hud_text or "").startswith("倒放"):
            self._hud_text = ""
        self._update_replay_overlay()
        # 暂停后在该进度后台重算 SMC/Pine（自动回放中不评估，避免阻塞/引用未来）
        try:
            if not self._replay_scrub_dragging:
                self._custom_cache_key = None
                self._recompute_custom_indicators()
        except Exception:
            pass
        self.update()

    def resume_replay(self) -> None:
        if not self._replay_active or not self._replay_paused:
            return
        if self._replay_visible <= self._replay_min():
            self._show_hud("已到最早", 1.3)
            self._update_replay_overlay()
            self.update()
            return
        self._replay_paused = False
        self._replay_timer.start(self._replay_interval_ms())
        self._update_replay_overlay()
        self.update()

    def _apply_replay_visible(self, count: int) -> bool:
        """把显示切片改为前 count 根（重算内置+自定义指标；可见价格基准自动适配）。"""
        if not self._replay_active or self._replay_full is None:
            return False
        lo = self._replay_min()
        hi = min(int(self._replay_total), len(self._replay_full))
        cnt = int(_clamp(count, lo, hi))
        if cnt == self._replay_visible:
            return False
        self._replay_visible = cnt
        self._klines = list(self._replay_full[:cnt])
        self._bar_times = [int(b["time"]) for b in self._klines]
        self._klines_sig = self._sig_for_bars(self._klines)
        self._recompute_indicators()
        self._clamp_view()
        return True

    def _on_replay_tick(self) -> None:
        if not self._replay_active or self._replay_paused:
            return
        if self._replay_visible <= self._replay_min():
            self._replay_paused = True
            self._replay_timer.stop()
            self._update_replay_overlay()
            try:
                self._custom_cache_key = None
                self._recompute_custom_indicators()
            except Exception:
                pass
            return
        if not self._apply_replay_visible(self._replay_visible - 1):
            return
        if self._replay_visible <= self._replay_min():
            self._replay_paused = True
            self._replay_timer.stop()
            self._update_replay_overlay()
            try:
                if not self._replay_scrub_dragging:
                    self._custom_cache_key = None
                    self._recompute_custom_indicators()
            except Exception:
                pass
            return
        self._update_replay_overlay()
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        self.update()

    # ---- v5.2：回放指标「即时演算」所需的预热上下文（不显示、不计入进度、不引用未来）
    def _indicator_context_bars(self) -> List[Dict[str, Any]]:
        """返回用于指标演算的 K 线：回放中 = 预热历史 + 当前回放可见切片；非回放 = 全部当前 K 线。"""
        if self._replay_active and self._replay_warmup:
            return list(self._replay_warmup) + list(self._klines)
        return list(self._klines)

    def _request_replay_warmup(self) -> None:
        """回放开始时向旧方向多取 _REPLAY_WARMUP_BARS 根，只用于指标预热。"""
        if not self._replay_active or self._bridge is None:
            return
        full = self._replay_full or []
        n = len(full)
        if n <= 0 or n >= _REPLAY_WARMUP_SKIP_BARS or self._all_history_mode:
            return
        try:
            limit = min(int(_MAX_KLINE_LIMIT), int(n) + int(_REPLAY_WARMUP_BARS) + 20)
        except Exception:
            return
        if limit <= n:
            return
        sym, tf, mode = str(self._symbol or ""), str(self._timeframe or ""), str(self._mode or "")
        key = (sym, tf, mode)
        self._replay_warmup_seq += 1
        seq = int(self._replay_warmup_seq)
        self._replay_warmup_key = key

        def job() -> Any:
            return self._bridge.klines(sym, tf, int(limit))

        try:
            run_async(
                job,
                on_ok=lambda res, s=seq, k=key: self._on_replay_warmup_ok(s, k, res),
                on_error=lambda _m, _i, s=seq: None,
                owner=self,
            )
        except Exception:
            pass

    def _on_replay_warmup_ok(self, seq: int, key: Tuple[str, str, str], payload: Any) -> None:
        if not self._replay_active or int(seq) != int(self._replay_warmup_seq):
            return
        cur_key = (str(self._symbol or ""), str(self._timeframe or ""), str(self._mode or ""))
        if key != cur_key or key != self._replay_warmup_key:
            return
        full = self._replay_full or []
        if not full:
            return
        try:
            bars = self._normalize_klines(payload)
        except Exception:
            bars = []
        if not bars:
            return
        try:
            first_ms = int(full[0]["time"])
            older = [dict(b) for b in bars if int(b["time"]) < first_ms]
        except Exception:
            older = []
        if not older:
            return
        older = older[-_REPLAY_WARMUP_BARS:]
        self._replay_warmup = older
        try:
            self._replay_warmup_sig = self._sig_for_bars(older)
        except Exception:
            self._replay_warmup_sig = ()
        # 数据窗口不变（仍只显示 full[:visible]）；只是指标上下文补足了前置历史。
        self._recompute_indicators()
        self._update_replay_overlay()
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        self.update()

    def step_replay(self, direction: int = -1) -> bool:
        """单步：-1 退一根（显示更少）/ +1 前进一根（显示更多）；返回是否有变化。

        手动单步会自动暂停自动回放（方便停在某根查看），resume 可继续。
        """
        if not self._replay_active:
            return False
        try:
            d = int(direction)
        except (TypeError, ValueError):
            return False
        if d == 0:
            return False
        d = -1 if d < 0 else 1
        if (self._hud_text or "").startswith("倒放"):
            self._hud_text = ""
        changed = self._apply_replay_visible(self._replay_visible + d)
        if changed:
            if not self._replay_paused:
                self._replay_paused = True
                self._replay_timer.stop()
            if self._replay_visible <= self._replay_min():
                self._replay_paused = True
                self._replay_timer.stop()
                self._show_hud("已到最早", 1.3)
            self._update_replay_overlay()
            try:
                if self._replay_paused and not self._replay_scrub_dragging:
                    self._custom_cache_key = None
                    self._recompute_custom_indicators()
            except Exception:
                pass
            try:
                self._emit_crosshair_payload()
            except Exception:
                pass
            self.update()
            return True
        if d < 0 and self._replay_visible <= self._replay_min():
            self._replay_paused = True
            self._replay_timer.stop()
            self._show_hud("已到最早", 1.3)
            self._update_replay_overlay()
            self.update()
        return False

    def set_replay_speed(self, speed: float) -> float:
        """设置倒放速度：0.5 / 1 / 2 / 4×（其它正数吸附最近档；<=0 保持当前）；返回生效值。"""
        eff = self._replay_normalize_speed(speed)
        self._replay_speed = eff
        try:
            self._replay_timer.setInterval(self._replay_interval_ms())
        except Exception:
            pass
        if self._replay_active and not self._replay_paused:
            self._replay_timer.start(self._replay_interval_ms())
        self._update_replay_overlay()
        return eff

    # ------------------------------------------------------------------ v4.2 图内倒放浮层控制条
    def _build_replay_overlay(self) -> None:
        """chart 子控件浮层：暂停/继续、上一步/下一步、1×/2×/4×、退出倒放、状态文字。"""
        try:
            ov = QFrame(self)
            ov.setObjectName("replayOverlay")
            ov.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            lay = QHBoxLayout(ov)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setSpacing(4)

            def mk(name: str, text: str, tip: str = "") -> QPushButton:
                b = QPushButton(text, ov)
                b.setObjectName(name)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFont(self._fonts["ui10"])
                b.setFixedHeight(22)
                if tip:
                    b.setToolTip(tip)
                lay.addWidget(b)
                return b

            self._replay_pause_btn = mk("replayPauseBtn", "⏸ 暂停", "暂停/继续倒放")
            self._replay_step_back_btn = mk("replayStepBackBtn", "◀ 上一步", "回退一根 K 线（-1）")
            self._replay_step_fwd_btn = mk("replayStepFwdBtn", "▶ 下一步", "前进一根 K 线（+1）")
            self._replay_speed_btn1 = mk("replaySpeedBtn1", "1×", "速度 1×（600ms/根）")
            self._replay_speed_btn2 = mk("replaySpeedBtn2", "2×", "速度 2×（300ms/根）")
            self._replay_speed_btn4 = mk("replaySpeedBtn4", "4×", "速度 4×（150ms/根）")
            self._replay_speed_btns = {
                1.0: self._replay_speed_btn1,
                2.0: self._replay_speed_btn2,
                4.0: self._replay_speed_btn4,
            }
            for sp, btn in self._replay_speed_btns.items():
                btn.setCheckable(True)
                btn.clicked.connect(lambda _c=False, s=sp: self.set_replay_speed(s))
            self._replay_exit_btn = mk("replayExitBtn", "退出倒放", "退出倒放并恢复全部 K 线（Esc）")
            self._replay_status_lbl = QLabel("", ov)
            self._replay_status_lbl.setObjectName("replayStatusLbl")
            self._replay_status_lbl.setFont(self._fonts["ui10b"])
            self._replay_status_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lay.addWidget(self._replay_status_lbl)
            self._replay_overlay = ov
            self._replay_pause_btn.clicked.connect(lambda _c=False: self._on_replay_pause_clicked())
            self._replay_step_back_btn.clicked.connect(lambda _c=False: self.step_replay(-1))
            self._replay_step_fwd_btn.clicked.connect(lambda _c=False: self.step_replay(1))
            self._replay_exit_btn.clicked.connect(lambda _c=False: self.stop_replay())
            self._style_replay_overlay()
            ov.hide()
        except Exception:
            self._replay_overlay = None

    def _style_replay_overlay(self) -> None:
        ov = getattr(self, "_replay_overlay", None)
        if ov is None:
            return
        try:
            text = self._c("chart_text").name()
            panel = self._c("panel_alt").name()
            border = self._c("border_light").name()
            accent = self._c("accent").name()
            accent_soft = self._c("accent_soft").name()
            ov.setStyleSheet(
                "#replayOverlay { background-color: rgba(255,255,255,246); border: 1px solid %s; border-radius: 6px; } "
                "#replayOverlay QLabel { color: %s; background: transparent; padding: 0 2px; } "
                "#replayOverlay QPushButton { color: %s; background-color: %s; border: 1px solid %s; border-radius: 3px; padding: 1px 7px; } "
                "#replayOverlay QPushButton:hover { background-color: %s; border-color: %s; } "
                "#replayOverlay QPushButton:checked { background-color: %s; color: #FFFFFF; border-color: %s; } "
                "#replayOverlay QPushButton:pressed { background-color: %s; }"
                % (border, text, text, panel, border, accent_soft, accent, accent, accent, accent_soft)
            )
            for w in ov.findChildren(QPushButton):
                w.setFont(self._fonts["ui10"])
            if getattr(self, "_replay_status_lbl", None) is not None:
                self._replay_status_lbl.setFont(self._fonts["ui10b"])
        except Exception:
            pass

    def _on_replay_pause_clicked(self) -> None:
        if not self._replay_active:
            return
        if self._replay_paused:
            self.resume_replay()
        else:
            self.pause_replay()

    def _update_replay_overlay(self) -> None:
        ov = getattr(self, "_replay_overlay", None)
        if ov is None:
            return
        if not self._replay_active:
            try:
                ov.hide()
            except Exception:
                pass
            return
        try:
            W = max(1, int(self.width()))
            # v5.2：回放条移入头部后采用紧凑按钮，只有超宽图表才显示完整文字
            full = W >= 1500
            tiny = W < 620
            pause_txt = "▶ 继续" if self._replay_paused else "⏸ 暂停"
            if full:
                self._replay_pause_btn.setText(pause_txt)
                self._replay_step_back_btn.setText("◀ 上一步")
                self._replay_step_fwd_btn.setText("▶ 下一步")
                self._replay_exit_btn.setText("退出倒放")
            else:
                self._replay_pause_btn.setText("▶" if self._replay_paused else "⏸")
                self._replay_step_back_btn.setText("◀")
                self._replay_step_fwd_btn.setText("▶")
                self._replay_exit_btn.setText("退出")
            at_min = self._replay_visible <= self._replay_min()
            cur = int(self._replay_visible)
            total = int(self._replay_total)
            ts = int(self._klines[-1]["time"]) if self._klines else 0
            tlabel = datetime.fromtimestamp(ts / 1000.0).strftime("%m-%d %H:%M") if ts else "--"
            if at_min:
                status = "已到最早 · %d / %d 根 · %s" % (cur, total, tlabel)
            elif self._replay_paused:
                status = "已暂停 · %d / %d 根 · %s" % (cur, total, tlabel)
            else:
                status = "倒放中 · %d / %d 根 · %s" % (cur, total, tlabel)
            if tiny:
                if at_min:
                    status = "已到最早 · %d/%d" % (cur, total)
                elif self._replay_paused:
                    status = "已暂停 · %d/%d" % (cur, total)
                else:
                    status = "倒放中 · %d/%d" % (cur, total)
            self._replay_status_lbl.setText(status)
            self._replay_status_lbl.setVisible(W >= 560)
            for sp, btn in self._replay_speed_btns.items():
                try:
                    btn.setChecked(abs(float(sp) - float(self._replay_speed)) < 1e-9)
                except Exception:
                    pass
            ov.setVisible(True)
            ov.adjustSize()
            self._position_replay_overlay()
        except Exception:
            pass

    def _position_replay_overlay(self) -> None:
        ov = getattr(self, "_replay_overlay", None)
        if ov is None or not self._replay_active:
            return
        try:
            ov.adjustSize()
            # v5.2：使用 _kline_layout 预留的头部回放槽位（标的物数据右侧 / 窄图独占一行），
            # 不再贴底覆盖副图或时间轴。
            rr = self._kline_layout().get("replay_rect")
            if rr is not None:
                ov.move(int(rr.x()), int(rr.y()))
            else:
                W = max(1, int(self.width()))
                w = int(ov.width())
                ov.move(int(max(4.0, W - w - 10.0)), 4)
            ov.raise_()
        except Exception:
            pass

    # ------------------------------------------------------------------ v5.2 回放日期轴可拖动进度条
    def _replay_scrub_track(self, layout: Dict[str, Any]) -> Tuple[float, float, float]:
        rect = layout.get("replay_scrub_rect")
        if rect is None:
            return 0.0, 0.0, 0.0
        tl = float(rect.left()) + 8.0
        tr = float(rect.right()) - 78.0
        if tr < tl + 24.0:
            tr = float(rect.right()) - 8.0
        return tl, tr, float(rect.center().y()) + 0.5

    def _paint_replay_scrubber(self, painter: QPainter, layout: Dict[str, Any]) -> None:
        """日期轴上的回放进度条：已播放（保留）段 = accent，圆形拖柄 + N/total；拖动/悬停时高亮。"""
        try:
            rect = layout.get("replay_scrub_rect")
            if rect is None or not self._replay_active:
                return
            tl, tr, cy = self._replay_scrub_track(layout)
            if tr <= tl:
                return
            lo = int(self._replay_min()); total = int(self._replay_total); hi = max(lo, total)
            cur = int(_clamp(float(self._replay_visible), float(lo), float(hi)))
            frac = ((cur - lo) / float(hi - lo)) if hi > lo else 1.0
            frac = _clamp(frac, 0.0, 1.0)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # 轨道
            track = QRectF(tl, cy - 2.0, max(8.0, tr - tl), 4.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._c("border_light", 235))
            painter.drawRoundedRect(track, 2.0, 2.0)
            # 保留段（右侧 = 尚未回退 / 已显示到当前）
            tx = tl + max(0.0, tr - tl) * frac
            fill = QRectF(tl, cy - 2.0, max(2.0, tx - tl), 4.0)
            painter.setBrush(self._c("accent"))
            painter.drawRoundedRect(fill, 2.0, 2.0)
            # 余下段用更浅的 accent 提示可拖动范围
            if tx < tr - 1.0:
                painter.setBrush(self._c("accent", 55))
                painter.drawRoundedRect(QRectF(tx, cy - 2.0, max(0.0, tr - tx), 4.0), 2.0, 2.0)
            # 拖柄
            rr = 7.2 if self._replay_scrub_dragging else 6.2
            painter.setPen(QPen(self._c("panel"), 1.6))
            painter.setBrush(self._c("accent"))
            painter.drawEllipse(QPointF(tx, cy), rr, rr)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._c("panel"))
            painter.drawEllipse(QPointF(tx, cy), 2.2, 2.2)
            # 进度文字（右侧）
            painter.setFont(self._fonts["mono9"])
            painter.setPen(self._c("chart_axis"))
            painter.drawText(
                QRectF(tr + 8.0, float(rect.top()) + 1.0, max(20.0, float(rect.right()) - tr - 10.0), float(rect.height()) - 2.0),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                "%d / %d" % (cur, total),
            )
            painter.restore()
        except Exception:
            pass

    def _replay_count_from_x(self, x: float) -> Optional[int]:
        if not self._replay_active:
            return None
        try:
            layout = self._kline_layout()
            tl, tr, _cy = self._replay_scrub_track(layout)
            if tr <= tl:
                return None
            frac = _clamp((float(x) - tl) / (tr - tl), 0.0, 1.0)
            lo = int(self._replay_min()); hi = max(lo, int(self._replay_total))
            return int(round(lo + frac * (hi - lo)))
        except Exception:
            return None

    def _replay_scrub_to_x(self, x: float) -> None:
        count = self._replay_count_from_x(x)
        if count is None:
            return
        changed = self._apply_replay_visible(int(count))
        if changed:
            self._update_replay_overlay()
            try:
                self._emit_crosshair_payload()
            except Exception:
                pass
        self.update()

    def _begin_replay_scrub(self, x: float) -> None:
        if not self._replay_active:
            return
        self._replay_scrub_was_playing = not self._replay_paused
        self._replay_scrub_dragging = True
        self._replay_paused = True
        try:
            self._replay_timer.stop()
        except Exception:
            pass
        self._hover_pos = None
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._update_replay_overlay()
        self._replay_scrub_to_x(x)

    def _finish_replay_scrub(self) -> None:
        if not self._replay_scrub_dragging:
            return
        self._replay_scrub_dragging = False
        self.unsetCursor()
        self._replay_paused = True
        # 停在当前进度；后台按当前进度重算 SMC/Pine（不引用未来）
        try:
            self._custom_cache_key = None
            self._recompute_custom_indicators()
        except Exception:
            pass
        self._update_replay_overlay()
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        self.update()

    def set_replay_progress(self, count: int) -> bool:
        """公共 API：跳到回放第 count 根（显示前 count 根），暂停并后台重算 SMC；返回是否有变化。"""
        if not self._replay_active:
            return False
        try:
            cnt = int(count)
        except (TypeError, ValueError):
            return False
        self._replay_scrub_dragging = True
        try:
            if not self._replay_paused:
                self._replay_paused = True
                try:
                    self._replay_timer.stop()
                except Exception:
                    pass
            changed = self._apply_replay_visible(cnt)
        finally:
            self._replay_scrub_dragging = False
        self._update_replay_overlay()
        try:
            self._emit_crosshair_payload()
        except Exception:
            pass
        try:
            self._custom_cache_key = None
            self._recompute_custom_indicators()
        except Exception:
            pass
        self.update()
        return changed

    # ------------------------------------------------------------------ v4.3 全部历史（API + 状态 badge）
    @property
    def all_history_active(self) -> bool:
        """是否处于全部历史模式（含加载中/已加载；失败/退出后 False）。"""
        return bool(self._all_history_mode)

    @property
    def all_history_loading(self) -> bool:
        """全部历史请求是否仍在加载（额外只读）。"""
        return bool(self._all_history_loading)

    @property
    def all_history_progress_text(self) -> str:
        """可读状态：加载中提示 / `全部历史 · N 根 · 起点 YYYY-MM-DD`；未激活为空串。"""
        return str(self._all_history_text or "")

    def _all_history_loading_text(self) -> str:
        if max(1, int(self.width())) < 560:
            return "全部历史加载中…"
        return "全部历史加载中… 首次读取 OKX 全量历史可能需数分钟"

    def _all_history_loaded_text(self) -> str:
        cnt = int(self._all_history_count)
        ms = self._all_history_start_ms
        try:
            start = datetime.fromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d") if ms else "--"
        except (TypeError, ValueError, OSError, OverflowError):
            start = "--"
        if max(1, int(self.width())) < 560:
            return "全部历史 · %d 根" % cnt
        return "全部历史 · %d 根 · 起点 %s" % (cnt, start)

    def _refresh_all_history_text(self) -> None:
        if not self._all_history_mode:
            self._all_history_text = ""
        elif self._all_history_loading or not self._all_history_loaded:
            self._all_history_text = self._all_history_loading_text()
        else:
            self._all_history_text = self._all_history_loaded_text()
        self._update_all_history_badge()

    def set_all_history(self, enabled: bool) -> bool:
        """开启/关闭「全部历史」：开启时 bridge.klines(..., limit="all")；返回调用后是否 active。"""
        if enabled:
            if self._all_history_mode:
                return True
            if self._depth_mode or not self._symbol:
                return False
            self._all_history_mode = True
            self._all_history_loading = True
            self._all_history_loaded = False
            self._all_history_count = 0
            self._all_history_start_ms = None
            self._all_history_seq = -1
            self._refresh_all_history_text()
            try:
                self.allHistoryStateChanged.emit(True)
            except Exception:
                pass
            # 立即发 limit="all"（强制新 seq，旧响应由 _kline_seq 丢弃）；不因当前 history_bars 截断。
            self._request_klines(force=True)
            self._apply_timer_plan()
            self.update()
            return True
        if not self._all_history_mode:
            return False
        self._deactivate_all_history(emit=True, reload=True)
        return False

    def toggle_all_history(self) -> bool:
        """切换全部历史；返回切换后是否 active（供主窗 toolbar `chartAllHistoryBtn` 调用）。"""
        if self._all_history_mode:
            self.set_all_history(False)
        else:
            self.set_all_history(True)
        return bool(self._all_history_mode)

    def _deactivate_all_history(
        self, emit: bool = True, reload: bool = False, clear_klines: bool = False
    ) -> None:
        """退出全部历史：清状态/badge，可选 emit False / 强制普通 limit 重拉 / 清 K 线。"""
        if not self._all_history_mode and not self._all_history_loading:
            return
        was_active = self._all_history_mode
        self._all_history_mode = False
        self._all_history_loading = False
        self._all_history_loaded = False
        self._all_history_count = 0
        self._all_history_start_ms = None
        self._all_history_seq = -1
        self._all_history_text = ""
        try:
            self._all_history_timeout_timer.stop()
        except Exception:
            pass
        self._update_all_history_badge()
        if clear_klines:
            self._clear_klines()
        if emit and was_active:
            try:
                self.allHistoryStateChanged.emit(False)
            except Exception:
                pass
        if reload and self._symbol and not self._depth_mode:
            self._request_klines(force=True)  # 普通 history_bars/backtest_chart_bars 重拉（新 seq 取消旧 all 响应）
            self._apply_timer_plan()
        self.update()

    def _on_all_history_timeout(self) -> None:
        if not self._all_history_mode or not self._all_history_loading:
            return
        seq = self._all_history_seq if self._all_history_seq >= 0 else self._kline_active_seq
        self._on_kline_err(seq, "全部历史加载超时，请重试", {})
        # 丢弃仍在途的旧 all 响应（它晚到时不能把已退出的模式数据写进来）
        self._kline_active_seq = -1
        self._kline_busy = False

    def _build_all_history_badge(self) -> None:
        try:
            lbl = QLabel("", self)
            lbl.setObjectName("allHistoryBadge")
            lbl.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            lbl.setFont(self._fonts["ui10b"])
            lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.hide()
            self._all_history_badge = lbl
            self._style_all_history_badge()
        except Exception:
            self._all_history_badge = None

    def _style_all_history_badge(self) -> None:
        lbl = getattr(self, "_all_history_badge", None)
        if lbl is None:
            return
        try:
            if self._all_history_loading or not self._all_history_loaded:
                wc = self._c("warning", 32)
                bg = "rgba(%d,%d,%d,%d)" % wc.getRgb()
                border = self._c("warning").name()
            else:
                bg = self._c("accent_soft").name()
                border = self._c("accent").name()
            text = self._c("chart_text").name()
            lbl.setStyleSheet(
                "#allHistoryBadge { background-color: %s; border: 1px solid %s; border-radius: 4px; "
                "padding: 3px 9px; color: %s; }" % (bg, border, text)
            )
            lbl.setFont(self._fonts["ui10b"])
        except Exception:
            pass

    def _update_all_history_badge(self) -> None:
        lbl = getattr(self, "_all_history_badge", None)
        if lbl is None:
            return
        if not self._all_history_mode:
            try:
                lbl.hide()
            except Exception:
                pass
            return
        try:
            if not self._all_history_text:
                self._all_history_text = (
                    self._all_history_loading_text()
                    if (self._all_history_loading or not self._all_history_loaded)
                    else self._all_history_loaded_text()
                )
            lbl.setText(self._all_history_text)
            self._style_all_history_badge()
            lbl.setVisible(True)
            lbl.adjustSize()
            self._position_all_history_badge()
            lbl.raise_()
        except Exception:
            pass

    def _position_all_history_badge(self) -> None:
        lbl = getattr(self, "_all_history_badge", None)
        if lbl is None or not self._all_history_mode:
            return
        try:
            lay = self._kline_layout()
            W = max(1, int(self.width()))
            w = int(lbl.width())
            h = int(lbl.height())
            x = _clamp(float(lay["right"]) - w - 6.0, 4.0, max(4.0, W - w - 4.0))
            y = _clamp(float(lay["top"]) + 5.0, 4.0, max(4.0, float(self.height()) - h - 4.0))
            lbl.move(int(x), int(y))
            lbl.raise_()
        except Exception:
            pass

    def apply_ui_config(self, ui: Optional[dict]) -> None:
        """重新 merge theme/chart/depth 配置并重绘；保持当前数据与视窗（spacing/ratio/偏移/高度）。"""
        old_range_mode = self._price_range_mode()
        self._ui = _merge_ui(ui if isinstance(ui, dict) else None)
        self._install_theme()
        self._sync_annotations_from_ui()
        self._style_replay_overlay()
        self._style_all_history_badge()
        self._spacing = _clamp(self._spacing, *self._spacing_bounds())
        self._candle_ratio = _clamp(self._candle_ratio, *self._ratio_bounds())
        self._price_zoom = _clamp(self._price_zoom, *self._price_zoom_bounds())
        lim = 3.0 * max(1.0, float(self.height()))
        self._price_shift_px = _clamp(self._price_shift_px, -lim, lim)
        total = _clamp(self._price_shift_px + self._price_anchor_px, -lim, lim)
        self._price_anchor_px = total - self._price_shift_px
        if self._price_range_mode() == "locked" and old_range_mode != "locked":
            # 从 all/visible 切回 locked：按当前默认视图重新锁定初始区间
            self._locked_range = None
            self._locked_range_key = None
            self._locked_seen_ts = None
        self._recompute_indicators()
        self._apply_timer_plan()
        if self._replay_active:
            self._update_replay_overlay()
        if self._all_history_mode:
            self._refresh_all_history_text()
        self.update()

    def refresh_now(self) -> None:
        """手动刷新：K 线视图拉 K 线，深度视图拉盘口（F5 / 重连后调用）。"""
        self._revive()
        if not self._symbol:
            self.update()
            return
        self._started = True
        if self._depth_mode:
            self._request_depth(force=True)
        else:
            self._request_klines(force=True)
        self._apply_timer_plan()
        self.update()

    def shift_time_bars(self, delta: int) -> bool:
        """按 K 线根数平移时间轴；delta>0 向历史，delta<0 向最新。"""
        if self._depth_mode or not self._klines or self._replay_active:
            return False
        layout = self._kline_layout()
        view = self._kline_view(layout)
        plot_w = float(layout["price_rect"].width())
        lo = self._min_right_offset(plot_w, len(self._klines), float(view["spacing"]))
        hi = self._max_right_offset(plot_w, len(self._klines), float(view["spacing"]))
        new_offset = _clamp(float(self._right_offset) + int(delta), lo, hi)
        if abs(new_offset - float(self._right_offset)) < 1e-9:
            return False
        self._right_offset = float(new_offset)
        self._clear_hover()
        self._emit_crosshair_payload()
        self._base_cache_key = None
        self.update()
        return True

    def reset_view(self) -> None:
        """回到最新 + 清 XY 偏移 + 恢复默认的时间缩放、蜡烛宽度与 K 线高度比例。"""
        if self._replay_active:
            self.stop_replay()
        self._reset_view_state()
        self._clear_hover()
        self._emit_crosshair_payload()
        if self._klines or self._depth_data is not None:
            self._show_hud("视图已重置 · 回到最新", 1.3)
        self.update()

    def stop(self) -> None:
        """窗口关闭 / 销毁前调用：停所有 QTimer，并让在途响应回调失效。"""
        if self._replay_active:
            self._exit_replay(apply_pending=False, show_hud=False)
        if self._all_history_mode:
            self._deactivate_all_history(emit=True, reload=False)
        self._stopped = True
        for timer in (
            self._kline_timer, self._depth_timer, self._anim_timer,
            self._replay_timer, self._all_history_timeout_timer,
            self._pine_proc_timer, self._overlay_timer,
        ):
            try:
                timer.stop()
            except Exception:
                pass
        self._kline_active_seq = -1
        self._depth_active_seq = -1
        self._kline_busy = False
        self._depth_busy = False
        self._hover_pos = None
        self._dragging = False
        self._drag_last = None
        self._overlay_seq += 1
        for state in self._overlay_data.values():
            state["busy"] = False
            state["seq"] = -1
        self._cancel_drawing_gesture(update=False)
        self._hud_text = ""
        self.unsetCursor()
        try:
            self._shutdown_pine_proc()
        except Exception:
            pass

    def _revive(self) -> None:
        """stop() 之后再次被显式调用（如重新连接后 refresh_now）时恢复运行。"""
        if self._stopped:
            self._stopped = False
            self._started = True

    # ------------------------------------------------------------------ 视图重置 / 公共只读属性
    def _reset_view_state(self) -> None:
        chart = self._chart_cfg()
        self._spacing = _clamp(_to_float(chart.get("bar_spacing"), 10.5) or 10.5, *self._spacing_bounds())
        self._candle_ratio = _clamp(
            _to_float(chart.get("candle_width_ratio"), 0.66) or 0.66, *self._ratio_bounds()
        )
        self._right_offset = 0.0
        self._price_shift_px = 0.0
        self._price_anchor_px = 0.0
        self._price_zoom = _clamp(
            _to_float(self._chart_cfg().get("price_zoom"), 1.0) or 1.0, *self._price_zoom_bounds()
        )
        # 锁定模式：reset 重新锁定（下次 _kline_view 时按默认可见窗口重算）
        self._locked_range = None
        self._locked_range_key = None
        self._locked_seen_ts = None

    @property
    def bar_spacing(self) -> float:
        return float(self._spacing)

    @property
    def candle_width_ratio(self) -> float:
        return float(self._candle_ratio)

    @property
    def right_offset(self) -> float:
        return float(self._right_offset)

    @property
    def price_shift_px(self) -> float:
        return float(self._price_shift_px)

    @property
    def price_zoom(self) -> float:
        """价格轴滚轮 K 线高度比例（1.0=默认自动适配；不影响时间缩放/蜡烛宽度/拖拽偏移）。"""
        return float(self._price_zoom)

    @property
    def price_range_mode(self) -> str:
        """价格范围基准："all"=全部已加载 K 线（固定，默认）/"visible"=当前可见窗口。"""
        return self._price_range_mode()

    @property
    def sub_indicator(self) -> str:
        """副图指标："macd" / "rsi" / "kdj" / "atr" / "none"。"""
        return self._sub_indicator()

    @property
    def symbol(self) -> str:
        return self._symbol

    @property
    def timeframe(self) -> str:
        return self._timeframe

    @property
    def mode(self) -> str:
        return self._mode

    def visible_bar_count(self) -> float:
        """当前绘图区按 spacing 连续计算的可见根数（无取整）。"""
        try:
            w = max(1.0, float(self._kline_layout()["price_rect"].width()))
        except Exception:
            w = max(1.0, float(self.width()) - 78.0)
        return w / self._spacing if self._spacing > 0 else 0.0

    # ------------------------------------------------------------------ 标的 / 标签 / 精度
    def _display_symbol(self) -> str:
        meta = self._meta or {}
        disp = meta.get("display")
        if isinstance(disp, str) and disp.strip():
            return disp.strip()
        sym = self._symbol or ""
        if not sym:
            return "—"
        if "/" in sym:
            return sym
        parts = [p for p in sym.split("-") if p]
        if len(parts) >= 2:
            return parts[0] + "/" + parts[1]
        return sym

    def _base_unit(self) -> str:
        meta = self._meta or {}
        base = meta.get("base")
        if isinstance(base, str) and base.strip():
            return base.strip()
        disp = self._display_symbol()
        if "/" in disp:
            return disp.split("/")[0]
        return disp if disp != "—" else ""

    def _quote_unit(self) -> str:
        meta = self._meta or {}
        quote = meta.get("quote")
        if isinstance(quote, str) and quote.strip():
            return quote.strip()
        disp = self._display_symbol()
        if "/" in disp:
            return disp.split("/")[1]
        return "USDT"

    def _apply_meta_precision(self) -> None:
        meta = self._meta or {}
        raw = meta.get("price_precision") if isinstance(meta, dict) else None
        p = _to_int(raw)
        if p is not None and 0 <= p <= 8:
            self._price_prec = p
            self._prec_auto = False
        else:
            self._price_prec = 2
            self._prec_auto = True

    def _infer_prec_from_prices(self, prices: Sequence[Any]) -> Optional[int]:
        vals: List[float] = []
        for item in prices:
            f = _to_float(item)
            if f is not None and f > 0:
                vals.append(f)
        if not vals:
            return None
        uniq = sorted(set(vals))
        if len(uniq) >= 2:
            min_diff: Optional[float] = None
            for a, b in zip(uniq, uniq[1:]):
                diff = round(b - a, 12)
                if diff > 1e-12 and (min_diff is None or diff < min_diff):
                    min_diff = diff
            if min_diff is not None:
                try:
                    return int(max(0, min(8, math.ceil(-math.log10(min_diff) - 1e-9))))
                except (ValueError, OverflowError):
                    pass
        p = uniq[0]
        if p >= 1000:
            return 2
        if p >= 10:
            return 3
        if p >= 1:
            return 4
        if p >= 0.1:
            return 5
        return 6

    def _infer_precision_from_bars(self, bars: List[Dict[str, float]]) -> None:
        prices: List[float] = []
        for b in bars[:800]:
            prices.extend((b["high"], b["low"], b["close"]))
        cand = self._infer_prec_from_prices(prices)
        if cand is not None:
            self._price_prec = cand

    def _infer_precision_from_depth(self, data: Dict[str, Any]) -> None:
        prices: List[float] = [p for p, _ in data.get("bids") or []]
        prices.extend(p for p, _ in data.get("asks") or [])
        cand = self._infer_prec_from_prices(prices)
        if cand is not None:
            self._price_prec = cand

    def _fmt_price(self, value: Any, prec: Optional[int] = None) -> str:
        p = self._price_prec if prec is None else max(self._price_prec, int(prec))
        return _fmt_num(_to_float(value, 0.0) or 0.0, p)

    def _tf_ms(self) -> int:
        v = TF_MS.get(self._timeframe)
        if v:
            return int(v)
        times = self._bar_times
        if len(times) >= 2:
            diffs = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
            if diffs:
                return max(1, int(diffs[len(diffs) // 2]))
        return _MIN_MS

    def _is_daily(self) -> bool:
        return self._tf_ms() >= _DAY_MS

    # ------------------------------------------------------------------ 数据加载（后台线程）
    def _auto_start(self) -> None:
        if self._stopped or self._started:
            return
        if not self._symbol:
            self._symbol = str(self._chart_cfg().get("default_symbol") or "BTC-USDT-SWAP")
            self._meta = {}
            self._apply_meta_precision()
            self._reset_view_state()
        self._started = True
        self._load_active()

    def _load_active(self) -> None:
        """按当前 symbol / 视图 / 模式加载对应数据（不清空已有同 key 缓存）。"""
        if not self._symbol:
            self._apply_timer_plan()
            self.update()
            return
        if self._depth_mode:
            key = (self._symbol, self._mode)
            if self._depth_key != key or self._depth_data is None:
                self._clear_depth()
            self._request_depth(force=True)
        else:
            key = (self._symbol, self._timeframe, self._mode)
            if self._klines_key != key or not self._klines:
                self._clear_klines()
            self._request_klines(force=True)
            self._sync_overlay_requests()
        self._apply_timer_plan()
        self.update()

    def _clear_klines(self) -> None:
        self._cancel_drawing_gesture(update=False)
        self._kline_active_seq = -1
        self._kline_busy = False
        self._kline_seq = max(self._kline_seq, 0)
        self._klines = []
        self._bar_times = []
        self._klines_key = None
        self._klines_sig = None
        self._kline_meta = {}
        self._kline_error = ""
        self._kline_loaded = False
        self._ma = {}
        self._ema = {}
        self._boll = {}
        self._sub = {}
        self._custom_overlays = []
        self._custom_oscillators = []
        self._custom_pine_drawings = []
        self._pine_candle_tints = []
        self._custom_cache_key = None
        self._locked_range = None
        self._locked_range_key = None
        self._locked_seen_ts = None

    def _clear_depth(self) -> None:
        self._depth_active_seq = -1
        self._depth_busy = False
        self._depth_data = None
        self._depth_key = None
        self._depth_sig_cache = None
        self._depth_error = ""
        self._depth_loaded = False
        self._depth_flash_until = 0.0

    def _request_klines(self, force: bool = False) -> None:
        if self._stopped or not self._symbol:
            return
        if self._kline_busy and not force:
            return
        sym = self._symbol
        tf = self._timeframe
        mode = self._mode
        chart = self._chart_cfg()
        if self._all_history_mode:
            # 全部历史：请求字符串 "all"（不受 history_bars/2000 限制；后端可返回最多 300k 根）
            limit_arg: Any = "all"
            limit = "all"
        else:
            hist = int(_clamp(_to_float(chart.get("history_bars"), 420) or 420.0, 20.0, float(_MAX_KLINE_LIMIT)))
            if mode == "backtest":
                back = int(_clamp(
                    _to_float(chart.get("backtest_chart_bars"), 600) or 600.0, 20.0, float(_MAX_KLINE_LIMIT)
                ))
                limit = max(hist, back)
            else:
                limit = hist
            limit_arg = limit
        self._kline_seq += 1
        seq = self._kline_seq
        self._kline_active_seq = seq
        self._kline_busy = True
        if self._all_history_mode:
            self._all_history_loading = True
            self._all_history_seq = seq
            self._refresh_all_history_text()
            try:
                self._all_history_timeout_timer.start(max(500, int(self._all_history_timeout_ms)))
            except Exception:
                pass
        self._kick_anim()
        bridge = self._bridge

        def job() -> Any:
            return bridge.klines(sym, tf, limit_arg)

        try:
            run_async(
                job,
                on_ok=lambda res: self._on_kline_ok(seq, res),
                on_error=lambda msg, info: self._on_kline_err(seq, msg, info),
                on_done=lambda: self._on_kline_done(seq),
            )
        except Exception as exc:  # 线程池启动失败等极端情况
            self._kline_busy = False
            self._on_kline_err(seq, "无法启动行情加载任务：%s" % exc, {})

    def _on_kline_tick(self) -> None:
        if self._stopped or self._depth_mode or self._mode != "live" or not self._symbol:
            return
        if self._all_history_mode or self._all_history_loading:
            # 全部历史/加载中：暂停 live 周期轮询，避免反复拉全部历史
            return
        if self._replay_active:
            # 回放期间不拉 live（避免 fetch+save 与回放重算叠加；退出回放后下一 tick 自然恢复）
            return
        if self._dragging or self._replay_scrub_dragging or self._drawing_gesture is not None:
            # 拖拽中不发新 live 请求，避免 tick 与平移/回放拖动叠加造成卡顿
            return
        if self._kline_busy:
            return
        self._request_klines()

    def _on_kline_done(self, seq: int) -> None:
        if self._stopped or seq != self._kline_active_seq:
            return
        self._kline_busy = False

    def _on_kline_ok(self, seq: int, payload: Any, _force: bool = False) -> None:
        if self._stopped or (not _force and seq != self._kline_active_seq):
            return
        self._kline_busy = False
        if self._replay_active:
            # 倒放期间冻结回放快照：忽略新数据对 _klines 的改动，只记下最新 payload 等退出时落地。
            self._replay_pending_payload = payload
            self._replay_pending_key = (self._symbol, self._timeframe, self._mode)
            self._replay_pending_seq = int(seq)
            return
        if self._dragging or self._drawing_gesture is not None:
            # 拖拽平移期间延迟应用 live payload（只保留最新）；松手后 _finish_drag 统一落地，
            # 避免 normalize+recompute+全量重绘（~40ms）与拖拽帧叠加造成 jank。
            self._drag_pending_payload = payload
            self._drag_pending_key = (self._symbol, self._timeframe, self._mode)
            self._drag_pending_seq = int(seq)
            self._drag_pending_error = None
            return
        try:
            bars = self._normalize_klines(payload)
            is_all_resp = bool(self._all_history_mode and seq == self._all_history_seq)
            p_mode = str(payload.get("mode") or self._mode) if isinstance(payload, dict) else self._mode
            sim: Optional[bool] = None
            source: Any = None
            server_time: Any = None
            limit_val: Any = None
            if isinstance(payload, dict):
                if payload.get("simulated") is not None:
                    sim = bool(payload.get("simulated"))
                elif payload.get("source_is_demo") is not None:
                    sim = bool(payload.get("source_is_demo"))
                source = payload.get("source")
                server_time = payload.get("server_time_ms")
                limit_val = payload.get("limit")
            if sim is None:
                sim = p_mode == "backtest"
            meta = {
                "mode": p_mode,
                "simulated": bool(sim),
                "source": source,
                "server_time_ms": server_time,
                "limit": limit_val,
                "offline": payload.get("offline") is True if isinstance(payload, dict) else False,
                "stale": payload.get("stale") is True if isinstance(payload, dict) else False,
                "cache_age_ms": payload.get("cache_age_ms") if isinstance(payload, dict) else None,
                "last_ok_ms": payload.get("last_ok_ms") if isinstance(payload, dict) else None,
            }
            key = (self._symbol, self._timeframe, self._mode)
            old_key = self._klines_key
            had_error = bool(self._kline_error)
            if not bars:
                if is_all_resp:
                    # 全部历史空响应 → 自动退出全部历史并走既有空数据错误显示
                    self._deactivate_all_history(emit=True, reload=False)
                if self._klines and old_key == key:
                    self._kline_error = "行情数据为空"
                    self._kline_loaded = True
                    self.update()
                else:
                    self._klines = []
                    self._bar_times = []
                    self._ma = {}
                    self._ema = {}
                    self._boll = {}
                    self._sub = {}
                    self._custom_overlays = []
                    self._custom_oscillators = []
                    self._custom_pine_drawings = []
                    self._pine_candle_tints = []
                    self._custom_cache_key = None
                    self._locked_range = None
                    self._locked_range_key = None
                    self._klines_sig = None
                    self._klines_key = key
                    self._kline_meta = meta
                    self._kline_error = ""
                    self._kline_loaded = True
                    self.update()
                    self._emit_data("kline")
                return
            if is_all_resp:
                self._all_history_loading = False
                self._all_history_loaded = True
                self._all_history_count = len(bars)
                self._all_history_start_ms = int(bars[0]["time"])
                self._all_history_seq = -1
                try:
                    self._all_history_timeout_timer.stop()
                except Exception:
                    pass
                # 全量数据到位：按全量重算 locked 基准（默认可见窗口）与右偏移上限
                self._locked_range = None
                self._locked_range_key = None
                self._locked_seen_ts = None
                self._refresh_all_history_text()
            sig = tuple(
                (
                    b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"],
                    b.get("confirm"), b.get("complete"),
                )
                for b in bars
            )
            same_key = old_key == key and bool(self._klines)
            prev_meta = self._kline_meta or {}
            meta_same = all(
                prev_meta.get(k) == meta.get(k)
                for k in ("mode", "simulated", "source", "limit", "offline", "stale", "cache_age_ms", "last_ok_ms")
            )
            if same_key and self._klines_sig == sig and meta_same and not had_error:
                prev_incomplete = self.is_bar_incomplete()
                self._kline_meta = meta
                self._kline_loaded = True
                if prev_incomplete != self.is_bar_incomplete():
                    # 数据未变但服务端时间跨过了收盘点：未完成→已完成，需刷新图例（收/徽标）。
                    self.update()
                    self._emit_crosshair_payload()
                return
            if not same_key:
                # 理论上 setter 已重置；这里兜底保证新 key 从默认视图开始。
                self._reset_view_state()
            else:
                delta = len(bars) - len(self._klines)
                if delta and abs(self._right_offset) > 1e-9:
                    # 用户正在看历史时，新 bar 追加不改变当前可见窗口。
                    self._right_offset += delta
            self._klines = bars
            self._bar_times = [int(b["time"]) for b in bars]
            self._klines_key = key
            self._klines_sig = sig
            self._kline_meta = meta
            self._kline_error = ""
            self._kline_loaded = True
            if self._prec_auto:
                self._infer_precision_from_bars(bars)
            self._recompute_indicators()
            self._clamp_view()
            self.update()
            self._emit_data("kline")
            self._emit_crosshair_payload()
        except Exception:
            self._kline_busy = False
            self._kline_loaded = True
            self._kline_error = "行情数据解析失败"
            self._emit_error("kline", self._kline_error)
            self.update()

    def _on_kline_err(self, seq: int, msg: Any, info: Any = None) -> None:
        if self._stopped or seq != self._kline_active_seq:
            return
        self._kline_busy = False
        if self._all_history_mode and seq == self._all_history_seq:
            # 全部历史失败/超时：自动退出全部历史（emit False）并走既有错误显示；用户可再次点击重试
            self._deactivate_all_history(emit=True, reload=False)
        if self._dragging and not self._replay_active:
            # 拖拽中延迟错误显示（与 payload 同样等松手落地），不覆盖当前预览帧
            self._drag_pending_error = (int(seq), msg, info)
            self._drag_pending_payload = None
            return
        if self._replay_active:
            return
        self._kline_loaded = True
        text = str(msg or "").strip() or "K 线数据加载失败"
        self._kline_error = text
        if self._klines and self._klines_key == (self._symbol, self._timeframe, self._mode):
            # 刷新失败但保留旧 K 线：明确降级为离线缓存，不能继续显示“实时”。
            self._kline_meta = dict(self._kline_meta or {}, offline=True)
        self._emit_error("kline", text)
        self.update()

    def _normalize_klines(self, payload: Any) -> List[Dict[str, Any]]:
        rows: Any = payload
        if isinstance(payload, dict):
            rows = payload.get("klines")
            if rows is None:
                rows = payload.get("data")
        if not isinstance(rows, (list, tuple)):
            return []
        out: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                t = int(float(row.get("time", row.get("ts"))))
                o = float(row.get("open"))
                h = float(row.get("high"))
                l = float(row.get("low"))
                c = float(row.get("close"))
                v = float(row.get("volume") or 0.0)
            except (TypeError, ValueError):
                continue
            if t <= 0 or not all(math.isfinite(x) for x in (o, h, l, c, v)):
                continue
            if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                continue
            h = max(h, o, c)
            l = min(l, o, c)
            if v < 0:
                v = 0.0
            item: Dict[str, Any] = {"time": t, "open": o, "high": h, "low": l, "close": c, "volume": v}
            # 保留交易所/数据源的收盘确认标记（OKX confirm=0/1；其它源可能给 complete=false）。
            if row.get("confirm") is not None:
                item["confirm"] = row.get("confirm")
            if row.get("complete") is not None:
                item["complete"] = row.get("complete")
            out.append(item)
        out.sort(key=lambda b: b["time"])
        dedup: Dict[int, Dict[str, float]] = {}
        for b in out:
            dedup[int(b["time"])] = b
        out = [dedup[t] for t in sorted(dedup)]
        if out and out[-1]["time"] < 100_000_000_000:
            for b in out:
                b["time"] = int(b["time"] * 1000)
        return out

    def _request_depth(self, force: bool = False) -> None:
        if self._stopped or not self._symbol:
            return
        if self._depth_busy and not force:
            return
        sym = self._symbol
        levels = self._depth_levels()
        self._depth_seq += 1
        seq = self._depth_seq
        self._depth_active_seq = seq
        self._depth_busy = True
        self._kick_anim()
        bridge = self._bridge

        def job() -> Any:
            return bridge.orderbook(sym, levels)

        try:
            run_async(
                job,
                on_ok=lambda res: self._on_depth_ok(seq, res),
                on_error=lambda msg, info: self._on_depth_err(seq, msg, info),
                on_done=lambda: self._on_depth_done(seq),
            )
        except Exception as exc:
            self._depth_busy = False
            self._on_depth_err(seq, "无法启动盘口加载任务：%s" % exc, {})

    def _on_depth_tick(self) -> None:
        if self._stopped or not self._depth_mode or self._mode != "live" or not self._symbol:
            return
        if self._depth_busy:
            return
        self._request_depth()

    def _on_depth_done(self, seq: int) -> None:
        if self._stopped or seq != self._depth_active_seq:
            return
        self._depth_busy = False

    def _on_depth_ok(self, seq: int, payload: Any) -> None:
        if self._stopped or seq != self._depth_active_seq:
            return
        self._depth_busy = False
        try:
            data = self._normalize_orderbook(payload)
            if data is None:
                self._on_depth_err(seq, "盘口数据格式异常", {})
                return
            key = (self._symbol, self._mode)
            sig = (
                tuple(data["bids"]),
                tuple(data["asks"]),
                round(data["last_price"], 10),
                round(data["spread"], 10),
                round(data["spread_pct"], 10),
                bool(data["simulated"]),
                data["mode"],
                data["badge_kind"],
            )
            same = self._depth_key == key and self._depth_data is not None and self._depth_sig_cache == sig
            had_error = bool(self._depth_error)
            if same:
                self._depth_loaded = True
                self._depth_error = ""
                if had_error:
                    self._emit_data("depth")
                    self.update()
                return
            data["received_at"] = time.time()
            self._depth_data = data
            self._depth_key = key
            self._depth_sig_cache = sig
            self._depth_error = ""
            self._depth_loaded = True
            if self._prec_auto:
                self._infer_precision_from_depth(data)
            self._depth_flash_until = time.monotonic() + 0.9
            self._kick_anim()
            self.update()
            self._emit_data("depth")
            self._emit_crosshair_payload()
        except Exception:
            self._depth_busy = False
            self._depth_loaded = True
            self._depth_error = "盘口数据解析失败"
            self._emit_error("depth", self._depth_error)
            self.update()

    def _on_depth_err(self, seq: int, msg: Any, info: Any = None) -> None:
        if self._stopped or seq != self._depth_active_seq:
            return
        self._depth_busy = False
        self._depth_loaded = True
        text = str(msg or "").strip() or "盘口数据加载失败"
        self._depth_error = text
        self._emit_error("depth", text)
        self.update()

    def _normalize_orderbook(self, payload: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(payload, dict):
            return None
        max_levels = self._depth_levels()

        def levels(rows: Any, reverse: bool) -> List[Tuple[float, float]]:
            acc: Dict[float, float] = {}
            if isinstance(rows, (list, tuple)):
                for row in rows:
                    if isinstance(row, dict):
                        p = _to_float(row.get("price", row.get("px")))
                        s = _to_float(row.get("size", row.get("qty", row.get("sz", row.get("amount")))))
                    elif isinstance(row, (list, tuple)) and len(row) >= 2:
                        p = _to_float(row[0])
                        s = _to_float(row[1])
                    else:
                        continue
                    if p is None or s is None or p <= 0 or s <= 0:
                        continue
                    key = round(float(p), 12)
                    acc[key] = acc.get(key, 0.0) + float(s)
            items = sorted(acc.items(), key=lambda kv: kv[0], reverse=reverse)
            return [(float(p), float(s)) for p, s in items[:max_levels]]

        bids = levels(payload.get("bids"), True)
        asks = levels(payload.get("asks"), False)
        best_bid = bids[0][0] if bids else None
        best_ask = asks[0][0] if asks else None
        last = _to_float(payload.get("last_price"))
        if last is None or last <= 0:
            if best_bid is not None and best_ask is not None:
                last = (best_bid + best_ask) / 2.0
            elif best_bid is not None:
                last = best_bid
            elif best_ask is not None:
                last = best_ask
            else:
                last = 0.0
        spread = _to_float(payload.get("spread"))
        if spread is None or spread < 0:
            spread = (best_ask - best_bid) if (best_bid is not None and best_ask is not None) else 0.0
        spread_pct = _to_float(payload.get("spread_pct"))
        if spread_pct is None:
            base = last if last > 0 else ((best_bid + best_ask) / 2.0 if best_bid and best_ask else 0.0)
            spread_pct = spread / base * 100.0 if base > 0 else 0.0
        ts = _to_int(payload.get("ts", payload.get("time")))
        if ts is None or ts <= 0:
            ts = int(time.time() * 1000)
        mode_raw = str(payload.get("mode") or self._mode or "live").strip().lower()
        mode = "backtest" if mode_raw == "backtest" else "live"
        method = str(payload.get("method") or "").strip().lower()
        sim_raw = payload.get("simulated")
        if sim_raw is None:
            simulated = (mode == "backtest") or (method == "synthetic")
        else:
            simulated = bool(sim_raw)
        label, badge_kind = self._depth_source(simulated, mode, method)
        return {
            "symbol": str(payload.get("symbol") or self._symbol),
            "bids": bids,
            "asks": asks,
            "last_price": float(last),
            "spread": float(max(0.0, spread)),
            "spread_pct": float(spread_pct),
            "ts": int(ts),
            "simulated": bool(simulated),
            "mode": mode,
            "method": method,
            "source_label": label,
            "badge_kind": badge_kind,
        }

    def _depth_source(self, simulated: bool, mode: str, method: str = "") -> Tuple[str, str]:
        if mode == "backtest" or (method == "synthetic" and simulated):
            return "回测合成盘口", "backtest"
        if not simulated:
            return "实时盘口", "live"
        return "模拟盘口（Paper）", "paper"

    def _depth_mid(self, data: Dict[str, Any]) -> float:
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        last = _to_float(data.get("last_price"), 0.0) or 0.0
        if bids and asks:
            return (bids[0][0] + asks[0][0]) / 2.0
        if bids:
            return last if (last > 0 and last >= bids[0][0]) else bids[0][0]
        if asks:
            return last if (last > 0 and last <= asks[0][0]) else asks[0][0]
        return last

    # ------------------------------------------------------------------ 指标 / 数据广播
    def _now_ms(self) -> int:
        """未完成 K 线判定用的“当前时间”：优先 payload server_time_ms，否则本地时钟。"""
        meta = self._kline_meta or {}
        st = _to_float(meta.get("server_time_ms"))
        if st is not None and st > 0:
            return int(st * 1000) if st < 100_000_000_000 else int(st)
        return int(time.time() * 1000)

    def is_bar_incomplete(self, index: Optional[int] = None) -> bool:
        """判断 bar 是否为“正在形成、尚未收盘”的最后一根（仅 live；backtest 恒为 False）。

        优先级：数据自带 confirm（0/1）→ complete（false/true）→
        ``bar.time + timeframe_ms > server_time_ms(或本地 now)``。
        """
        n = len(self._klines)
        if n <= 0:
            return False
        try:
            i = n - 1 if index is None else int(index)
        except (TypeError, ValueError):
            return False
        if i < 0 or i >= n or i != n - 1:
            return False
        if self._mode == "backtest":
            return False
        bar = self._klines[i]
        confirm = bar.get("confirm")
        if confirm is not None:
            if isinstance(confirm, bool):
                return not confirm
            cs = str(confirm).strip().lower()
            if cs in ("0", "false", "no"):
                return True
            if cs in ("1", "true", "yes"):
                return False
        complete = bar.get("complete")
        if complete is not None:
            if isinstance(complete, str):
                cs = complete.strip().lower()
                if cs in ("0", "false", "no"):
                    return True
                if cs in ("1", "true", "yes"):
                    return False
            else:
                return not bool(complete)
        try:
            return int(bar["time"]) + int(self._tf_ms()) > self._now_ms()
        except (KeyError, TypeError, ValueError):
            return False

    def indicator_snapshot(self, index: Optional[int] = None) -> Dict[str, Any]:
        """当前（或指定）bar 的指标数值快照；不足周期的值为 None。供设置面板/QA 使用。"""
        n = len(self._klines)
        if n > 0:
            try:
                self._ensure_all_sub_indicators()
            except Exception:
                pass
        base: Dict[str, Any] = {
            "index": None, "time": None, "incomplete": False,
            "ma": {}, "ema": {},
            "boll": {"period": self._boll_period(), "mult": self._boll_mult(), "mid": None, "upper": None, "lower": None},
            "macd": {"fast": 12, "slow": 26, "signal": 9, "dif": None, "dea": None, "hist": None},
            "rsi": {"period": self._rsi_period(), "value": None},
            "kdj": {"period": 9, "k_period": 3, "d_period": 3, "k": None, "d": None, "j": None},
            "atr": {"period": self._atr_period(), "value": None},
            "cci": {"period": 20, "value": None},
            "williams_r": {"period": 14, "value": None},
            "roc": {"period": 12, "value": None},
            "mfi": {"period": 14, "value": None},
            "obv": {"value": None},
            "adx": {"period": 14, "value": None},
            "trix": {"period": 12, "value": None},
            "ao": {"fast": 5, "slow": 34, "value": None},
            "custom": {},
        }
        if n <= 0:
            return base
        try:
            idx = n - 1 if index is None else int(_clamp(index, 0.0, float(n - 1)))
        except (TypeError, ValueError):
            idx = n - 1
        idx = max(0, min(n - 1, idx))
        boll = self._boll or {}
        macd = (self._sub or {}).get("macd") or {}
        rsi = (self._sub or {}).get("rsi") or {}
        kdj = (self._sub or {}).get("kdj") or {}
        atr = (self._sub or {}).get("atr") or {}
        cci = (self._sub or {}).get("cci") or {}
        wpr = (self._sub or {}).get("williams_r") or {}
        roc = (self._sub or {}).get("roc") or {}
        mfi = (self._sub or {}).get("mfi") or {}
        obv = (self._sub or {}).get("obv") or {}
        adx = (self._sub or {}).get("adx") or {}
        trix = (self._sub or {}).get("trix") or {}
        ao = (self._sub or {}).get("ao") or {}
        base.update({
            "index": idx,
            "time": int(self._klines[idx]["time"]),
            "incomplete": self.is_bar_incomplete(idx),
            "ma": {p: _series_at(arr, idx) for p, arr in (self._ma or {}).items()},
            "ema": {p: _series_at(arr, idx) for p, arr in (self._ema or {}).items()},
            "boll": {
                "period": boll.get("period", self._boll_period()),
                "mult": boll.get("mult", self._boll_mult()),
                "mid": _series_at(boll.get("mid"), idx),
                "upper": _series_at(boll.get("upper"), idx),
                "lower": _series_at(boll.get("lower"), idx),
            },
            "macd": {
                "fast": macd.get("fast", 12), "slow": macd.get("slow", 26), "signal": macd.get("signal", 9),
                "dif": _series_at(macd.get("dif"), idx),
                "dea": _series_at(macd.get("dea"), idx),
                "hist": _series_at(macd.get("hist"), idx),
            },
            "rsi": {"period": rsi.get("period", self._rsi_period()), "value": _series_at(rsi.get("values"), idx)},
            "kdj": {
                "period": kdj.get("period", 9), "k_period": kdj.get("k_period", 3), "d_period": kdj.get("d_period", 3),
                "k": _series_at(kdj.get("k"), idx),
                "d": _series_at(kdj.get("d"), idx),
                "j": _series_at(kdj.get("j"), idx),
            },
            "atr": {"period": atr.get("period", self._atr_period()), "value": _series_at(atr.get("values"), idx)},
            "cci": {"period": 20, "value": _series_at(cci.get("values"), idx)},
            "williams_r": {"period": 14, "value": _series_at(wpr.get("values"), idx)},
            "roc": {"period": 12, "value": _series_at(roc.get("values"), idx)},
            "mfi": {"period": 14, "value": _series_at(mfi.get("values"), idx)},
            "obv": {"value": _series_at(obv.get("values"), idx)},
            "adx": {"period": 14, "value": _series_at(adx.get("values"), idx)},
            "trix": {"period": 12, "value": _series_at(trix.get("values"), idx)},
            "ao": {"fast": 5, "slow": 34, "value": _series_at(ao.get("values"), idx)},
            # 自定义指标：{spec_id: {formula_name: value|None}}；禁用/非法 spec 不出现
            "custom": {
                str(group.get("key")): {
                    str(f.get("name")): _series_at(f.get("values"), idx)
                    for f in (group.get("formulas") or [])
                }
                for group in (list(self._custom_overlays) + list(self._custom_oscillators))
            },
        })
        return base

    def _indicator_context_arrays(self) -> Tuple[List[float], List[float], List[float], List[float]]:
        """当前指标上下文（含回放预热前缀）的 OHLCV 数组缓存（按数据/回放状态签名复用）。"""
        sig = self._indicator_context_sig()
        cache = self._ind_ctx_cache
        if cache is not None and cache[0] == sig:
            return cache[1]
        ctx = self._indicator_context_bars()
        arr = (
            [b["close"] for b in ctx], [b["high"] for b in ctx],
            [b["low"] for b in ctx], [b["volume"] for b in ctx],
        )
        self._ind_ctx_cache = (sig, arr)
        return arr

    def _indicator_context_sig(self) -> Any:
        """OHLCV / 全量副图懒计算共用的数据与回放状态签名。"""
        sig = (
            self._klines_key, self._klines_sig, len(self._klines), self._replay_active,
            self._replay_visible, self._replay_paused, len(self._replay_warmup), self._replay_warmup_sig,
        )
        return sig

    def _build_sub_kind(
        self, kind: str, closes: Sequence[float], highs: Sequence[float], lows: Sequence[float],
        volumes: Sequence[float], n: int,
    ) -> Optional[Dict[str, Any]]:
        """计算单个副图 kind（只算被请求的那一个），返回裁剪到 n 根的 dict。"""
        if kind == "macd":
            fast, slow, signal = self._macd_params()
            dif, dea, hist = _macd_series(closes, fast, slow, signal)
            return {"fast": fast, "slow": slow, "signal": signal, "dif": _tail_n(dif, n), "dea": _tail_n(dea, n), "hist": _tail_n(hist, n)}
        if kind == "rsi":
            rp = self._rsi_period()
            return {"period": rp, "values": _tail_n(_rsi_series(closes, rp), n)}
        if kind == "kdj":
            kn, kk, kd = self._kdj_params()
            karr, darr, jarr = _kdj_series(highs, lows, closes, kn, kk, kd)
            return {"period": kn, "k_period": kk, "d_period": kd, "k": _tail_n(karr, n), "d": _tail_n(darr, n), "j": _tail_n(jarr, n)}
        if kind == "atr":
            atrp = self._atr_period()
            return {"period": atrp, "values": _tail_n(_atr_series(highs, lows, closes, atrp), n)}
        if kind == "cci":
            arr = _cci_series(highs, lows, closes, 20)
            return {"period": 20, "values": _tail_n(arr, n), "decimals": _custom_value_decimals(arr)}
        if kind == "williams_r":
            return {"period": 14, "values": _tail_n(_williams_r_series(highs, lows, closes, 14), n), "decimals": 1}
        if kind == "roc":
            arr = _roc_series(closes, 12)
            return {"period": 12, "values": _tail_n(arr, n), "decimals": _custom_value_decimals(arr)}
        if kind == "mfi":
            return {"period": 14, "values": _tail_n(_mfi_series(highs, lows, closes, volumes, 14), n), "decimals": 1}
        if kind == "obv":
            return {"values": _tail_n(_obv_series(closes, volumes), n), "decimals": 0}
        if kind == "adx":
            return {"period": 14, "values": _tail_n(_adx_series(highs, lows, closes, 14), n), "decimals": 1}
        if kind == "trix":
            arr = _trix_series(closes, 12)
            return {"period": 12, "values": _tail_n(arr, n), "decimals": _custom_value_decimals(arr)}
        if kind == "ao":
            arr = _ao_series(highs, lows, 5, 34)
            return {"fast": 5, "slow": 34, "values": _tail_n(arr, n), "decimals": _custom_value_decimals(arr)}
        return None

    def _ensure_sub_kind(self, kind: str) -> Optional[Dict[str, Any]]:
        """懒计算并缓存某个副图 kind（旧测试/QA 直接访问 _sub[kind] 或 snapshot 时用）。"""
        try:
            submap = self._sub
            if dict.__contains__(submap, kind):
                return dict.__getitem__(submap, kind)
            if kind not in _ALL_SUB_KINDS or not self._klines:
                return None
            closes, highs, lows, volumes = self._indicator_context_arrays()
            data = self._build_sub_kind(kind, closes, highs, lows, volumes, len(self._klines))
            if data is None:
                return None
            dict.__setitem__(submap, kind, data)
            return data
        except Exception:
            return None

    def _ensure_all_sub_indicators(self) -> None:
        """indicator_snapshot 等需要全字段时，补齐所有副图 kind（每数据/回放状态一次）。"""
        if not self._klines:
            return
        sig = self._indicator_context_sig()
        if self._ind_full_ready and self._ind_full_sig == sig:
            return
        self._ind_full_ready = True
        self._ind_full_sig = sig
        for k in _ALL_SUB_KINDS:
            self._ensure_sub_kind(k)

    def _recompute_indicators(self) -> None:
        """v5.2.1 性能：MA/EMA/BOLL 正常算（BOLL 已滚动 O(n)），**副图只算当前选中的 kind**；
        其它 kind 由 _sub 懒字典 / indicator_snapshot 的 _ensure_all_sub_indicators 按需补算并缓存。
        复盘/回放时仍基于预热前缀 + 当前切片，结果与旧版一致。"""
        n = len(self._klines)
        self._ind_full_ready = False
        self._ind_full_sig = None
        self._ind_ctx_cache = None
        if n <= 0:
            self._ma = {}
            self._ema = {}
            self._boll = {"period": self._boll_period(), "mult": self._boll_mult(), "mid": [], "upper": [], "lower": []}
            self._sub = _LazySubMap(self._ensure_sub_kind)
            self._recompute_custom_indicators()
            self._sync_pine_settings_buttons()
            return

        closes, highs, lows, volumes = self._indicator_context_arrays()
        nc = len(closes)
        periods = self._ma_periods()
        result: Dict[int, List[Optional[float]]] = {}
        for p in periods:
            arr: List[Optional[float]] = [None] * nc
            if p > 0 and p <= nc:
                running = 0.0
                for i in range(p):
                    running += closes[i]
                arr[p - 1] = running / p
                for i in range(p, nc):
                    running += closes[i] - closes[i - p]
                    arr[i] = running / p
            result[p] = _tail_n(arr, n)
        self._ma = result
        ema: Dict[int, List[Optional[float]]] = {}
        for p in self._ema_periods():
            ema[p] = _tail_n(_ema_series(closes, p), n)
        self._ema = ema
        bp = self._boll_period()
        bm = self._boll_mult()
        mid, upper, lower = _boll_series(closes, bp, bm)
        self._boll = {"period": bp, "mult": bm, "mid": _tail_n(mid, n), "upper": _tail_n(upper, n), "lower": _tail_n(lower, n)}
        kind = self._sub_indicator()
        self._sub = _LazySubMap(self._ensure_sub_kind)
        if kind in _ALL_SUB_KINDS:
            data = self._build_sub_kind(kind, closes, highs, lows, volumes, n)
            if data is not None:
                dict.__setitem__(self._sub, kind, data)
        self._recompute_custom_indicators()
        self._sync_pine_settings_buttons()

    def _custom_fingerprint(self) -> Any:
        """custom_indicators 配置签名（用于评估缓存；与视窗/主题无关）。"""
        raw = self._chart_cfg().get("custom_indicators")
        try:
            return repr(raw)
        except Exception:
            return ""

    def _custom_color(self, color: Any, fallback_index: int) -> QColor:
        """formula.color → QColor；非法/缺失时用兜底色板（不崩）。"""
        try:
            text = str(color or "").strip()
            if text:
                c = QColor(text)
                if c.isValid():
                    return c
        except Exception:
            pass
        try:
            idx = abs(int(fallback_index)) % len(_CUSTOM_FALLBACK_COLORS)
        except (TypeError, ValueError):
            idx = 0
        return QColor(_CUSTOM_FALLBACK_COLORS[idx])

    def _custom_community_normalize(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """社区 JSON spec 兜底归一化（旧版 custom_formula 仅允许 source ai/user 时也能绘制）。"""
        try:
            name = str(item.get("name") or "").strip()
            kind = str(item.get("kind") or "").strip().lower()
            if not name or kind not in ("overlay", "oscillator"):
                return None
            raw_formulas = item.get("formulas")
            if not isinstance(raw_formulas, (list, tuple)) or not raw_formulas or len(raw_formulas) > 6:
                return None
            formulas: List[Dict[str, Any]] = []
            seen = set()
            for fi, formula in enumerate(raw_formulas):
                if not isinstance(formula, dict):
                    return None
                fname = str(formula.get("name") or "").strip()
                expr = str(formula.get("expr") or "").strip()
                if not fname or not expr or fname in seen:
                    return None
                seen.add(fname)
                if _validate_formula_expr is not None:
                    errs = _validate_formula_expr(expr)
                    if errs:
                        return None
                color = formula.get("color")
                if not color and _default_formula_color is not None:
                    color = _default_formula_color(fi)
                formulas.append({"name": fname, "expr": expr, "color": color})
            out: Dict[str, Any] = {
                "name": name, "kind": kind, "formulas": formulas, "enabled": True,
                "source": "community",
            }
            ident = str(item.get("id") or "").strip()
            if ident:
                out["id"] = ident
            return out
        except Exception:
            return None

    # ------------------------------------------------------------------ v5.2 性能：Pine 异步评估缓存
    def _pine_token(self, si: int, item: Dict[str, Any]) -> str:
        try:
            fpr = hash(repr(item))
        except Exception:
            fpr = id(item)
        return "%s|%s|%s|%s|%s|%s" % (
            str(self._symbol or ""), str(self._timeframe or ""), str(self._mode or ""),
            int(si), str(item.get("id") or item.get("name") or ""), fpr,
        )

    def _pine_data_key(self, bars_use: Sequence[Dict[str, Any]]) -> Any:
        try:
            ks = hash(self._klines_sig) if self._klines_sig is not None else 0
        except Exception:
            ks = 0
        if self._replay_active and self._replay_warmup:
            try:
                ws = hash(self._replay_warmup_sig) if self._replay_warmup_sig else 0
            except Exception:
                ws = 0
            return ("replay", len(bars_use), ks, len(self._replay_warmup), ws)
        return ("live", len(bars_use), ks)

    def _pine_closed_key(self) -> Any:
        """已收盘 K 线签名：当前（最后一根未完成）K 线的 tick 变化不改变它 → 不重复整段评估。"""
        sig = self._klines_sig
        try:
            if not sig:
                return None
            last = sig[-1]
            return (len(sig), last[0], last[6], last[7], hash(sig[:-1]))
        except Exception:
            return None

    def _pine_cache_lookup(self, token: str, data_key: Any, closed_key: Any, n: int) -> Optional[Dict[str, Any]]:
        entries = self._pine_eval_cache.get(token) or []
        for e in reversed(entries):
            if e.get("data_key") == data_key:
                return e
        if self._replay_active:
            return None
        # 盘中当前 bar 变动：沿用本 bar 较早一次评估（不阻塞、不重复评估）
        for e in reversed(entries):
            if closed_key is not None and e.get("closed_key") == closed_key and abs(int(e.get("n") or 0) - int(n)) <= 1:
                return e
        # 新 bar/刚收盘：先用上一根结果过渡，后台立刻重算最新
        for e in reversed(entries):
            if abs(int(e.get("n") or 0) - int(n)) <= 1:
                return e
        return None

    def _pine_maybe_schedule(self, token: str, item: Dict[str, Any], si: int, bars_use: Sequence[Dict[str, Any]],
                             data_key: Any, closed_key: Any, entry: Optional[Dict[str, Any]]) -> None:
        if token in self._pine_eval_pending:
            return
        now = time.time()
        last = float(self._pine_eval_sched_ts.get(token) or 0.0)
        if self._replay_active:
            # 自动回放中不评估（避免跨进度 stale / 参考未来）；暂停/单步停住/拖完后再算当前进度。
            if self._replay_scrub_dragging or not self._replay_paused:
                return
            if now - last < 0.15:
                return
            self._pine_schedule(token, item, si, bars_use, data_key, closed_key)
            return
        if entry is None:
            if now - last >= 0.15:
                self._pine_schedule(token, item, si, bars_use, data_key, closed_key)
            return
        closed_changed = closed_key is not None and entry.get("closed_key") != closed_key
        if closed_changed:
            if now - last >= 0.15:
                self._pine_schedule(token, item, si, bars_use, data_key, closed_key)
            return
        # 同一根未完成 bar 内：最多每 PINE_LIVE_INTRABAR_REFRESH_S 秒后台刷新一次（当前 bar 的 OB/区间变化）
        if entry.get("data_key") != data_key and now - max(last, float(entry.get("ts") or 0.0)) >= PINE_LIVE_INTRABAR_REFRESH_S:
            self._pine_schedule(token, item, si, bars_use, data_key, closed_key)

    def _pine_schedule(self, token: str, item: Dict[str, Any], si: int, bars_use: Sequence[Dict[str, Any]],
                       data_key: Any, closed_key: Any) -> bool:
        if token in self._pine_eval_pending or self._stopped:
            return False
        if self._replay_active and (self._replay_scrub_dragging or not self._replay_paused):
            return False
        self._pine_eval_pending[token] = data_key
        self._pine_eval_sched_ts[token] = time.time()
        try:
            item_copy = copy.deepcopy(item)
            bars_copy = list(bars_use)
        except Exception:
            self._pine_eval_pending.pop(token, None)
            return False
        request = {
            "token": token, "item": item_copy, "bars_use": bars_copy,
            "data_key": data_key, "closed_key": closed_key, "bars_copy": bars_copy,
        }

        if self._pine_proc_starting:
            # 握手完全异步：当前请求等连接就绪后直接交子进程，主线程不等待 spawn/accept。
            self._pine_proc_deferred.append(request)
            return True

        # 首选：独立子进程评估（2s+ SMC 评估在另一个进程运行，主线程/120fps 不被 GIL 拖慢）
        if self._pine_proc is None and not self._pine_proc_disabled:
            try:
                if not self._ensure_pine_proc():
                    self._pine_proc_disabled = True
            except Exception:
                self._pine_proc_disabled = True
                self._shutdown_pine_proc()
        if self._pine_proc_starting:
            # proc.start 已返回但 worker 仍在导入：请求留到握手成功后直接发往子进程。
            self._pine_proc_deferred.append(request)
            return True
        if self._pine_proc is not None and self._pine_proc_conn is not None and self._pine_proc_authenticated:
            try:
                if self._pine_proc.is_alive():
                    self._dispatch_pine_request(request)
                    return True
            except Exception:
                self._pine_proc_failed()
                # 继续走线程池回退（保留 pending / sched_ts）

        return self._pine_run_pool(item_copy, bars_copy, token, data_key, closed_key)

    def _dispatch_pine_request(self, request: Dict[str, Any]) -> None:
        """仅认证成功后发送 eval；每个 seq 独立记录，支持多指标同时在途。"""
        conn = self._pine_proc_conn
        if conn is None or not self._pine_proc_authenticated:
            raise RuntimeError("Pine 子进程尚未认证")
        from .pine_worker import send_msg as _pworker_send

        self._pine_proc_seq += 1
        seq = int(self._pine_proc_seq)
        _pworker_send(conn, ("eval", seq, request["item"], list(request["bars_use"])))
        self._pine_proc_pending[seq] = {
            "token": request["token"], "data_key": request["data_key"],
            "closed_key": request["closed_key"], "bars_copy": request["bars_copy"],
            "item": request["item"], "bars_use": request["bars_use"],
            "seq": seq, "ts": time.time(),
        }
        self._pine_proc_timer.start()

    def _pine_run_pool(self, item: Dict[str, Any], bars: Sequence[Dict[str, Any]], token: str,
                       data_key: Any, closed_key: Any) -> bool:
        """子进程启动失败/暂不可用时立即回退线程池，不阻塞 UI。"""
        bars_snapshot = list(bars)

        def job() -> Any:
            try:
                return _eval_pine_full_job(item, list(bars_snapshot))
            except Exception:
                return None

        def on_ok(res: Any) -> None:
            self._on_pine_eval_ok(token, data_key, closed_key, bars_snapshot, res)

        def on_err(_msg: Any, _info: Any) -> None:
            self._pine_eval_pending.pop(token, None)

        try:
            run_async(job, on_ok=on_ok, on_error=on_err, owner=self)
        except Exception:
            self._pine_eval_pending.pop(token, None)
            return False
        return True

    def _ensure_pine_proc(self) -> bool:
        """立即登记 spawn 的 Pine 子进程，TCP 握手交给 25ms QTimer（UI 零等待）。"""
        try:
            if (
                self._pine_proc is not None
                and self._pine_proc.is_alive()
                and self._pine_proc_conn is not None
                and self._pine_proc_authenticated
            ):
                return True
            if self._pine_proc_starting:
                return True
            if self._stopped:
                return False
            self._shutdown_pine_proc()
            import secrets
            import multiprocessing as _mp
            import socket as _socket
            from .pine_worker import worker_main as _pine_worker_main
            ls = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
            proc = None
            try:
                ls.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
                ls.bind(("127.0.0.1", 0))
                ls.listen(1)
                port = int(ls.getsockname()[1])
                ctx = _mp.get_context("spawn")
                # 一次性 capability token 只传给本次 spawn 的 worker，不写日志/配置。
                capability = secrets.token_urlsafe(32)
                proc = ctx.Process(target=_pine_worker_main, args=(port, capability), daemon=True)
                proc.start()
                # proc.start 后立即登记；即使随后握手失败，也一定 terminate + join。
                self._pine_proc = proc
                self._pine_proc_starting = True
                self._pine_proc_auth_token = capability
                self._pine_proc_auth_buf = bytearray()
                self._pine_proc_authenticated = False
                self._pine_proc_start_seq += 1
                self._pine_proc_started_at = time.monotonic()
                ls.setblocking(False)
                self._pine_proc_listener = ls
                self._pine_proc_timer.start()
                return True
            finally:
                if self._pine_proc_listener is not ls:
                    ls.close()
        except Exception:
            try:
                self._shutdown_pine_proc()
            except Exception:
                pass
            return False

    def _poll_pine_start(self) -> bool:
        """非阻塞握手；返回 True 表示已连接或已失败（失败时自动回退线程池）。"""
        ls = self._pine_proc_listener
        proc = self._pine_proc
        if proc is None or (ls is None and self._pine_proc_conn is None):
            self._pine_start_failed()
            return True
        if time.monotonic() - self._pine_proc_started_at > 3.0 or not proc.is_alive():
            self._pine_start_failed()
            return True
        try:
            import hmac
            import socket as _socket
            import select as _select

            if self._pine_proc_conn is None:
                try:
                    conn, _addr = ls.accept()
                except (BlockingIOError, _socket.timeout):
                    return False
                try:
                    conn.setsockopt(_socket.IPPROTO_TCP, _socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                conn.setblocking(False)
                self._pine_proc_conn = conn
                self._pine_proc_listener = None
                self._pine_proc_auth_buf = bytearray()
                ls.close()

            conn = self._pine_proc_conn
            readable, _w, _x = _select.select([conn], [], [], 0.0)
            if not readable:
                return False
            chunk = conn.recv(256)
            if not chunk:
                self._pine_start_failed()
                return True
            self._pine_proc_auth_buf.extend(chunk)
            if len(self._pine_proc_auth_buf) < 2:
                return False
            from .pine_worker import AUTH_HEADER, MAX_AUTH_TOKEN_BYTES

            token_len = AUTH_HEADER.unpack(bytes(self._pine_proc_auth_buf[:2]))[0]
            if token_len <= 0 or token_len > MAX_AUTH_TOKEN_BYTES:
                self._pine_start_failed()
                return True
            frame_len = AUTH_HEADER.size + token_len
            if len(self._pine_proc_auth_buf) < frame_len:
                return False
            # 认证帧后夹带任何数据都拒绝；成功前绝不调用 recv_msg/pickle.loads。
            if len(self._pine_proc_auth_buf) != frame_len:
                self._pine_start_failed()
                return True
            supplied = bytes(self._pine_proc_auth_buf[AUTH_HEADER.size:frame_len])
            expected = str(self._pine_proc_auth_token or "").encode("ascii")
            if not expected or not hmac.compare_digest(supplied, expected):
                self._pine_start_failed()
                return True

            from .pine_worker import AUTH_OK

            conn.sendall(AUTH_OK)
            conn.settimeout(0.08)
            self._pine_proc_authenticated = True
            self._pine_proc_auth_token = ""
            self._pine_proc_auth_buf.clear()
            self._pine_proc_starting = False
            try:
                self._flush_pine_deferred()
            except Exception:
                self._pine_proc_failed()
            return True
        except Exception:
            self._pine_start_failed()
            return True

    def _flush_pine_deferred(self) -> None:
        """认证后按顺序发送全部 deferred 请求；失败时保留未发送部分供统一回退。"""
        deferred = self._pine_proc_deferred
        self._pine_proc_deferred = []
        for index, request in enumerate(deferred):
            try:
                self._dispatch_pine_request(request)
            except Exception:
                self._pine_proc_deferred = deferred[index:]
                raise
        if self._pine_proc_pending:
            self._pine_proc_timer.start()
        else:
            self._pine_proc_timer.stop()

    def _pine_start_failed(self) -> None:
        deferred = self._pine_proc_deferred
        self._pine_proc_deferred = []
        self._pine_proc_starting = False
        self._pine_proc_disabled = True
        self._shutdown_pine_proc()
        for request in deferred:
            if not self._stopped:
                self._pine_run_pool(request["item"], request["bars_copy"], request["token"],
                                    request["data_key"], request["closed_key"])

    def _shutdown_pine_proc(self) -> None:
        was_authenticated = self._pine_proc_authenticated
        try:
            self._pine_proc_timer.stop()
        except Exception:
            pass
        abandoned = list(self._pine_proc_pending.values()) + list(self._pine_proc_deferred)
        self._pine_proc_pending.clear()
        for request in abandoned:
            self._pine_eval_pending.pop(request.get("token"), None)
        self._pine_proc_starting = False
        self._pine_proc_deferred = []
        self._pine_proc_auth_token = ""
        self._pine_proc_auth_buf = bytearray()
        self._pine_proc_authenticated = False
        listener = self._pine_proc_listener
        self._pine_proc_listener = None
        if listener is not None:
            try:
                listener.close()
            except Exception:
                pass
        conn = self._pine_proc_conn
        proc = self._pine_proc
        self._pine_proc_conn = None
        self._pine_proc = None
        if conn is not None:
            try:
                # 未认证连接只关闭/terminate，绝不先发送 pickle quit。
                if was_authenticated:
                    from .pine_worker import send_msg as _pworker_send
                    _pworker_send(conn, ("quit",))
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        if proc is not None:
            try:
                proc.join(0.4)
            except Exception:
                pass
            try:
                if proc.is_alive():
                    proc.terminate()
                    proc.join(0.5)
            except Exception:
                pass

    def _pine_proc_failed(self) -> None:
        """子进程异常：清理并按需安排线程池回退，避免卡死等待。"""
        try:
            abandoned = list(self._pine_proc_pending.values()) + list(self._pine_proc_deferred)
            self._pine_proc_pending.clear()
            self._pine_proc_deferred = []
            for request in abandoned:
                self._pine_eval_pending.pop(request.get("token"), None)
            try:
                self._pine_proc_timer.stop()
            except Exception:
                pass
            conn = self._pine_proc_conn
            proc = self._pine_proc
            listener = self._pine_proc_listener
            self._pine_proc_listener = None
            if listener is not None:
                try:
                    listener.close()
                except Exception:
                    pass
            self._pine_proc_conn = None
            self._pine_proc = None
            self._pine_proc_auth_token = ""
            self._pine_proc_auth_buf = bytearray()
            self._pine_proc_authenticated = False
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            if proc is not None:
                try:
                    proc.terminate()
                    proc.join(0.3)
                except Exception:
                    pass
            self._pine_proc_disabled = True
            self._custom_cache_key = None
            for request in abandoned:
                if not self._stopped:
                    try:
                        self._pine_run_pool(request["item"], request["bars_copy"], request["token"],
                                            request["data_key"], request["closed_key"])
                    except Exception:
                        pass
        except Exception:
            pass

    def _expire_pine_requests(self) -> None:
        """逐请求清理超时项；其它在途请求继续由同一 worker 处理。"""
        now = time.time()
        expired = [seq for seq, request in self._pine_proc_pending.items()
                   if now - float(request.get("ts") or 0.0) > 25.0]
        for seq in expired:
            request = self._pine_proc_pending.pop(seq, None)
            if not isinstance(request, dict):
                continue
            self._pine_eval_pending.pop(request.get("token"), None)
            if not self._stopped:
                try:
                    self._pine_run_pool(request["item"], request["bars_copy"], request["token"],
                                        request["data_key"], request["closed_key"])
                except Exception:
                    pass
        if expired:
            self._custom_cache_key = None

    def _poll_pine_proc(self) -> None:
        """主线程 QTimer 轮询子进程结果（非阻塞；排空当前可读的全部消息）。"""
        if self._pine_proc_starting:
            self._poll_pine_start()
            return
        conn = self._pine_proc_conn
        if conn is None:
            if self._pine_proc_pending:
                self._pine_proc_failed()
                return
            try:
                self._pine_proc_timer.stop()
            except Exception:
                pass
            return
        self._expire_pine_requests()
        if not self._pine_proc_pending:
            try:
                self._pine_proc_timer.stop()
            except Exception:
                pass
            return
        try:
            import select as _select
            while self._pine_proc_pending:
                r, _w, _x = _select.select([conn], [], [], 0.0)
                if not r:
                    break
                if not self._pine_proc_authenticated:
                    self._pine_proc_failed()
                    return
                from .pine_worker import recv_msg as _pworker_recv
                msg = _pworker_recv(conn, timeout=0.08)
                if msg is None:
                    self._pine_proc_failed()
                    return
                if not isinstance(msg, tuple) or len(msg) < 2:
                    self._pine_proc_failed()
                    return
                try:
                    seq = int(msg[1])
                except (TypeError, ValueError):
                    self._pine_proc_failed()
                    return
                pend = self._pine_proc_pending.pop(seq, None)
                if pend is None:
                    continue
                if msg[0] != "ok" or len(msg) != 4:
                    self._pine_eval_pending.pop(pend.get("token"), None)
                    self._custom_cache_key = None
                    continue
                self._on_pine_eval_ok(pend["token"], pend["data_key"], pend["closed_key"], pend["bars_copy"], (msg[2], msg[3]))
        except Exception:
            self._pine_proc_failed()
            return
        if not self._pine_proc_pending:
            try:
                self._pine_proc_timer.stop()
            except Exception:
                pass

    def _on_pine_eval_ok(self, token: str, data_key: Any, closed_key: Any,
                         bars_copy: Sequence[Dict[str, Any]], res: Any) -> None:
        self._pine_eval_pending.pop(token, None)
        if self._stopped or not isinstance(res, tuple) or len(res) != 2:
            return
        spec_p, result = res
        if not isinstance(spec_p, dict) or not isinstance(result, dict):
            return
        entry = {
            "token": token, "data_key": data_key, "closed_key": closed_key,
            "n": len(bars_copy), "ts": time.time(), "spec_p": spec_p, "result": result,
        }
        entries = [e for e in (self._pine_eval_cache.get(token) or []) if e.get("data_key") != data_key]
        entries.append(entry)
        self._pine_eval_cache[token] = entries[-PINE_EVAL_CACHE_KEEP:]
        # 清理已不在配置/很旧的 token 缓存（保留最近 8 个）
        if len(self._pine_eval_cache) > 8:
            try:
                keep = set(list(self._pine_eval_cache.keys())[-8:])
                self._pine_eval_cache = {k: v for k, v in self._pine_eval_cache.items() if k in keep}
            except Exception:
                pass
        self._custom_cache_key = None
        try:
            self._recompute_indicators()
        except Exception:
            pass
        self.update()

    def _custom_resolve(self, item: Dict[str, Any], si: int, bars: Optional[List[Dict[str, Any]]] = None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        """解析单个 custom spec → (normalized_spec, evaluation)。

        v5.2：Pine 优先走 pine_engine.evaluate_pine_artifacts（含完整 Pine 绘图输出 labels/boxes/
        lines/tables/bgcolor/plotshapes）；绘图对象放在 result["__pine_drawings__"]。
        普通公式与社区 JSON 仍走 custom_formula。
        """
        is_pine = str(item.get("engine") or "").strip().lower() == "pine" or bool(item.get("pine_code"))
        # v5.2 性能：完整 Pine（SMC 等）在后台子进程 validate/normalize/evaluate；主线程不解析 31k 脚本、
        # 不评估（此前每 tick validate+normalize+eval 合计 2.1–2.3s）。命中缓存时直接复用结果。
        if is_pine and _pine_engine is not None and _pine_is_extended_item(item):
            try:
                bars_use = bars if bars is not None else self._klines
                token = self._pine_token(si, item)
                data_key = self._pine_data_key(bars_use)
                closed_key = None if self._replay_active else self._pine_closed_key()
                entry = self._pine_cache_lookup(token, data_key, closed_key, len(bars_use))
                if entry is not None:
                    self._pine_maybe_schedule(token, item, si, bars_use, data_key, closed_key, entry)
                    return entry["spec_p"], entry["result"]
                self._pine_maybe_schedule(token, item, si, bars_use, data_key, closed_key, None)
                return None
            except Exception:
                pass
        if is_pine and _pine_engine is not None:
            try:
                ok_p, _errs_p = _pine_engine.validate_pine(item)
            except Exception:
                ok_p = False
            if ok_p:
                try:
                    spec_p = _pine_engine.normalize_pine_indicator(item)
                    bars_use = bars if bars is not None else self._klines
                    # v5.2 性能：完整 Pine（SMC 等）放后台线程 + 缓存，UI 线程不再被 2s+ 评估阻塞。
                    if isinstance(spec_p, dict) and _pine_is_extended_item(item):
                        token = self._pine_token(si, item)
                        data_key = self._pine_data_key(bars_use)
                        closed_key = None if self._replay_active else self._pine_closed_key()
                        entry = self._pine_cache_lookup(token, data_key, closed_key, len(bars_use))
                        if entry is not None:
                            self._pine_maybe_schedule(token, item, si, bars_use, data_key, closed_key, entry)
                            return entry["spec_p"], entry["result"]
                        self._pine_maybe_schedule(token, item, si, bars_use, data_key, closed_key, None)
                        return None
                    inputs_p = spec_p.get("inputs") or []
                    n_in = len(inputs_p)
                    iv_raw = spec_p.get("input_values")
                    iv = list(iv_raw) if isinstance(iv_raw, (list, tuple)) else []
                    if len(iv) < n_in:
                        iv = iv + [None] * (n_in - len(iv))
                    elif len(iv) > n_in:
                        iv = iv[:n_in]
                    # v5.2 参考默认开关：没有显式 input_values 的旧 SMC spec 套用参考预设（不修改 Pine 源码）
                    if not any(v is not None for v in iv):
                        try:
                            from ..indicators.pine_presets import pine_preset_for, preset_input_values
                            _ps = pine_preset_for(inputs_p)
                            if _ps is not None:
                                iv = preset_input_values(inputs_p, _ps)
                        except Exception:
                            pass
                    color_candles = bool(spec_p.get("color_candles"))
                    # 「K线实体染色」是 TradingFlow 应用级选项：SMC 只有趋势背景 bgcolor，没有 barcolor。
                    # 若用户只开实体染色、未开「Confirmed Swing Trend Background」，临时让脚本算出 trendBg，
                    # 但抑制背景层绘制；颜色由同一组 Bullish/Bearish Trend（或自定义色）驱动。
                    tbg_idx: Optional[int] = None
                    for _ii, _inp in enumerate(inputs_p):
                        _ttl = str(_inp.get("title") or "").strip().lower()
                        if _inp.get("type") == "bool" and "trend background" in _ttl:
                            tbg_idx = _ii
                            break
                    _tbg_val = False
                    if tbg_idx is not None and tbg_idx < n_in:
                        _v = iv[tbg_idx] if tbg_idx < len(iv) else None
                        _tbg_val = bool(_v) if _v is not None else bool(inputs_p[tbg_idx].get("default", False))
                    injected_bg = False
                    if color_candles and tbg_idx is not None and not _tbg_val:
                        iv[tbg_idx] = True
                        injected_bg = True
                    _custom_cols: List[str] = []
                    for _ii, _inp in enumerate(inputs_p):
                        if str(_inp.get("type") or "") != "color":
                            continue
                        _v = iv[_ii] if _ii < len(iv) else None
                        if not isinstance(_v, str) or not _v.strip():
                            continue
                        try:
                            from .pine_drawings import _color as _pine_pd_color
                            _qc = _pine_pd_color(_v.strip())
                            if _qc.isValid():
                                _hex = _qc.name().upper()
                                if _hex != str(_inp.get("default") or "").strip().upper():
                                    _custom_cols.append(_hex)
                        except Exception:
                            pass
                    arts_fn = getattr(_pine_engine, "evaluate_pine_artifacts", None)
                    if callable(arts_fn):
                        arts = arts_fn(spec_p, bars_use, input_values=(iv if any(v is not None for v in iv) else None))
                    else:
                        arts = {"series": _pine_engine.evaluate_pine_indicator(spec_p, bars_use, input_values=(iv if any(v is not None for v in iv) else None)), "drawings": {}}
                except Exception:
                    spec_p, arts = None, None
                if isinstance(spec_p, dict) and isinstance(arts, dict):
                    result_p = arts.get("series")
                    result_p = dict(result_p) if isinstance(result_p, dict) else {}
                    drawings_p = arts.get("drawings")
                    drawings_p = drawings_p if isinstance(drawings_p, dict) else {}
                    draw_nonempty = any(bool(drawings_p.get(k)) for k in ("labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"))
                    if result_p or draw_nonempty or spec_p.get("formulas"):
                        result_p["__pine_drawings__"] = drawings_p
                        result_p["__pine_meta__"] = {
                            "input_values": iv,
                            "color_candles": color_candles,
                            "suppress_bgcolor": bool(injected_bg),
                            "custom_colors": _custom_cols,
                        }
                        return spec_p, result_p
        if _validate_custom_indicator is not None and _normalize_custom_indicator is not None and _evaluate_custom_indicator is not None:
            try:
                ok, _errs = _validate_custom_indicator(item)
            except Exception:
                ok = False
            if ok:
                try:
                    spec = _normalize_custom_indicator(item)
                except Exception:
                    spec = None
                if isinstance(spec, dict):
                    try:
                        result = _evaluate_custom_indicator(spec, bars if bars is not None else self._klines)
                    except Exception:
                        result = None
                    if isinstance(result, dict) and result:
                        return spec, result
        src = str(item.get("source") or "").strip().lower()
        eng = str(item.get("engine") or "").strip().lower()
        if src == "community" or eng == "community":
            spec_c = self._custom_community_normalize(item)
            if spec_c is not None and _evaluate_custom_indicator is not None:
                try:
                    result_c = _evaluate_custom_indicator(spec_c, bars if bars is not None else self._klines)
                except Exception:
                    result_c = None
                if isinstance(result_c, dict) and result_c:
                    return spec_c, result_c
        return None

    def _recompute_custom_indicators(self) -> None:
        """解析 ui.chart.custom_indicators 并用公式引擎评估（缓存按数据签名+spec 指纹）。

        * 只接受 enabled（非 False）且通过 ``validate_custom_indicator`` 的 overlay/oscillator；
          未知 kind / 非法 spec / 异常内容静默跳过，绝不影响内置指标与绘制。
        * 结果：``_custom_overlays`` / ``_custom_oscillators`` 组（每条 formula 带等长数值数组、
          颜色、oscillator 小数位）。评估失败（引擎不存在）时静默为空。
        * 只在数据/配置变化时由 ``_recompute_indicators`` 调用，paint 内不重复评估。
        """
        n = len(self._klines)
        ctx = self._indicator_context_bars()
        nc = len(ctx)
        fingerprint = self._custom_fingerprint()
        warm_sig = (len(self._replay_warmup), int(self._replay_warmup[0]["time"]) if self._replay_warmup else 0)
        cache_key = (self._klines_key, self._klines_sig, fingerprint, n, warm_sig)
        if cache_key == self._custom_cache_key:
            return
        self._custom_cache_key = cache_key
        self._custom_overlays = []
        self._custom_oscillators = []
        self._custom_pine_drawings = []
        self._pine_candle_tints = []
        if n <= 0 or nc <= 0 or (_evaluate_custom_indicator is None and _pine_engine is None):
            return
        raw = self._chart_cfg().get("custom_indicators")
        if not isinstance(raw, (list, tuple)) or not raw:
            return
        used_ids: set = set()
        for si, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            if item.get("enabled") is False:
                continue
            resolved = self._custom_resolve(item, si, ctx)
            if resolved is None:
                continue
            spec, result = resolved
            if not isinstance(spec, dict) or spec.get("enabled") is False:
                continue
            kind = str(spec.get("kind") or "")
            if kind not in ("overlay", "oscillator"):
                continue
            ident = str(spec.get("id") or ("custom_%d" % si))
            key_id = ident
            suffix = 2
            while key_id in used_ids:
                key_id = "%s_%d" % (ident, suffix)
                suffix += 1
            used_ids.add(key_id)
            self._custom_eval_count += 1
            if not isinstance(result, dict):
                continue
            # v5.2 Pine 绘图对象：按回放上下文偏移/可见切片裁剪后缓存，paint 时绘制
            draw_pack = result.get("__pine_drawings__")
            pine_meta = result.get("__pine_meta__") if isinstance(result.get("__pine_meta__"), dict) else {}
            if isinstance(draw_pack, dict):
                try:
                    trimmed = self._prepare_pine_drawings(draw_pack, n, max(0, nc - n))
                except Exception:
                    trimmed = None
                if isinstance(trimmed, dict):
                    trend_bg = list(trimmed.get("bgcolor") or []) if isinstance(trimmed.get("bgcolor"), list) else []
                    color_candles = bool(pine_meta.get("color_candles"))
                    suppress_bg = bool(pine_meta.get("suppress_bgcolor"))
                    if suppress_bg:
                        # 仅「K线实体染色」开启而趋势背景关闭：隐藏 bgcolor 层，但保留 trend_bg 给蜡烛着色
                        trimmed = dict(trimmed)
                        trimmed["bgcolor"] = [None] * n
                    has_drawings = any(bool(trimmed.get(k)) for k in ("labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"))
                    tint_ready = bool(color_candles and any(v is not None for v in trend_bg))
                    if has_drawings or tint_ready:
                        self._custom_pine_drawings.append({
                            "key": key_id,
                            "id": ident,
                            "name": str(spec.get("name") or "Pine 绘图"),
                            "kind": kind,
                            "drawings": trimmed,
                            "spec_index": si,
                            "color_candles": color_candles,
                            "custom_colors": list(pine_meta.get("custom_colors") or []),
                            "trend_bg": trend_bg if color_candles else [],
                            "suppress_bgcolor": suppress_bg,
                        })
            formulas: List[Dict[str, Any]] = []
            for fi, formula in enumerate(spec.get("formulas") or []):
                if not isinstance(formula, dict):
                    continue
                fname = str(formula.get("name") or "").strip()
                if not fname:
                    continue
                raw_vals = result.get(fname)
                arr: List[Optional[float]] = [None] * n
                if isinstance(raw_vals, (list, tuple)):
                    # 回放上下文可能长于可见切片：只取尾部 n 个值对齐当前 K 线
                    seq = list(raw_vals[-n:]) if len(raw_vals) > n else list(raw_vals)
                    off = n - len(seq)
                    for i, v in enumerate(seq):
                        if v is None or isinstance(v, bool):
                            continue
                        try:
                            fv = float(v)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(fv):
                            arr[off + i] = fv
                formulas.append({
                    "name": fname,
                    "expr": str(formula.get("expr") or ""),
                    "color": self._custom_color(formula.get("color"), si * 3 + fi),
                    "values": arr,
                })
            if not formulas:
                continue
            group: Dict[str, Any] = {
                "key": key_id,
                "id": ident,
                "name": str(spec.get("name") or "自定义指标"),
                "kind": kind,
                "formulas": formulas,
            }
            if kind == "overlay":
                self._custom_overlays.append(group)
            else:
                for formula in formulas:
                    formula["decimals"] = _custom_value_decimals(formula["values"])
                self._custom_oscillators.append(group)
        # K线实体染色：从已启用「Color Candles」的 Pine 绘图集取 trend_bg（与 bgcolor 同源，已按可见区裁剪），
        # 用本体主题色/用户自定义色着色蜡烛实体与影线；未开启/无趋势背景时保持原涨跌色。
        self._pine_candle_tints = []
        if self._custom_pine_drawings:
            try:
                from .pine_drawings import pine_harmonize_color
            except Exception:
                pine_harmonize_color = None
            for ds in self._custom_pine_drawings:
                if not ds.get("color_candles"):
                    continue
                tb = ds.get("trend_bg") or []
                vals: List[Optional[QColor]] = []
                for v in tb:
                    if v is None:
                        vals.append(None)
                        continue
                    qc = None
                    try:
                        if pine_harmonize_color is not None:
                            qc = pine_harmonize_color(v, self._ui, custom_colors=ds.get("custom_colors") or [], alpha=255)
                    except Exception:
                        qc = None
                    if qc is not None and qc.alpha() < 255:
                        qc.setAlpha(255)
                    vals.append(qc)
                if any(x is not None for x in vals):
                    self._pine_candle_tints = vals
                    break

    def _prepare_pine_drawings(self, pack: Dict[str, Any], n: int, offset: int) -> Dict[str, Any]:
        """把 Pine 绘图对象从「预热+可见」上下文坐标转换为当前可见切片坐标。

        * offset = 预热根数；x 坐标（bar_index）减 offset，完全落在预热区的对象丢弃；
        * 跨入可见区的 box/line 左端夹到 0；未来延伸（x > n-1，如 rangeExt）保留由 painter 映射；
        * bgcolor / plotshape.series 只取尾部 n；tables 原样（无坐标）。
        """
        n = max(0, int(n))
        off = max(0, int(offset))

        def sx(v: Any) -> Optional[int]:
            try:
                return int(round(float(v))) - off
            except (TypeError, ValueError):
                return None

        out: Dict[str, Any] = {"labels": [], "boxes": [], "lines": [], "tables": [], "bgcolor": [None] * n, "plotshapes": []}
        for item in pack.get("labels") or []:
            if not isinstance(item, dict):
                continue
            x = sx(item.get("x"))
            if x is None or x < 0:
                continue
            copy = dict(item); copy["x"] = x
            out["labels"].append(copy)
        for kind_name in ("boxes", "lines"):
            for item in pack.get(kind_name) or []:
                if not isinstance(item, dict):
                    continue
                x1 = sx(item.get("x1")); x2 = sx(item.get("x2"))
                if x1 is None or x2 is None:
                    continue
                if max(x1, x2) < 0:
                    continue
                copy = dict(item)
                copy["x1"] = max(0, x1)
                copy["x2"] = max(copy["x1"] + 1, x2) if kind_name == "boxes" else x2
                out[kind_name].append(copy)
        for item in pack.get("tables") or []:
            if isinstance(item, dict):
                out["tables"].append(dict(item))
        bg = pack.get("bgcolor")
        if isinstance(bg, (list, tuple)) and n > 0:
            tail = list(bg[-n:]) if len(bg) >= n else list(bg)
            out["bgcolor"] = [None] * (n - len(tail)) + tail
        for item in pack.get("plotshapes") or []:
            if not isinstance(item, dict):
                continue
            series = item.get("series")
            if not isinstance(series, (list, tuple)):
                continue
            copy = dict(item)
            copy["series"] = list(series[-n:]) if n > 0 and len(series) > n else list(series)
            out["plotshapes"].append(copy)
        return out

    def _custom_overlay_legend_row(self, spec_index: int, idx: int) -> List[Dict[str, Any]]:
        """主图图例里单条 自定义指标 overlay 的数值行（当前/悬停 bar；None→—）。"""
        if spec_index < 0 or spec_index >= len(self._custom_overlays):
            return []
        group = self._custom_overlays[spec_index]
        tokens: List[Dict[str, Any]] = [
            self._badge_token("自定义指标", "paper", gap=7.0),
            self._text_token(group.get("name") or "自定义指标", "ui10b", "chart_text", gap=10.0),
        ]
        for formula in group.get("formulas") or []:
            val = _series_at(formula.get("values"), idx)
            color = formula.get("color") or self._c("accent")
            col = color if val is not None else self._c("muted")
            tokens.append({
                "runs": [
                    self._run(formula.get("name") or "值", "mono10b", col),
                    self._run(" ", "mono10", col),
                    self._run(self._fmt_price(val) if val is not None else "—", "mono11", col),
                ],
                "gap": 12.0,
            })
        return tokens

    def _custom_osc_header_tokens(self, idx: int) -> List[Dict[str, Any]]:
        """自定义 oscillator 副图 header：``自定义指标 · 名称(公式 值…)``；随 hover idx 更新。"""
        tokens: List[Dict[str, Any]] = []
        groups = self._custom_oscillators
        if not groups:
            return tokens
        tokens.append(self._text_token("自定义指标", "mono10b", "accent", gap=5.0))
        for gi, group in enumerate(groups):
            prefix = "· " if gi == 0 else "  ·  "
            runs: List[Dict[str, Any]] = [
                self._run("%s%s(" % (prefix, group.get("name") or "自定义指标"), "ui10b", "chart_text")
            ]
            for fi, formula in enumerate(group.get("formulas") or []):
                val = _series_at(formula.get("values"), idx)
                color = formula.get("color") or self._c("accent")
                col = color if val is not None else self._c("muted")
                try:
                    dec = int(formula.get("decimals", 2))
                except (TypeError, ValueError):
                    dec = 2
                txt = _fmt_num(val, dec) if val is not None else "—"
                if fi:
                    runs.append(self._run("  ", "mono10", self._c("muted")))
                runs.append(self._run(formula.get("name") or "值", "mono10", col))
                runs.append(self._run(" ", "mono10", col))
                runs.append(self._run(txt, "mono10b", col))
            runs.append(self._run(")", "ui10b", "chart_text"))
            tokens.append({"runs": runs, "gap": 10.0})
        return tokens

    def _kline_badge(self) -> Tuple[str, str]:
        m = self._kline_meta or {}
        if not self._klines and not m:
            return "等待行情", "neutral"
        return _data_status(m, self._mode, self._timeframe)

    def _emit_data(self, kind: str) -> None:
        try:
            payload = self._data_payload(kind)
            self.dataUpdated.emit(payload)
        except Exception:
            pass

    def _data_payload(self, kind: str) -> Dict[str, Any]:
        if kind == "kline":
            m = self._kline_meta or {}
            return {
                "symbol": self._symbol,
                "timeframe": self._timeframe,
                "count": len(self._klines),
                "kind": "kline",
                "mode": self._mode,
                "simulated": bool(m.get("simulated")),
                "source": m.get("source"),
                "limit": m.get("limit"),
                "offline": bool(m.get("offline")),
                "stale": bool(m.get("stale")),
                "cache_age_ms": m.get("cache_age_ms"),
                "last_ok_ms": m.get("last_ok_ms"),
                "status": _data_status(m, self._mode, self._timeframe)[0],
            }
        d = self._depth_data or {}
        bids = d.get("bids") or []
        asks = d.get("asks") or []
        return {
            "symbol": self._symbol,
            "timeframe": self._timeframe,
            "count": len(bids) + len(asks),
            "kind": "depth",
            "mode": self._mode,
            "simulated": bool(d.get("simulated")),
            "source_label": d.get("source_label"),
            "last_price": d.get("last_price"),
            "spread": d.get("spread"),
            "spread_pct": d.get("spread_pct"),
            "updated_ms": d.get("ts"),
            "levels": {"bids": len(bids), "asks": len(asks)},
        }

    def _emit_error(self, kind: str, message: str) -> None:
        text = str(message or "").strip() or "数据加载失败"
        now = time.monotonic()
        prev_msg, prev_at = self._last_err_emit.get(kind, ("", 0.0))
        if text == prev_msg and (now - prev_at) < 4.0:
            return
        self._last_err_emit[kind] = (text, now)
        try:
            self.errorOccurred.emit(text)
        except Exception:
            pass

    def _emit_crosshair(self, payload: Dict[str, Any]) -> None:
        try:
            self.crosshairChanged.emit(payload)
        except Exception:
            pass

    # ------------------------------------------------------------------ 定时器计划 / 动画
    def _apply_timer_plan(self) -> None:
        if self._stopped or not self._symbol:
            self._kline_timer.stop()
            self._depth_timer.stop()
            self._overlay_timer.stop()
            return
        if self._mode != "live":
            self._kline_timer.stop()
            self._depth_timer.stop()
            self._overlay_timer.stop()
            return
        if self._depth_mode:
            self._kline_timer.stop()
            self._arm_timer(self._depth_timer, self._depth_interval_ms())
            self._overlay_timer.stop()
        else:
            self._depth_timer.stop()
            self._arm_timer(self._kline_timer, self._kline_interval_ms())
            if any(item.enabled for item in self._overlay_specs) and not self._replay_active:
                self._arm_timer(self._overlay_timer, 2000)
            else:
                self._overlay_timer.stop()

    @staticmethod
    def _arm_timer(timer: QTimer, interval_ms: int) -> None:
        if timer.interval() != interval_ms:
            timer.setInterval(interval_ms)
        if not timer.isActive():
            timer.start()

    def _kick_anim(self) -> None:
        if self._stopped:
            return
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def _on_anim_tick(self) -> None:
        now = time.monotonic()
        need = False
        if self._hud_text:
            if now < self._hud_until:
                need = True
            else:
                self._hud_text = ""
        if now < self._depth_flash_until:
            need = True
        if self._depth_mode:
            if self._depth_busy and (self._depth_data is None or not (self._depth_data.get("bids") or self._depth_data.get("asks"))):
                need = True
        else:
            if self._kline_busy and not self._klines:
                need = True
        self.update()
        if not need:
            self._anim_timer.stop()

    def _show_hud(self, text: str, seconds: float = 1.15) -> None:
        self._hud_text = str(text)
        self._hud_until = time.monotonic() + max(0.25, float(seconds))
        self._kick_anim()

    # ------------------------------------------------------------------ 布局 / 几何
    def _axis_w_kline(self) -> float:
        last = self._klines[-1]["close"] if self._klines else 68250.0
        sample = _fmt_num(last if last > 0 else 68250.0, self._price_prec)
        w = self._fm["mono10b"].horizontalAdvance(sample) + 18.0
        return float(_clamp(w, 68.0, 104.0))

    def _kline_legend_plan(self, width: float) -> List[str]:
        chart = self._chart_cfg()
        has_ma = bool(chart.get("show_ma", True)) and bool(self._ma_periods())
        has_ema = bool(chart.get("show_ema", False)) and bool(self._ema_periods())
        has_boll = bool(chart.get("show_boll", False))
        if width >= 720.0:
            plan = ["meta_ohlc", "change_ma"]
            if has_ema or has_boll:
                plan.append("ema_boll")
        elif width >= 560.0:
            plan = ["meta_change", "ohlc_stats"]
            if has_ma or has_ema:
                plan.append("ma_ema")
            if has_boll:
                plan.append("boll")
        else:
            plan = ["meta", "ohlc", "change_stats"]
            if has_ma or has_ema or has_boll:
                plan.append("ma_ema_boll")
        # v4：每条已启用 overlay 自定义指标占一行「自定义指标」数值行（始终在最后）
        n_custom_overlay = len(self._custom_overlays)
        if n_custom_overlay:
            plan = plan + ["custom_overlay"] * n_custom_overlay
        n_symbol_overlays = sum(1 for item in self._overlay_specs if item.enabled)
        if n_symbol_overlays:
            plan = plan + ["symbol_overlay"] * n_symbol_overlays
        return plan

    def _pane_heights(
        self, total_h: float, show_vol: bool, show_sub: bool, vol_ratio: float,
        compact: bool = False, show_osc: bool = False,
    ) -> Tuple[float, float, float, float, float]:
        """价格区优先的竖向分配：返回 (price_h, vol_h, sub_h, osc_h, gap)。

        osc_h 仅在有启用的 自定义指标 oscillator 时 >0；没有自定义指标时数值与 v3 完全一致。
        """
        if total_h <= 0:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        if compact:
            # 短窗口（1536×864 + dock 330 实测图表高约 405px）：压缩副图/成交量，让价格区 ≥260px。
            gap = 4.0
            if show_osc:
                # 短窗口 + 自定义副图：进一步压缩内置副图/成交量，保住价格区与 38px 自定义 pane。
                sub_h = _clamp(total_h * 0.10, 34.0, 44.0) if show_sub else 0.0
                vol_h = _clamp(total_h * 0.065, 20.0, 32.0) if show_vol else 0.0
                osc_h = _clamp(total_h * 0.11, 38.0, 42.0)
            else:
                sub_h = _clamp(total_h * 0.125, 44.0, 52.0) if show_sub else 0.0
                vol_h = _clamp(total_h * 0.085, 24.0, 40.0) if show_vol else 0.0
                osc_h = 0.0
            gaps = (gap if show_vol else 0.0) + (gap if show_sub else 0.0) + (gap if show_osc else 0.0)
            price_h = total_h - gaps - vol_h - sub_h - osc_h
            min_price = max(32.0, min(80.0, total_h * 0.45))
            if price_h < min_price:
                need = min_price - price_h
                take = min(need, max(0.0, sub_h - 30.0))
                sub_h -= take
                need -= take
                take = min(need, max(0.0, vol_h - 18.0))
                vol_h -= take
                need -= take
                take = min(need, max(0.0, osc_h - 34.0))
                osc_h -= take
                price_h = total_h - gaps - vol_h - sub_h - osc_h
            return max(1.0, price_h), vol_h, sub_h, osc_h, gap
        gap = 6.0 if total_h >= 220.0 else 5.0
        vol_h = max(28.0, total_h * vol_ratio) if show_vol else 0.0
        sub_h = _clamp(total_h * 0.14, 56.0, 88.0) if show_sub else 0.0
        osc_h = _clamp(total_h * 0.08, 40.0, 46.0) if show_osc else 0.0
        if total_h < 200.0:
            if show_vol:
                vol_h = min(vol_h, 30.0)
            if show_sub:
                sub_h = min(sub_h, 48.0)
            if show_osc:
                osc_h = min(osc_h, 40.0)
        elif total_h < 260.0 and show_sub:
            sub_h = min(sub_h, 58.0)
            if show_osc:
                osc_h = min(osc_h, 42.0)
        gaps = (gap if show_vol else 0.0) + (gap if show_sub else 0.0) + (gap if show_osc else 0.0)
        if show_osc and show_vol and total_h >= 420.0:
            # 有自定义副图时成交量略收（1000×620：120.6→98.6），把高度让给价格区。
            vol_h = min(vol_h, max(28.0, total_h * 0.18))
        # 小窗口优先保证价格区（必要时压缩副图/成交量），避免 400×240 价格区只剩一条缝。
        min_price = max(56.0, min(72.0, total_h * 0.40))
        price_h = total_h - gaps - vol_h - sub_h - osc_h
        if price_h < min_price:
            need = min_price - price_h
            take = min(need, max(0.0, sub_h - 34.0))
            sub_h -= take
            need -= take
            take = min(need, max(0.0, vol_h - 20.0))
            vol_h -= take
            need -= take
            take = min(need, max(0.0, sub_h - 22.0))
            sub_h -= take
            need -= take
            take = min(need, max(0.0, osc_h - 36.0))
            osc_h -= take
            price_h = total_h - gaps - vol_h - sub_h - osc_h
        return max(1.0, price_h), vol_h, sub_h, osc_h, gap

    def _header_collapsed(self) -> bool:
        return bool(self._chart_cfg().get("header_collapsed", False))

    def _collapsed_header_rect(self, layout: Optional[Dict[str, Any]] = None) -> QRectF:
        """标的名右侧的同高圆角方形开关。"""
        W = float(layout.get("W", self.width())) if layout else float(self.width())
        left = float(layout.get("left", 10.0)) if layout else 10.0
        top = float(layout.get("legend_top", 2.0)) if layout else 2.0
        fm = self._fm["symbol"]
        side = float(fm.height())
        text_w = float(fm.horizontalAdvance(self._display_symbol() or "未选择"))
        x = min(max(left + text_w + 6.0, left), max(left, W - side - 4.0))
        return QRectF(x, top, side, side)

    def _toggle_header_collapsed(self) -> None:
        cfg = self._chart_cfg()
        cfg["header_collapsed"] = not self._header_collapsed()
        patch = {"header_collapsed": cfg["header_collapsed"]}
        bridge = self._bridge
        if bridge is not None and callable(getattr(bridge, "update_ui", None)):
            try:
                bridge.update_ui({"chart": patch})
            except Exception as exc:
                self._show_hud("图表头部状态保存失败：%s" % (str(exc) or "未知错误"), 2.0)
        self._base_cache_key = None
        self.update()

    def _paint_collapsed_header(self, painter: QPainter, layout: Dict[str, Any]) -> None:
        """只绘制无背景色标的名与右侧折叠开关。"""
        x0 = float(layout.get("left", 10.0))
        y0 = float(layout.get("legend_top", 2.0))
        fm = self._fm["symbol"]
        text_h = float(fm.height())
        painter.save()
        painter.setFont(self._fonts["symbol"])
        painter.setPen(QColor("#111111"))
        painter.drawText(
            QRectF(x0, y0, max(1.0, float(fm.horizontalAdvance(self._display_symbol() or "未选择")) + 2.0), text_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._display_symbol() or "未选择",
        )
        rect = self._collapsed_header_rect(layout)
        painter.setPen(QPen(QColor("#6B7280"), 1.0))
        painter.setBrush(QColor("#F3F4F6"))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        cx, cy = rect.center().x(), rect.center().y()
        painter.setPen(QPen(QColor("#111111"), 1.4))
        if self._header_collapsed():
            painter.drawLine(QPointF(cx - 2.5, cy), QPointF(cx + 2.5, cy))
        else:
            painter.drawLine(QPointF(cx, cy - 2.5), QPointF(cx, cy + 2.5))
            painter.drawLine(QPointF(cx - 2.5, cy), QPointF(cx + 2.5, cy))
        painter.restore()

    def _drawing_toolbar_expand_rect(self, layout: Optional[Dict[str, Any]] = None) -> QRectF:
        W = float(layout.get("W", self.width())) if layout else float(self.width())
        left = float(layout.get("left", 10.0)) if layout else 10.0
        top = float(layout.get("legend_top", 2.0)) if layout else 2.0
        side = max(16.0, float(self._fm["symbol"].height()))
        y = top + float(self._fm["symbol"].height()) + 2.0
        return QRectF(left, y, side, side)

    def _paint_drawing_toolbar_expand(self, painter: QPainter, layout: Dict[str, Any]) -> None:
        if not self._drawing_toolbar_collapsed:
            return
        rect = self._drawing_toolbar_expand_rect(layout)
        painter.save()
        painter.setPen(QPen(QColor("#6B7280"), 1.0))
        painter.setBrush(QColor("#F3F4F6"))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        cx, cy = rect.center().x(), rect.center().y()
        painter.setPen(QPen(QColor("#111111"), 1.4))
        painter.drawLine(QPointF(cx - 2.5, cy), QPointF(cx + 2.5, cy))
        painter.drawLine(QPointF(cx + 2.5, cy), QPointF(cx, cy - 2.5))
        painter.drawLine(QPointF(cx + 2.5, cy), QPointF(cx, cy + 2.5))
        painter.restore()

    def _kline_layout(self) -> Dict[str, Any]:
        W = max(1, int(self.width()))
        H = max(1, int(self.height()))
        chart = self._chart_cfg()
        # v5.2：回放控制条移到标的物数据右侧的头部区域；预留右侧列，不复用底部浮层，
        # 不再遮挡主图 / 成交量 / 副图。窗口过窄时改为图例下方独占一行（仍不覆盖图表）。
        replay_mode = False
        ov_w = ov_h = 0.0
        ov = getattr(self, "_replay_overlay", None)
        if self._replay_active and ov is not None:
            try:
                ov.adjustSize()
                ov_w = float(ov.width())
                ov_h = float(ov.height())
                replay_mode = ov_w > 0.0 and ov_h > 0.0
            except Exception:
                replay_mode = False
        reserve_replay = bool(replay_mode and W >= 720 and ov_w <= float(W) * 0.52)
        # v5.2：Pine 顶部表格（SMC Dashboard 等）从主图右上角移到头部预留区，避免遮挡 K 线/标注/右轴；
        # 与回放条共用右侧预留列（回放条在上、表格在下）；窄图回放条放到表格下方。
        table_metrics: List[Dict[str, Any]] = []
        if self._custom_pine_drawings:
            try:
                from .pine_drawings import pine_table_metrics
                table_metrics = pine_table_metrics(self._custom_pine_drawings, self._ui)
            except Exception:
                table_metrics = []
        top_table_idx = [i for i, m in enumerate(table_metrics) if str(m.get("position") or "").startswith("top_right")]
        _pine_btn_w = 96.0
        _pine_btn_gap = 6.0
        tr_w = (max(float(table_metrics[i]["width"]) for i in top_table_idx) + 12.0 + _pine_btn_w + _pine_btn_gap) if top_table_idx else 0.0
        tr_h = (sum(float(table_metrics[i]["height"]) + 4.0 for i in top_table_idx) - 4.0) if top_table_idx else 0.0
        replay_rw = (ov_w + 16.0) if reserve_replay else 0.0
        reserve_w = max(replay_rw, tr_w) if (replay_rw > 0.0 or tr_w > 0.0) else 0.0
        legend_w = max(220.0, float(W) - reserve_w)
        header_collapsed = self._header_collapsed()
        plan = self._kline_legend_plan(float(legend_w)) if self._klines and not header_collapsed else ["meta"]
        compact = H < 520
        row_h = 17.0 if compact else 18.0
        legend_top = 2.0 if compact else 4.0
        if header_collapsed:
            row_h = max(16.0, float(self._fm["symbol"].height()))
            legend_top = 2.0
        legend_bottom = legend_top + len(plan) * row_h + (2.0 if compact else 4.0)
        if self._drawing_toolbar_collapsed:
            legend_bottom += max(16.0, float(self._fm["symbol"].height())) + 4.0
        header_bottom = legend_bottom
        legend_bottom_draw = legend_bottom
        legend_right = float(W) - 10.0
        replay_rect: Optional[QRectF] = None
        table_placements: List[Optional[QRectF]] = [None] * len(table_metrics)
        table_buttons: List[Dict[str, Any]] = []
        table_y = legend_top + 1.0
        if replay_mode and reserve_replay:
            ry = legend_top + max(0.0, (legend_bottom - legend_top - ov_h) / 2.0)
            replay_rect = QRectF(float(W) - ov_w - 10.0, ry, ov_w, ov_h)
            header_bottom = max(header_bottom, replay_rect.bottom() + 4.0)
            table_y = max(table_y, replay_rect.bottom() + 4.0)
        if top_table_idx:
            ty = table_y
            for i in top_table_idx:
                m = table_metrics[i]
                w_i, h_i = float(m["width"]), float(m["height"])
                x_i = float(W) - w_i - 8.0
                if x_i < 140.0:
                    continue  # 极窄：退回主图内旧位置
                table_placements[i] = QRectF(x_i, ty, w_i, h_i)
                ty += h_i + 4.0
            if any(p is not None for p in table_placements):
                header_bottom = max(header_bottom, ty - 4.0 + 3.0)
                _seen_btn_di: set = set()
                for i, pl in enumerate(table_placements):
                    if pl is None:
                        continue
                    mt_i = table_metrics[i]
                    di = int(mt_i.get("drawing_index", -1))
                    if di in _seen_btn_di:
                        continue
                    _seen_btn_di.add(di)
                    bx_i = float(pl.x()) - _pine_btn_gap - _pine_btn_w
                    if bx_i < 120.0:
                        continue
                    table_buttons.append({
                        "rect": QRectF(bx_i, float(pl.y()), _pine_btn_w, min(26.0, float(pl.height()))),
                        "spec_index": int(mt_i.get("spec_index", -1)),
                        "drawing_index": di,
                        "name": str(mt_i.get("name") or "Pine 指标"),
                    })
        if replay_mode and not reserve_replay:
            # 窄图：若有顶部表格，回放条放到表格下方；否则仍在图例下方独占一行
            ry = max(legend_bottom + 2.0, (table_y + tr_h + 5.0) if top_table_idx else (legend_bottom + 2.0))
            replay_rect = QRectF(max(4.0, float(W) - ov_w - 10.0), ry, ov_w, ov_h)
            header_bottom = max(header_bottom, ry + ov_h + 4.0)
        if reserve_w > 0.0:
            legend_right = max(120.0, float(W) - reserve_w - 8.0)
            header_bottom = max(header_bottom, legend_bottom)
        if any(p is not None for p in table_placements) or (replay_mode and reserve_replay):
            legend_bottom_draw = header_bottom
        top = header_bottom + (3.0 if compact else 4.0)
        axis_w = self._axis_w_kline()
        overlay_axis_w = 0.0
        if self._has_independent_overlays():
            overlay_axis_w = 58.0 if W >= 520.0 else 46.0
            axis_w += overlay_axis_w
        left = 10.0
        right = max(left + 40.0, float(W) - axis_w)
        # v5.2：回放时在日期轴上方增加可拖动进度条（独立时间轴带，不遮 K 线/时间刻度）
        replay_bar_h = 20.0 if self._replay_active else 0.0
        time_h = (22.0 if compact else 24.0) + replay_bar_h
        plot_bottom = float(H) - time_h
        if plot_bottom - top < 40.0:
            plot_bottom = max(top + 40.0, float(H) - 12.0)
        replay_scrub_rect: Optional[QRectF] = None
        if self._replay_active and replay_bar_h > 0.0:
            replay_scrub_rect = QRectF(left, plot_bottom, max(20.0, right - left), replay_bar_h)
        volume_overlay = bool(chart.get("show_volume", True) and chart.get("volume_overlay", False))
        show_vol = bool(chart.get("show_volume", True)) and not volume_overlay
        total_h = plot_bottom - top
        sub_kind = self._sub_indicator()
        show_sub = sub_kind != "none" and total_h >= 80.0
        show_osc = bool(self._custom_oscillators) and total_h >= 80.0
        if compact and H < 300 and show_osc:
            # 极小窗口（400×240 等）有 自定义指标副图时让出内置副图，避免价格区只剩几像素；
            # 正常/主窗尺寸（≥300px 高）仍保持「内置副图 + 自定义副图」同时显示。
            show_sub = False
        vol_ratio = _clamp(_to_float(chart.get("volume_height_ratio"), 0.18) or 0.18, 0.10, 0.40)
        price_h, vol_h, sub_h, osc_h, gap = self._pane_heights(
            total_h, show_vol, show_sub, vol_ratio, compact=compact, show_osc=show_osc
        )
        if vol_h <= 0.0:
            show_vol = False
        if sub_h <= 0.0:
            show_sub = False
        if osc_h <= 0.0:
            show_osc = False
        vol_rect: Optional[QRectF] = None
        sub_rect: Optional[QRectF] = None
        osc_rect: Optional[QRectF] = None
        cursor = plot_bottom
        if show_osc:
            osc_rect = QRectF(left, plot_bottom - osc_h, right - left, osc_h)
            cursor = osc_rect.top() - gap
        if show_sub:
            sub_rect = QRectF(left, cursor - sub_h, right - left, sub_h)
            cursor = sub_rect.top() - gap
        if show_vol:
            vol_rect = QRectF(left, cursor - vol_h, right - left, vol_h)
            cursor = vol_rect.top() - gap
        price_bottom = cursor if (show_osc or show_sub or show_vol) else plot_bottom
        price_rect = QRectF(left, top, right - left, max(4.0, price_bottom - top))
        if not show_sub:
            sub_kind = ""
        return {
            "W": W,
            "H": H,
            "left": left,
            "right": right,
            "top": top,
            "plot_bottom": plot_bottom,
            "axis_w": axis_w,
            "overlay_axis_w": overlay_axis_w,
            "time_h": time_h,
            "replay_bar_h": replay_bar_h,
            "replay_scrub_rect": replay_scrub_rect,
            "legend_top": legend_top,
            "row_h": row_h,
            "legend_bottom": legend_bottom_draw,
            "legend_w": legend_w,
            "legend_right": legend_right,
            "header_bottom": header_bottom,
            "header_collapsed": header_collapsed,
            "header_toggle_rect": self._collapsed_header_rect({"W": W, "left": left, "legend_top": legend_top}),
            "drawing_toolbar_expand_rect": self._drawing_toolbar_expand_rect({"W": W, "left": left, "legend_top": legend_top}),
            "replay_rect": replay_rect,
            "replay_reserved": reserve_w,
            "pine_table_placements": table_placements,
            "pine_table_buttons": table_buttons,
            "price_rect": price_rect,
            "vol_rect": vol_rect,
            "sub_rect": sub_rect,
            "sub_kind": sub_kind,
            "show_sub": sub_rect is not None,
            "osc_rect": osc_rect,
            "show_osc": osc_rect is not None,
            "show_volume": vol_rect is not None,
            "volume_overlay": volume_overlay,
            "pane_gap": gap,
            "compact": compact,
            "plan": plan,
        }

    def _max_right_offset(self, plot_w: float, n: int, spacing: float) -> float:
        if n <= 0 or spacing <= 0 or plot_w <= 0:
            return 0.0
        slots = float(plot_w) / float(spacing)
        return max(0.0, (float(n) - 1.0) + self._right_padding() - slots)

    def _min_right_offset(self, plot_w: float, n: int, spacing: float) -> float:
        """允许的负偏移下限：滚轮缩放以鼠标为锚点时，需要短暂在最新 bar 右侧留出额外空白。

        仍至少保留最后 3 根（数据不足时全部）在视窗内，因此不会滚出数据范围；
        拖拽不会主动把偏移推到这个下限（默认从 0 开始，向左拖回最新即停）。
        """
        if n <= 0 or spacing <= 0 or plot_w <= 0:
            return 0.0
        slots = float(plot_w) / float(spacing)
        min_visible = min(3, int(n))
        return min(0.0, self._right_padding() + float(min_visible) - 1.0 - slots)

    def _default_bar_spacing(self) -> float:
        v = _to_float(self._chart_cfg().get("bar_spacing"), 10.5)
        return _clamp(v if v is not None else 10.5, *self._spacing_bounds())

    def _compute_locked_range(self) -> Optional[Tuple[float, float]]:
        """locked 模式基准：按默认视图（right_offset=0、默认 spacing、当前宽度）可见窗口 ±8% padding。"""
        n = len(self._klines)
        if n <= 0:
            return None
        spacing = self._default_bar_spacing()
        try:
            pw = float(self._kline_layout()["price_rect"].width())
        except Exception:
            pw = max(1.0, float(self.width()) - 78.0)
        right_edge = (n - 1) + self._right_padding()
        left_idx = right_edge - pw / max(0.05, spacing)
        i0 = max(0, int(math.floor(left_idx)))
        i1 = min(n - 1, int(math.ceil(right_edge)))
        if i0 > i1:
            i0 = i1 = max(0, min(n - 1, int(round(right_edge))))
        window = self._klines[i0:i1 + 1] or self._klines
        lo = min(b["low"] for b in window)
        hi = max(b["high"] for b in window)
        span = hi - lo
        pad_px = span * 0.08 if span > 0 and math.isfinite(span) else max(abs(hi) * 0.002, 1e-9)
        return (lo - pad_px, hi + pad_px)

    def _get_locked_range(self) -> Optional[Tuple[float, float]]:
        """取 locked 基准（首次/新数据 key 时计算）。

        只有**锁定之后新增/仍在形成**的 bar（time >= 上次已见的最后一根时间）的 high/low
        超出范围时才扩展；锁定前已有的旧 bar（哪怕 60k 这种远离区间）绝不触发扩展——
        平移到旧区时它们被裁剪，这是锁定的代价。reset / 切 symbol·tf·mode / 切回 locked
        会清空 seen 并按默认可见窗口重新锁定。
        """
        n = len(self._klines)
        if n <= 0:
            return None
        key = self._klines_key
        if self._locked_range is None or self._locked_range_key != key:
            self._locked_range = self._compute_locked_range()
            self._locked_range_key = key
            self._locked_seen_ts = int(self._klines[-1]["time"])
            return self._locked_range
        rng = self._locked_range
        if rng is None:
            return None
        base_lo, base_hi = rng
        seen_ts = self._locked_seen_ts
        if seen_ts is None:
            seen_ts = int(self._klines[-1]["time"])
        # 只看锁定后新到达的 bar + 当时最后一根（可能仍在形成并刷新 high/low）；
        # 更早的历史 bar 不参与，避免初始锁定区间被旧数据吞成 all-range。
        # v5.2.1 性能：用 bisect 在已排序 _bar_times 上定位 seen_ts，只扫尾部新增 bar；
        # 246k 全历史下旧的全量列表推导 ~44ms/次 → O(log n) 定位 + 尾部切片（通常 1–2 根）。
        times = self._bar_times
        if len(times) != n:
            times = [int(b["time"]) for b in self._klines]
        try:
            pos = bisect_left(times, int(seen_ts))
        except Exception:
            pos = 0
        newbars = self._klines[pos:] if pos < n else []
        if newbars:
            nlo = min(b["low"] for b in newbars)
            nhi = max(b["high"] for b in newbars)
            if nlo < base_lo or nhi > base_hi:
                span = max(nhi, base_hi) - min(nlo, base_lo)
                pad = span * 0.08 if span > 0 and math.isfinite(span) else 0.0
                if nlo < base_lo:
                    base_lo = nlo - pad
                if nhi > base_hi:
                    base_hi = nhi + pad
                self._locked_range = (base_lo, base_hi)
        self._locked_seen_ts = int(self._klines[-1]["time"])
        return self._locked_range

    def _clamp_view(self) -> None:
        self._spacing = _clamp(self._spacing, *self._spacing_bounds())
        self._candle_ratio = _clamp(self._candle_ratio, *self._ratio_bounds())
        self._price_zoom = _clamp(self._price_zoom, *self._price_zoom_bounds())
        lim = 3.0 * max(1.0, float(self.height()))
        self._price_shift_px = _clamp(self._price_shift_px, -lim, lim)
        total = _clamp(self._price_shift_px + self._price_anchor_px, -lim, lim)
        self._price_anchor_px = total - self._price_shift_px
        if self._klines:
            pw = self._kline_layout()["price_rect"].width()
            n = len(self._klines)
            max_off = self._max_right_offset(pw, n, self._spacing)
            min_off = self._min_right_offset(pw, n, self._spacing)
            self._right_offset = _clamp(self._right_offset, min_off, max_off)
        else:
            self._right_offset = 0.0

    def _kline_view(self, layout: Dict[str, Any]) -> Dict[str, Any]:
        """由连续视图参数推导坐标映射与可见范围；所有绘制/交互共用同一套映射。"""
        n = len(self._klines)
        pr: QRectF = layout["price_rect"]
        left = layout["left"]
        right = layout["right"]
        spacing = max(0.05, float(self._spacing))
        pad = self._right_padding()
        plot_w = pr.width()
        max_off = self._max_right_offset(plot_w, n, spacing)
        min_off = self._min_right_offset(plot_w, n, spacing)
        ro = _clamp(self._right_offset, min_off, max_off)
        self._right_offset = ro
        right_edge = (n - 1) + pad - ro
        left_idx = right_edge - plot_w / spacing
        i0 = max(0, int(math.floor(left_idx)))
        i1 = min(n - 1, int(math.ceil(right_edge)))
        if i0 > i1:
            i0 = i1 = max(0, min(n - 1, int(round(right_edge))))
        range_mode = self._price_range_mode()
        if self._replay_active:
            # 倒放：价格基准按当前回放窗口自适应（visible 语义），保证旧段 K 线可读；
            # 退出时恢复原 locked/all/visible 与保存的锁定区间。
            range_mode = "visible"
        if range_mode == "locked":
            # 默认：锁初始可见窗口区间（平移/时间缩放/实体宽度/副图参数不重算；新数据只扩展）。
            rng = self._get_locked_range()
            if rng is not None:
                base_lo, base_hi = rng
            else:
                base_lo, base_hi = 0.0, 1.0
        elif range_mode == "visible":
            window = self._klines[i0:i1 + 1] or [self._klines[-1]]
            lo = min(b["low"] for b in window)
            hi = max(b["high"] for b in window)
            span = hi - lo
            pad_px = span * 0.08 if span > 0 and math.isfinite(span) else max(abs(hi) * 0.002, 1e-9)
            base_lo = lo - pad_px
            base_hi = hi + pad_px
        else:
            # all：固定用全部已加载 K 线的 low/high + 8% padding 作为价格基准。
            lo = min(b["low"] for b in self._klines)
            hi = max(b["high"] for b in self._klines)
            span = hi - lo
            pad_px = span * 0.08 if span > 0 and math.isfinite(span) else max(abs(hi) * 0.002, 1e-9)
            base_lo = lo - pad_px
            base_hi = hi + pad_px
        if base_hi <= base_lo:
            base_hi = base_lo + max(abs(base_lo) * 0.001, 1e-9)
        # 基准自动适配缩放 × 价格轴滚轮给出的连续高度比例；所有价格↔像素映射共用它。
        base_scale = pr.height() / (base_hi - base_lo)
        scale = base_scale * float(self._price_zoom)
        shift = float(self._price_shift_px) + float(self._price_anchor_px)

        def x_of_index(i: float) -> float:
            return right - (right_edge - i) * spacing

        def idx_at_x(x: float) -> float:
            return right_edge - (right - x) / spacing

        def y_of(price: float) -> float:
            return pr.top() + (base_hi - price) * scale + shift

        def price_of(y: float) -> float:
            return base_hi - (y - pr.top() - shift) / scale

        return {
            "n": n,
            "spacing": spacing,
            "ratio": float(self._candle_ratio),
            "price_rect": pr,
            "vol_rect": layout.get("vol_rect"),
            "right_edge": right_edge,
            "left_idx": left_idx,
            "i0": i0,
            "i1": i1,
            "base_lo": base_lo,
            "base_hi": base_hi,
            "range_mode": range_mode,
            "price_zoom": float(self._price_zoom),
            "base_scale": base_scale,
            "scale": scale,
            "shift": shift,
            "x_of_index": x_of_index,
            "idx_at_x": idx_at_x,
            "y_of": y_of,
            "price_of": price_of,
        }

    def _kline_state(self) -> Optional[str]:
        if not self._symbol:
            return "no_symbol"
        if self._klines:
            return None
        if self._kline_error:
            return "error"
        if self._kline_busy:
            return "loading"
        if self._kline_loaded:
            return "empty"
        return "loading"

    def _hover_from_pos(
        self, view: Optional[Dict[str, Any]], layout: Dict[str, Any], pos: Optional[QPointF]
    ) -> Optional[Dict[str, Any]]:
        if view is None or pos is None:
            return None
        left = layout["left"]
        right = layout["right"]
        top = layout["top"]
        bottom = layout["plot_bottom"]
        if pos.x() < left - 0.5 or pos.x() > right + 0.5:
            return None
        if pos.y() < top - 0.5 or pos.y() > bottom + 0.5:
            return None
        n = view["n"]
        idx = int(round(_clamp(view["idx_at_x"](pos.x()), 0.0, float(n - 1))))
        idx = max(0, min(n - 1, idx))
        pr: QRectF = layout["price_rect"]
        in_price = pos.y() <= pr.bottom() + 0.5
        price = None
        if in_price:
            price = view["price_of"](_clamp(pos.y(), pr.top(), pr.bottom()))
        return {"index": idx, "in_price": in_price, "price": price, "x": pos.x(), "y": pos.y()}

    def _bar_index_for_time(self, ts: float) -> Optional[int]:
        times = self._bar_times
        if not times:
            return None
        t = _to_float(ts)
        if t is None:
            return None
        if t < 100_000_000_000:
            t *= 1000.0
        pos = bisect.bisect_left(times, t)
        candidates: List[int] = []
        if pos < len(times):
            candidates.append(pos)
        if pos > 0:
            candidates.append(pos - 1)
        if not candidates:
            return None
        best = min(candidates, key=lambda k: abs(times[k] - t))
        tol = max(1.0, self._tf_ms() * 0.75)
        if abs(times[best] - t) > tol:
            return None
        return int(best)

    # ------------------------------------------------------------------ 文本 token / 图例
    def _run(self, text: Any, font_key: str, color: Any) -> Dict[str, Any]:
        col = color if isinstance(color, QColor) else self._c(str(color))
        return {
            "text": str(text),
            "font": self._fonts[font_key],
            "fm": self._fm[font_key],
            "color": col,
        }

    def _text_token(self, text: Any, font_key: str, color: Any, gap: float = 8.0) -> Dict[str, Any]:
        return {"runs": [self._run(text, font_key, color)], "gap": gap}

    def _pair_token(
        self,
        label: str,
        value: str,
        value_font: str = "mono11",
        value_color: Any = "chart_text",
        label_font: str = "ui10",
        label_color: Any = "muted",
        gap: float = 10.0,
        inner: float = 3.0,
    ) -> Dict[str, Any]:
        return {
            "runs": [self._run(label, label_font, label_color), self._run(value, value_font, value_color)],
            "gap": gap,
            "inner": inner,
        }

    def _pill_token(
        self,
        text: Any,
        font_key: str = "tf",
        bg_key: str = "accent_soft",
        fg_key: str = "accent",
        gap: float = 7.0,
        pad_x: float = 6.0,
    ) -> Dict[str, Any]:
        return {
            "runs": [self._run(text, font_key, fg_key)],
            "gap": gap,
            "pill_bg": self._c(bg_key),
            "pill_border": None,
            "pad_x": pad_x,
        }

    def _badge_style(self, kind: str) -> Tuple[QColor, QColor, QColor]:
        if kind == "live":
            return self._c("up_soft"), self._c("up"), self._c("up", 80)
        if kind == "paper":
            return self._c("accent_soft"), self._c("accent"), self._c("accent", 80)
        if kind in ("backtest", "warn"):
            return self._c("warning", 30), self._c("warning"), self._c("warning", 90)
        return self._c("panel_alt"), self._c("text_secondary"), self._c("border_light")

    def _badge_token(self, text: Any, kind: str = "neutral", gap: float = 8.0) -> Dict[str, Any]:
        bg, fg, border = self._badge_style(kind)
        return {
            "runs": [self._run(text, "badge", fg)],
            "gap": gap,
            "pill_bg": bg,
            "pill_border": border,
            "pad_x": 6.0,
        }

    def _token_width(self, tok: Dict[str, Any]) -> float:
        w = 0.0
        for run in tok.get("runs") or []:
            w += float(run["fm"].horizontalAdvance(run["text"]))
        if tok.get("swatch") is not None:
            w += 21.0
        if tok.get("pill_bg") is not None:
            w += 2.0 * float(tok.get("pad_x", 6.0))
        w += float(tok.get("inner", 0.0))
        return w

    def _tokens_width(self, tokens: Sequence[Dict[str, Any]]) -> float:
        total = 0.0
        items = list(tokens or [])
        for i, tok in enumerate(items):
            total += self._token_width(tok)
            if i < len(items) - 1:
                total += float(tok.get("gap", 10.0))
        return total

    def _draw_tokens(
        self, painter: QPainter, tokens: Sequence[Dict[str, Any]], x: float, ycenter: float, max_x: float
    ) -> float:
        """在单行内依次绘制 token；放不下则整枚跳过（保证不裁切/不溢出）。"""
        cursor = float(x)
        for tok in tokens or []:
            w = self._token_width(tok)
            if cursor + w > max_x + 0.5:
                break
            tx = cursor
            sw = tok.get("swatch")
            if sw is not None:
                sw_pen = QPen(sw, 2.6)
                sw_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(sw_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(QPointF(cursor + 1.0, ycenter), QPointF(cursor + 15.0, ycenter))
                tx = cursor + 21.0
            bg = tok.get("pill_bg")
            if bg is not None:
                ph = 17.0
                rect = QRectF(cursor, ycenter - ph / 2.0, w, ph)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(rect, 3.0, 3.0)
                border = tok.get("pill_border")
                if border is not None:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(border, 1.0))
                    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 2.5, 2.5)
                tx = cursor + float(tok.get("pad_x", 6.0))
            for run in tok.get("runs") or []:
                tw = float(run["fm"].horizontalAdvance(run["text"]))
                painter.setFont(run["font"])
                painter.setPen(run["color"])
                painter.drawText(
                    QRectF(tx, ycenter - 9.0, tw + 2.0, 18.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    run["text"],
                )
                tx += tw
                inner = float(tok.get("inner", 0.0))
                if inner and run is not (tok.get("runs") or [])[-1]:
                    tx += inner
            cursor += w + float(tok.get("gap", 10.0))
        return cursor

    def _kline_legend_rows(self, width: float, hover_idx: Optional[int] = None) -> List[List[Dict[str, Any]]]:
        if not self._klines or not self._symbol:
            rows = [[
                self._text_token(self._display_symbol(), "symbol", "chart_text", gap=8.0),
                self._pill_token(self._timeframe, "tf", "accent_soft", "accent", gap=8.0),
            ]]
            if not self._symbol:
                badge = ("未选择", "neutral")
            else:
                state = self._kline_state()
                if state == "error":
                    badge = ("加载失败", "warn")
                elif state == "loading":
                    badge = ("加载中", "neutral")
                elif state == "empty":
                    badge = ("暂无数据", "neutral")
                else:
                    badge = ("等待行情", "neutral")
            rows[0].append(self._badge_token(badge[0], badge[1], gap=8.0))
            return rows
        chart = self._chart_cfg()
        n = len(self._klines)
        idx = int(_clamp(hover_idx if hover_idx is not None else n - 1, 0.0, float(n - 1)))
        bar = self._klines[idx]
        prev = self._klines[idx - 1]["close"] if idx > 0 else bar["open"]
        chg_abs = float(bar["close"]) - float(prev)
        chg = (chg_abs / prev * 100.0) if prev > 0 else 0.0
        amp = ((float(bar["high"]) - float(bar["low"])) / prev * 100.0) if prev > 0 else 0.0
        dir_color = "up" if bar["close"] >= bar["open"] else "down"
        chg_color = "up" if chg_abs >= 0 else "down"
        incomplete = self.is_bar_incomplete(idx)
        compact = width < 560.0
        plan = self._kline_legend_plan(width)
        meta: List[Dict[str, Any]] = [
            self._text_token(self._display_symbol(), "symbol", "chart_text", gap=7.0),
            self._pill_token(self._timeframe, "tf", "accent_soft", "accent", gap=7.0),
            self._badge_token(*self._kline_badge(), gap=8.0),
            self._text_token(
                _fmt_tick_time(bar["time"], self._is_daily()), "mono10",
                "chart_text" if hover_idx is not None else "text_secondary", gap=8.0,
            ),
        ]
        labels = ("O", "H", "L") if compact else ("开", "高", "低")
        vals = (bar["open"], bar["high"], bar["low"])
        ohlc = [
            self._pair_token(lbl, self._fmt_price(v), value_color=dir_color, gap=10.0)
            for lbl, v in zip(labels, vals)
        ]
        if not incomplete:
            # 未完成（正在形成）的最后一根 live K 线：完全不显示“收”字段，改由徽标提示。
            ohlc.append(
                self._pair_token(
                    "C" if compact else "收", self._fmt_price(bar["close"]), value_color=dir_color, gap=10.0
                )
            )
        inc_tok = self._badge_token("未完成 · 形成中", "warn", gap=8.0) if incomplete else None
        chg_tok = self._pair_token(
            "涨跌",
            "%s (%s)" % (_fmt_pct(chg, signed=True), _fmt_signed_num(chg_abs, self._price_prec)),
            value_font="mono11b",
            value_color=chg_color,
            gap=12.0,
        )
        amp_tok = self._pair_token(
            "振幅", _fmt_pct(amp), value_font="mono11", value_color="chart_text", gap=10.0
        )
        vol_tok = self._pair_token(
            "量" if compact else "成交量",
            _fmt_volume(bar["volume"]),
            value_font="mono11",
            value_color="text_secondary",
            gap=10.0,
        )
        ma_toks: List[Dict[str, Any]] = []
        if bool(chart.get("show_ma", True)):
            for i, p in enumerate(self._ma_periods()):
                color = self._ma_color(i)
                val = _series_at(self._ma.get(p), idx)
                ma_toks.append({
                    "runs": [
                        self._run("MA%d" % p, "mono10b", color),
                        self._run(" ", "mono10", color),
                        self._run(self._fmt_price(val) if val is not None else "—", "mono11", color),
                    ],
                    "gap": 12.0,
                })
        ema_toks: List[Dict[str, Any]] = []
        if bool(chart.get("show_ema", False)):
            for i, p in enumerate(self._ema_periods()):
                color = self._ema_color(i)
                val = _series_at(self._ema.get(p), idx)
                ema_toks.append({
                    "runs": [
                        self._run("EMA%d" % p, "mono10b", color),
                        self._run(" ", "mono10", color),
                        self._run(self._fmt_price(val) if val is not None else "—", "mono11", color),
                    ],
                    "gap": 12.0,
                })
        boll_toks: List[Dict[str, Any]] = []
        if bool(chart.get("show_boll", False)):
            bc = self._boll_color()
            boll = self._boll or {}
            bp = int(boll.get("period", self._boll_period()))
            bm = float(boll.get("mult", self._boll_mult()))
            boll_toks.append({"runs": [self._run("BOLL(%d,%g)" % (bp, bm), "mono10b", bc)], "gap": 6.0})
            for lbl, key in (("上", "upper"), ("中", "mid"), ("下", "lower")):
                val = _series_at(boll.get(key), idx)
                boll_toks.append(
                    self._pair_token(
                        lbl, self._fmt_price(val) if val is not None else "—",
                        value_font="mono11", value_color=bc, gap=8.0,
                    )
                )
        rows: List[List[Dict[str, Any]]] = []
        custom_oi = 0
        overlay_oi = 0
        for part in plan:
            if part == "meta":
                rows.append(meta)
            elif part == "meta_ohlc":
                rows.append(meta + ohlc + ([inc_tok] if inc_tok is not None else []))
            elif part == "change_ma":
                rows.append([chg_tok, amp_tok, vol_tok] + ma_toks)
            elif part == "ema_boll":
                rows.append(ema_toks + boll_toks)
            elif part == "meta_change":
                rows.append(meta + [chg_tok])
            elif part == "ohlc_stats":
                rows.append(ohlc + ([inc_tok] if inc_tok is not None else []) + [amp_tok, vol_tok])
            elif part == "ma_ema":
                rows.append(ma_toks + ema_toks)
            elif part == "boll":
                rows.append(boll_toks)
            elif part == "ohlc":
                rows.append(ohlc + ([inc_tok] if inc_tok is not None else []))
            elif part == "change_stats":
                rows.append([chg_tok, amp_tok, vol_tok])
            elif part == "ma_ema_boll":
                rows.append(ma_toks + ema_toks + boll_toks)
            elif part == "custom_overlay":
                rows.append(self._custom_overlay_legend_row(custom_oi, idx))
                custom_oi += 1
            elif part == "symbol_overlay":
                rows.append(self._symbol_overlay_legend_row(overlay_oi, idx))
                overlay_oi += 1
        rows = [r for r in rows if r]
        return rows or [meta]

    def _paint_legend_rows(self, painter: QPainter, layout: Dict[str, Any], rows: List[List[Dict[str, Any]]]) -> None:
        x0 = layout["left"]
        y0 = layout["legend_top"]
        rh = layout["row_h"]
        max_x = float(layout.get("legend_right", layout["W"] - 10.0))
        expand_shift = (max(16.0, float(self._fm["symbol"].height())) + 4.0) if self._drawing_toolbar_collapsed else 0.0
        painter.save()
        painter.setClipRect(QRectF(x0 - 1.0, y0 - 1.0, max(1.0, max_x - x0 + 2.0), len(rows) * rh + expand_shift + 4.0))
        for j, tokens in enumerate(rows):
            yc = y0 + j * rh + rh / 2.0 + (expand_shift if j > 0 else 0.0)
            self._draw_tokens(painter, tokens, x0, yc, max_x)
        painter.restore()
        painter.setPen(QPen(self._c("border_light"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(
            QPointF(x0, layout["legend_bottom"] - 1.0),
            QPointF(max_x, layout["legend_bottom"] - 1.0),
        )

    # ------------------------------------------------------------------ 时间刻度 / 价格刻度
    def _x_of_time(self, view: Dict[str, Any], layout: Dict[str, Any], ts: float) -> float:
        times = self._bar_times
        n = len(times)
        if n <= 0:
            return layout["right"]
        tf_ms = self._tf_ms()
        right = layout["right"]
        right_edge = view["right_edge"]
        spacing = view["spacing"]
        if ts <= times[0]:
            idx = (ts - times[0]) / tf_ms
            return right - (right_edge - idx) * spacing
        if ts >= times[-1]:
            idx = (n - 1) + (ts - times[-1]) / tf_ms
            return right - (right_edge - idx) * spacing
        j = bisect.bisect_right(times, ts) - 1
        j = max(0, min(n - 2, j))
        dt = times[j + 1] - times[j]
        frac = (ts - times[j]) / dt if dt > 0 else 0.0
        return right - (right_edge - (j + frac)) * spacing

    def _interval_ticks(self, t_l: float, t_r: float, step_ms: int) -> List[int]:
        out: List[int] = []
        step = int(step_ms)
        if step <= 0:
            return out
        if step < _DAY_MS:
            d = datetime.fromtimestamp(t_l / 1000.0).date()
            base = _local_midnight_ms(d)
            k0 = int(math.floor((t_l - step - base) / step))
            t = base + k0 * step
            guard = 0
            while t <= t_r + step and guard < 600:
                if t >= t_l - step:
                    out.append(int(t))
                t += step
                guard += 1
            return out
        days = max(1, int(round(step / _DAY_MS)))
        d0 = datetime.fromtimestamp(t_l / 1000.0).date() - timedelta(days=days + 2)
        o = d0.toordinal()
        if days % 7 == 0:
            o -= (o - 1) % 7
        else:
            o -= (o - 1) % days
        cur = date.fromordinal(max(1, o))
        end = datetime.fromtimestamp(t_r / 1000.0).date() + timedelta(days=days + 2)
        while cur <= end:
            ms = _local_midnight_ms(cur)
            if t_l - days * _DAY_MS <= ms <= t_r + days * _DAY_MS:
                out.append(ms)
            cur += timedelta(days=days)
        return out

    def _calendar_ticks(self, t_l: float, t_r: float, mult: int, unit: str) -> List[int]:
        out: List[int] = []
        if unit == "d":
            days = max(1, int(mult))
            d0 = datetime.fromtimestamp(t_l / 1000.0).date() - timedelta(days=days + 2)
            o = d0.toordinal()
            if days % 7 == 0:
                o -= (o - 1) % 7
            else:
                o -= (o - 1) % days
            cur = date.fromordinal(max(1, o))
            end = datetime.fromtimestamp(t_r / 1000.0).date() + timedelta(days=days + 2)
            while cur <= end:
                ms = _local_midnight_ms(cur)
                if t_l - days * _DAY_MS <= ms <= t_r + days * _DAY_MS:
                    out.append(ms)
                cur += timedelta(days=days)
            return out
        step_months = max(1, int(mult))
        dt0 = datetime.fromtimestamp(t_l / 1000.0)
        cur = _add_months(date(dt0.year, dt0.month, 1), -step_months * 2)
        end = datetime.fromtimestamp(t_r / 1000.0).date() + timedelta(days=62)
        while cur <= end:
            ms = _local_midnight_ms(cur)
            if t_l - 40 * _DAY_MS <= ms <= t_r + 40 * _DAY_MS:
                out.append(ms)
            cur = _add_months(cur, step_months)
        return out

    def _separator_times(self, t_l: float, t_r: float, is_daily: bool) -> List[int]:
        out: List[int] = []
        if is_daily:
            dt0 = datetime.fromtimestamp(t_l / 1000.0)
            cur = date(dt0.year, dt0.month, 1)
            end = datetime.fromtimestamp(t_r / 1000.0).date() + timedelta(days=32)
            while cur <= end:
                ms = _local_midnight_ms(cur)
                if t_l + 1 < ms < t_r - 1:
                    out.append(ms)
                cur = _add_months(cur, 1)
            return out
        cur = datetime.fromtimestamp(t_l / 1000.0).date() - timedelta(days=1)
        end = datetime.fromtimestamp(t_r / 1000.0).date() + timedelta(days=1)
        while cur <= end:
            ms = _local_midnight_ms(cur)
            if t_l + 1 < ms < t_r - 1:
                out.append(ms)
            cur += timedelta(days=1)
        return out

    def _time_ticks(self, view: Dict[str, Any], layout: Dict[str, Any]) -> Dict[str, Any]:
        n = view["n"]
        if n <= 0:
            return {"ticks": [], "separators": [], "is_daily": self._is_daily()}
        tf_ms = self._tf_ms()
        is_daily = tf_ms >= _DAY_MS
        i0 = view["i0"]
        i1 = view["i1"]
        t_l = float(self._klines[i0]["time"])
        t_r = float(self._klines[i1]["time"])
        spacing = view["spacing"]
        fm10 = self._fm["mono10"]
        if is_daily:
            min_px = fm10.horizontalAdvance("12-25") + 26.0
            plan = [
                (1, "d", _DAY_MS),
                (2, "d", 2 * _DAY_MS),
                (3, "d", 3 * _DAY_MS),
                (7, "d", 7 * _DAY_MS),
                (14, "d", 14 * _DAY_MS),
                (1, "m", 30.44 * _DAY_MS),
                (2, "m", 60.88 * _DAY_MS),
                (3, "m", 91.3 * _DAY_MS),
                (6, "m", 182.6 * _DAY_MS),
                (12, "m", 365.25 * _DAY_MS),
            ]
            chosen = plan[-1]
            for item in plan:
                if item[2] / float(tf_ms) * spacing >= min_px:
                    chosen = item
                    break
            tick_times = self._calendar_ticks(t_l, t_r, chosen[0], chosen[1])
        else:
            min_px = fm10.horizontalAdvance("12-25 22:30") + 28.0
            steps = [
                _MIN_MS, 2 * _MIN_MS, 5 * _MIN_MS, 10 * _MIN_MS, 15 * _MIN_MS, 30 * _MIN_MS,
                _HOUR_MS, 2 * _HOUR_MS, 3 * _HOUR_MS, 4 * _HOUR_MS, 6 * _HOUR_MS, 12 * _HOUR_MS,
                _DAY_MS, 2 * _DAY_MS, 3 * _DAY_MS, 7 * _DAY_MS, 14 * _DAY_MS, 30 * _DAY_MS,
                60 * _DAY_MS, 90 * _DAY_MS, 180 * _DAY_MS, 365 * _DAY_MS,
            ]
            step = steps[-1]
            for s in steps:
                if s / float(tf_ms) * spacing >= min_px:
                    step = s
                    break
            tick_times = self._interval_ticks(t_l, t_r, step)
        ticks: List[Tuple[float, int, str]] = []
        for t in tick_times:
            x = self._x_of_time(view, layout, t)
            if x < layout["left"] - 0.5 or x > layout["right"] + 0.5:
                continue
            ticks.append((x, t, _fmt_tick_time(t, is_daily)))
        seps: List[float] = []
        for t in self._separator_times(t_l, t_r, is_daily):
            x = self._x_of_time(view, layout, t)
            if layout["left"] + 0.5 < x < layout["right"] - 0.5:
                seps.append(x)
        return {"ticks": ticks, "separators": seps, "is_daily": is_daily}

    def _kline_price_ticks(self, view: Dict[str, Any]) -> Tuple[List[float], float, int]:
        pr: QRectF = view["price_rect"]
        vis_hi = view["price_of"](pr.top())
        vis_lo = view["price_of"](pr.bottom())
        target = int(_clamp(round(pr.height() / 64.0), 5, 8))
        ticks, step = _nice_ticks(vis_lo, vis_hi, target=target, min_count=5, max_count=8)
        dec = max(self._price_prec, _decimals_for_step(step))
        return ticks, step, dec

    def _dash_pattern(self) -> List[float]:
        raw = self._chart_cfg().get("grid_dash")
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            try:
                d0 = float(raw[0])
                d1 = float(raw[1])
                if d0 > 0 and d1 > 0:
                    return [d0, d1]
            except (TypeError, ValueError):
                pass
        return [4.0, 4.0]

    def _indicator_path(self, series: Optional[Sequence[Optional[float]]], view: Dict[str, Any]) -> QPainterPath:
        """可见范围内指标曲线（None 处断开；无未来数据）。"""
        path = QPainterPath()
        if not series:
            return path
        n = len(self._klines)
        y_of = view["y_of"]
        x_of = view["x_of_index"]
        started = False
        for i in range(max(0, view["i0"] - 1), min(n - 1, view["i1"] + 1) + 1):
            v = series[i] if i < len(series) else None
            if v is None:
                started = False
                continue
            px = x_of(i)
            py = y_of(float(v))
            if not started:
                path.moveTo(px, py)
                started = True
            else:
                path.lineTo(px, py)
        return path

    # ------------------------------------------------------------------ K 线绘制
    def _dpr(self) -> float:
        """当前屏幕 DPR（统一走 QWidget 基类；raster / QOpenGLWidget 动态基类均可用）。"""
        try:
            v = float(QWidget.devicePixelRatioF(self) or 1.0)
            return v if math.isfinite(v) and v > 0.0 else 1.0
        except Exception:
            return 1.0

    def paintEvent(self, event: Any) -> None:
        if _CHART_GPU:
            # QOpenGLWidget 基类：由 Qt 在其 GL context 绑定后调用 paintGL()
            return super().paintEvent(event)
        painter = QPainter(self)
        try:
            self._paint_frame(painter)
        finally:
            painter.end()

    def paintGL(self) -> None:
        """v5.2.1 GPU 实验路径：与 raster 共用 _paint_frame（DPR 物理像素底图 + 拖拽预览 + 悬停层）。"""
        if not _CHART_GPU:
            return
        try:
            painter = QPainter(self)
        except Exception as exc:  # pragma: no cover - GL context 失败时不留白
            self._paint_error = "%s: %s" % (type(exc).__name__, exc)
            return
        try:
            self._paint_frame(painter)
        finally:
            painter.end()

    def _paint_frame(self, painter: QPainter) -> None:
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            if self._depth_mode:
                if self._drawing_toolbar is not None and self._drawing_toolbar.isVisible():
                    self._drawing_toolbar.hide()
                self._drawing_hover_id = None
                painter.fillRect(self.rect(), self._c("chart_bg"))
                self._paint_depth(painter, self._depth_layout())
            else:
                if self._drawing_toolbar is not None and self._drawing_toolbar_visible and not self._drawing_toolbar.isVisible():
                    self._drawing_toolbar.show()
                # v5.2.1：底图缓存按物理像素分配（DPR 感知），拖拽中走移位预览，松手全量重建。
                self._clamp_view()
                layout = self._kline_layout()
                self._position_drawing_toolbar(layout)
                dpr = self._dpr()
                if not math.isfinite(dpr) or dpr <= 0.0:
                    dpr = 1.0
                # 向上取整分配物理像素：ceil 避免 drawPixmap 时亚像素缩放；多出的 <1px 由 widget 裁掉。
                pw = max(1, int(math.ceil(float(self.width()) * dpr - 1e-6)))
                ph = max(1, int(math.ceil(float(self.height()) * dpr - 1e-6)))
                pm = self._base_cache_pixmap
                if self._drag_preview_can_use(pm, pw, ph, dpr):
                    self._paint_drag_preview(painter, layout, pm)
                else:
                    key = self._base_frame_key()
                    cache_ok = (
                        pm is not None
                        and self._base_cache_key == key
                        and pm.width() == pw and pm.height() == ph
                        and abs(pm.devicePixelRatio() - dpr) < 1e-6
                    )
                    if not cache_ok:
                        pm = QPixmap(pw, ph)
                        pm.setDevicePixelRatio(dpr)  # 物理像素分配 + DPR；QPainter 仍按逻辑坐标绘制
                        pm.fill(self._c("chart_bg"))
                        p2 = QPainter(pm)
                        try:
                            p2.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                            p2.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
                            saved_hover = self._hover_pos
                            self._hover_pos = None
                            try:
                                self._paint_kline(p2, layout, _preclamped=True)
                            finally:
                                self._hover_pos = saved_hover
                        finally:
                            p2.end()
                        self._base_cache_pixmap = pm
                        self._base_cache_key = key
                        if self._dragging:
                            self._begin_drag_preview_base()
                    # 底图不透明且铺满整幅：Source 直接复制比 SourceOver 混合更快；随后恢复 SourceOver 给悬停层
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    painter.drawPixmap(0, 0, pm)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                    if self._hover_pos is not None and self._klines and not self._dragging and self._drawing_gesture is None:
                        view = self._kline_view(layout)
                        hover = self._hover_from_pos(view, layout, self._hover_pos)
                        if hover is not None:
                            self._paint_hover_overlay(painter, layout, view, hover)
                    if self._klines and not self._dragging and (
                        self._drawing_gesture is not None or self._drawing_store.selected_id or self._drawing_hover_id
                    ):
                        view = self._kline_view(layout)
                        self._paint_drawing_interaction_overlay(painter, layout, view)
            self._paint_error = ""
        except Exception as exc:  # 任何绘制异常都退化为可读提示，绝不让窗口崩掉
            self._paint_error = "%s: %s" % (type(exc).__name__, exc)
            try:
                painter.fillRect(self.rect(), self._c("chart_bg"))
                painter.setPen(self._c("down"))
                painter.setFont(self._fonts["ui11"])
                painter.drawText(
                    self.rect().adjusted(16, 16, -16, -16),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    "图表绘制异常：%s" % self._paint_error,
                )
            except Exception:
                pass

    # ------------------------------------------------------------------ v5.2 120fps 底图缓存 / 悬停覆盖层
    def _base_frame_key(self) -> Any:
        """非悬停底图的签名：只有这些状态变化才重绘整图；鼠标悬停不在其中。"""
        try:
            ui_obj = self._ui
            cached = self._ui_hash_cache
            if cached is not None and cached[0] == id(ui_obj):
                ui_hash = cached[1]
            else:
                ui_hash = hash(repr(ui_obj))
                self._ui_hash_cache = (id(ui_obj), ui_hash)
        except Exception:
            ui_hash = id(self._ui)
        try:
            mk = self._markers
            mc = self._markers_hash_cache
            if mc is not None and mc[0] == id(mk) and mc[1] == len(mk):
                markers_hash = mc[2]
            else:
                markers_hash = hash(repr(mk))
                self._markers_hash_cache = (id(mk), len(mk), markers_hash)
        except Exception:
            markers_hash = id(self._markers)
        try:
            # v5.2.1：meta 只保留影响画面的稳定字段；server_time_ms 每次 poll 变化，放进来会导致
            # 数据未变也强制全底图重建（审计 P2）。
            _meta = self._kline_meta or {}
            meta_key = tuple((k, str(_meta.get(k))) for k in ("mode", "simulated", "source", "limit"))
            # 新鲜度徽标变化必须重建底图；只放稳定文案，不放逐帧增长的 age/server_time。
            meta_key += (_data_status(_meta, self._mode, self._timeframe)[0],)
        except Exception:
            meta_key = ()
        try:
            state = self._kline_state()
        except Exception:
            state = None
        dpr_key = round(self._dpr(), 4)
        return (
            self.width(), self.height(), dpr_key, self._depth_mode, ui_hash,
            self._symbol, self._timeframe, self._mode, self._price_prec,
            id(self._ma), id(self._ema), id(self._boll), id(self._sub),
            id(self._custom_overlays), id(self._custom_oscillators),
            id(self._custom_pine_drawings), id(self._pine_candle_tints), self._custom_cache_key, self._custom_eval_count,
            self._drawing_store.revision, self._drawing_base_hidden_id, self._overlay_revision,
            self._klines_key, self._klines_sig,
            round(float(self._spacing), 4), round(float(self._candle_ratio), 4), round(float(self._price_zoom), 4),
            round(float(self._price_shift_px), 3), round(float(self._price_anchor_px), 3), round(float(self._right_offset), 4),
            self._locked_range_key,
            self._replay_active, self._replay_visible, self._replay_total, self._replay_paused,
            self._replay_scrub_dragging, len(self._replay_warmup), self._replay_warmup_sig,
            self._all_history_mode, self._all_history_loading, self._all_history_count, self._all_history_start_ms,
            self._kline_error, self._kline_loaded, state, self._hud_text,
            markers_hash, self._markers_tf, meta_key,
        )

    # ---- v5.2.1 拖拽平移快速预览（复用物理像素底图，按位移裁剪 blit；松手后全量重绘）----
    def _begin_drag_preview_base(self) -> None:
        """把当前视角记为预览基准（与 _base_cache_pixmap 对应）。"""
        try:
            self._drag_base_ro = float(self._right_offset)
            self._drag_base_shift = float(self._price_shift_px)
            self._drag_base_spacing = float(self._spacing)
            self._drag_base_anchor = float(self._price_anchor_px)
            self._drag_base_zoom = float(self._price_zoom)
            self._drag_base_ratio = float(self._candle_ratio)
            self._drag_preview_ready = True
            self._drag_preview_active = True
        except Exception:
            self._drag_preview_ready = False
            self._drag_preview_active = False

    def _drag_preview_can_use(self, pm: Any, pw: int, ph: int, dpr: float) -> bool:
        if not (self._dragging and self._drag_preview_ready and self._drag_preview_active):
            return False
        if pm is None or pm.width() != pw or pm.height() != ph:
            return False
        try:
            if abs(float(pm.devicePixelRatio()) - float(dpr)) > 1e-6:
                return False
            if self._drag_base_spacing <= 0.0:
                return False
            if abs(float(self._spacing) - self._drag_base_spacing) > 1e-9:
                return False
            if abs(float(self._price_zoom) - self._drag_base_zoom) > 1e-9:
                return False
            if abs(float(self._candle_ratio) - self._drag_base_ratio) > 1e-9:
                return False
            if abs(float(self._price_anchor_px) - self._drag_base_anchor) > 1e-4:
                return False
        except Exception:
            return False
        return True

    def _paint_drag_preview(self, painter: QPainter, layout: Dict[str, Any], pm: Any) -> None:
        """拖拽预览：静态区（图例/轴/标签/副图 header）原样保留，各 pane 内容按位移平移，
        暴露边条铺底色；不做 Pine 重绘/刻度重算，松手后由 _finish_drag 触发全量高质量重绘。"""
        try:
            dx = (float(self._right_offset) - self._drag_base_ro) * self._drag_base_spacing
            dy = float(self._price_shift_px) - self._drag_base_shift
        except Exception:
            dx = dy = 0.0
        if abs(dx) < 0.01 and abs(dy) < 0.01:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawPixmap(0, 0, pm)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            return
        pr: QRectF = layout["price_rect"]
        vr = layout.get("vol_rect")
        sr = layout.get("sub_rect")
        osc = layout.get("osc_rect")
        bodies: List[Tuple[QRectF, float, float]] = [(pr, dx, dy)]
        if vr is not None:
            bodies.append((vr, dx, 0.0))
        if sr is not None:
            sub_h = 18.0 if sr.height() >= 58.0 else 15.0
            if sr.height() > sub_h + 2.0:
                bodies.append((QRectF(sr.left(), sr.top() + sub_h, sr.width(), sr.height() - sub_h), dx, 0.0))
        if osc is not None and self._custom_oscillators:
            osc_h = 16.0 if osc.height() >= 42.0 else 14.0
            if osc.height() > osc_h + 2.0:
                bodies.append((QRectF(osc.left(), osc.top() + osc_h, osc.width(), osc.height() - osc_h), dx, 0.0))
        # 1) 静态区（图例、价格/时间轴、副图 header 等）先用旧底图原样铺回（不随平移移动）
        clip: Any = None
        try:
            clip = QRegion(self.rect())
            for body, _sx, _sy in bodies:
                clip = clip.subtracted(QRegion(body.toAlignedRect()))
        except Exception:
            clip = None
        painter.save()
        try:
            if clip is not None and not clip.isEmpty():
                painter.setClipRegion(clip)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawPixmap(0, 0, pm)
        finally:
            painter.restore()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        # 2) 各 pane 按位移平移：旧 pane 与新 pane 的交集用旧底图平移像素；暴露区域铺底色
        bg = self._c("chart_bg")
        for body, sx, sy in bodies:
            try:
                valid = body.intersected(body.translated(sx, sy))
            except Exception:
                valid = QRectF()
            painter.save()
            try:
                painter.setClipRect(body)
                painter.fillRect(body, bg)
                if not valid.isEmpty():
                    painter.setClipRect(valid)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    painter.drawPixmap(QPointF(float(sx), float(sy)), pm)
            finally:
                painter.restore()

    def _paint_hover_overlay(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any], hover: Dict[str, Any]) -> None:
        """在缓存的底图上只重绘悬停相关部分（图例值 / 副图 header / 十字线+标签）。"""
        try:
            hover_idx = hover["index"]
            left = layout["left"]; right = layout["right"]; W = float(layout["W"])
            pr: QRectF = layout["price_rect"]
            plot_bottom = float(layout["plot_bottom"])
            # 1) 图例区重绘（裁到表格/回放条左侧，不覆盖头部右侧卡片）
            lr = float(layout.get("legend_right", W - 10.0))
            hb = float(layout.get("header_bottom", layout.get("legend_bottom", 40.0))) + 6.0
            painter.save()
            painter.setClipRect(QRectF(0.0, 0.0, max(1.0, lr + 2.0), max(1.0, hb)))
            painter.fillRect(QRectF(0.0, 0.0, max(1.0, lr + 2.0), max(1.0, hb)), self._c("chart_bg"))
            if layout.get("header_collapsed"):
                self._paint_collapsed_header(painter, layout)
            else:
                self._paint_legend_rows(painter, layout, self._kline_legend_rows(float(layout.get("legend_w", W)), hover_idx))
            self._paint_drawing_toolbar_expand(painter, layout)
            painter.restore()
            # 2) 副图 header 仅重绘标题带
            sr = layout.get("sub_rect")
            if sr is not None:
                top = sr.top()
                header_h = 18.0 if sr.height() >= 58.0 else 15.0
                painter.save()
                painter.setClipRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0))
                painter.fillRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0), self._c("chart_bg"))
                kind = str(layout.get("sub_kind") or self._sub_indicator())
                self._draw_tokens(painter, self._sub_header_tokens(kind, hover_idx), left + 2.0, top + header_h / 2.0, right - 2.0)
                painter.restore()
            # 3) 自定义 oscillator header
            osc = layout.get("osc_rect")
            if osc is not None and self._custom_oscillators:
                top = osc.top()
                header_h = 16.0 if osc.height() >= 42.0 else 14.0
                painter.save()
                painter.setClipRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0))
                painter.fillRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0), self._c("chart_bg"))
                self._draw_tokens(painter, self._custom_osc_header_tokens(hover_idx), left + 2.0, top + header_h / 2.0, right - 2.0)
                painter.restore()
            # 4) 十字线、价格/时间标签
            self._paint_hover_crosshair(painter, layout, view, hover)
        except Exception:
            try:
                # 覆盖层失败时退回完整重绘
                self._base_cache_key = None
                self.update()
            except Exception:
                pass

    def _paint_hover_crosshair(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any], hover: Dict[str, Any]) -> None:
        left = float(layout["left"]); right = float(layout["right"]); top = float(layout["top"])
        plot_bottom = float(layout["plot_bottom"]); pr: QRectF = layout["price_rect"]
        bars = self._klines
        idx = hover["index"]
        hx = _clamp(view["x_of_index"](idx), left, right)
        ch_pen = QPen(self._c("chart_crosshair", 195), 1.0)
        ch_pen.setDashPattern([4.0, 4.0])
        painter.setPen(ch_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(hx, top), QPointF(hx, plot_bottom))
        if hover.get("in_price"):
            hy = _clamp(hover["y"], pr.top(), pr.bottom())
            painter.drawLine(QPointF(left, hy), QPointF(right, hy))
            tag_y = _clamp(hy, top + 9.0, pr.bottom() - 9.0)
            self._draw_axis_tag(
                painter, layout, tag_y, self._fmt_price(view["price_of"](hy)), self._c("chart_text")
            )
        bar = bars[idx]
        ttext = _fmt_full_time(bar["time"], self._is_daily())
        tw = float(self._fm["mono10b"].horizontalAdvance(ttext)) + 14.0
        tx = _clamp(hx - tw / 2.0, left, max(left, right - tw))
        time_label_top = plot_bottom + float(layout.get("replay_bar_h") or 0.0)
        trect = QRectF(tx, time_label_top + 3.0, tw, 18.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._c("chart_text"))
        painter.drawRoundedRect(trect, 2.5, 2.5)
        painter.setFont(self._fonts["mono10b"])
        painter.setPen(self._c("chart_bg"))
        painter.drawText(trect, Qt.AlignmentFlag.AlignCenter, ttext)

    def _volume_color(self, bar: Dict[str, Any]) -> QColor:
        col = QColor(self._c("volume_up") if bar["close"] >= bar["open"] else self._c("volume_down"))
        col.setAlpha(128)  # 50% 不透明，避免遮挡主图 K 线。
        return col

    def _paint_volume_overlay(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        """成交量叠加主图底部 22%，50% 透明度，绘制在 K 线之前。"""
        bars = self._klines
        if not bars:
            return
        pr: QRectF = layout["price_rect"]
        left, right = float(layout["left"]), float(layout["right"])
        spacing = float(view["spacing"])
        body_w = max(1.0, spacing * float(view["ratio"]))
        vis = [bars[i]["volume"] for i in range(view["i0"], view["i1"] + 1)]
        max_vol = max(max(vis, default=0.0), 1e-12)
        overlay_h = _clamp(pr.height() * 0.22, 24.0, 120.0)
        base_y = pr.bottom() - 2.0
        painter.save()
        painter.setClipRect(pr)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(max(0, view["i0"] - 1), min(len(bars) - 1, view["i1"] + 1) + 1):
            bar = bars[i]
            x = view["x_of_index"](i)
            if x < left - spacing or x > right + spacing or bar["volume"] <= 0:
                continue
            bh = max(1.0, min(overlay_h, bar["volume"] / max_vol * overlay_h))
            painter.setBrush(self._volume_color(bar))
            painter.drawRect(QRectF(x - body_w / 2.0, base_y - bh, body_w, bh))
        painter.restore()

    def _paint_kline(self, painter: QPainter, layout: Dict[str, Any], _preclamped: bool = False) -> None:
        if not _preclamped:
            self._clamp_view()
        view = self._kline_view(layout) if self._klines else None
        hover = self._hover_from_pos(view, layout, self._hover_pos) if view is not None else None
        hover_idx = hover["index"] if hover else None
        if layout.get("header_collapsed"):
            self._paint_collapsed_header(painter, layout)
        else:
            rows = self._kline_legend_rows(float(layout.get("legend_w", layout["W"])), hover_idx)
            self._paint_legend_rows(painter, layout, rows)
        self._paint_drawing_toolbar_expand(painter, layout)
        state = self._kline_state()
        body = QRectF(
            layout["left"], layout["top"], layout["right"] - layout["left"], layout["plot_bottom"] - layout["top"]
        )
        if state is not None or view is None:
            self._paint_kline_state(painter, body, state or "empty")
            return
        bars = self._klines
        n = view["n"]
        pr: QRectF = layout["price_rect"]
        vr: Optional[QRectF] = layout["vol_rect"]
        sub_rect: Optional[QRectF] = layout.get("sub_rect")
        sub_kind: str = str(layout.get("sub_kind") or "")
        osc_rect: Optional[QRectF] = layout.get("osc_rect")
        left = layout["left"]
        right = layout["right"]
        top = layout["top"]
        plot_bottom = layout["plot_bottom"]
        W = float(layout["W"])
        chart = self._chart_cfg()
        spacing = view["spacing"]
        body_w = max(1.0, spacing * view["ratio"])
        show_grid = bool(chart.get("show_grid", True))
        dash = [4.0, 4.0]
        raw_dash = chart.get("grid_dash")
        if isinstance(raw_dash, (list, tuple)) and len(raw_dash) >= 2:
            try:
                d0 = float(raw_dash[0])
                d1 = float(raw_dash[1])
                if d0 > 0 and d1 > 0:
                    dash = [d0, d1]
            except (TypeError, ValueError):
                pass
        grid_pen = QPen(self._c("chart_grid"), 1.0)
        grid_pen.setDashPattern(dash)
        sep_pen = QPen(self._c("chart_axis", 112), 1.0)
        sep_pen.setDashPattern(dash)
        time_info = self._time_ticks(view, layout)
        p_ticks, _p_step, p_dec = self._kline_price_ticks(view)

        # ---- 网格 + 成交量（全绘图区裁剪）----
        painter.save()
        painter.setClipRect(QRectF(left, top, right - left, plot_bottom - top + 1.0))
        if show_grid:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(grid_pen)
            for x, _t, _label in time_info["ticks"]:
                painter.drawLine(QPointF(x, top), QPointF(x, plot_bottom))
            for tick in p_ticks:
                y = view["y_of"](tick)
                if y < pr.top() - 0.5 or y > pr.bottom() + 0.5:
                    continue
                painter.drawLine(QPointF(left, y), QPointF(right, y))
            # 周期分割：日线用月界、日内用本地零点；比普通网格略深但仍为虚线。
            painter.setPen(sep_pen)
            for x in time_info["separators"]:
                painter.drawLine(QPointF(x, top), QPointF(x, plot_bottom))
        max_vol = 0.0
        vis_vols = [bars[i]["volume"] for i in range(view["i0"], view["i1"] + 1)]
        if vis_vols:
            max_vol = max(vis_vols)
        if vr is not None:
            vm = max(max_vol, 1e-12)
            base_y = vr.bottom() - 1.0
            avail_h = max(1.0, vr.height() - 6.0)
            for i in range(max(0, view["i0"] - 1), min(n - 1, view["i1"] + 1) + 1):
                b = bars[i]
                x = view["x_of_index"](i)
                if x < left - spacing or x > right + spacing:
                    continue
                vol = b["volume"]
                if vol <= 0:
                    continue
                bh = max(1.0, min(avail_h, vol / vm * avail_h))
                col = self._volume_color(b)
                painter.fillRect(QRectF(x - body_w / 2.0, base_y - bh, body_w, bh), col)
        painter.restore()

        # ---- MA / 蜡烛 / 最新价线（价格 pane 裁剪）----
        painter.save()
        painter.setClipRect(pr)
        # v5.2：Pine 背景层——bgcolor 与无边框价位矩形先于均线/蜡烛绘制（参考图：区域在蜡烛之下）
        if self._custom_pine_drawings:
            try:
                from .pine_drawings import paint_pine_drawings as _paint_pine_drawings
                _paint_pine_drawings(
                    painter, chart=self, layout=layout, view=view,
                    drawing_sets=self._custom_pine_drawings, ui=self._ui, layer="background",
                )
            except Exception:
                pass
        if layout.get("volume_overlay"):
            self._paint_volume_overlay(painter, layout, view)
        if bool(chart.get("show_boll", False)) and self._boll:
            boll = self._boll or {}
            mid_arr = boll.get("mid") or []
            up_arr = boll.get("upper") or []
            lo_arr = boll.get("lower") or []
            if mid_arr:
                bc = self._boll_color()
                # 上下轨之间的淡色带（按可见连续段填充）
                run: List[Tuple[float, float, float]] = []

                def _flush_band() -> None:
                    if len(run) >= 2:
                        poly = QPolygonF()
                        for bx, byu, byl in run:
                            poly.append(QPointF(bx, byu))
                        for bx, byu, byl in reversed(run):
                            poly.append(QPointF(bx, byl))
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(self._c("chart_axis", 16))
                        painter.drawPolygon(poly)
                    run.clear()

                for i in range(max(0, view["i0"] - 1), min(n - 1, view["i1"] + 1) + 1):
                    u = _series_at(up_arr, i)
                    l = _series_at(lo_arr, i)
                    if u is None or l is None:
                        _flush_band()
                        continue
                    bx = view["x_of_index"](i)
                    run.append((bx, view["y_of"](u), view["y_of"](l)))
                _flush_band()
                for arr, dashed, width in ((up_arr, True, 1.0), (lo_arr, True, 1.0), (mid_arr, False, 1.2)):
                    path = self._indicator_path(arr, view)
                    if path.isEmpty():
                        continue
                    pen = QPen(bc, width)
                    if dashed:
                        pen.setDashPattern([3.0, 3.0])
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)
        if bool(chart.get("show_ma", True)):
            for ci, period in enumerate(self._ma_periods()):
                arr = self._ma.get(period)
                if not arr:
                    continue
                path = QPainterPath()
                started = False
                for i in range(max(0, view["i0"] - 1), min(n - 1, view["i1"] + 1) + 1):
                    val = arr[i] if i < len(arr) else None
                    if val is None:
                        started = False
                        continue
                    px = view["x_of_index"](i)
                    py = view["y_of"](val)
                    if not started:
                        path.moveTo(px, py)
                        started = True
                    else:
                        path.lineTo(px, py)
                if not path.isEmpty():
                    pen = QPen(self._ma_color(ci), 1.35)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)
        if bool(chart.get("show_ema", False)):
            for ei, period in enumerate(self._ema_periods()):
                arr = self._ema.get(period)
                if not arr:
                    continue
                path = self._indicator_path(arr, view)
                if path.isEmpty():
                    continue
                pen = QPen(self._ema_color(ei), 1.25)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
        # v4：自定义指标 overlay（主图价格轴；None 断开；在蜡烛之下、内置线之上绘制）
        if self._custom_overlays:
            for group in self._custom_overlays:
                for formula in group.get("formulas") or []:
                    path = self._indicator_path(formula.get("values"), view)
                    if path.isEmpty():
                        continue
                    pen = QPen(formula.get("color") or self._c("accent"), 1.5)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)
        _candle_tints = self._pine_candle_tints
        for i in range(max(0, view["i0"] - 1), min(n - 1, view["i1"] + 1) + 1):
            b = bars[i]
            x = view["x_of_index"](i)
            if x < left - body_w - 2.0 or x > right + body_w + 2.0:
                continue
            up = b["close"] >= b["open"]
            col = self._c("up") if up else self._c("down")
            if _candle_tints and i < len(_candle_tints) and _candle_tints[i] is not None:
                col = _candle_tints[i]
            yh = view["y_of"](b["high"])
            yl = view["y_of"](b["low"])
            yo = view["y_of"](b["open"])
            yc = view["y_of"](b["close"])
            if yl - yh < 1.0:
                yl = yh + 1.0
            wx = float(round(x - 0.5))  # 影线 1px 对齐像素列，避免发虚
            painter.fillRect(QRectF(wx, yh, 1.0, max(1.0, yl - yh)), col)
            y_top = min(yo, yc)
            y_bot = max(yo, yc)
            painter.fillRect(QRectF(x - body_w / 2.0, y_top, body_w, max(1.0, y_bot - y_top)), col)
        # V5.5：多品种叠加与主图共享时间轴，归一化模式按涨跌幅映射。
        self._paint_symbol_overlays(painter, layout, view)
        last_close = bars[-1]["close"]
        y_last = view["y_of"](last_close)
        show_last = bool(chart.get("show_last_price_line", True))
        last_visible = bool(show_last and pr.top() - 0.5 <= y_last <= pr.bottom() + 0.5)
        if last_visible:
            lp = QPen(self._c("chart_last_price", 210), 1.1)
            lp.setDashPattern([4.0, 4.0])
            painter.setPen(lp)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(left, y_last), QPointF(right, y_last))
        painter.restore()

        # ---- 回测买卖标记（自己裁剪，可略微超出价格 pane 边界）----
        self._paint_markers(painter, view, layout)

        # ---- 副图指标（成交量下方；与主图同 x / 同右轴）----
        if sub_rect is not None and sub_kind:
            self._paint_sub(painter, layout, view, hover_idx, hover)
        if osc_rect is not None:
            self._paint_custom_osc(painter, layout, view, hover_idx, hover)
        # v5.2 Pine 绘图对象（labels/boxes/lines/tables/bgcolor/plotshapes）——主图区域、在蜡烛与指标之上
        if self._custom_pine_drawings:
            try:
                from .pine_drawings import paint_pine_drawings
                paint_pine_drawings(
                    painter, chart=self, layout=layout, view=view,
                    drawing_sets=self._custom_pine_drawings, ui=self._ui, layer="foreground",
                )
            except Exception:
                pass
        # 用户绘图置顶，但不覆盖坐标轴 / HUD / 回放控制。
        self._paint_user_drawings(painter, layout, view, hidden_id=self._drawing_base_hidden_id)

        # ---- 坐标轴与标签 ----
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._c("border"), 1.0))
        painter.drawLine(QPointF(right, top), QPointF(right, plot_bottom))
        painter.drawLine(QPointF(0.0, plot_bottom), QPointF(W, plot_bottom))
        if vr is not None:
            sep_y = vr.top() - 3.0
            if sep_y > pr.bottom():
                painter.setPen(QPen(self._c("border_light"), 1.0))
                painter.drawLine(QPointF(left, sep_y), QPointF(right, sep_y))
        if sub_rect is not None:
            prev_bottom = vr.bottom() if vr is not None else pr.bottom()
            sep_y = sub_rect.top() - 3.0
            if sep_y > prev_bottom:
                painter.setPen(QPen(self._c("border_light"), 1.0))
                painter.drawLine(QPointF(left, sep_y), QPointF(right, sep_y))
        if osc_rect is not None:
            prev_bottom = (
                sub_rect.bottom() if sub_rect is not None else
                (vr.bottom() if vr is not None else pr.bottom())
            )
            sep_y = osc_rect.top() - 3.0
            if sep_y > prev_bottom:
                painter.setPen(QPen(self._c("border_light"), 1.0))
                painter.drawLine(QPointF(left, sep_y), QPointF(right, sep_y))

        last_tag_y: Optional[float] = None
        if last_visible:
            last_tag_y = _clamp(y_last, top + 9.0, pr.bottom() - 9.0)
        hover_tag_y: Optional[float] = None
        if hover is not None and hover.get("in_price"):
            hover_tag_y = _clamp(hover["y"], top + 9.0, pr.bottom() - 9.0)
        reserved: List[float] = []
        if last_tag_y is not None:
            reserved.append(last_tag_y)
        if hover_tag_y is not None:
            reserved.append(hover_tag_y)
        painter.setFont(self._fonts["mono10"])
        main_axis_text_w = max(10.0, float(layout["axis_w"]) - float(layout.get("overlay_axis_w") or 0.0) - 8.0)
        for tick in p_ticks:
            y = view["y_of"](tick)
            if y < pr.top() - 0.5 or y > pr.bottom() + 0.5:
                continue
            if any(abs(y - ry) < 13.0 for ry in reserved):
                continue
            txt = _fmt_num(tick, p_dec)
            painter.setPen(QPen(self._c("border"), 1.0))
            painter.drawLine(QPointF(right, y), QPointF(right + 4.0, y))
            painter.setPen(self._c("chart_axis"))
            painter.drawText(
                QRectF(right + 6.0, y - 9.0, main_axis_text_w, 18.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                txt,
            )
        if vr is not None:
            painter.setFont(self._fonts["mono9"])
            painter.setPen(self._c("muted"))
            painter.drawText(
                QRectF(right + 6.0, vr.top(), main_axis_text_w, 14.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                _fmt_volume(max_vol),
            )
            painter.drawText(
                QRectF(right + 6.0, vr.bottom() - 14.0, main_axis_text_w, 14.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                "0",
            )
            painter.setFont(self._fonts["ui9"])
            painter.setPen(self._c("muted"))
            painter.drawText(
                QRectF(left + 2.0, vr.top() + 2.0, 80.0, 14.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "成交量",
            )
        self._paint_overlay_independent_axis(painter, layout, view)
        painter.setFont(self._fonts["mono10"])
        prev_right = -1e9
        time_label_top = plot_bottom + float(layout.get("replay_bar_h") or 0.0)
        for x, _t, label in time_info["ticks"]:
            tw = float(self._fm["mono10"].horizontalAdvance(label))
            if x - tw / 2.0 < left + 1.0 or x + tw / 2.0 > right - 1.0:
                continue
            if x - tw / 2.0 < prev_right + 8.0:
                continue
            painter.setPen(QPen(self._c("border"), 1.0))
            painter.drawLine(QPointF(x, time_label_top), QPointF(x, time_label_top + 4.0))
            painter.setPen(self._c("chart_axis"))
            painter.drawText(
                QRectF(x - tw / 2.0 - 3.0, time_label_top + 3.0, tw + 6.0, 18.0),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            prev_right = x + tw / 2.0

        # v5.2：回放日期轴可拖动进度条（位于时间刻度上方的独立条带；拖动查看任意进度）
        if self._replay_active:
            self._paint_replay_scrubber(painter, layout)

        # v5.2：Pine 价位矩形上下阈值 → 右侧价格轴同色标签（在原生刻度之后、最新价/悬停标签之前）
        self._paint_pine_axis_tags(painter, layout, view)

        # 最新价右轴标签（主题色）
        if last_visible and last_tag_y is not None:
            self._draw_axis_tag(painter, layout, last_tag_y, self._fmt_price(last_close), self._c("chart_last_price"))

        # ---- 十字光标（paintEvent 底图缓存模式下由 _paint_hover_overlay 复用同一 helper）----
        if hover is not None:
            self._paint_hover_crosshair(painter, layout, view, hover)

        # 刷新失败但保留旧数据时的提醒
        if self._kline_error and self._klines:
            self._paint_warn_banner(painter, pr, "刷新失败 · 显示最近数据 · F5 重试")
        self._paint_hud(painter, layout)

    def _sub_header_tokens(self, kind: str, idx: int) -> List[Dict[str, Any]]:
        """副图 header：名称+参数+当前/悬停 bar 数值（不足周期显示 —）。"""
        sub = self._sub or {}
        pdec = max(1, min(int(self._price_prec), 6))

        def _pair(label: str, value: Optional[float], color: QColor, gap: float = 10.0, dec: Optional[int] = None) -> Dict[str, Any]:
            if value is None:
                return self._pair_token(label, "—", value_font="mono10", value_color="muted", gap=gap)
            return self._pair_token(
                label, _fmt_num(value, pdec if dec is None else dec), value_font="mono10",
                value_color=color, gap=gap,
            )

        if kind in _SIMPLE_SUB_SPECS:
            spec = _SIMPLE_SUB_SPECS[kind]
            subp = (self._sub or {}).get(kind) or {}
            val = _series_at(subp.get("values"), idx)
            try:
                dec = int(subp.get("decimals", 2))
            except (TypeError, ValueError):
                dec = 2
            color = self._ma_color(int(spec.get("color_idx", 0)))
            head = str(spec["title"]) + (("(%s)" % spec["args"]) if spec.get("args") else "")
            col = color if val is not None else self._c("muted")
            txt = _fmt_num(val, dec) if val is not None else "—"
            return [{
                "runs": [
                    self._run(head, "mono10b", "chart_text"),
                    self._run("  ", "mono10", "muted"),
                    self._run(txt, "mono10b", col),
                ],
                "gap": 10.0,
            }]
        if kind == "macd":
            m = sub.get("macd") or {}
            dif = _series_at(m.get("dif"), idx)
            dea = _series_at(m.get("dea"), idx)
            hist = _series_at(m.get("hist"), idx)
            hcol = self._c("up") if (hist is not None and hist >= 0) else self._c("down")
            return [
                self._text_token(
                    "MACD(%d,%d,%d)" % (m.get("fast", 12), m.get("slow", 26), m.get("signal", 9)),
                    "mono10b", "chart_text", gap=10.0,
                ),
                _pair("DIF", dif, self._ma_color(0)),
                _pair("DEA", dea, self._ma_color(1)),
                _pair("柱", hist, hcol, gap=10.0),
            ]
        if kind == "rsi":
            r = sub.get("rsi") or {}
            period = int(r.get("period", self._rsi_period()))
            val = _series_at(r.get("values"), idx)
            col = self._ma_color(0) if val is not None else self._c("muted")
            txt = ("%.1f" % val) if val is not None else "—"
            return [{
                "runs": [
                    self._run("RSI(%d)" % period, "mono10b", "chart_text"),
                    self._run("  ", "mono10", "muted"),
                    self._run(txt, "mono10b", col),
                ],
                "gap": 10.0,
            }]
        if kind == "kdj":
            kd = sub.get("kdj") or {}
            head = "KDJ(%d,%d,%d)" % (
                kd.get("period", 9), kd.get("k_period", 3), kd.get("d_period", 3)
            )
            return [
                self._text_token(head, "mono10b", "chart_text", gap=10.0),
                _pair("K", _series_at(kd.get("k"), idx), self._ma_color(0), dec=1),
                _pair("D", _series_at(kd.get("d"), idx), self._ma_color(1), dec=1),
                _pair("J", _series_at(kd.get("j"), idx), self._ma_color(2), dec=1),
            ]
        if kind == "atr":
            a = sub.get("atr") or {}
            period = int(a.get("period", self._atr_period()))
            val = _series_at(a.get("values"), idx)
            col = self._ma_color(1) if val is not None else self._c("muted")
            txt = _fmt_num(val, pdec) if val is not None else "—"
            return [{
                "runs": [
                    self._run("ATR(%d)" % period, "mono10b", "chart_text"),
                    self._run("  ", "mono10", "muted"),
                    self._run(txt, "mono10b", col),
                ],
                "gap": 10.0,
            }]
        return []

    def _paint_sub(
        self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any],
        hover_idx: Optional[int], hover: Optional[Dict[str, Any]],
    ) -> None:
        """成交量下方的紧凑副图：MACD / RSI / KDJ / ATR（同 x、同右轴；含 header 与数值）。"""
        sr: Optional[QRectF] = layout.get("sub_rect")
        kind = str(layout.get("sub_kind") or self._sub_indicator())
        bars = self._klines
        n = len(bars)
        if sr is None or not kind or n <= 0:
            return
        left = float(layout["left"])
        right = float(layout["right"])
        W = float(layout["W"])
        top = sr.top()
        idx = int(hover_idx) if hover_idx is not None else n - 1
        idx = max(0, min(n - 1, idx))
        header_h = 18.0 if sr.height() >= 58.0 else 15.0
        splot = QRectF(left, top + header_h, right - left, max(5.0, sr.height() - header_h - 3.0))
        show_grid = bool(self._chart_cfg().get("show_grid", True))
        dash = self._dash_pattern()
        grid_pen = QPen(self._c("chart_grid"), 1.0)
        grid_pen.setDashPattern(dash)

        # header（名称 + 参数 + 当前/悬停值）
        painter.save()
        painter.setClipRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0))
        self._draw_tokens(
            painter, self._sub_header_tokens(kind, idx), left + 2.0, top + header_h / 2.0, right - 2.0
        )
        painter.restore()

        i_lo = max(0, view["i0"] - 1)
        i_hi = min(n - 1, view["i1"] + 1)

        def visible_values(arr: Optional[Sequence[Optional[float]]]) -> List[float]:
            out: List[float] = []
            if not arr:
                return out
            for i in range(i_lo, i_hi + 1):
                v = _series_at(arr, i)
                if v is not None:
                    out.append(v)
            return out

        y_of: Optional[Any] = None
        axis_ticks: List[float] = []
        axis_dec = 1
        grid_ticks: List[float] = []
        series: List[Tuple[Sequence[Optional[float]], QColor, float]] = []
        special: Optional[Any] = None
        has_values = False
        tgt = 3 if splot.height() >= 44.0 else 2
        maxc = 5 if splot.height() >= 44.0 else 3

        if kind == "macd":
            m = (self._sub or {}).get("macd") or {}
            dif = m.get("dif") or []
            dea = m.get("dea") or []
            hist = m.get("hist") or []
            vals = visible_values(dif) + visible_values(dea) + visible_values(hist)
            has_values = bool(vals)
            if has_values:
                allv = vals + [0.0]
                lo = min(allv)
                hi = max(allv)
                span = hi - lo
                if span <= 1e-12:
                    pad = max(abs(hi) * 0.05, 0.01)
                else:
                    pad = span * 0.12
                ylo, yhi = lo - pad, hi + pad
                ticks, step = _nice_ticks(ylo, yhi, target=tgt, min_count=2, max_count=maxc)
                axis_ticks = ticks
                grid_ticks = ticks
                axis_dec = max(1, min(int(self._price_prec), 6), _decimals_for_step(step) if step > 0 else 1)

                def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                    return splot.bottom() - (float(v) - _lo) / (_hi - _lo) * splot.height()

                spacing = view["spacing"]
                hbar_w = max(1.0, spacing * min(0.55, max(0.16, view["ratio"] * 0.6)))

                def special(painter: QPainter, _y_of: Any = y_of, _hist: Any = hist, _w: float = hbar_w) -> None:
                    y0 = _y_of(0.0)
                    zp = QPen(self._c("chart_axis", 130), 1.0)
                    zp.setDashPattern([3.0, 3.0])
                    painter.setPen(zp)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    if splot.top() - 0.5 <= y0 <= splot.bottom() + 0.5:
                        painter.drawLine(QPointF(left, y0), QPointF(right, y0))
                    for i in range(i_lo, i_hi + 1):
                        hv = _series_at(_hist, i)
                        if hv is None:
                            continue
                        x = view["x_of_index"](i)
                        if x < left - _w or x > right + _w:
                            continue
                        yv = _y_of(hv)
                        rect = QRectF(x - _w / 2.0, min(y0, yv), _w, max(1.0, abs(yv - y0)))
                        painter.fillRect(
                            rect, self._c("up", 205) if hv >= 0 else self._c("down", 205)
                        )

                series = [(dif, self._ma_color(0), 1.35), (dea, self._ma_color(1), 1.35)]
        elif kind == "rsi":
            r = (self._sub or {}).get("rsi") or {}
            arr = r.get("values") or []
            vals = visible_values(arr)
            has_values = bool(vals)
            ylo, yhi = -6.0, 106.0

            def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                return splot.top() + (_hi - float(v)) / (_hi - _lo) * splot.height()

            axis_ticks = [30.0, 70.0]
            axis_dec = 0

            def special(painter: QPainter, _y_of: Any = y_of) -> None:
                rp = QPen(self._c("warning", 130), 1.0)
                rp.setDashPattern([3.0, 3.0])
                painter.setPen(rp)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for rv in (30.0, 70.0):
                    yy = _y_of(rv)
                    painter.drawLine(QPointF(left, yy), QPointF(right, yy))
                mp = QPen(self._c("chart_grid", 150), 1.0)
                mp.setDashPattern([2.0, 4.0])
                painter.setPen(mp)
                painter.drawLine(QPointF(left, _y_of(50.0)), QPointF(right, _y_of(50.0)))

            series = [(arr, self._ma_color(0), 1.45)]
        elif kind == "kdj":
            kd = (self._sub or {}).get("kdj") or {}
            karr = kd.get("k") or []
            darr = kd.get("d") or []
            jarr = kd.get("j") or []
            vals = visible_values(karr) + visible_values(darr) + visible_values(jarr)
            has_values = bool(vals)
            if has_values:
                lo = min([0.0] + vals)
                hi = max([100.0] + vals)
                pad = (hi - lo) * 0.06
                ylo, yhi = lo - pad, hi + pad
                ticks, step = _nice_ticks(ylo, yhi, target=tgt, min_count=2, max_count=maxc)
                axis_ticks = ticks
                grid_ticks = ticks
                axis_dec = max(0, _decimals_for_step(step) if step > 0 else 0)

                def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                    return splot.bottom() - (float(v) - _lo) / (_hi - _lo) * splot.height()

                series = [
                    (karr, self._ma_color(0), 1.3),
                    (darr, self._ma_color(1), 1.3),
                    (jarr, self._ma_color(2), 1.3),
                ]
        elif kind == "atr":
            a = (self._sub or {}).get("atr") or {}
            arr = a.get("values") or []
            vals = visible_values(arr)
            has_values = bool(vals)
            if has_values:
                hi = max(vals) * 1.15
                if hi <= 0:
                    hi = 1.0
                ylo, yhi = 0.0, hi
                ticks, step = _nice_ticks(0.0, hi, target=tgt, min_count=2, max_count=maxc)
                axis_ticks = ticks
                grid_ticks = ticks
                axis_dec = max(0, _decimals_for_step(step) if step > 0 else 0)

                def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                    return splot.bottom() - (float(v) - _lo) / (_hi - _lo) * splot.height()

                def special(painter: QPainter, _y_of: Any = y_of, _arr: Any = arr) -> None:
                    valid = [i for i in range(i_lo, i_hi + 1) if _series_at(_arr, i) is not None]
                    if len(valid) < 2:
                        return
                    poly = QPolygonF()
                    for i in valid:
                        vv = _series_at(_arr, i)
                        if vv is not None:
                            poly.append(QPointF(view["x_of_index"](i), _y_of(vv)))
                    poly.append(QPointF(view["x_of_index"](valid[-1]), splot.bottom()))
                    poly.append(QPointF(view["x_of_index"](valid[0]), splot.bottom()))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(self._c("chart_axis", 18))
                    painter.drawPolygon(poly)

                series = [(arr, self._ma_color(1), 1.45)]
        elif kind in _SIMPLE_SUB_SPECS:
            # v5.0 新增 8 个内置单序列副图：固定/自动定标、零轴与参考虚线、hover 点、右侧刻度
            spec = _SIMPLE_SUB_SPECS[kind]
            subp = (self._sub or {}).get(kind) or {}
            arr = subp.get("values") or []
            vals = visible_values(arr)
            has_values = bool(vals)
            fixed = spec.get("fixed")
            if has_values:
                if fixed is not None:
                    ylo = float(fixed[0]) - 4.0
                    yhi = float(fixed[1]) + 4.0
                else:
                    lo = min(vals)
                    hi = max(vals)
                    span = hi - lo
                    pad = span * 0.12 if span > 1e-12 else max(abs(hi) * 0.05, 0.01)
                    ylo, yhi = lo - pad, hi + pad
                ticks, step = _nice_ticks(ylo, yhi, target=tgt, min_count=2, max_count=maxc)
                axis_ticks = ticks
                grid_ticks = ticks
                axis_dec = max(0, _decimals_for_step(step) if step > 0 else 0)

                def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                    return splot.bottom() - (float(v) - _lo) / (_hi - _lo) * splot.height()

                col = self._ma_color(int(spec.get("color_idx", 0)))
                refs = tuple(spec.get("refs") or ())
                draw_zero = bool(spec.get("zero"))

                def special(
                    painter: QPainter, _y_of: Any = y_of, _refs: Any = refs,
                    _zero: bool = draw_zero, _lo: float = ylo, _hi: float = yhi,
                ) -> None:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    if _zero and _lo < 0.0 < _hi:
                        zp = QPen(self._c("chart_axis", 155), 1.0)
                        zp.setDashPattern([3.0, 3.0])
                        painter.setPen(zp)
                        zy = _y_of(0.0)
                        painter.drawLine(QPointF(left, zy), QPointF(right, zy))
                    if _refs:
                        rp = QPen(self._c("warning", 125), 1.0)
                        rp.setDashPattern([3.0, 3.0])
                        painter.setPen(rp)
                        for rv in _refs:
                            if _lo <= float(rv) <= _hi:
                                ry = _y_of(float(rv))
                                painter.drawLine(QPointF(left, ry), QPointF(right, ry))

                series = [(arr, col, 1.45)]
        else:
            return

        painter.save()
        painter.setClipRect(splot)
        if show_grid and has_values and y_of is not None:
            painter.setPen(grid_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for gv in grid_ticks:
                gy = y_of(gv)
                if splot.top() - 0.5 <= gy <= splot.bottom() + 0.5:
                    painter.drawLine(QPointF(left, gy), QPointF(right, gy))
        if special is not None:
            special(painter)
        if has_values and y_of is not None:
            for arr, col, width in series:
                path = QPainterPath()
                started = False
                for i in range(i_lo, i_hi + 1):
                    vv = _series_at(arr, i)
                    if vv is None:
                        started = False
                        continue
                    px = view["x_of_index"](i)
                    py = y_of(vv)
                    if not started:
                        path.moveTo(px, py)
                        started = True
                    else:
                        path.lineTo(px, py)
                if path.isEmpty():
                    continue
                pen = QPen(col, width)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            if hover is not None and hover_idx is not None:
                hx = view["x_of_index"](idx)
                if left - 0.5 <= hx <= right + 0.5:
                    for arr, col, _w in series:
                        vv = _series_at(arr, idx)
                        if vv is None:
                            continue
                        yy = y_of(vv)
                        if yy < splot.top() - 0.5 or yy > splot.bottom() + 0.5:
                            continue
                        painter.setPen(QPen(self._c("chart_bg"), 1.4))
                        painter.setBrush(col)
                        painter.drawEllipse(QPointF(hx, yy), 2.8, 2.8)
        else:
            painter.setFont(self._fonts["ui9"])
            painter.setPen(self._c("muted"))
            painter.drawText(splot, Qt.AlignmentFlag.AlignCenter, "指标数据不足 · 等待更多 K 线")
        painter.restore()

        # 右轴刻度（与价格/成交量共用同一轴列；带刻度短线）
        if has_values and y_of is not None and axis_ticks:
            painter.setFont(self._fonts["mono9"])
            for tv in axis_ticks:
                ty = y_of(tv)
                if ty < splot.top() - 0.5 or ty > splot.bottom() + 0.5:
                    continue
                painter.setPen(QPen(self._c("border"), 1.0))
                painter.drawLine(QPointF(right, ty), QPointF(right + 3.0, ty))
                painter.setPen(self._c("chart_axis"))
                painter.drawText(
                    QRectF(right + 5.0, ty - 8.0, max(10.0, W - right - 7.0), 16.0),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    _fmt_num(tv, axis_dec),
                )

    def _paint_custom_osc(
        self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any],
        hover_idx: Optional[int], hover: Optional[Dict[str, Any]],
    ) -> None:
        """自定义指标 oscillator 紧凑副图：可见序列自动定标、多 formula 共 pane、header/hover 跟随。"""
        sr: Optional[QRectF] = layout.get("osc_rect")
        bars = self._klines
        n = len(bars)
        groups = self._custom_oscillators
        if sr is None or not groups or n <= 0:
            return
        left = float(layout["left"])
        right = float(layout["right"])
        W = float(layout["W"])
        top = sr.top()
        idx = int(hover_idx) if hover_idx is not None else n - 1
        idx = max(0, min(n - 1, idx))
        header_h = 16.0 if sr.height() >= 42.0 else 14.0
        splot = QRectF(left, top + header_h, right - left, max(4.0, sr.height() - header_h - 2.0))
        show_grid = bool(self._chart_cfg().get("show_grid", True))
        dash = self._dash_pattern()
        grid_pen = QPen(self._c("chart_grid"), 1.0)
        grid_pen.setDashPattern(dash)

        # header：自定义指标 · 名称(公式 值…)；悬停 bar 更新
        painter.save()
        painter.setClipRect(QRectF(left - 1.0, top - 1.0, right - left + 2.0, header_h + 1.0))
        self._draw_tokens(
            painter, self._custom_osc_header_tokens(idx), left + 2.0, top + header_h / 2.0, right - 2.0
        )
        painter.restore()

        i_lo = max(0, view["i0"] - 1)
        i_hi = min(n - 1, view["i1"] + 1)
        series: List[Tuple[Sequence[Optional[float]], QColor, float]] = []
        for group in groups:
            for formula in group.get("formulas") or []:
                series.append((
                    formula.get("values") or [],
                    formula.get("color") or self._c("accent"),
                    1.35,
                ))
        vals: List[float] = []
        for arr, _col, _w in series:
            for i in range(i_lo, i_hi + 1):
                v = _series_at(arr, i)
                if v is not None:
                    vals.append(v)
        has_values = bool(vals)
        y_of: Optional[Any] = None
        axis_ticks: List[float] = []
        axis_dec = 2
        if has_values:
            lo = min(vals)
            hi = max(vals)
            span = hi - lo
            if span <= 1e-12:
                pad = max(abs(hi) * 0.05, 0.01)
            else:
                pad = span * 0.12
            ylo, yhi = lo - pad, hi + pad
            tgt = 2 if splot.height() < 34.0 else 3
            maxc = 2 if splot.height() < 28.0 else 3
            ticks, step = _nice_ticks(ylo, yhi, target=tgt, min_count=2, max_count=maxc)
            axis_ticks = list(ticks)
            if ylo < 0.0 < yhi and 0.0 not in axis_ticks:
                axis_ticks = sorted(axis_ticks + [0.0])
            axis_dec = max(0, _decimals_for_step(step) if step > 0 else 2)

            def y_of(v: float, _lo: float = ylo, _hi: float = yhi) -> float:
                return splot.bottom() - (float(v) - _lo) / (_hi - _lo) * splot.height()

        painter.save()
        painter.setClipRect(splot)
        if has_values and y_of is not None:
            if show_grid:
                painter.setPen(grid_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for gv in axis_ticks:
                    if abs(gv) <= 1e-12:
                        continue
                    gy = y_of(gv)
                    if splot.top() - 0.5 <= gy <= splot.bottom() + 0.5:
                        painter.drawLine(QPointF(left, gy), QPointF(right, gy))
            # 零轴：仅当 0 落在可见范围时绘制（虚线，略深于网格）
            if ylo < 0.0 < yhi:
                zy = y_of(0.0)
                zp = QPen(self._c("chart_axis", 155), 1.0)
                zp.setDashPattern([3.0, 3.0])
                painter.setPen(zp)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(QPointF(left, zy), QPointF(right, zy))
            for arr, col, width in series:
                path = QPainterPath()
                started = False
                for i in range(i_lo, i_hi + 1):
                    vv = _series_at(arr, i)
                    if vv is None:
                        started = False
                        continue
                    px = view["x_of_index"](i)
                    py = y_of(vv)
                    if not started:
                        path.moveTo(px, py)
                        started = True
                    else:
                        path.lineTo(px, py)
                if path.isEmpty():
                    continue
                pen = QPen(col, width)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            if hover is not None and hover_idx is not None:
                hx = view["x_of_index"](idx)
                if left - 0.5 <= hx <= right + 0.5:
                    for arr, col, _w in series:
                        vv = _series_at(arr, idx)
                        if vv is None:
                            continue
                        yy = y_of(vv)
                        if splot.top() - 0.5 <= yy <= splot.bottom() + 0.5:
                            painter.setPen(QPen(self._c("chart_bg"), 1.4))
                            painter.setBrush(col)
                            painter.drawEllipse(QPointF(hx, yy), 2.6, 2.6)
        else:
            painter.setFont(self._fonts["ui9"])
            painter.setPen(self._c("muted"))
            painter.drawText(splot, Qt.AlignmentFlag.AlignCenter, "自定义指标数据不足 · 等待更多 K 线")
        painter.restore()

        # 右轴刻度：小 pane 只画能放下的标签（避免重叠）
        if has_values and y_of is not None and axis_ticks:
            painter.setFont(self._fonts["mono9"])
            drawn: List[float] = []
            for tv in sorted(axis_ticks, key=lambda z: y_of(z)):
                ty = y_of(tv)
                if ty < splot.top() + 0.5 or ty > splot.bottom() - 0.5:
                    continue
                if any(abs(ty - dy) < 11.0 for dy in drawn):
                    continue
                drawn.append(ty)
                painter.setPen(QPen(self._c("border"), 1.0))
                painter.drawLine(QPointF(right, ty), QPointF(right + 3.0, ty))
                painter.setPen(self._c("chart_axis"))
                painter.drawText(
                    QRectF(right + 5.0, ty - 8.0, max(10.0, W - right - 7.0), 16.0),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    _fmt_num(tv, axis_dec),
                )

    # ------------------------------------------------------------------ v5.2 Pine 阈值价位 → 右轴同色标签
    def _paint_pine_axis_tags(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        """把 SMC/Pine 价位矩形的上下阈值同步染到右侧价格轴。

        * 价格来自 boxes 的 y1/y2（按价格去重，颜色取 box bgcolor）；
        * 以 18.5px 间距避让（优先保留彩色供需/溢价折价区域，其次中性区间），最多 10 个；
        * 画在原生轴刻度之后、最新价/悬停标签之前：同价位时最新价标签优先；
        * 不修改绘图对象，仅记录 ``_pine_axis_tags`` 供测试/诊断。
        """
        self._pine_axis_tags = []
        if not self._custom_pine_drawings:
            return
        try:
            from .pine_drawings import pine_axis_levels
            levels = pine_axis_levels(self._custom_pine_drawings, self._ui)
        except Exception:
            return
        if not levels:
            return
        pr: Optional[QRectF] = layout.get("price_rect")
        if pr is None:
            return
        custom_keys: set = set()
        try:
            for _ds in self._custom_pine_drawings:
                for _h in (_ds.get("custom_colors") or []):
                    _hs = str(_h).strip().upper().lstrip("#")[:6]
                    if _hs:
                        custom_keys.add("#" + _hs)
        except Exception:
            custom_keys = set()
        cand: List[Dict[str, Any]] = []
        for lv in levels:
            try:
                price = float(lv.get("price"))
                y = float(view["y_of"](price))
            except Exception:
                continue
            if y < pr.top() - 2.0 or y > pr.bottom() + 2.0:
                continue
            try:
                bg = QColor(lv.get("color"))
            except Exception:
                continue
            if not bg.isValid():
                continue
            bg.setAlpha(242)
            lum = (0.2126 * bg.red() + 0.7152 * bg.green() + 0.0722 * bg.blue()) / 255.0
            fg = QColor("#0E131C") if lum > 0.62 else QColor("#FFFFFF")
            try:
                txt = self._fmt_price(price)
            except Exception:
                txt = "%.2f" % price
            cand.append({
                "price": price, "y": y, "color": bg, "fg": fg, "text": txt,
                "priority": float(lv.get("priority") or 0.0),
                "has_text": bool(lv.get("has_text")),
                "custom": ("#" + str(bg.name()).upper().lstrip("#")) in custom_keys,
            })
        if not cand:
            return
        # 最新价右轴标签稍后绘制且优先：阈值标签避让其所在位置，避免互相遮盖
        last_y: Optional[float] = None
        try:
            if self._klines:
                _ly = float(view["y_of"](self._klines[-1]["close"]))
                if pr.top() - 10.0 <= _ly <= pr.bottom() + 10.0:
                    last_y = _ly
        except Exception:
            last_y = None
        center = (pr.top() + pr.bottom()) / 2.0
        # 先放大区域（Range / Premium / Discount / Equilibrium 等无文字 box）的上下阈值，再放 OB/FVG 的小阈值，
        # 防止 5 个同色 OB 的 10 个阈值占满右轴，导致 PD/区间阈值（尤其自定义颜色）看不到；同组再按面积/优先级/居中。
        # 自定义颜色阈值优先（用户明确改色的区域应能在右轴上看到）；其次大区域（无文字 box），
        # 再按区域跨度/优先级/居中排序；同色≤3 + 18px 避让 + 最新价优先仍生效。
        cand.sort(key=lambda it: (
            0 if it.get("custom") else 1,
            1 if it.get("has_text") else 0,
            -it["priority"], abs(it["y"] - center),
        ))
        kept: List[Dict[str, Any]] = []
        deferred: List[Dict[str, Any]] = []
        min_gap = 18.0  # 标签高 18px：18px 间距刚好不重叠（T23 断言 ≥18px）
        # 多价位区时保证颜色/类型多样：同一颜色最多 3 个标签（先保留 OB 绿/溢价红/区间灰等不同语义），
        # 余量再回填高优先级阈值；避免 5 个同色 OB 占满 10 个槽位、把 PD/区间阈值全部挤掉。
        color_counts: Dict[str, int] = {}
        max_per_color = 3
        for it in cand:
            if last_y is not None and abs(it["y"] - last_y) < 20.0:
                continue
            if any(abs(it["y"] - k["y"]) < min_gap for k in kept):
                continue
            ck = it["color"].name().upper()
            if color_counts.get(ck, 0) >= max_per_color:
                deferred.append(it)
                continue
            kept.append(it)
            color_counts[ck] = color_counts.get(ck, 0) + 1
            if len(kept) >= 10:
                break
        if len(kept) < 10:
            for it in deferred:
                if len(kept) >= 10:
                    break
                if last_y is not None and abs(it["y"] - last_y) < 20.0:
                    continue
                if any(abs(it["y"] - k["y"]) < min_gap for k in kept):
                    continue
                kept.append(it)
        kept.sort(key=lambda it: it["y"])
        for it in kept:
            try:
                self._draw_axis_tag(painter, layout, float(it["y"]), str(it["text"]), it["color"], it["fg"])
            except Exception:
                continue
        self._pine_axis_tags = [
            {"price": float(it["price"]), "y": float(it["y"]), "color": str(it["color"].name()).upper(), "text": str(it["text"])}
            for it in kept
        ]

    def _draw_axis_tag(
        self,
        painter: QPainter,
        layout: Dict[str, Any],
        ycenter: float,
        text: str,
        bg: QColor,
        fg: Optional[QColor] = None,
        font_key: str = "mono10b",
    ) -> None:
        W = float(layout["W"])
        right = float(layout["right"])
        axis_text_w = max(10.0, float(layout.get("axis_w") or (W - right)) - float(layout.get("overlay_axis_w") or 0.0))
        rect = QRectF(right + 2.0, ycenter - 9.0, axis_text_w - 4.0, 18.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 2.5, 2.5)
        painter.setFont(self._fonts[font_key])
        painter.setPen(fg if fg is not None else self._c("chart_bg"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_time_tag(
        self, painter: QPainter, rect: QRectF, text: str, bg: QColor, fg: Optional[QColor] = None
    ) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 2.5, 2.5)
        painter.setFont(self._fonts["mono10b"])
        painter.setPen(fg if fg is not None else self._c("chart_bg"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_warn_banner(self, painter: QPainter, plot_rect: QRectF, text: str) -> None:
        fm = self._fm["badge"]
        max_w = max(80.0, plot_rect.width() - 16.0)
        w = min(fm.horizontalAdvance(text) + 22.0, max_w)
        top_offset = 40.0 if self._drawing_toolbar_visible else 6.0
        rect = QRectF(plot_rect.right() - w - 8.0, plot_rect.top() + top_offset, w, 22.0)
        painter.setPen(QPen(self._c("warning", 110), 1.0))
        painter.setBrush(self._c("warning", 28))
        painter.drawRoundedRect(rect, 4.0, 4.0)
        painter.setFont(self._fonts["badge"])
        painter.setPen(self._c("warning"))
        shown = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max(20.0, w - 16.0)))
        painter.drawText(
            rect.adjusted(8.0, 0.0, -8.0, 0.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            shown,
        )

    def _paint_hud(self, painter: QPainter, layout: Dict[str, Any]) -> None:
        if not self._hud_text:
            return
        remaining = self._hud_until - time.monotonic()
        if remaining <= 0:
            return
        alpha = 1.0 if remaining >= 0.38 else max(0.0, remaining / 0.38)
        a = int(228 * alpha)
        fm = self._fm["hud"]
        w = float(fm.horizontalAdvance(self._hud_text)) + 26.0
        cx = (layout["left"] + layout["right"]) / 2.0
        x = _clamp(cx - w / 2.0, layout["left"] + 6.0, max(layout["left"] + 6.0, layout["right"] - w - 6.0))
        y = layout["plot_bottom"] - 32.0
        if self._replay_active and getattr(self, "_replay_overlay", None) is not None:
            try:
                if self._replay_overlay.isVisible():
                    # 倒放浮层可见时，HUD 抬到浮层上方，避免被控制条盖住（如「已到最早」）。
                    y = _clamp(
                        float(self._replay_overlay.y()) - 30.0,
                        float(layout["top"]) + 4.0,
                        float(layout["plot_bottom"]) - 30.0,
                    )
            except Exception:
                pass
        rect = QRectF(x, y, w, 24.0)
        bg = QColor(self._c("chart_text"))
        bg.setAlpha(a)
        fg = QColor(self._c("chart_bg"))
        fg.setAlpha(int(255 * alpha))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 4.0, 4.0)
        painter.setFont(self._fonts["hud"])
        painter.setPen(fg)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._hud_text)

    def _paint_kline_state(self, painter: QPainter, body: QRectF, state: str) -> None:
        if state == "no_symbol":
            self._paint_state(painter, body, "请选择标的", "从左侧自选列表选择交易对后查看行情。")
        elif state == "loading":
            title = "正在重试 K 线…" if self._kline_error else "正在加载 K 线…"
            self._paint_state(
                painter, body, title, "%s · %s" % (self._display_symbol(), self._timeframe), loading=True
            )
        elif state == "error":
            sub = (self._kline_error or "K 线数据加载失败") + "\n按 F5 刷新重试"
            self._paint_state(painter, body, "K 线加载失败", sub, loading=self._kline_busy, warn=True)
        else:
            self._paint_state(
                painter, body, "暂无 K 线数据", "当前标的与周期暂无可用行情，请稍后重试或切换周期。"
            )

    def _paint_state(
        self,
        painter: QPainter,
        rect: QRectF,
        title: str,
        sub: str = "",
        loading: bool = False,
        warn: bool = False,
    ) -> None:
        cx = rect.center().x()
        top = rect.top()
        h = rect.height()
        cy = top + max(24.0, h * 0.40)
        if loading:
            r = 10.0
            ring = QRectF(cx - r, cy - 44.0, 2.0 * r, 2.0 * r)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._c("border_light"), 2.2))
            painter.drawEllipse(ring)
            ang = int((time.monotonic() * 260.0) % 360.0)
            arc_pen = QPen(self._c("accent"), 2.2)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(ring, int(-ang * 16), int(110 * 16))
        max_title_w = max(80.0, rect.width() - 28.0)
        title_font = self._fonts["state"]
        title_txt = self._fm["state"].elidedText(title, Qt.TextElideMode.ElideRight, int(max_title_w))
        tw = float(self._fm["state"].horizontalAdvance(title_txt))
        painter.setFont(title_font)
        painter.setPen(self._c("warning") if warn else self._c("chart_text"))
        painter.drawText(
            QRectF(cx - tw / 2.0 - 6.0, cy - 12.0, tw + 12.0, 24.0),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            title_txt,
        )
        if sub:
            painter.setFont(self._fonts["state_sub"])
            painter.setPen(self._c("text_secondary"))
            max_w = max(80.0, min(480.0, rect.width() - 36.0))
            sub_rect = QRectF(cx - max_w / 2.0, cy + 14.0, max_w, max(20.0, rect.bottom() - cy - 24.0))
            painter.drawText(
                sub_rect,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                sub,
            )

    # ------------------------------------------------------------------ 回测标记
    def _marker_kind(self, marker: Dict[str, Any]) -> Optional[str]:
        action = str(marker.get("action") or marker.get("kind") or marker.get("type") or "").strip().upper()
        side = str(marker.get("side") or "").strip().lower()
        a = action.replace("-", "_").replace(" ", "_")
        if ("EXIT" in a) or ("CLOSE" in a) or ("FLAT" in a) or ("平" in action):
            return "exit_short" if "SHORT" in a else "exit_long"
        if a in ("BUY", "B", "LONG", "OPEN_LONG", "LONG_ENTRY", "ENTRY_LONG") or side == "buy":
            return "buy"
        if a in ("SELL", "S", "SHORT", "OPEN_SHORT", "SHORT_ENTRY", "ENTRY_SHORT") or side == "sell":
            return "sell"
        if "BUY" in a or "LONG" in a:
            return "buy"
        if "SELL" in a or "SHORT" in a:
            return "sell"
        return None

    def _resolve_markers(
        self, view: Dict[str, Any], layout: Optional[Dict[str, Any]] = None
    ) -> List[Tuple[Dict[str, Any], int, str]]:
        """过滤并映射回测标记 → [(marker, bar_index, kind)]；仅匹配 symbol / timeframe 的画。"""
        out: List[Tuple[Dict[str, Any], int, str]] = []
        if not self._chart_cfg().get("show_trade_markers", True) or not self._markers:
            return out
        for marker in self._markers:
            if not isinstance(marker, dict):
                continue
            msym = marker.get("symbol")
            if msym and str(msym) != self._symbol:
                continue
            mtf = marker.get("timeframe") or self._markers_tf
            if mtf and str(mtf) != self._timeframe:
                continue
            raw_time = marker.get("time")
            if raw_time is None:
                raw_time = marker.get("ts")
            if self._replay_active and raw_time is not None and self._klines:
                # 倒放切片：只显示时间 ≤ 当前回放最后一根的标记（未来标记随回退消失；退出恢复全部）
                _rt = _to_float(raw_time)
                if _rt is not None:
                    if _rt < 100_000_000_000:
                        _rt *= 1000.0
                    if _rt > float(self._klines[-1]["time"]) + 1.0:
                        continue
            bi = self._bar_index_for_time(raw_time) if raw_time is not None else None
            if bi is None:
                continue
            if bi < view["i0"] - 1 or bi > view["i1"] + 1:
                continue
            kind = self._marker_kind(marker)
            if kind is None:
                continue
            out.append((marker, bi, kind))
        return out

    def _paint_markers(self, painter: QPainter, view: Dict[str, Any], layout: Dict[str, Any]) -> None:
        if not self._chart_cfg().get("show_trade_markers", True) or not self._markers:
            return
        bars = self._klines
        pr: QRectF = layout["price_rect"]
        painter.save()
        painter.setClipRect(QRectF(0.0, pr.top() - 1.0, float(layout["W"]), pr.height() + 2.0))
        for marker, bi, kind in self._resolve_markers(view):
            x = view["x_of_index"](bi)
            if x < layout["left"] - 14.0 or x > layout["right"] + 14.0:
                continue
            bar = bars[bi]
            price = _to_float(marker.get("price"))
            py = view["y_of"](price) if price is not None else None
            if kind == "buy":
                anchor = max(view["y_of"](bar["low"]), py) if py is not None else view["y_of"](bar["low"])
                box_w, box_h = 18.0, 15.0
                box_top = anchor + 12.0
                if box_top + box_h > pr.bottom() - 2.0:
                    box_top = pr.bottom() - 2.0 - box_h
                if box_top < pr.top() + 2.0:
                    box_top = pr.top() + 2.0
                apex_y = max(pr.top() + 1.0, min(box_top - 2.0, anchor + 8.0))
                col = self._c("up")
                self._draw_marker_pointer(painter, x, apex_y, box_top, col)
                self._draw_marker_badge(painter, x, box_top, "B", col, box_w, box_h)
            elif kind == "sell":
                anchor = min(view["y_of"](bar["high"]), py) if py is not None else view["y_of"](bar["high"])
                box_w, box_h = 18.0, 15.0
                box_top = anchor - 12.0 - box_h
                if box_top < pr.top() + 2.0:
                    box_top = pr.top() + 2.0
                if box_top + box_h > pr.bottom() - 2.0:
                    box_top = pr.bottom() - 2.0 - box_h
                box_bottom = box_top + box_h
                apex_y = min(pr.bottom() - 1.0, max(box_bottom + 2.0, anchor - 8.0))
                col = self._c("down")
                self._draw_marker_pointer(painter, x, apex_y, box_bottom, col)
                self._draw_marker_badge(painter, x, box_top, "S", col, box_w, box_h)
            else:
                yv = py if py is not None else view["y_of"](bar["close"])
                yv = _clamp(yv, pr.top() + 6.0, pr.bottom() - 6.0)
                col = self._c("down") if kind == "exit_long" else self._c("up")
                r = 5.2
                poly = QPolygonF([
                    QPointF(x, yv - r),
                    QPointF(x + r, yv),
                    QPointF(x, yv + r),
                    QPointF(x - r, yv),
                ])
                painter.setPen(QPen(self._c("chart_bg"), 1.2))
                painter.setBrush(col)
                painter.drawPolygon(poly)
        painter.restore()

    def _draw_marker_pointer(
        self, painter: QPainter, cx: float, apex_y: float, base_y: float, color: QColor
    ) -> None:
        half = 4.2
        poly = QPolygonF([
            QPointF(cx, apex_y),
            QPointF(cx - half, base_y),
            QPointF(cx + half, base_y),
        ])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(poly)

    def _draw_marker_badge(
        self, painter: QPainter, cx: float, top: float, text: str, color: QColor, w: float, h: float
    ) -> None:
        rect = QRectF(cx - w / 2.0, top, w, h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(rect, 3.0, 3.0)
        painter.setFont(self._fonts["mono10b"])
        painter.setPen(self._c("chart_bg"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    # ------------------------------------------------------------------ 深度图布局 / 几何
    def _axis_w_depth(self, data: Optional[Dict[str, Any]] = None) -> float:
        d = data if data is not None else self._depth_data
        total = 0.0
        if d:
            total = max(
                sum(s for _, s in (d.get("bids") or [])),
                sum(s for _, s in (d.get("asks") or [])),
            )
        sample = _fmt_num(total * 1.2 if total > 0 else 12.345, 0 if total >= 1000 else 2)
        w = self._fm["mono10b"].horizontalAdvance(sample) + 18.0
        return float(_clamp(w, 68.0, 104.0))

    def _depth_layout(self) -> Dict[str, Any]:
        W = max(1, int(self.width()))
        H = max(1, int(self.height()))
        left = 10.0
        axis_w = self._axis_w_depth()
        right = max(left + 40.0, float(W) - axis_w)
        time_h = 24.0
        top = 80.0
        plot_bottom = float(H) - time_h
        if plot_bottom - top < 50.0:
            top = max(64.0, plot_bottom - 50.0)
        plot = QRectF(left, top, max(10.0, right - left), max(10.0, plot_bottom - top))
        return {
            "W": W,
            "H": H,
            "left": left,
            "right": right,
            "axis_w": axis_w,
            "top": top,
            "plot_bottom": plot_bottom,
            "plot_rect": plot,
            "row1": 20.0,
            "row2": 43.0,
            "row3": 65.0,
            "header_bottom": 76.0,
            "time_h": time_h,
        }

    def _depth_state(self) -> Optional[str]:
        if not self._symbol:
            return "no_symbol"
        if self._depth_data is not None:
            if not (self._depth_data.get("bids") or self._depth_data.get("asks")):
                return "empty"
            return None
        if self._depth_error:
            return "error"
        if self._depth_busy:
            return "loading"
        if self._depth_loaded:
            return "empty"
        return "loading"

    def _depth_steps(
        self, levels: Sequence[Tuple[float, float]], mid: float
    ) -> List[Tuple[float, float]]:
        """由最优档向外累计，生成阶梯线顶点 (price, cum)；买盘 price 递减、卖盘递增。"""
        pts: List[Tuple[float, float]] = [(float(mid), 0.0)]
        if not levels:
            return pts
        cums: List[float] = []
        running = 0.0
        for _p, size in levels:
            running += float(size)
            cums.append(running)
        pts.append((float(levels[0][0]), 0.0))
        pts.append((float(levels[0][0]), cums[0]))
        for j in range(1, len(levels)):
            pts.append((float(levels[j][0]), cums[j - 1]))
            pts.append((float(levels[j][0]), cums[j]))
        return pts

    def _depth_model(self, layout: Dict[str, Any], data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        plot: QRectF = layout["plot_rect"]
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        if not bids and not asks:
            return None
        mid = self._depth_mid(data)
        last = _to_float(data.get("last_price"), 0.0) or 0.0
        prices = [p for p, _ in bids] + [p for p, _ in asks]
        left_ext = max(0.0, mid - min(prices))
        right_ext = max(0.0, max(prices) - mid)
        half = max(left_ext, right_ext)
        if half <= 0:
            half = max(abs(mid) * 0.001, 1e-9)
        # 最少给一点价格带宽，避免档位极密时曲线贴成一条竖线；该下限要远小于盘口实际跨度，
        # 否则 16 档的 BTC 盘口会被 0.06% 的相对带宽压成中间一条细缝。
        half = max(half * 1.10, abs(mid) * 0.00005, 1e-9)
        x_lo = mid - half
        x_hi = mid + half
        if x_hi <= x_lo:
            x_hi = x_lo + 1e-9
        total_bid = sum(float(s) for _, s in bids)
        total_ask = sum(float(s) for _, s in asks)
        max_total = max(total_bid, total_ask)
        if max_total <= 0:
            return None
        y_pad = max_total * 1.12
        y_ticks, y_step = _nice_ticks(0.0, y_pad, target=6, min_count=4, max_count=8)
        y_hi = y_pad
        if y_ticks:
            y_hi = max(y_pad, y_ticks[-1])
        if y_hi <= 0:
            y_hi = y_pad
        x_ticks, x_step = _nice_ticks(x_lo, x_hi, target=7, min_count=4, max_count=9)
        pdec = max(self._price_prec, _decimals_for_step(x_step))
        qdec = _decimals_for_step(y_step)
        pw = max(1.0, plot.width())
        ph = max(1.0, plot.height())

        def x_of(price: float) -> float:
            return plot.left() + (price - x_lo) / (x_hi - x_lo) * pw

        def y_of(cum: float) -> float:
            return plot.bottom() - (cum / y_hi) * ph

        return {
            "plot": plot,
            "bids": bids,
            "asks": asks,
            "mid": float(mid),
            "last": float(last),
            "x_lo": x_lo,
            "x_hi": x_hi,
            "y_hi": y_hi,
            "x_ticks": x_ticks,
            "y_ticks": y_ticks,
            "pdec": pdec,
            "qdec": qdec,
            "x_of": x_of,
            "y_of": y_of,
            "bid_pts": self._depth_steps(bids, mid),
            "ask_pts": self._depth_steps(asks, mid),
            "total_bid": total_bid,
            "total_ask": total_ask,
            "max_total": max_total,
        }

    def _depth_hover_values(
        self, data: Dict[str, Any], model: Dict[str, Any], pos: Optional[QPointF]
    ) -> Optional[Dict[str, Any]]:
        if pos is None:
            return None
        plot: QRectF = model["plot"]
        if pos.x() < plot.left() or pos.x() > plot.right() or pos.y() < plot.top() or pos.y() > plot.bottom():
            return None
        ratio = (pos.x() - plot.left()) / max(1e-9, plot.width())
        price = model["x_lo"] + ratio * (model["x_hi"] - model["x_lo"])
        mid = float(model["mid"])
        bids = model["bids"]
        asks = model["asks"]
        if price < mid:
            cum = sum(float(s) for p, s in bids if p >= price - 1e-12)
            side, label = "bid", "买盘累计"
            color = self._dc("bid_color", "up")
        elif price > mid:
            cum = sum(float(s) for p, s in asks if p <= price + 1e-12)
            side, label = "ask", "卖盘累计"
            color = self._dc("ask_color", "down")
        else:
            cum, side, label = 0.0, "mid", "中间价"
            color = self._c("chart_axis")
        return {
            "price": float(price),
            "cum": float(cum),
            "side": side,
            "label": label,
            "color": color,
            "x": float(pos.x()),
            "y": float(model["y_of"](cum)),
        }

    # ------------------------------------------------------------------ 深度图绘制
    def _depth_header_tokens(
        self, data: Optional[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        if data is None:
            return [], []
        base = self._base_unit()
        quote = self._quote_unit()
        last = _to_float(data.get("last_price"), 0.0) or 0.0
        mid = self._depth_mid(data)
        spread = _to_float(data.get("spread"), 0.0) or 0.0
        spct = _to_float(data.get("spread_pct"), 0.0) or 0.0
        metrics = [
            self._pair_token(
                "最新价", self._fmt_price(last), value_font="mono11b", value_color="chart_last_price", gap=14.0
            ),
            self._pair_token("点差", self._fmt_price(spread), value_font="mono11", value_color="chart_text", gap=14.0),
            self._pair_token("点差%", _fmt_pct(spct), value_font="mono11", value_color="chart_text", gap=14.0),
            self._pair_token(
                "中间价", self._fmt_price(mid), value_font="mono11", value_color="text_secondary", gap=14.0
            ),
        ]
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        total_bid = sum(float(s) for _, s in bids)
        total_ask = sum(float(s) for _, s in asks)
        max_total = max(total_bid, total_ask)
        bid_color = self._dc("bid_color", "up")
        ask_color = self._dc("ask_color", "down")
        wide = float(self.width()) >= 760.0
        bid_runs = [self._run("买盘累计", "ui10", "muted")]
        if wide and total_bid > 0:
            bid_runs.append(self._run(" " + _fmt_qty_value(total_bid), "mono11", bid_color))
        ask_runs = [self._run("卖盘累计", "ui10", "muted")]
        if wide and total_ask > 0:
            ask_runs.append(self._run(" " + _fmt_qty_value(total_ask), "mono11", ask_color))
        legend: List[Dict[str, Any]] = [
            {"runs": bid_runs, "swatch": bid_color, "gap": 14.0},
            {"runs": ask_runs, "swatch": ask_color, "gap": 14.0},
            self._pair_token("最大量", _fmt_qty_value(max_total, base), gap=14.0),
            self._pair_token("档位数", "%d / %d" % (len(bids), len(asks)), gap=14.0),
        ]
        if bids:
            legend.append(
                self._pair_token("买一", self._fmt_price(bids[0][0]), value_color=bid_color, gap=14.0)
            )
        if asks:
            legend.append(
                self._pair_token("卖一", self._fmt_price(asks[0][0]), value_color=ask_color, gap=14.0)
            )
        if base:
            legend.append(self._pair_token("累计量", "(%s)" % base, value_color="text_secondary", gap=14.0))
        if quote:
            legend.append(self._pair_token("价格", "(%s)" % quote, value_color="text_secondary", gap=14.0))
        return metrics, legend

    def _paint_depth_header(
        self, painter: QPainter, layout: Dict[str, Any], data: Optional[Dict[str, Any]]
    ) -> None:
        W = float(layout["W"])
        left = float(layout["left"])
        right = W - 10.0
        row1 = layout["row1"]
        row2 = layout["row2"]
        row3 = layout["row3"]
        title = "实时深度图 · %s" % (self._display_symbol() or "—")
        fm_title = self._fm["title"]
        full_w = float(fm_title.horizontalAdvance(title))
        max_title_w = max(40.0, right - left - 40.0)
        draw_w = min(full_w, max_title_w)
        painter.setFont(self._fonts["title"])
        painter.setPen(self._c("chart_text"))
        shown = fm_title.elidedText(title, Qt.TextElideMode.ElideRight, int(draw_w)) if full_w > draw_w else title
        painter.drawText(
            QRectF(left, row1 - 12.0, draw_w + 4.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            shown,
        )
        if data is not None:
            btext = str(data.get("source_label") or "")
            bkind = str(data.get("badge_kind") or "neutral")
        else:
            state = self._depth_state()
            if state == "no_symbol":
                btext, bkind = "未选择", "neutral"
            elif state == "loading":
                btext, bkind = "加载中", "neutral"
            elif state == "error":
                btext, bkind = "加载失败", "warn"
            else:
                btext, bkind = "等待盘口", "neutral"
        btok = self._badge_token(btext, bkind, gap=0.0)
        bw = self._token_width(btok)
        bx = left + min(full_w, max_title_w) + 10.0
        if bx + bw <= right:
            self._draw_tokens(painter, [btok], bx, row1, right)
        if data is not None:
            utxt = "更新 " + _fmt_clock(data.get("ts"))
            ufm = self._fm["mono10"]
            uw = float(ufm.horizontalAdvance(utxt))
            ux = right - uw
            if ux > bx + bw + 14.0:
                painter.setFont(self._fonts["mono10"])
                painter.setPen(self._c("text_secondary"))
                painter.drawText(
                    QRectF(ux, row1 - 9.0, uw + 2.0, 18.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    utxt,
                )
                remaining = self._depth_flash_until - time.monotonic()
                alpha = 0.35
                if remaining > 0:
                    alpha = 0.35 + 0.65 * _clamp(remaining / 0.9, 0.0, 1.0)
                dot_col = self._c(
                    "up" if data.get("badge_kind") == "live" else "accent", int(255 * alpha)
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(dot_col)
                painter.drawEllipse(QPointF(ux - 8.0, row1), 3.0, 3.0)
        metrics, legend = self._depth_header_tokens(data)
        if metrics:
            self._draw_tokens(painter, metrics, left, row2, right)
        if legend:
            # 右侧图例：买盘累计 / 卖盘累计 / 最大量 / 档位数 / 买一卖一 / 单位
            legend_w = self._tokens_width(legend)
            if legend_w <= right - left:
                self._draw_tokens(painter, legend, right - legend_w, row3, right)
            else:
                self._draw_tokens(painter, legend, left, row3, right)
        painter.setPen(QPen(self._c("border_light"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(
            QPointF(left, layout["header_bottom"] - 1.0), QPointF(right, layout["header_bottom"] - 1.0)
        )

    def _draw_float_tag(
        self,
        painter: QPainter,
        layout: Dict[str, Any],
        x_center: float,
        y_top: float,
        text: str,
        fg: QColor,
    ) -> None:
        """深度图绘图区内的白底小标签（中间价 / 最新价）。"""
        fm = self._fm["mono10"]
        w = float(fm.horizontalAdvance(text)) + 14.0
        left = float(layout["left"])
        right = float(layout["right"])
        x = _clamp(x_center - w / 2.0, left + 3.0, max(left + 3.0, right - w - 3.0))
        rect = QRectF(x, y_top, w, 18.0)
        painter.setPen(QPen(self._c("border_light"), 1.0))
        painter.setBrush(self._c("chart_bg", 238))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        painter.setFont(self._fonts["mono10"])
        painter.setPen(fg)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_depth(self, painter: QPainter, layout: Dict[str, Any]) -> None:
        data = self._depth_data
        self._paint_depth_header(painter, layout, data)
        plot: QRectF = layout["plot_rect"]
        state = self._depth_state()
        if state is not None or data is None:
            self._paint_depth_state(painter, plot, state or "empty")
            return
        model = self._depth_model(layout, data)
        if model is None:
            self._paint_depth_state(painter, plot, "empty")
            return
        left = plot.left()
        right = plot.right()
        top = plot.top()
        bottom = plot.bottom()
        W = float(layout["W"])
        chart = self._chart_cfg()
        show_grid = bool(chart.get("show_grid", True))
        dash = [4.0, 4.0]
        raw_dash = chart.get("grid_dash")
        if isinstance(raw_dash, (list, tuple)) and len(raw_dash) >= 2:
            try:
                d0 = float(raw_dash[0])
                d1 = float(raw_dash[1])
                if d0 > 0 and d1 > 0:
                    dash = [d0, d1]
            except (TypeError, ValueError):
                pass
        grid_pen = QPen(self._c("chart_grid"), 1.0)
        grid_pen.setDashPattern(dash)
        bid_color = self._dc("bid_color", "up")
        ask_color = self._dc("ask_color", "down")
        bid_fill = self._dc("bid_fill", "up_soft")
        ask_fill = self._dc("ask_fill", "down_soft")

        painter.save()
        painter.setClipRect(plot)
        if show_grid:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(grid_pen)
            for val in model["y_ticks"]:
                y = model["y_of"](val)
                if top - 0.5 <= y <= bottom + 0.5:
                    painter.drawLine(QPointF(left, y), QPointF(right, y))
            for val in model["x_ticks"]:
                x = model["x_of"](val)
                if left - 0.5 <= x <= right + 0.5:
                    painter.drawLine(QPointF(x, top), QPointF(x, bottom))

        # 阶梯线 + 半透明面积（买盘在左、卖盘在右，均从中间价 0 起跳）
        for pts, fill_col, stroke_col in (
            (model["bid_pts"], bid_fill, bid_color),
            (model["ask_pts"], ask_fill, ask_color),
        ):
            if len(pts) < 2:
                continue
            poly = QPolygonF()
            path = QPainterPath()
            for k, (price, cum) in enumerate(pts):
                point = QPointF(model["x_of"](price), model["y_of"](cum))
                poly.append(point)
                if k == 0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
            poly.append(QPointF(model["x_of"](pts[-1][0]), model["y_of"](0.0)))
            grad = QLinearGradient(0.0, top, 0.0, bottom)
            c_top = QColor(fill_col)
            c_top.setAlpha(225)
            c_low = QColor(fill_col)
            c_low.setAlpha(42)
            grad.setColorAt(0.0, c_top)
            grad.setColorAt(1.0, c_low)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawPolygon(poly)
            stroke = QPen(stroke_col, 1.7)
            stroke.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            stroke.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(stroke)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        # 中间价 / 最新价线
        mid_x = model["x_of"](model["mid"])
        mid_pen = QPen(self._c("chart_axis", 150), 1.0)
        mid_pen.setDashPattern([4.0, 4.0])
        painter.setPen(mid_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(mid_x, top), QPointF(mid_x, bottom))
        last = float(model["last"])
        last_x: Optional[float] = None
        if last > 0 and model["x_lo"] <= last <= model["x_hi"]:
            last_x = model["x_of"](last)
        distinct = last_x is not None and abs(last_x - mid_x) >= 2.0
        if distinct and last_x is not None:
            lp = QPen(self._c("chart_last_price", 220), 1.1)
            lp.setDashPattern([2.0, 3.0])
            painter.setPen(lp)
            painter.drawLine(QPointF(last_x, top), QPointF(last_x, bottom))
            self._draw_float_tag(
                painter, layout, mid_x, top + 4.0, "中间价 " + self._fmt_price(model["mid"]), self._c("text_secondary")
            )
            self._draw_float_tag(
                painter, layout, last_x, top + 25.0, "最新价 " + self._fmt_price(last), self._c("chart_last_price")
            )
        else:
            shown_price = last if last > 0 else model["mid"]
            self._draw_float_tag(
                painter,
                layout,
                mid_x,
                top + 4.0,
                "中间价 / 最新价 " + self._fmt_price(shown_price),
                self._c("chart_text"),
            )
        painter.restore()

        # ---- 坐标轴与刻度 ----
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._c("border"), 1.0))
        painter.drawLine(QPointF(right, top), QPointF(right, bottom))
        painter.drawLine(QPointF(left, bottom), QPointF(W, bottom))
        painter.setFont(self._fonts["mono10"])
        for val in model["y_ticks"]:
            y = model["y_of"](val)
            if y < top - 0.5 or y > bottom + 0.5:
                continue
            ly = _clamp(y, top + 7.0, bottom - 7.0)
            painter.setPen(QPen(self._c("border"), 1.0))
            painter.drawLine(QPointF(right, y), QPointF(right + 4.0, y))
            painter.setPen(self._c("chart_axis"))
            painter.drawText(
                QRectF(right + 6.0, ly - 9.0, max(10.0, W - right - 8.0), 18.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                _fmt_num(val, model["qdec"]),
            )
        prev_right = -1e9
        for val in model["x_ticks"]:
            x = model["x_of"](val)
            if x < left - 0.5 or x > right + 0.5:
                continue
            txt = _fmt_num(val, model["pdec"])
            tw = float(self._fm["mono10"].horizontalAdvance(txt))
            painter.setPen(QPen(self._c("border"), 1.0))
            painter.drawLine(QPointF(x, bottom), QPointF(x, bottom + 4.0))
            if x - tw / 2.0 < left + 1.0 or x + tw / 2.0 > right - 1.0:
                continue
            if x - tw / 2.0 < prev_right + 8.0:
                continue
            painter.setPen(self._c("chart_axis"))
            painter.drawText(
                QRectF(x - tw / 2.0 - 3.0, bottom + 3.0, tw + 6.0, 18.0),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                txt,
            )
            prev_right = x + tw / 2.0

        # ---- 十字光标（吸附到累计量曲线）----
        hover = self._depth_hover_values(data, model, self._hover_pos) if self._hover_pos is not None else None
        if hover is not None:
            hx = hover["x"]
            hy = hover["y"]
            ch_pen = QPen(self._c("chart_crosshair", 195), 1.0)
            ch_pen.setDashPattern([4.0, 4.0])
            painter.setPen(ch_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(hx, top), QPointF(hx, bottom))
            painter.drawLine(QPointF(left, hy), QPointF(right, hy))
            painter.setPen(QPen(self._c("chart_bg"), 1.4))
            painter.setBrush(hover["color"])
            painter.drawEllipse(QPointF(hx, hy), 3.5, 3.5)
            # 底部价格标签
            ptext = _fmt_num(hover["price"], model["pdec"])
            ptw = float(self._fm["mono10b"].horizontalAdvance(ptext)) + 14.0
            pxx = _clamp(hx - ptw / 2.0, left, max(left, right - ptw))
            self._draw_time_tag(painter, QRectF(pxx, bottom + 3.0, ptw, 18.0), ptext, self._c("chart_text"))
            # 右轴累计量标签
            ctext = _fmt_num(hover["cum"], max(int(model["qdec"]), 2))
            cy = _clamp(hy, top + 9.0, bottom - 9.0)
            cbg = hover["color"] if hover["side"] != "mid" else self._c("chart_text")
            self._draw_axis_tag(painter, layout, cy, ctext, cbg)
            # 悬浮提示：方向 + 累计量（含 base 单位）
            tip = "%s %s" % (hover["label"], _fmt_qty_value(hover["cum"], self._base_unit()))
            tfm = self._fm["mono10b"]
            tw = float(tfm.horizontalAdvance(tip)) + 16.0
            tx = hx + 12.0
            ty = hy - 30.0
            if tx + tw > right - 4.0:
                tx = hx - 12.0 - tw
            tx = _clamp(tx, left + 4.0, max(left + 4.0, right - tw - 4.0))
            ty = _clamp(ty, top + 4.0, max(top + 4.0, bottom - 26.0))
            trect = QRectF(tx, ty, tw, 22.0)
            tbg = QColor(self._c("chart_text"))
            tbg.setAlpha(238)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tbg)
            painter.drawRoundedRect(trect, 4.0, 4.0)
            painter.setFont(self._fonts["mono10b"])
            painter.setPen(self._c("chart_bg"))
            painter.drawText(trect, Qt.AlignmentFlag.AlignCenter, tip)

        if self._depth_error and data is not None:
            self._paint_warn_banner(painter, plot, "盘口刷新失败 · 显示上次快照 · F5 重试")

    def _paint_depth_state(self, painter: QPainter, plot: QRectF, state: str) -> None:
        if state == "no_symbol":
            self._paint_state(painter, plot, "请选择标的", "从左侧自选列表选择交易对后查看盘口深度。")
        elif state == "loading":
            self._paint_state(
                painter,
                plot,
                "正在加载盘口…",
                "%s · 盘口深度 %d 档" % (self._display_symbol(), self._depth_levels()),
                loading=True,
            )
        elif state == "error":
            sub = (self._depth_error or "盘口数据加载失败") + "\n按 F5 刷新重试"
            self._paint_state(painter, plot, "盘口加载失败", sub, loading=self._depth_busy, warn=True)
        else:
            data = self._depth_data or {}
            if self._depth_error:
                sub = "刷新失败：%s\n稍后将自动重试。" % self._depth_error
            elif self._mode == "backtest":
                sub = "回测合成盘口暂无有效档位，请稍后重试或按 F5 刷新。"
            else:
                sub = "当前订单簿暂无有效档位，稍后将自动重试。"
            self._paint_state(painter, plot, "等待盘口数据…", sub, loading=bool(self._depth_busy))

    # ================================================================== V5.5 绘图 / 模板 / 品种叠加
    def _annotation_patch(self) -> Dict[str, Any]:
        return {
            "drawings": self._drawing_store.to_list(),
            "drawing_templates": [item.to_dict() for item in self._drawing_templates],
            "symbol_overlays": [item.to_dict() for item in self._overlay_specs],
            "default_drawing_style": self._drawing_default_style.to_dict(),
        }

    def _sync_annotations_from_ui(self) -> None:
        """Apply externally supplied ui.chart annotations without losing selection unnecessarily."""
        chart = self._chart_cfg()
        old_selected = self._drawing_store.selected_id
        drawings = normalize_drawings(chart.get("drawings"))
        if [item.to_dict() for item in drawings] != self._drawing_store.to_list():
            self._cancel_drawing_gesture(update=False)
            self._drawing_store.replace(drawings)
            if self._drawing_store.get(old_selected) is not None:
                self._drawing_store.select(old_selected)
        templates = normalize_templates(chart.get("drawing_templates"))
        self._drawing_templates = templates
        overlays = normalize_overlays(chart.get("symbol_overlays", chart.get("overlays")))
        if [item.to_dict() for item in overlays] != [item.to_dict() for item in self._overlay_specs]:
            self._overlay_specs = overlays
            valid_ids = {item.id for item in overlays}
            for overlay_id in list(self._overlay_data):
                if overlay_id not in valid_ids:
                    self._overlay_data.pop(overlay_id, None)
            self._overlay_revision += 1
            self._sync_overlay_requests()
            self._apply_timer_plan()
        self._drawing_default_style = DrawingStyle.from_dict(chart.get("default_drawing_style"))
        self._drawing_toolbar_visible = bool(chart.get("drawing_toolbar_visible", True))
        self._sync_drawing_toolbar_visibility()
        self._sync_drawing_snap_controls()

    def _persist_annotations(self) -> None:
        """Persist only annotation keys; never overwrite unrelated ui.chart settings."""
        patch = self._annotation_patch()
        chart = self._chart_cfg()
        chart.update(copy.deepcopy(patch))
        bridge = self._bridge
        if bridge is not None and callable(getattr(bridge, "update_ui", None)):
            try:
                bridge.update_ui({"chart": copy.deepcopy(patch)})
            except Exception as exc:
                self._show_hud("绘图配置保存失败：%s" % (str(exc) or "未知错误"), 2.4)
                try:
                    self.errorOccurred.emit("绘图配置保存失败：%s" % (str(exc) or "未知错误"))
                except Exception:
                    pass
        # MainWindow already listens to this signal for ui.chart updates.  Reusing it
        # keeps persistence/lifecycle integration out of the forbidden controller/window files.
        try:
            self.customIndicatorsChanged.emit(copy.deepcopy(self._ui))
        except Exception:
            pass
        try:
            self.drawingsChanged.emit({"drawings": copy.deepcopy(patch["drawings"])})
            self.overlaysChanged.emit({"symbol_overlays": copy.deepcopy(patch["symbol_overlays"])})
        except Exception:
            pass
        self._base_cache_key = None
        self.update()

    def get_drawings(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self._drawing_store.to_list())

    @property
    def drawings(self) -> List[Dict[str, Any]]:
        return self.get_drawings()

    @property
    def drawing_tool(self) -> str:
        return self._drawing_tool

    @property
    def selected_drawing_id(self) -> Optional[str]:
        return self._drawing_store.selected_id

    def set_drawings(self, drawings: Any, *, persist: bool = True) -> List[Dict[str, Any]]:
        self._cancel_drawing_gesture(update=False)
        self._drawing_store.replace(drawings if isinstance(drawings, (list, tuple)) else [])
        self._drawing_base_hidden_id = None
        if persist:
            self._persist_annotations()
        else:
            self._base_cache_key = None
            self.update()
        return self.get_drawings()

    def add_drawing(
        self,
        kind: Any,
        points: Sequence[Any],
        *,
        style: Any = None,
        text: str = "",
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if "id" in kwargs and "drawing_id" not in kwargs:
            kwargs["drawing_id"] = kwargs.pop("id")
        new_style = style if style is not None else copy.deepcopy(self._drawing_default_style)
        if style is None and str(kind).strip().lower() in ("text", "textbox", "note"):
            new_style.fill_opacity = max(0.82, float(new_style.fill_opacity))
        drawing = create_drawing(
            kind,
            points,
            style=new_style,
            text=text,
            **kwargs,
        )
        self._drawing_store.add(drawing)
        self._persist_annotations()
        return drawing.to_dict()

    def select_drawing(self, drawing_id: Any) -> bool:
        changed = self._drawing_store.select(drawing_id)
        self.update()
        return changed

    def update_drawing(self, drawing_id: str, **changes: Any) -> Optional[Dict[str, Any]]:
        current = self._drawing_store.get(drawing_id)
        if current is None:
            return None
        raw = current.to_dict()
        for key, value in changes.items():
            if key in ("kind", "type"):
                raw["kind"] = value
            elif key in ("points", "anchors"):
                raw["points"] = value
            elif key == "style" and isinstance(value, dict):
                raw["style"] = {**raw.get("style", {}), **value}
            elif key in ("color", "width", "line_width", "opacity", "alpha", "fill_color", "fill_opacity", "line_style"):
                raw["style"][key] = value
            else:
                raw[key] = value
        try:
            updated = Drawing.from_dict(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if not self._drawing_store.update(drawing_id, updated):
            return None
        self._persist_annotations()
        return updated.to_dict()

    def delete_drawing(self, drawing_id: Any = None) -> bool:
        key = str(drawing_id or self._drawing_store.selected_id or "")
        removed = self._drawing_store.remove(key)
        if removed:
            if self._drawing_base_hidden_id == key:
                self._drawing_base_hidden_id = None
            self._persist_annotations()
        return removed

    def delete_selected_drawing(self) -> bool:
        return self.delete_drawing(self._drawing_store.selected_id)

    def clear_drawings(self) -> None:
        self._cancel_drawing_gesture(update=False)
        self._drawing_store.clear()
        self._drawing_base_hidden_id = None
        self._persist_annotations()

    def set_drawing_tool(self, tool: Any, *, persist: bool = False) -> str:
        aliases = {
            "trendline": "trend", "line": "trend", "rect": "rectangle", "box": "rectangle",
            "oval": "ellipse", "fibonacci": "fib", "fib_retracement": "fib", "textbox": "text", "text_box": "text",
            "hline": "horizontal", "horizontal_line": "horizontal",
            "delete": "select", "pan": "select",
        }
        key = str(tool or "select").strip().lower().replace("-", "_").replace(" ", "_")
        key = aliases.get(key, key)
        if key not in ("select", "trend", "horizontal", "rectangle", "ellipse", "fib", "text", "eraser"):
            key = "select"
        if self._drawing_gesture is not None and key != self._drawing_tool:
            self._cancel_drawing_gesture(update=False)
        self._drawing_tool = key
        self._chart_cfg()["drawing_tool"] = key
        self._sync_drawing_tool_buttons()
        if key == "select":
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)
        if persist:
            self._persist_annotations()
        self.update()
        return key

    def cancel_drawing(self) -> None:
        self._cancel_drawing_gesture(update=False)
        self._drawing_tool = "select"
        self._chart_cfg()["drawing_tool"] = "select"
        self._sync_drawing_tool_buttons()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_drawing_style(self, style: Any, drawing_id: Any = None, *, persist: bool = True) -> Dict[str, Any]:
        normalized = style if isinstance(style, DrawingStyle) else DrawingStyle.from_dict(style)
        target_id = str(drawing_id or self._drawing_store.selected_id or "")
        target = self._drawing_store.get(target_id)
        if target is not None:
            updated = target.clone()
            updated.style = copy.deepcopy(normalized)
            self._drawing_store.update(target.id, updated)
        else:
            self._drawing_default_style = copy.deepcopy(normalized)
        if persist:
            self._persist_annotations()
        else:
            self.update()
        return normalized.to_dict()

    def edit_drawing_text(self, drawing_id: str, text: Any) -> Optional[Dict[str, Any]]:
        return self.update_drawing(drawing_id, text=str(text or ""))

    def edit_selected_text(self, text: Any = None) -> Optional[Dict[str, Any]]:
        selected = self._drawing_store.selected
        if selected is None or selected.kind != "text":
            return None
        if text is None:
            return self._open_text_editor(selected)
        return self.edit_drawing_text(selected.id, text)

    def list_drawing_templates(self) -> List[Dict[str, Any]]:
        return [item.to_dict() for item in builtin_templates() + self._drawing_templates]

    def save_drawing_template(self, name: str, *, description: str = "") -> Dict[str, Any]:
        self._drawing_templates, template = save_template(
            self._drawing_templates, name, list(self._drawing_store), description=description,
        )
        self._persist_annotations()
        return template.to_dict()

    def load_drawing_template(
        self, template_id: str, *, replace: bool = True, preserve_ids: bool = False,
    ) -> List[Dict[str, Any]]:
        template = find_template(list(builtin_templates()) + self._drawing_templates, template_id)
        if template is None:
            raise KeyError("未知图形模板：%s" % template_id)
        layout = self._kline_layout()
        view = self._kline_view(layout) if self._klines else None
        if view is not None:
            reference_time = float(self._bar_times[-1])
            price_low, price_high = float(view["base_lo"]), float(view["base_hi"])
        else:
            reference_time = time.time() * 1000.0
            price_low, price_high = 0.0, 1.0
        loaded = template.instantiate(
            reference_time=reference_time,
            timeframe_ms=self._tf_ms(),
            price_low=price_low,
            price_high=price_high,
            preserve_ids=preserve_ids,
        )
        if replace:
            self._drawing_store.replace(loaded)
        else:
            for drawing in loaded:
                self._drawing_store.add(drawing)
        self._persist_annotations()
        return self.get_drawings()

    def delete_drawing_template(self, template_id: str) -> bool:
        self._drawing_templates, removed = delete_template(self._drawing_templates, template_id)
        if removed:
            self._persist_annotations()
        return removed

    def _has_independent_overlays(self) -> bool:
        return any(item.enabled and item.mode == "independent" for item in self._overlay_specs)

    def add_overlay(
        self,
        symbol: str,
        timeframe: Optional[str] = None,
        *,
        mode: str = "normalized",
        color: Optional[str] = None,
        enabled: bool = True,
        persist: bool = True,
        load: bool = True,
    ) -> Dict[str, Any]:
        sym = str(symbol or "").strip().upper()
        tf = str(timeframe or self._timeframe or "15m").strip().lower()
        if not sym:
            raise ValueError("叠加标的不能为空")
        if tf not in TF_MS:
            raise ValueError("不支持的叠加周期：%s" % tf)
        if sym == str(self._symbol or "").upper() and tf == self._timeframe:
            raise ValueError("不能把主图当前标的/周期重复添加为叠加")
        normalized_mode = normalize_overlay_mode(mode)
        existing = next((item for item in self._overlay_specs if item.symbol == sym and item.timeframe == tf), None)
        if existing is not None:
            existing.mode = normalized_mode
            existing.enabled = bool(enabled)
            if color:
                existing.color = color
            overlay = existing
        else:
            if len(self._overlay_specs) >= 8:
                raise ValueError("最多同时添加 8 个品种叠加")
            palette = ("#8B5CF6", "#F59E0B", "#0EA5E9", "#EC4899", "#84CC16", "#F97316", "#14B8A6", "#6366F1")
            overlay = SymbolOverlay(
                symbol=sym,
                timeframe=tf,
                mode=normalized_mode,
                enabled=bool(enabled),
                color=color or palette[len(self._overlay_specs) % len(palette)],
            )
            self._overlay_specs.append(overlay)
        self._overlay_revision += 1
        if persist:
            self._persist_annotations()
        else:
            self._base_cache_key = None
            self.update()
        if load and overlay.enabled:
            self._request_overlay(overlay.id, force=True)
        self._apply_timer_plan()
        return overlay.to_dict()

    def remove_overlay(self, overlay_id: str) -> bool:
        key = str(overlay_id or "")
        before = len(self._overlay_specs)
        self._overlay_specs = [item for item in self._overlay_specs if item.id != key]
        self._overlay_data.pop(key, None)
        if len(self._overlay_specs) != before:
            self._overlay_revision += 1
            self._persist_annotations()
            self._apply_timer_plan()
            return True
        return False

    def set_overlay_enabled(self, overlay_id: str, enabled: Any) -> bool:
        overlay = next((item for item in self._overlay_specs if item.id == str(overlay_id or "")), None)
        if overlay is None:
            return False
        overlay.enabled = bool(enabled)
        self._overlay_revision += 1
        self._persist_annotations()
        if overlay.enabled:
            self._request_overlay(overlay.id, force=True)
        self._apply_timer_plan()
        return True

    def update_overlay(self, overlay_id: str, **changes: Any) -> Optional[Dict[str, Any]]:
        overlay = next((item for item in self._overlay_specs if item.id == str(overlay_id or "")), None)
        if overlay is None:
            return None
        raw = overlay.to_dict()
        raw.update(changes)
        try:
            updated = SymbolOverlay.from_dict(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if updated.timeframe not in TF_MS:
            return None
        if any(other.id != overlay.id and other.symbol == updated.symbol and other.timeframe == updated.timeframe for other in self._overlay_specs):
            return None
        index = self._overlay_specs.index(overlay)
        self._overlay_specs[index] = updated
        self._overlay_data.pop(overlay.id, None)
        self._overlay_revision += 1
        self._persist_annotations()
        if updated.enabled:
            self._request_overlay(updated.id, force=True)
        self._apply_timer_plan()
        return updated.to_dict()

    def overlay_snapshot(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for overlay in self._overlay_specs:
            state = self._overlay_data.get(overlay.id) or {}
            item = overlay.to_dict()
            bars = state.get("bars") or []
            values = series_values(bars, overlay.mode)
            item.update({
                "loading": bool(state.get("busy")),
                "error": str(state.get("error") or ""),
                "bars": len(bars),
                "last_value": float(values[-1].value) if values else None,
            })
            out.append(item)
        return out

    # Stable, descriptive aliases for external toolbar/controller integrations.
    def set_tool(self, tool: Any, *, persist: bool = False) -> str:
        return self.set_drawing_tool(tool, persist=persist)

    def save_template(self, name: str, *, description: str = "") -> Dict[str, Any]:
        return self.save_drawing_template(name, description=description)

    def load_template(self, template_id: str, *, replace: bool = True, preserve_ids: bool = False) -> List[Dict[str, Any]]:
        return self.load_drawing_template(template_id, replace=replace, preserve_ids=preserve_ids)

    def add_symbol_overlay(self, symbol: str, timeframe: Optional[str] = None, **kwargs: Any) -> Dict[str, Any]:
        return self.add_overlay(symbol, timeframe, **kwargs)

    def remove_symbol_overlay(self, overlay_id: str) -> bool:
        return self.remove_overlay(overlay_id)

    def toggle_overlay(self, overlay_id: str, enabled: Any = None) -> bool:
        overlay = next((item for item in self._overlay_specs if item.id == str(overlay_id or "")), None)
        if overlay is None:
            return False
        return self.set_overlay_enabled(overlay.id, (not overlay.enabled) if enabled is None else enabled)

    def get_overlays(self) -> List[Dict[str, Any]]:
        return self.overlay_snapshot()

    def clear_overlays(self) -> None:
        self._overlay_specs = []
        self._overlay_data = {}
        self._overlay_revision += 1
        self._persist_annotations()
        self._apply_timer_plan()

    def _request_overlay(self, overlay_id: str, *, force: bool = False) -> None:
        overlay = next((item for item in self._overlay_specs if item.id == str(overlay_id or "")), None)
        bridge = self._bridge
        if overlay is None or not overlay.enabled or self._stopped:
            return
        state = self._overlay_data.setdefault(overlay.id, {"bars": [], "times": [], "busy": False, "error": ""})
        if state.get("busy") and not force:
            return
        if bridge is None or not callable(getattr(bridge, "klines", None)):
            state["busy"] = False
            state["error"] = "行情桥不可用"
            self._overlay_revision += 1
            self.update()
            return
        self._overlay_seq += 1
        seq = self._overlay_seq
        state["busy"] = True
        state["seq"] = seq
        state["error"] = ""
        self._overlay_revision += 1
        self.update()
        limit = int(_clamp(_to_float(self._chart_cfg().get("history_bars"), 420) or 420.0, 20.0, float(_MAX_KLINE_LIMIT)))
        limit_arg: Any = "all" if self._all_history_mode else limit

        def job() -> Any:
            return bridge.klines(overlay.symbol, overlay.timeframe, limit_arg)

        try:
            run_async(
                job,
                on_ok=lambda payload: self._on_overlay_ok(overlay.id, seq, payload),
                on_error=lambda msg, info: self._on_overlay_err(overlay.id, seq, msg, info),
                on_done=lambda: self._on_overlay_done(overlay.id, seq),
                owner=self,
            )
        except Exception as exc:
            state["busy"] = False
            state["error"] = str(exc) or "叠加请求启动失败"
            self._overlay_revision += 1
            self.update()

    # ------------------------------------------------------------------ 十字光标信号
    def _clear_hover(self) -> None:
        had = self._hover_pos is not None
        self._hover_pos = None
        if had and not self._stopped:
            self._emit_crosshair_payload()

    def _emit_crosshair_payload(self) -> None:
        if self._stopped:
            return
        try:
            if self._depth_mode:
                data = self._depth_data
                if data is not None and self._hover_pos is not None:
                    layout = self._depth_layout()
                    model = self._depth_model(layout, data)
                    if model is not None:
                        hov = self._depth_hover_values(data, model, self._hover_pos)
                        if hov is not None:
                            self._emit_crosshair({
                                "kind": "depth",
                                "active": True,
                                "symbol": self._symbol,
                                "timeframe": self._timeframe,
                                "price": hov["price"],
                                "cum": hov["cum"],
                                "side": hov["side"],
                                "label": hov["label"],
                                "last_price": data.get("last_price"),
                                "mid": model["mid"],
                            })
                            return
                self._emit_crosshair({"kind": "depth", "active": False, "symbol": self._symbol, "timeframe": self._timeframe})
                return
            if not self._klines or self._hover_pos is None or not self._symbol:
                self._emit_crosshair({"kind": "kline", "active": False, "symbol": self._symbol, "timeframe": self._timeframe})
                return
            layout = self._kline_layout()
            view = self._kline_view(layout)
            hov = self._hover_from_pos(view, layout, self._hover_pos)
            if hov is None:
                self._emit_crosshair({"kind": "kline", "active": False, "symbol": self._symbol, "timeframe": self._timeframe})
                return
            idx = hov["index"]
            bar = self._klines[idx]
            prev = self._klines[idx - 1]["close"] if idx > 0 else bar["open"]
            chg = ((bar["close"] - prev) / prev * 100.0) if prev > 0 else 0.0
            self._emit_crosshair({
                "kind": "kline",
                "active": True,
                "symbol": self._symbol,
                "timeframe": self._timeframe,
                "index": idx,
                "time": bar["time"],
                "open": bar["open"],
                "high": bar["high"],
                "low": bar["low"],
                "close": bar["close"],
                "volume": bar["volume"],
                "change_pct": chg,
                "incomplete": bool(self.is_bar_incomplete(idx)),
                "price": hov["price"],
                "x": hov["x"],
                "y": hov["y"],
            })
        except Exception:
            pass

    # ------------------------------------------------------------------ 鼠标 / 滚轮交互
    def _handle_hover(self, pos: QPointF) -> None:
        if self._drawing_gesture is not None:
            return
        if self._depth_mode:
            inside = False
            if self._depth_data is not None and (self._depth_data.get("bids") or self._depth_data.get("asks")):
                layout = self._depth_layout()
                inside = bool(layout["plot_rect"].contains(pos))
            if inside:
                self._hover_pos = QPointF(pos)
                self.setCursor(Qt.CursorShape.CrossCursor)
            else:
                self._hover_pos = None
                if not self._dragging:
                    self.unsetCursor()
            self._emit_crosshair_payload()
            self.update()
            return
        if not self._klines or not self._symbol:
            self._hover_pos = None
            if not self._dragging:
                self.unsetCursor()
            self._emit_crosshair_payload()
            self.update()
            return
        layout = self._kline_layout()
        view = self._kline_view(layout)
        hov = self._hover_from_pos(view, layout, pos)
        hover_id: Optional[str] = None
        cursor = Qt.CursorShape.CrossCursor
        if self._drawing_tool in ("select", "eraser"):
            hover_id = self._drawing_hit_at(pos, layout, view)
            if hover_id and self._drawing_tool == "select":
                cursor = Qt.CursorShape.SizeAllCursor
        self._drawing_hover_id = hover_id
        if hov is None:
            self._hover_pos = None
            if not self._dragging:
                self.unsetCursor()
        else:
            self._hover_pos = QPointF(pos)
            self.setCursor(cursor)
        self._emit_crosshair_payload()
        self.update()

    def _drag_to(self, pos: QPointF) -> None:
        if not self._klines or not self._symbol:
            return
        self._clamp_view()
        layout = self._drag_layout
        if layout is None or abs(float(layout.get("W") or 0.0) - float(self.width())) > 0.5:
            layout = self._kline_layout()
            self._drag_layout = layout
        if self._drag_last is None:
            self._drag_last = QPointF(pos)
            return
        dx = float(pos.x() - self._drag_last.x())
        dy = float(pos.y() - self._drag_last.y())
        if abs(dx) + abs(dy) > 1e-9:
            pr: QRectF = layout["price_rect"]
            n = len(self._klines)
            max_off = self._max_right_offset(pr.width(), n, self._spacing)
            # 向右拖 dx>0 → right_offset 增大 → 看到更早数据；向左拖回到最新。
            self._right_offset = _clamp(self._right_offset + dx / self._spacing, float(self._drag_min_ro), max_off)
            # 向下拖 dy>0 → 内容下移（价格视窗向上平移）。
            lim = 3.0 * max(1.0, float(self.height()))
            self._price_shift_px = _clamp(self._price_shift_px + dy, -lim, lim)
            self._drag_last = QPointF(pos)
            self._hover_pos = None
            self.update()

    def _finish_drag(self, pos: Optional[QPointF]) -> None:
        self._dragging = False
        self._drag_last = None
        self._drag_preview_ready = False
        self._drag_preview_active = False
        self._drag_layout = None
        self._flush_drag_pending()
        if pos is not None:
            self._handle_hover(QPointF(pos))
        else:
            self._hover_pos = None
            self.unsetCursor()
            self._emit_crosshair_payload()
            self.update()

    def _flush_drag_pending(self) -> None:
        """拖拽结束：应用拖拽期间延迟的最新 live payload（或错误）；轮询/seq 语义保持。"""
        payload = self._drag_pending_payload
        pkey = self._drag_pending_key
        pseq = self._drag_pending_seq
        perr = self._drag_pending_error
        self._drag_pending_payload = None
        self._drag_pending_key = None
        self._drag_pending_seq = -1
        self._drag_pending_error = None
        if self._stopped or self._replay_active:
            return
        curkey = (self._symbol, self._timeframe, self._mode)
        try:
            if perr is not None and int(perr[0]) == int(self._kline_active_seq):
                self._on_kline_err(int(perr[0]), perr[1], perr[2])
            if (
                payload is not None and pkey == curkey
                and int(pseq) == int(self._kline_active_seq)
                and not self._kline_busy
            ):
                self._on_kline_ok(int(pseq), payload, _force=True)
        except Exception:
            pass

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        if self._dragging or self._drawing_gesture is not None:
            return
        try:
            pos = event.position()
        except Exception:
            return
        self._handle_hover(QPointF(pos))

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        if self._dragging or self._drawing_gesture is not None:
            return
        self._drawing_hover_id = None
        if self._hover_pos is not None:
            self._hover_pos = None
            self._emit_crosshair_payload()
        self.unsetCursor()
        self.update()

    def event(self, event: Any) -> bool:
        # 当测试显式设置 WA_TransparentForMouseEvents 时，连顶层窗口收到的真实鼠标事件也丢弃，
        # 避免真实桌面鼠标移动覆盖 scripted hover（直接调用 mouseMoveEvent 等 handler 的测试不受影响）。
        # 正常实例未设置该属性，仍完整接收真实鼠标/滚轮事件。
        try:
            if QWidget.testAttribute(self, Qt.WidgetAttribute.WA_TransparentForMouseEvents):
                et = event.type()
                if et in (
                    QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                    QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel, QEvent.Type.Enter,
                    QEvent.Type.Leave, QEvent.Type.HoverEnter, QEvent.Type.HoverLeave,
                    QEvent.Type.HoverMove, QEvent.Type.ContextMenu,
                ):
                    return False
        except Exception:
            pass
        return super().event(event)

    def keyPressEvent(self, event: Any) -> None:
        try:
            if self._replay_active and event.key() == Qt.Key.Key_Escape:
                self.stop_replay()
                event.accept()
                return
        except Exception:
            pass
        try:
            if event.key() == Qt.Key.Key_Escape:
                self.cancel_drawing()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._drawing_store.selected_id:
                self.delete_selected_drawing()
                event.accept()
                return
        except Exception:
            pass
        try:
            super().keyPressEvent(event)
        except Exception:
            pass

    # ------------------------------------------------------------------ v5.2 Pine 仪表盘「指标设置」按钮 / 独立设置窗口
    def _sync_pine_settings_buttons(self) -> None:
        """按头部 Pine 表格按钮布局同步子控件 QPushButton（位于 SMC Dashboard 左侧，随窗口缩放移动）。"""
        try:
            lay = self._kline_layout()
            entries = list(lay.get("pine_table_buttons") or [])
        except Exception:
            entries = []
        try:
            while len(self._pine_settings_buttons) < len(entries):
                b = QPushButton("⚙ 指标设置", self)
                b.setObjectName("pineIndicatorSettingsBtn")
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setAccessibleName("指标设置")
                b.clicked.connect(self._on_pine_settings_button_clicked)
                self._pine_settings_buttons.append(b)
            for i, b in enumerate(self._pine_settings_buttons):
                if i < len(entries):
                    ent = entries[i]
                    rect = ent["rect"]
                    b.setGeometry(int(round(rect.x())), int(round(rect.y())), int(round(rect.width())), int(round(rect.height())))
                    b.setProperty("specIndex", int(ent.get("spec_index", -1)))
                    b.setProperty("indicatorName", str(ent.get("name") or "Pine 指标"))
                    b.setText("⚙ 指标设置")
                    b.setToolTip("打开 %s 指标设置（独立窗口：输入 / 样式 / 可见范围）" % str(ent.get("name") or "Pine 指标"))
                    b.show()
                    b.raise_()
                else:
                    b.hide()
            if entries:
                p = theme.palette(self._ui)
                qss = (
                    "QPushButton#pineIndicatorSettingsBtn { background: %(panel)s; color: %(text)s; border: 1px solid %(border)s;"
                    " border-radius: 5px; font-size: 11px; font-weight: 600; padding: 2px 6px; }"
                    " QPushButton#pineIndicatorSettingsBtn:hover { background: %(accent_soft)s; color: %(accent)s; border-color: %(accent)s; }"
                    " QPushButton#pineIndicatorSettingsBtn:pressed { background: %(accent_soft)s; }"
                ) % {
                    "panel": p.get("panel", "#FFFFFF"), "text": p.get("text", "#1D2633"),
                    "border": p.get("border", "#C7D0DB"), "accent": p.get("accent", "#1F6FD6"),
                    "accent_soft": p.get("accent_soft", "#E4EFFF"),
                }
                for b in self._pine_settings_buttons:
                    b.setStyleSheet(qss)
        except Exception:
            pass

    def _on_pine_settings_button_clicked(self) -> None:
        try:
            sender = QObject.sender(self)
            idx = int(sender.property("specIndex")) if sender is not None and sender.property("specIndex") is not None else -1
        except Exception:
            idx = -1
        self._open_pine_indicator_settings(idx)

    def _open_pine_indicator_settings(self, spec_index: int) -> Any:
        """打开指定自定义 Pine 指标的独立设置窗口（非模态；按钮/测试共用）。"""
        raw = self._chart_cfg().get("custom_indicators")
        raw = raw if isinstance(raw, list) else []
        idx = int(spec_index) if isinstance(spec_index, (int, float)) else -1
        if not (0 <= idx < len(raw)) or not isinstance(raw[idx], dict):
            idx = -1
            for i, it in enumerate(raw):
                if isinstance(it, dict) and (str(it.get("engine") or "").lower() == "pine" or it.get("pine_code")):
                    idx = i
                    break
        if idx < 0:
            return None
        try:
            from .pine_indicator_settings import PineIndicatorSettingsDialog
            dlg = PineIndicatorSettingsDialog(
                self._bridge, self._ui, self, parent=QWidget.window(self), spec_index=idx,
            )
            dlg.changed.connect(self._on_pine_settings_ui_changed)
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            self._pine_settings_dialog = dlg
            return dlg
        except Exception as exc:
            try:
                self.errorOccurred.emit("无法打开指标设置：%s" % (str(exc) or "未知错误"))
            except Exception:
                pass
            return None

    def _on_pine_settings_ui_changed(self, new_ui: Any) -> None:
        if isinstance(new_ui, dict) and new_ui:
            self._ui = new_ui
        try:
            self._sync_pine_settings_buttons()
        except Exception:
            pass
        self.update()

    def mousePressEvent(self, event: Any) -> None:
        # 顶部标的名数据层折叠开关：与文本同高的圆角方形按钮。
        if event.button() == Qt.MouseButton.LeftButton and not self._depth_mode:
            try:
                layout = self._kline_layout()
                rect = layout.get("header_toggle_rect")
                if rect is not None and rect.adjusted(-3.0, -3.0, 3.0, 3.0).contains(event.position()):
                    self._toggle_header_collapsed()
                    event.accept()
                    return
                expand_rect = layout.get("drawing_toolbar_expand_rect")
                if expand_rect is not None and expand_rect.adjusted(-3.0, -3.0, 3.0, 3.0).contains(event.position()):
                    self._toggle_drawing_toolbar()
                    event.accept()
                    return
            except Exception:
                pass
        # v5.2：回放日期轴进度条拖动（优先于图表平移/十字线）
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not self._depth_mode
            and self._replay_active
            and self._klines
        ):
            try:
                _lay = self._kline_layout()
                _sr = _lay.get("replay_scrub_rect")
                if _sr is not None and _sr.adjusted(-4.0, -2.0, 4.0, 2.0).contains(event.position()):
                    self._begin_replay_scrub(float(event.position().x()))
                    event.accept()
                    return
            except Exception:
                pass
        # V5.5：绘图工具优先于图表平移；选择工具命中图形时才拦截拖动。
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not self._depth_mode
            and self._symbol
            and self._klines
        ):
            layout = self._kline_layout()
            view = self._kline_view(layout)
            pos = event.position()
            pr: QRectF = layout["price_rect"]
            if pr.contains(pos):
                tool = self._drawing_tool
                if tool == "eraser":
                    hit_id = self._drawing_hit_at(pos, layout, view)
                    if hit_id:
                        self.delete_drawing(hit_id)
                        self._show_hud("图形已删除", 0.8)
                    event.accept()
                    return
                if tool == "text":
                    self._begin_drawing_create("text", pos, layout, view)
                    event.accept()
                    return
                if tool != "select":
                    self._begin_drawing_create(tool, pos, layout, view)
                    event.accept()
                    return
                handle = self._drawing_handle_at(pos, layout, view)
                if handle is not None:
                    drawing = self._drawing_store.get(handle[0])
                    if drawing is not None:
                        if drawing.locked:
                            self._show_hud("图形已锁定，不能缩放", 1.0)
                        else:
                            self._begin_drawing_resize(drawing, handle[1], pos, layout, view)
                        event.accept()
                        return
                hit_id = self._drawing_hit_at(pos, layout, view)
                if hit_id:
                    drawing = self._drawing_store.get(hit_id)
                    self._drawing_store.select(hit_id)
                    if drawing is not None:
                        if drawing.locked:
                            self._show_hud("图形已锁定", 0.9)
                        else:
                            self._begin_drawing_press(drawing, pos, layout, view)
                    self.update()
                    event.accept()
                    return
                self._drawing_store.select(None)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and not self._depth_mode
            and self._symbol
            and self._klines
        ):
            layout = self._kline_layout()
            pos = event.position()
            if pos.y() >= layout["top"] - 2.0 and pos.y() <= float(layout["H"]) and pos.x() >= 0.0:
                self._dragging = True
                self._drag_last = QPointF(pos)
                self._drag_layout = layout
                self._begin_drag_preview_base()
                # 默认从最新（ro=0）开始拖时，向左拖回到最新即停；若刚用滚轮锚定出
                # 额外右侧空白（ro<0），本次拖拽不会继续加大空白，只允许向右回看历史。
                self._drag_min_ro = min(0.0, float(self._right_offset))
                if self._hover_pos is not None:
                    self._hover_pos = None
                    self._emit_crosshair_payload()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position()
        if self._drawing_press is not None:
            press = self._drawing_press
            start = QPointF(press.get("pos") or QPointF(0, 0))
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._cancel_drawing_press()
            elif abs(pos.x() - start.x()) + abs(pos.y() - start.y()) > 4.0:
                self._cancel_drawing_press()
                drawing = self._drawing_store.get(str(press.get("drawing_id") or ""))
                layout, view = self._drawing_layout_view()
                if drawing is not None and layout is not None and view is not None:
                    self._begin_drawing_move(drawing, start, layout, view)
                    self._update_drawing_gesture(pos)
                    event.accept()
                    return
        if self._replay_scrub_dragging:
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._finish_replay_scrub()
                event.accept()
                return
            self._replay_scrub_to_x(float(pos.x()))
            event.accept()
            return
        if self._drawing_gesture is not None:
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._finish_drawing_gesture(QPointF(pos))
                event.accept()
                return
            self._update_drawing_gesture(QPointF(pos))
            event.accept()
            return
        if self._dragging:
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._finish_drag(QPointF(pos))
                event.accept()
                return
            self._drag_to(QPointF(pos))
            event.accept()
            return
        if not self._depth_mode:
            try:
                layout = self._kline_layout()
                rect = layout.get("header_toggle_rect")
                expand_rect = layout.get("drawing_toolbar_expand_rect")
                if (rect is not None and rect.adjusted(-3.0, -3.0, 3.0, 3.0).contains(pos)) or (
                    expand_rect is not None and expand_rect.adjusted(-3.0, -3.0, 3.0, 3.0).contains(pos)
                ):
                    if QWidget.cursor(self).shape() != Qt.CursorShape.PointingHandCursor:
                        self.setCursor(Qt.CursorShape.PointingHandCursor)
                elif QWidget.cursor(self).shape() == Qt.CursorShape.PointingHandCursor:
                    self.unsetCursor()
            except Exception:
                pass
        if self._replay_active and not self._dragging:
            try:
                _sr = self._kline_layout().get("replay_scrub_rect")
                if _sr is not None and _sr.adjusted(-4.0, -2.0, 4.0, 2.0).contains(pos):
                    if QWidget.cursor(self).shape() != Qt.CursorShape.SizeHorCursor:
                        self.setCursor(Qt.CursorShape.SizeHorCursor)
                elif QWidget.cursor(self).shape() == Qt.CursorShape.SizeHorCursor:
                    self.unsetCursor()
            except Exception:
                pass
        self._handle_hover(QPointF(pos))
        event.accept()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drawing_press is not None:
            self._cancel_drawing_press()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._replay_scrub_dragging:
            self._finish_replay_scrub()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._drawing_gesture is not None:
            self._finish_drawing_gesture(QPointF(event.position()))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._finish_drag(QPointF(event.position()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._replay_active:
            try:
                _sr = self._kline_layout().get("replay_scrub_rect")
                if _sr is not None and _sr.adjusted(-4.0, -2.0, 4.0, 2.0).contains(event.position()):
                    event.accept()
                    return
            except Exception:
                pass
        if event.button() == Qt.MouseButton.LeftButton and not self._depth_mode and self._klines:
            layout = self._kline_layout()
            view = self._kline_view(layout)
            hit_id = self._drawing_hit_at(event.position(), layout, view)
            drawing = self._drawing_store.get(hit_id) if hit_id else None
            if drawing is not None and drawing.kind == "text":
                self._drawing_store.select(drawing.id)
                self._open_text_editor(drawing)
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._drag_last = None
            self._drag_preview_ready = False
            self._drag_preview_active = False
            self._drag_layout = None
            self._drag_pending_payload = None
            self._drag_pending_key = None
            self._drag_pending_seq = -1
            self._drag_pending_error = None
            self.reset_view()
            try:
                self._handle_hover(QPointF(event.position()))
            except Exception:
                pass
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: Any) -> None:
        try:
            if self._depth_mode or not self._symbol or not self._klines:
                event.accept()
                return
            pd = event.pixelDelta()
            ad = event.angleDelta()
            delta = 0.0
            if pd is not None and not pd.isNull() and pd.y() != 0:
                delta = float(pd.y())
            elif ad is not None and ad.y() != 0:
                delta = float(ad.y())
            elif ad is not None and ad.x() != 0:
                delta = float(ad.x())
            if delta == 0.0 or not math.isfinite(delta):
                event.accept()
                return
            self._clamp_view()
            layout = self._kline_layout()
            view = self._kline_view(layout)
            plot: QRectF = layout["price_rect"]
            pos = event.position()
            # 右侧价格轴列（价格刻度/标签/轴内空白，含成交量轴右列；不含底部时间轴）。
            on_price_axis = (
                pos.x() >= layout["right"] - 0.5
                and layout["top"] - 2.0 <= pos.y() < layout["plot_bottom"]
            )
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                # Shift+滚轮：连续调蜡烛实体宽度，不改时间跨度 / 偏移
                new_ratio = self._candle_ratio - delta * self._shift_sens()
                self._candle_ratio = _clamp(new_ratio, *self._ratio_bounds())
                self._show_hud("蜡烛实体宽度 · %.1f%%" % (self._candle_ratio * 100.0))
            elif on_price_axis:
                # 价格轴滚轮：连续无级调 K 线高度（Y 轴价格比例），不改时间缩放/蜡烛宽度/拖拽偏移。
                # 向上滚（delta>0）→ 拉高；以鼠标所在 y 的价格为锚点，保持该价格在鼠标下方。
                z0 = self._price_zoom
                z1 = _clamp(z0 * math.exp(delta * self._price_zoom_sens()), *self._price_zoom_bounds())
                if z1 > 0 and abs(z1 - z0) > 1e-12:
                    ay = _clamp(pos.y(), plot.top(), plot.bottom())
                    total_old = self._price_shift_px + self._price_anchor_px
                    rel = ay - plot.top() - total_old
                    total_new = (ay - plot.top()) - rel * (z1 / z0)
                    lim = 3.0 * max(1.0, float(self.height()))
                    total_new = _clamp(total_new, -lim, lim)
                    self._price_zoom = z1
                    self._price_anchor_px = total_new - self._price_shift_px
                    self._show_hud("K线高度连续缩放 · %.1f%%" % (z1 * 100.0))
            else:
                # 普通滚轮：指数连续缩放时间跨度，以鼠标下的 bar 为锚点
                factor = math.exp(-delta * self._zoom_sens())
                if not math.isfinite(factor) or factor <= 0:
                    factor = 1.0
                old_spacing = self._spacing
                new_spacing = _clamp(old_spacing * factor, *self._spacing_bounds())
                if new_spacing > 0 and abs(new_spacing - old_spacing) > 1e-12:
                    anchor_x = _clamp(event.position().x(), plot.left(), plot.right())
                    anchor_idx = view["idx_at_x"](anchor_x)
                    n = len(self._klines)
                    self._spacing = new_spacing
                    right_edge_new = anchor_idx + (plot.right() - anchor_x) / new_spacing
                    max_off = self._max_right_offset(plot.width(), n, new_spacing)
                    min_off = self._min_right_offset(plot.width(), n, new_spacing)
                    ro = (n - 1) + self._right_padding() - right_edge_new
                    self._right_offset = _clamp(ro, min_off, max_off)
                self._show_hud("时间跨度连续缩放 · %.1f 根" % (plot.width() / self._spacing))
            self._emit_crosshair_payload()
            self.update()
            event.accept()
        except Exception:
            event.accept()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        try:
            self._clamp_view()
            if self._hover_pos is not None:
                self._hover_pos = None
                self._emit_crosshair_payload()
            if self._replay_active:
                self._update_replay_overlay()
            if self._all_history_mode:
                self._refresh_all_history_text()
            self._sync_pine_settings_buttons()
            self._position_drawing_toolbar()
        except Exception:
            pass
        self.update()

    def closeEvent(self, event: Any) -> None:
        self.stop()
        super().closeEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(940, 560)

    def minimumSizeHint(self) -> QSize:
        return QSize(400, 240)


__all__ = ["MarketChart"]
