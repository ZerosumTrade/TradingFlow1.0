"""安全的自定义指标公式引擎（AI 生成指标 + 图表渲染共用）。

设计目标
========
* **绝不执行任意代码**：公式只允许一个很小的表达式 DSL；用 ``ast.parse(..., mode="eval")``
  解析后**自行遍历 AST 求值**（不使用 ``eval`` / ``exec`` / ``compile``）。属性访问、下标、
lambda、推导式、字符串、逻辑/条件表达式、关键字参数、``import``、``__builtins__`` 等（v5.1 起支持单个比较运算，输出 1.0/0.0）
  一律在验证阶段拒绝。
* **只读行情**：变量仅 ``open, high, low, close, volume``；函数仅白名单内 12 个。
* **数值安全**：warmup 不足、除零/取模零、非有限结果一律输出 ``None``；评估过程不抛异常
  （单条公式坏 → 该公式输出与 bars 等长的 ``None`` 列表；验证层负责提前拦截）。
* **确定性、无副作用**：相同 (spec, bars) 输出相同；不修改入参。

允许的 DSL
==========
变量：``open, high, low, close, volume``
函数（仅这些，参数周期 ``n`` 必须是十进制整数常量）::

    ma(x, n)       简单移动平均
    ema(x, n)      指数移动平均（alpha=2/(n+1)，首值用前 n 个值的 SMA 作为 seed）
    rsi(x, n)      相对强弱 RSI（Wilder 平滑；首个有效值在 index n）
    rsi(n)         等价于 rsi(close, n)
    atr(n)         Wilder 平均真实波幅（首个有效值在 index n-1；TR=max(H-L,|H-prevC|,|L-prevC|)）
    std(x, n)      总体标准差（除以 n）
    highest(x, n)  最近 n 个值的最大值
    lowest(x, n)   最近 n 个值的最小值
    ref(x, n)      向前 n 根（n=0 为当前值；i-n<0 → None）
    abs(x)         绝对值
    max(a, b)      逐元素较大值
    min(a, b)      逐元素较小值

运算符：二元 ``+ - * / %``、一元 ``+ -``、数字常量、圆括号。``/`` 与 ``%`` 右侧为 0 → None；
结果非有限（inf/nan）→ None。不支持 ``**``、``//``、逻辑、三元、下标、属性、字符串等；比较 ``> >= < <= == !=`` 返回 1.0/0.0（任一侧 None → None）。

周期范围
========
``ma/ema/std/highest/lowest``：1–500；``rsi``：2–500；``atr``：1–500；``ref``：0–500。
周期参数必须是**整数字面量**（如 ``14``；不能是 ``2.5``、``close`` 或 ``2+3``）。

spec 结构（``ui.chart.custom_indicators`` 元素）
================================================
::

    {
      "id": "ai_momentum_pulse",      # 小写字母开头 3–32 位 [a-z0-9_]；缺失时 normalize 按 name 生成
      "name": "动量脉冲",             # ≤24 字符
      "description": "……",            # ≤500 字符（可缺省）
      "kind": "overlay" | "oscillator",
      "formulas": [                    # 1–3 条；name 1–12 字符且唯一
        {"name": "快线", "expr": "ema(close, 9) - ema(close, 21)", "color": "#F0B969"}
      ],
      "enabled": true,
      "source": "ai" | "user",
      "created_at_ms": 1790000000000
    }

与图表（native-chart）的约定
============================
* 图表直接把**自己的 K 线列表**（``_klines``：dict 列表，含 open/high/low/close/volume）传给
  ``evaluate_custom_indicator(spec, bars)``；返回值 ``{formula.name: [与 bars 等长]}`，
  下标与 K 线一一对应，可直接按下标绘制（``None`` 处跳过 / 断开线段）。
* 额外兼容：``bars`` 可为 list/tuple；元素可为 dict、``[open, high, low, close, volume]``
  位置数组，或 ``{"open": [...], ...}`` 列式映射；字段值可为数字或数字字符串。
* ``overlay`` 用主图价格轴，``oscillator`` 用独立副图（例如 RSI/ATR/差值），由图表决定。

公共 API（契约）
================
``CUSTOM_FORMULA_MAX_FORMULAS``, ``ALLOWED_FUNCTIONS``,
``validate_custom_indicator(spec) -> (ok, errors)``,
``normalize_custom_indicator(spec) -> dict``（非法 spec 抛 ``ValueError``）,
``evaluate_custom_indicator(spec, bars) -> {formula_name: [float|None, ...]}``（不抛异常）,
``evaluate_formula_expr(expr, bars) -> [float|None, ...]``（单表达式；v4.1 formula 因子共用同一 AST 引擎）,
``default_formula_color(index) -> str``。
"""
from __future__ import annotations

import ast
import hashlib
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..utils import now_ms

__all__ = [
    "CUSTOM_FORMULA_MAX_FORMULAS",
    "ALLOWED_FUNCTIONS",
    "CUSTOM_FORMULA_MAX_EXPR_LEN",
    "CUSTOM_FORMULA_MAX_NODES",
    "CUSTOM_FORMULA_MAX_PERIOD",
    "CUSTOM_FORMULA_VARIABLES",
    "validate_custom_indicator",
    "validate_formula_expr",
    "normalize_custom_indicator",
    "evaluate_custom_indicator",
    "evaluate_formula_expr",
    "default_formula_color",
    "is_pine_indicator",
]

CUSTOM_FORMULA_MAX_FORMULAS = 3
CUSTOM_FORMULA_MAX_NAME = 24
CUSTOM_FORMULA_MAX_DESCRIPTION = 500
CUSTOM_FORMULA_MAX_FORMULA_NAME = 12
CUSTOM_FORMULA_MAX_FORMULA_NAME_LEN = 12
CUSTOM_FORMULA_MAX_EXPR_LEN = 300
CUSTOM_FORMULA_MAX_NODES = 200
CUSTOM_FORMULA_MAX_DEPTH = 32
CUSTOM_FORMULA_MAX_PERIOD = 500
CUSTOM_FORMULA_COLOR_MAX_LEN = 32

ALLOWED_FUNCTIONS: Tuple[str, ...] = (
    "ma", "ema", "rsi", "atr", "std", "highest", "lowest", "abs", "max", "min", "ref",
)
# v5.0：新增派生 series（hl2=(high+low)/2、hlc3=(high+low+close)/3、ohlc4=(open+high+low+close)/4）
CUSTOM_FORMULA_VARIABLES: Tuple[str, ...] = ("open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4")
_VARIABLES = frozenset(CUSTOM_FORMULA_VARIABLES)
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_SAFE_ID_CHARS = re.compile(r"[^a-z0-9_]+")
_ALLOWED_SOURCES = ("ai", "user", "community", "local-demo", "demo", "builtin")
_COMMUNITY_FUNC = "community"
# 社区指标结果缓存（默认 provider；按 id/output/args + 行情指纹；小容量）
_COMMUNITY_RESULT_CACHE: Dict[Any, List[Optional[float]]] = {}
_COMMUNITY_CACHE_MAX = 48

_DEFAULT_COLORS: Tuple[str, ...] = (
    "#F0B969", "#6DA9FF", "#C084FC", "#27C98C", "#F06468", "#E5B94E", "#22D3EE", "#F59E0B",
)


def default_formula_color(index: Any) -> str:
    """formula 的默认颜色（按序号循环，稳定可复现）。"""
    try:
        idx = int(index)
    except (TypeError, ValueError):
        idx = 0
    if idx < 0:
        idx = 0
    return _DEFAULT_COLORS[idx % len(_DEFAULT_COLORS)]


# ===========================================================================
# 表达式验证
# ===========================================================================
class _FormulaError(Exception):
    pass


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _literal_int(node: Any) -> Optional[int]:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return int(node.value)
    return None


def _period_bounds(func: str) -> Tuple[int, int]:
    if func == "ref":
        return 0, CUSTOM_FORMULA_MAX_PERIOD
    if func == "rsi":
        return 2, CUSTOM_FORMULA_MAX_PERIOD
    if func == "atr":
        return 1, CUSTOM_FORMULA_MAX_PERIOD
    return 1, CUSTOM_FORMULA_MAX_PERIOD


def _check_period(node: Any, func: str) -> None:
    value = _literal_int(node)
    if value is None:
        raise _FormulaError("%s 的周期参数必须为整数常量（例如 14）" % func)
    low, high = _period_bounds(func)
    if value < low or value > high:
        raise _FormulaError("%s 周期必须在 %d–%d 之间（当前 %s）" % (func, low, high, value))


def is_pine_indicator(spec: Any) -> bool:
    """spec 是否走 Pine 引擎：``engine=="pine"`` 或（未显式 engine 时）含非空 ``pine_code``。"""
    if not isinstance(spec, dict):
        return False
    raw = spec.get("engine")
    engine = raw.strip().lower() if isinstance(raw, str) else ""
    if engine == "pine":
        return True
    if engine == "formula":
        return False
    code = spec.get("pine_code")
    return isinstance(code, str) and bool(code.strip())


def _engine_errors(spec: Dict[str, Any]) -> List[str]:
    raw = spec.get("engine")
    if raw in (None, ""):
        return []
    if not isinstance(raw, str) or raw.strip().lower() not in ("formula", "pine"):
        return ["engine 必须为 formula 或 pine"]
    if raw.strip().lower() == "formula":
        code = spec.get("pine_code")
        if isinstance(code, str) and code.strip():
            return ["engine='formula' 时不能提供 pine_code（Pine 指标需 engine='pine'）"]
    return []


def _literal_number_ast(node: Any) -> Tuple[bool, Optional[float], bool]:
    """AST 数字字面量（可带一元正负）→ (ok, float, 是否整数值)。"""
    is_int = False
    val: Any = None
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        val = node.value
        is_int = isinstance(node.value, int)
    elif (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, (ast.UAdd, ast.USub))
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
        and not isinstance(node.operand.value, bool)
    ):
        val = node.operand.value
        is_int = isinstance(node.operand.value, int)
        if isinstance(node.op, ast.USub):
            val = -val
    else:
        return False, None, False
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError):
        return False, None, False
    if not math.isfinite(fv):
        return False, None, False
    return True, fv, is_int


def _parse_community_call(node: ast.Call) -> Tuple[Optional[str], Optional[str], List[Tuple[float, bool]], List[str]]:
    """解析 community("id", "output"?, arg1, ...) 的静态参数；返回 (id, output, [(num,is_int)], errors)。"""
    args = list(node.args)
    errs: List[str] = []
    if node.keywords:
        errs.append("community() 不支持关键字参数")
    if any(isinstance(a, ast.Starred) for a in args):
        errs.append("community() 不支持 * 参数展开")
    if errs:
        return None, None, [], errs
    if not args:
        return None, None, [], ["community() 至少需要社区指标 id（字符串字面量）"]
    a0 = args[0]
    if not (isinstance(a0, ast.Constant) and isinstance(a0.value, str) and a0.value.strip()):
        return None, None, [], ["community() 第一个参数必须为社区指标 id 字符串字面量"]
    cid = a0.value.strip()
    idx = 1
    output: Optional[str] = None
    if len(args) >= 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str):
        output = args[1].value.strip() or None
        idx = 2
        if args[1].value.strip() == "":
            return cid, None, [], ["community() 的 output 名称不能为空字符串"]
    nums: List[Tuple[float, bool]] = []
    for a in args[idx:]:
        ok, fv, is_int = _literal_number_ast(a)
        if not ok or fv is None:
            return cid, output, nums, ["community() 的输入参数只允许数值字面量（int/float，可用一元负号；不支持变量/表达式）"]
        nums.append((fv, is_int))
    return cid, output, nums, []


def _check_community_call(node: ast.Call, state: Dict[str, Any], depth: int) -> None:
    """校验 community(...)：静态参数 + 社区 registry 的 id/output/inputs 范围（registry 不可用时仅静态）。"""
    cid, output, nums, errs = _parse_community_call(node)
    state["nodes"] = int(state.get("nodes", 0)) + len(node.args)
    if errs or cid is None:
        raise _FormulaError(errs[0] if errs else "community() 参数非法")
    try:
        from . import community as community_mod  # 延迟导入，避免循环依赖；registry 不可用时仅做静态校验
    except Exception:
        return
    try:
        entry = community_mod.get_community_indicator(cid)
    except Exception:
        entry = None
    if entry is None:
        raise _FormulaError("未知社区指标: %s（请检查 community_library 的 id）" % cid)
    try:
        outputs = list(community_mod.community_outputs(cid) or [])
        inputs = list(community_mod.community_inputs(cid) or [])
    except Exception:
        return
    if output is not None and output not in outputs:
        raise _FormulaError("未知社区指标输出: %s（%s 可用输出: %s）" % (output, cid, ", ".join(outputs) or "无"))
    if len(nums) > len(inputs):
        raise _FormulaError("community(%s) 最多接受 %d 个输入参数（当前 %d 个）" % (cid, len(inputs), len(nums)))
    for i, (val, is_int) in enumerate(nums):
        spec_in = inputs[i] if isinstance(inputs[i], dict) else {}
        pname = str(spec_in.get("name") or ("参数%d" % (i + 1)))
        typ = str(spec_in.get("type") or "float")
        if typ == "bool":
            raise _FormulaError("community(%s) 第 %d 个输入 %s 需要布尔值（此处仅支持数值字面量）" % (cid, i + 1, pname))
        if typ == "int" and not float(val).is_integer():
            raise _FormulaError("community(%s) 第 %d 个输入 %s 必须为整数（当前 %s）" % (cid, i + 1, pname, val))
        mn = spec_in.get("min")
        mx = spec_in.get("max")
        if _is_number(mn) and val < float(mn):
            raise _FormulaError("community(%s) 第 %d 个输入 %s=%s 低于最小值 %s" % (cid, i + 1, pname, val, mn))
        if _is_number(mx) and val > float(mx):
            raise _FormulaError("community(%s) 第 %d 个输入 %s=%s 高于最大值 %s" % (cid, i + 1, pname, val, mx))


def _check_node(node: Any, state: Dict[str, Any], depth: int = 0) -> None:
    state["nodes"] = int(state.get("nodes", 0)) + 1
    if state["nodes"] > CUSTOM_FORMULA_MAX_NODES:
        raise _FormulaError("表达式过于复杂（节点数上限 %d）" % CUSTOM_FORMULA_MAX_NODES)
    if depth > CUSTOM_FORMULA_MAX_DEPTH:
        raise _FormulaError("表达式嵌套过深（上限 %d 层）" % CUSTOM_FORMULA_MAX_DEPTH)

    if isinstance(node, ast.Expression):
        _check_node(node.body, state, depth + 1)
        return
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _FormulaError("仅允许数字常量（不允许字符串/布尔/None 等）")
        try:
            fv = float(value)
        except (TypeError, ValueError, OverflowError):
            raise _FormulaError("数字常量非法")
        if not math.isfinite(fv):
            raise _FormulaError("数字常量必须为有限值")
        return
    if isinstance(node, ast.Name):
        if node.id not in _VARIABLES:
            raise _FormulaError("未知变量: %s（仅允许 %s）" % (node.id, "/".join(CUSTOM_FORMULA_VARIABLES)))
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise _FormulaError("不支持的一元运算符")
        _check_node(node.operand, state, depth + 1)
        return
    if isinstance(node, ast.Compare):
        # v5.1：比较运算返回数值 1.0/0.0（如 close > ma(close,20)），可作图编辑器里的 >/< 运算符卡；
        # 任一操作数缺失（warmup）→ None；仅支持单个比较（不支持 Python 链式 a < b < c）。
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise _FormulaError("比较仅支持单个运算符（a > b）；不支持链式比较")
        if not isinstance(node.ops[0], (ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq)):
            raise _FormulaError("不支持的比较运算符")
        _check_node(node.left, state, depth + 1)
        _check_node(node.comparators[0], state, depth + 1)
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)):
            raise _FormulaError("不支持的运算符: %s（仅允许 + - * / %%）" % type(node.op).__name__)
        _check_node(node.left, state, depth + 1)
        _check_node(node.right, state, depth + 1)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise _FormulaError("不支持函数调用形式")
        func = node.func.id
        if func == _COMMUNITY_FUNC:
            if not state.get("community_enabled", True):
                raise _FormulaError("当前不允许 community() 调用")
            _check_community_call(node, state, depth)
            return
        if func not in ALLOWED_FUNCTIONS:
            raise _FormulaError("不支持的函数: %s（仅允许 %s，以及社区调用 community(...)）" % (func, ", ".join(ALLOWED_FUNCTIONS)))
        if node.keywords:
            raise _FormulaError("函数不支持关键字参数")
        args = list(node.args)
        if any(isinstance(arg, ast.Starred) for arg in args):
            raise _FormulaError("不支持 * 参数展开")
        if func in ("ma", "ema", "std", "highest", "lowest", "ref"):
            if len(args) != 2:
                raise _FormulaError("%s 需要 2 个参数：%s(x, n)" % (func, func))
            _check_node(args[0], state, depth + 1)
            _check_period(args[1], func)
        elif func == "rsi":
            if len(args) == 1:
                _check_period(args[0], func)
            elif len(args) == 2:
                _check_node(args[0], state, depth + 1)
                _check_period(args[1], func)
            else:
                raise _FormulaError("rsi 需要 1 或 2 个参数：rsi(n) 或 rsi(x, n)")
        elif func == "atr":
            if len(args) != 1:
                raise _FormulaError("atr 需要 1 个参数：atr(n)")
            _check_period(args[0], func)
        elif func == "abs":
            if len(args) != 1:
                raise _FormulaError("abs 需要 1 个参数：abs(x)")
            _check_node(args[0], state, depth + 1)
        elif func in ("max", "min"):
            if len(args) != 2:
                raise _FormulaError("%s 需要 2 个参数：%s(a, b)" % (func, func))
            _check_node(args[0], state, depth + 1)
            _check_node(args[1], state, depth + 1)
        else:  # pragma: no cover - 已由 ALLOWED_FUNCTIONS 拦截
            raise _FormulaError("不支持的函数: %s" % func)
        return
    # 其余一律拒绝（Attribute/Subscript/Lambda/ListComp/BoolOp/IfExp/JoinedStr/...）
    raise _FormulaError("不支持的表达式语法: %s（不允许属性、下标、lambda、推导式、字符串、逻辑/三元表达式等；比较仅支持 > >= < <= == !=）" % type(node).__name__)


def validate_formula_expr(expr: Any, community_enabled: bool = True) -> List[str]:
    """校验单条公式表达式；返回中文错误列表（空列表表示合法）。

    默认允许并校验 ``community("id", "output"?, arg1, ...)``（按社区指标库的 id/output/inputs 范围）；
    ``community_enabled=False`` 可禁用社区调用（旧行为/受限场景）。旧单参调用完全兼容。
    """
    if not isinstance(expr, str):
        return ["公式表达式必须为字符串"]
    text = expr.strip()
    if not text:
        return ["公式表达式不能为空"]
    if len(text) > CUSTOM_FORMULA_MAX_EXPR_LEN:
        return ["公式表达式过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_EXPR_LEN]
    # 控制字符（含换行）直接拒绝：公式应为单行表达式
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return ["公式表达式不能包含换行/控制字符"]
    try:
        tree = ast.parse(text, mode="eval")
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        return ["公式表达式语法错误"]
    except Exception:
        return ["公式表达式无法解析"]
    try:
        _check_node(tree, {"nodes": 0, "community_enabled": bool(community_enabled)}, 0)
    except _FormulaError as exc:
        return [str(exc)]
    except RecursionError:
        return ["公式表达式嵌套过深"]
    except Exception:
        return ["公式表达式校验失败"]
    return []


# ===========================================================================
# spec 校验 / 归一化
# ===========================================================================
def _clean_str(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value.strip()


def validate_custom_indicator(spec: Any) -> Tuple[bool, List[str]]:
    """校验自定义指标 spec，返回 ``(ok, errors)``（errors 为中文可读列表）。

    * 允许 ``id`` 缺失（由 :func:`normalize_custom_indicator` 按 name 生成）；若提供则必须匹配
      ``^[a-z][a-z0-9_]{2,31}$``。
    * ``formulas`` 必须 1–3 条；名称 1–12 字符且唯一；每条表达式按 DSL 白名单验证。
    * 未知顶层键忽略（normalize 会丢弃）；任何不安全表达式都会被拒绝。
    """
    errors: List[str] = []

    def add(msg: str) -> None:
        if len(errors) < 60:
            errors.append(msg)

    if not isinstance(spec, dict):
        return False, ["自定义指标必须是 JSON 对象"]

    for msg in _engine_errors(spec):
        add(msg)
    pine = is_pine_indicator(spec)

    # ---- id
    raw_id = spec.get("id")
    if raw_id not in (None, ""):
        if not isinstance(raw_id, str) or not _ID_RE.match(raw_id.strip()):
            add("id 非法：必须为小写字母开头、3–32 位 [a-z0-9_]（如 ai_momentum_pulse）")
        elif raw_id != raw_id.strip():
            add("id 不能包含首尾空白")

    # ---- name（Pine：可由 indicator(...) 标题提供；formula：必填）
    title: Optional[str] = None
    if pine:
        from . import pine_engine as _pine_engine
        _ok_p, pine_errors = _pine_engine.validate_pine(spec)
        for msg in pine_errors:
            add(str(msg))
        if _ok_p:
            try:
                _prep, _ = _pine_engine.prepare_pine(_pine_engine.pine_code_of(spec))
                title = ((_prep or {}).get("indicator") or {}).get("title")
            except Exception:
                title = None
        spec_name = _clean_str(spec.get("name"))
        name = spec_name if spec_name else (title.strip() if isinstance(title, str) and title.strip() else None)
        if name is None or not name:
            add("name 必须为非空字符串（Pine 指标可由 indicator(...) 标题提供）")
        elif len(name) > CUSTOM_FORMULA_MAX_NAME:
            add("name 过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_NAME)
    else:
        name = _clean_str(spec.get("name"))
        if name is None or not name:
            add("name 必须为非空字符串")
        elif len(name) > CUSTOM_FORMULA_MAX_NAME:
            add("name 过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_NAME)

    # ---- description
    desc = spec.get("description")
    if desc is not None:
        if not isinstance(desc, str):
            add("description 必须为字符串")
        elif len(desc.strip()) > CUSTOM_FORMULA_MAX_DESCRIPTION:
            add("description 过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_DESCRIPTION)

    # ---- kind（Pine 可省略/由 overlay 推断；formula 必填）
    kind = spec.get("kind")
    if pine:
        if kind not in (None, ""):
            if kind not in ("overlay", "oscillator"):
                add("kind 必须为 overlay 或 oscillator")
        elif _ok_p:
            # overlay 缺省 true → overlay；false → oscillator（由 validate_pine 保证 overlay 为 bool）
            pass
        else:
            add("kind 必须为 overlay 或 oscillator")
    elif kind not in ("overlay", "oscillator"):
        add("kind 必须为 overlay 或 oscillator")

    # ---- enabled / source / created_at_ms / community_id
    if "enabled" in spec and not isinstance(spec.get("enabled"), bool):
        add("enabled 必须为布尔值")
    if "source" in spec and spec.get("source") not in _ALLOWED_SOURCES:
        add("source 必须为 %s 之一" % "/".join(_ALLOWED_SOURCES))
    if "created_at_ms" in spec and spec.get("created_at_ms") is not None:
        ts = spec.get("created_at_ms")
        if isinstance(ts, bool) or not isinstance(ts, int) or ts < 0:
            add("created_at_ms 必须为非负整数（UTC 毫秒）")
    if "community_id" in spec and spec.get("community_id") is not None:
        cid = spec.get("community_id")
        if not isinstance(cid, str) or not cid.strip() or len(cid.strip()) > 64:
            add("community_id 必须为 1–64 字符字符串")

    if pine:
        return len(errors) == 0, errors

    # ---- formulas（仅 formula 引擎；Pine 的 formulas 由 normalize 按 plot 声明合成）
    formulas = spec.get("formulas")
    if not isinstance(formulas, (list, tuple)):
        add("formulas 必须为数组（1–%d 条公式）" % CUSTOM_FORMULA_MAX_FORMULAS)
        return len(errors) == 0, errors
    if len(formulas) < 1:
        add("formulas 至少需要 1 条公式")
    if len(formulas) > CUSTOM_FORMULA_MAX_FORMULAS:
        add("formulas 最多 %d 条公式（当前 %d 条）" % (CUSTOM_FORMULA_MAX_FORMULAS, len(formulas)))
    seen_names = set()
    for idx, formula in enumerate(formulas):
        prefix = "第 %d 条公式" % (idx + 1)
        if not isinstance(formula, dict):
            add("%s 必须为对象" % prefix)
            continue
        fname = _clean_str(formula.get("name"))
        if fname is None or not fname:
            add("%s name 必须为非空字符串" % prefix)
            fname = ""
        else:
            prefix = "公式「%s」" % fname
            if len(fname) > CUSTOM_FORMULA_MAX_FORMULA_NAME:
                add("%s name 过长（上限 %d 字符）" % (prefix, CUSTOM_FORMULA_MAX_FORMULA_NAME))
            if fname in seen_names:
                add("formula 名称重复: %s（每条公式 name 必须唯一）" % fname)
            seen_names.add(fname)
        color = formula.get("color")
        if color is not None:
            if not isinstance(color, str):
                add("%s color 必须为字符串" % prefix)
            else:
                c = color.strip()
                if len(c) > CUSTOM_FORMULA_COLOR_MAX_LEN or any(ord(ch) < 32 or ord(ch) == 127 for ch in c):
                    add("%s color 非法（上限 %d 字符且不得含控制字符）" % (prefix, CUSTOM_FORMULA_COLOR_MAX_LEN))
        expr = formula.get("expr")
        if expr is None:
            add("%s 缺少 expr 表达式" % prefix)
            continue
        if not isinstance(expr, str):
            add("%s expr 必须为字符串" % prefix)
            continue
        for msg in validate_formula_expr(expr):
            add("%s: %s" % (prefix, msg))
    return len(errors) == 0, errors


def _derive_id(name: str) -> str:
    """由 name 派生合法 id（英文 slug；非 ASCII 名用 custom_<hash8>）。"""
    text = str(name or "").strip().lower()
    slug = _SAFE_ID_CHARS.sub("_", text)
    slug = re.sub(r"_+", "_", slug).strip("_")
    if slug and not slug[0].isalpha():
        slug = "x_" + slug
    if len(slug) >= 3 and len(slug) <= 32:
        return slug
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    if slug and slug[0].isalpha():
        return (slug[: 32 - 9] + "_" + digest)[:32]
    return "custom_" + digest


def normalize_custom_indicator(spec: Any) -> Dict[str, Any]:
    """把合法 spec 归一化为标准结构（幂等）。

    * 缺失 ``id`` → 由 ``name`` 派生（英文 slug 或 ``custom_<hash8>``）；
    * 补 ``enabled=True`` / ``source="user"`` / 每条 formula 的默认 ``color`` / ``created_at_ms``；
    * 丢弃未知顶层字段；表达式仅去除首尾空白（不改写内部逻辑）。
    * 非法 spec 抛 ``ValueError``（errors 合并为消息）；请先用 ``validate_custom_indicator`` 校验。
    """
    ok, errors = validate_custom_indicator(spec)
    if not ok:
        raise ValueError("非法自定义指标: " + "; ".join(errors))
    if is_pine_indicator(spec):
        from . import pine_engine as _pine_engine
        out_pine = _pine_engine.normalize_pine_indicator(spec)
        return out_pine
    name = str(spec.get("name")).strip()
    raw_id = spec.get("id")
    if isinstance(raw_id, str) and raw_id.strip():
        ident = raw_id.strip()
    else:
        ident = _derive_id(name)
    desc = spec.get("description")
    formulas_out: List[Dict[str, Any]] = []
    for idx, formula in enumerate(spec.get("formulas") or []):
        fname = str(formula.get("name")).strip()
        expr = str(formula.get("expr")).strip()
        color = formula.get("color")
        color_text = str(color).strip() if isinstance(color, str) and str(color).strip() else default_formula_color(idx)
        formulas_out.append({"name": fname, "expr": expr, "color": color_text})
    source = spec.get("source") if spec.get("source") in _ALLOWED_SOURCES else "user"
    enabled = spec.get("enabled") if isinstance(spec.get("enabled"), bool) else True
    created = spec.get("created_at_ms")
    if isinstance(created, bool) or not isinstance(created, int) or created < 0:
        created = int(now_ms())
    out: Dict[str, Any] = {
        "id": ident,
        "name": name,
        "description": str(desc).strip() if isinstance(desc, str) else "",
        "kind": str(spec.get("kind")),
        "formulas": formulas_out,
        "enabled": bool(enabled),
        "source": source,
        "created_at_ms": int(created),
    }
    # 仅当 spec 带 community_id 时追加（普通 formula spec 仍精确保持旧 9 键/顺序）
    cid = spec.get("community_id")
    if isinstance(cid, str) and cid.strip():
        out["community_id"] = cid.strip()
    return out


# ===========================================================================
# 数值计算（数组级，全部返回与输入等长；无效 → None）
# ===========================================================================
def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        out = float(value)
    elif isinstance(value, str):
        try:
            out = float(value.strip())
        except (TypeError, ValueError):
            return None
    else:
        return None
    if not math.isfinite(out):
        return None
    return out


def _clean_arr(values: Sequence[Any]) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for v in values:
        if v is None:
            out.append(None)
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
            out.append(float(v))
        else:
            out.append(None)
    return out


def _norm_row(o: Any, h: Any, low: Any, c: Any, v: Any) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]]:
    o = _num(o)
    h = _num(h)
    low = _num(low)
    c = _num(c)
    v = _num(v)
    if o is None:
        o = c
    if h is None:
        h = max([x for x in (o, low, c) if x is not None], default=None)
    if low is None:
        low = min([x for x in (o, h, c) if x is not None], default=None)
    if v is None:
        v = 0.0
    return o, h, low, c, v


def _add_derived_arrays(arrays: Dict[str, List[Optional[float]]]) -> Dict[str, List[Optional[float]]]:
    """派生 series：hl2=(high+low)/2；hlc3=(high+low+close)/3；ohlc4=(open+high+low+close)/4。"""
    hs = arrays.get("high") or []
    ls = arrays.get("low") or []
    cs = arrays.get("close") or []
    os_ = arrays.get("open") or []
    n = len(cs)
    hl2: List[Optional[float]] = []
    hlc3: List[Optional[float]] = []
    ohlc4: List[Optional[float]] = []
    for i in range(n):
        h = hs[i] if i < len(hs) else None
        l = ls[i] if i < len(ls) else None
        c = cs[i] if i < len(cs) else None
        o = os_[i] if i < len(os_) else None
        hl2.append((h + l) / 2.0 if h is not None and l is not None else None)
        hlc3.append((h + l + c) / 3.0 if h is not None and l is not None and c is not None else None)
        ohlc4.append((o + h + l + c) / 4.0 if None not in (o, h, l, c) else None)
    arrays["hl2"] = hl2
    arrays["hlc3"] = hlc3
    arrays["ohlc4"] = ohlc4
    return arrays


def _bars_to_arrays(bars: Any) -> Tuple[Optional[Dict[str, List[Optional[float]]]], int]:
    """把多种 bars 形式归一为列数组（含派生 hl2/hlc3/ohlc4）。返回 (arrays|None, n)。"""
    if bars is None or isinstance(bars, (str, bytes, bytearray)):
        return None, 0
    if isinstance(bars, Mapping):
        close_col = bars.get("close")
        if not isinstance(close_col, (list, tuple)):
            return None, 0
        n = len(close_col)
        cols: Dict[str, List[Optional[float]]] = {}
        for key in ("open", "high", "low", "close", "volume"):
            raw = bars.get(key)
            if isinstance(raw, (list, tuple)):
                cols[key] = [_num(raw[i]) if i < len(raw) else None for i in range(n)]
            else:
                cols[key] = [None] * n
        o, h, low, c, v = [], [], [], [], []
        for i in range(n):
            oo, hh, ll, cc, vv = _norm_row(cols["open"][i], cols["high"][i], cols["low"][i], cols["close"][i], cols["volume"][i])
            o.append(oo); h.append(hh); low.append(ll); c.append(cc); v.append(vv)
        return _add_derived_arrays({"open": o, "high": h, "low": low, "close": c, "volume": v}), n
    try:
        seq = list(bars)
    except Exception:
        return None, 0
    n = len(seq)
    if n == 0:
        return {key: [] for key in _VARIABLES}, 0
    arrays: Dict[str, List[Optional[float]]] = {key: [] for key in _VARIABLES}
    for item in seq:
        if isinstance(item, Mapping):
            o, h, low, c, v = _norm_row(item.get("open"), item.get("high"), item.get("low"), item.get("close"), item.get("volume"))
        elif isinstance(item, (list, tuple)):
            vals = list(item)
            if len(vals) >= 5:
                o, h, low, c, v = _norm_row(vals[0], vals[1], vals[2], vals[3], vals[4])
            elif len(vals) == 4:
                o, h, low, c, v = _norm_row(vals[0], vals[1], vals[2], vals[3], 0.0)
            else:
                o, h, low, c, v = _norm_row(None, None, None, None, None)
        else:
            try:
                o, h, low, c, v = _norm_row(
                    getattr(item, "open", None), getattr(item, "high", None), getattr(item, "low", None),
                    getattr(item, "close", None), getattr(item, "volume", None),
                )
            except Exception:
                o, h, low, c, v = _norm_row(None, None, None, None, None)
        arrays["open"].append(o); arrays["high"].append(h); arrays["low"].append(low); arrays["close"].append(c); arrays["volume"].append(v)
    return _add_derived_arrays(arrays), n


def _ma(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n <= 0:
        return out
    total = 0.0
    bad = 0
    for i in range(N):
        v = x[i]
        if v is None:
            bad += 1
        else:
            total += v
        if i >= n:
            old = x[i - n]
            if old is None:
                bad -= 1
            else:
                total -= old
        if i >= n - 1 and bad == 0:
            out[i] = total / n
    return out


def _ema(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n <= 0 or N == 0:
        return out
    alpha = 2.0 / (n + 1.0)
    prev: Optional[float] = None
    started = False
    seed: List[float] = []
    for i in range(N):
        v = x[i]
        if not started:
            # 首个 seed 需要连续 n 个有效值（允许开头有 None，例如 ema(rsi(close,14), 5)）
            if v is None:
                seed = []
                continue
            seed.append(float(v))
            if len(seed) < n:
                continue
            prev = sum(seed) / n
            out[i] = prev
            started = True
            seed = []
        else:
            if v is None:
                # 中间缺口：该点 None，状态保留，后续有效值继续平滑
                continue
            prev = alpha * float(v) + (1.0 - alpha) * prev
            out[i] = prev
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss <= 0:
        return 50.0 if avg_gain <= 0 else 100.0
    if avg_gain <= 0:
        return 0.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def _rsi(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n < 2 or N == 0:
        return out
    avg_gain: Optional[float] = None
    avg_loss: Optional[float] = None
    count = 0
    prev: Optional[float] = None
    for i in range(N):
        cur = x[i]
        if cur is None or prev is None:
            prev = cur
            avg_gain = None
            avg_loss = None
            count = 0
            continue
        delta = cur - prev
        prev = cur
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        if count < n:
            if avg_gain is None:
                avg_gain = 0.0
                avg_loss = 0.0
            avg_gain += gain
            avg_loss += loss
            count += 1
            if count == n:
                avg_gain /= n
                avg_loss /= n
                out[i] = _rsi_value(avg_gain, avg_loss)
        else:
            if avg_gain is None or avg_loss is None:
                continue
            avg_gain = (avg_gain * (n - 1) + gain) / n
            avg_loss = (avg_loss * (n - 1) + loss) / n
            out[i] = _rsi_value(avg_gain, avg_loss)
    return out


def _atr(high: Sequence[Optional[float]], low: Sequence[Optional[float]], close: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(high)
    out: List[Optional[float]] = [None] * N
    if n < 1 or N == 0:
        return out
    trs: List[Optional[float]] = [None] * N
    for i in range(N):
        h = high[i]
        low_v = low[i]
        c = close[i]
        if h is None or low_v is None:
            continue
        if i == 0 or close[i - 1] is None:
            trs[i] = h - low_v
        else:
            pc = close[i - 1]
            trs[i] = max(h - low_v, abs(h - pc), abs(low_v - pc))
    if N < n:
        return out
    seed_window = trs[:n]
    if any(v is None for v in seed_window):
        return out
    prev = sum(v for v in seed_window if v is not None) / n
    out[n - 1] = prev
    for i in range(n, N):
        tr = trs[i]
        if tr is None:
            continue
        prev = (prev * (n - 1) + tr) / n
        out[i] = prev
    return out


def _std(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n <= 0:
        return out
    for i in range(n - 1, N):
        window = x[i - n + 1:i + 1]
        if any(v is None for v in window):
            continue
        vals = [float(v) for v in window if v is not None]
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / n
        out[i] = math.sqrt(max(var, 0.0))
    return out


def _highest(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n <= 0:
        return out
    for i in range(n - 1, N):
        window = x[i - n + 1:i + 1]
        if any(v is None for v in window):
            continue
        out[i] = max(float(v) for v in window if v is not None)
    return out


def _lowest(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n <= 0:
        return out
    for i in range(n - 1, N):
        window = x[i - n + 1:i + 1]
        if any(v is None for v in window):
            continue
        out[i] = min(float(v) for v in window if v is not None)
    return out


def _ref(x: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    N = len(x)
    out: List[Optional[float]] = [None] * N
    if n < 0 or n > N:
        return out
    for i in range(N):
        if i - n >= 0:
            out[i] = x[i - n]
    return out


# ===========================================================================
# 表达式求值（AST 解释器，无 eval）
# ===========================================================================
def _coerce_values(vals: Any, n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    try:
        seq = list(vals or [])
    except Exception:
        seq = []
    for i in range(n):
        if i < len(seq):
            out.append(_num(seq[i]))
        else:
            out.append(None)
    return out


def _coerce_community_result(res: Any, output: Optional[str], n: int) -> List[Optional[float]]:
    if isinstance(res, dict):
        if output is not None and output in res:
            return _coerce_values(res.get(output), n)
        if output is None and res:
            return _coerce_values(next(iter(res.values())), n)
        return [None] * n
    if isinstance(res, (list, tuple)):
        return _coerce_values(res, n)
    return [None] * n


def _default_community_array(cid: str, output: Optional[str], args: List[float], ctx: Dict[str, Any], n: int) -> List[Optional[float]]:
    """默认社区 provider：调用 community.evaluate_community_indicator；带模块级小缓存（按行情指纹）。"""
    base = [None] * n
    if not output:
        return base
    ckey: Any = None
    try:
        v = ctx["vars"]
        ckey = (
            cid, output, tuple(args), n,
            hash(tuple(v.get("close") or [])), hash(tuple(v.get("high") or [])),
            hash(tuple(v.get("low") or [])), hash(tuple(v.get("volume") or [])),
        )
        cached = _COMMUNITY_RESULT_CACHE.get(ckey)
        if cached is not None:
            return list(cached)
    except Exception:
        ckey = None
    vals: List[Optional[float]] = base
    try:
        from . import community as community_mod
        bars = ctx.get("bars")
        all_out = community_mod.evaluate_community_indicator(cid, bars, args=list(args))
        if isinstance(all_out, dict) and output in all_out:
            vals = _coerce_values(all_out.get(output), n)
    except Exception:
        vals = base
    if ckey is not None:
        try:
            if len(_COMMUNITY_RESULT_CACHE) >= _COMMUNITY_CACHE_MAX:
                _COMMUNITY_RESULT_CACHE.pop(next(iter(_COMMUNITY_RESULT_CACHE)), None)
            _COMMUNITY_RESULT_CACHE[ckey] = list(vals)
        except Exception:
            pass
    return vals


def _eval_community_call(node: ast.Call, ctx: Dict[str, Any]) -> List[Optional[float]]:
    """求值 community("id", "output"?, arg1, ...) → 等长数组；错误/未知 → 全 None（不崩）。"""
    n = int(ctx["n"])
    base: List[Optional[float]] = [None] * n
    cid, output, nums, errs = _parse_community_call(node)
    if errs or cid is None:
        return base
    args = [v for v, _is_int in nums]
    out_name = output
    if out_name is None:
        try:
            from . import community as community_mod
            outs = community_mod.community_outputs(cid)
            out_name = outs[0] if outs else None
        except Exception:
            out_name = None
    key = (cid, out_name, tuple(args))
    local = ctx.setdefault("community_cache", {})
    if key in local:
        return list(local[key])
    provider = ctx.get("community_provider")
    if provider is None:
        arr = _default_community_array(cid, out_name, args, ctx, n)
    else:
        try:
            res = provider(cid, out_name, list(args), ctx.get("bars"))
        except Exception:
            res = None
        arr = _coerce_community_result(res, out_name, n)
    local[key] = list(arr)
    return list(arr)


def _eval_node(node: Any, ctx: Dict[str, Any], cache: Dict[int, List[Optional[float]]]) -> List[Optional[float]]:
    key = id(node)
    cached = cache.get(key)
    if cached is not None:
        return cached
    N = int(ctx["n"])
    variables = ctx["vars"]
    out: List[Optional[float]]

    if isinstance(node, ast.Expression):
        out = _eval_node(node.body, ctx, cache)
    elif isinstance(node, ast.Constant):
        val = float(node.value)
        out = [val] * N
    elif isinstance(node, ast.Name):
        if node.id not in variables:
            raise _FormulaError("未知变量: %s" % node.id)
        out = variables[node.id]
    elif isinstance(node, ast.UnaryOp):
        arr = _eval_node(node.operand, ctx, cache)
        if isinstance(node.op, ast.UAdd):
            out = list(arr)
        elif isinstance(node.op, ast.USub):
            out = [None if v is None else -v for v in arr]
        else:
            raise _FormulaError("不支持的一元运算符")
    elif isinstance(node, ast.Compare):
        left = _eval_node(node.left, ctx, cache)
        right = _eval_node(node.comparators[0], ctx, cache)
        op = node.ops[0]
        out = [None] * N
        for i in range(N):
            a = left[i]
            b = right[i]
            if a is None or b is None:
                continue
            try:
                if isinstance(op, ast.Gt):
                    ok = a > b
                elif isinstance(op, ast.GtE):
                    ok = a >= b
                elif isinstance(op, ast.Lt):
                    ok = a < b
                elif isinstance(op, ast.LtE):
                    ok = a <= b
                elif isinstance(op, ast.Eq):
                    ok = a == b
                elif isinstance(op, ast.NotEq):
                    ok = a != b
                else:
                    raise _FormulaError("不支持的比较运算符")
            except (TypeError, ValueError):
                continue
            out[i] = 1.0 if ok else 0.0
    elif isinstance(node, ast.BinOp):
        left = _eval_node(node.left, ctx, cache)
        right = _eval_node(node.right, ctx, cache)
        op = node.op
        out = [None] * N
        for i in range(N):
            a = left[i]
            b = right[i]
            if a is None or b is None:
                continue
            try:
                if isinstance(op, ast.Add):
                    r = a + b
                elif isinstance(op, ast.Sub):
                    r = a - b
                elif isinstance(op, ast.Mult):
                    r = a * b
                elif isinstance(op, ast.Div):
                    if b == 0:
                        continue
                    r = a / b
                elif isinstance(op, ast.Mod):
                    if b == 0:
                        continue
                    r = a % b
                else:
                    raise _FormulaError("不支持的运算符")
            except (ZeroDivisionError, OverflowError, ValueError):
                continue
            if math.isfinite(r):
                out[i] = r
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise _FormulaError("不支持函数调用形式")
        func = node.func.id
        args = list(node.args)
        if func == _COMMUNITY_FUNC:
            out = _eval_community_call(node, ctx)
        elif func in ("ma", "ema", "std", "highest", "lowest", "ref"):
            x = _eval_node(args[0], ctx, cache)
            n = _literal_int(args[1])
            if n is None:
                raise _FormulaError("%s 周期非法" % func)
            if func == "ma":
                out = _ma(x, n)
            elif func == "ema":
                out = _ema(x, n)
            elif func == "std":
                out = _std(x, n)
            elif func == "highest":
                out = _highest(x, n)
            elif func == "lowest":
                out = _lowest(x, n)
            else:
                out = _ref(x, n)
        elif func == "rsi":
            if len(args) == 1:
                n = _literal_int(args[0])
                if n is None:
                    raise _FormulaError("rsi 周期非法")
                out = _rsi(variables["close"], n)
            else:
                x = _eval_node(args[0], ctx, cache)
                n = _literal_int(args[1])
                if n is None:
                    raise _FormulaError("rsi 周期非法")
                out = _rsi(x, n)
        elif func == "atr":
            n = _literal_int(args[0])
            if n is None:
                raise _FormulaError("atr 周期非法")
            out = _atr(variables["high"], variables["low"], variables["close"], n)
        elif func == "abs":
            arr = _eval_node(args[0], ctx, cache)
            out = [None if v is None else abs(v) for v in arr]
        elif func in ("max", "min"):
            a_arr = _eval_node(args[0], ctx, cache)
            b_arr = _eval_node(args[1], ctx, cache)
            out = [None] * N
            for i in range(N):
                a = a_arr[i]
                b = b_arr[i]
                if a is None or b is None:
                    continue
                out[i] = max(a, b) if func == "max" else min(a, b)
        else:
            raise _FormulaError("不支持的函数: %s" % func)
    else:
        raise _FormulaError("不支持的表达式语法: %s" % type(node).__name__)

    out = _clean_arr(out)
    if len(out) != N:
        out = (out + [None] * N)[:N]
    cache[key] = out
    return out


def _evaluate_expr_on_arrays(
    expr: Any,
    arrays: Dict[str, List[Optional[float]]],
    n: int,
    *,
    bars: Any = None,
    community_provider: Any = None,
) -> List[Optional[float]]:
    """对已归一化的列数组求值单条表达式；非法/异常 → 与 n 等长的 None 列表（内部 helper）。"""
    values: List[Optional[float]] = [None] * n
    try:
        if isinstance(expr, str) and expr.strip() and len(expr.strip()) <= CUSTOM_FORMULA_MAX_EXPR_LEN:
            tree = ast.parse(expr.strip(), mode="eval")
            _check_node(tree, {"nodes": 0, "community_enabled": True}, 0)
            ctx = {"n": n, "vars": arrays, "bars": bars, "community_provider": community_provider, "community_cache": {}}
            evaluated = _eval_node(tree, ctx, {})
            values = _clean_arr(evaluated)
            if len(values) != n:
                values = (values + [None] * n)[:n]
    except Exception:
        values = [None] * n
    return values


def evaluate_formula_expr(expr: Any, bars: Any, community_provider: Any = None) -> List[Optional[float]]:
    """对单条公式表达式求值：返回与 ``bars`` 等长的 ``List[float|None]``；永不抛异常。

    这是 FactorEngine 的 ``kind="formula"`` 因子与 AI 生成因子共用的入口；与
    ``evaluate_custom_indicator`` 使用同一套白名单 AST 校验/求值逻辑（不重复实现）。
    * ``expr`` 非法/过长/为空，或 ``bars`` 非法 → 返回 ``[]``（bars 非法/None）或与 bars 等长的
      ``[None] * n``（expr 非法）；调用方（FactorEngine.validate_scheme）应先校验表达式。
    * v5.0：expr 可含 ``community("id", "output"?, arg1, ...)``；默认自动调用社区指标库（带缓存），
      也可传 ``community_provider``（callable ``(community_id, output_name, args_list, bars) -> list|dict``）。
    * ``bars`` 支持与 ``evaluate_custom_indicator`` 相同的全部形式（dict 列表、list/tuple、
      位置数组、列式映射）；warmup/除零/非有限 → None；变量含 hl2/hlc3/ohlc4。
    """
    try:
        arrays, n = _bars_to_arrays(bars)
        if arrays is None:
            return []
        return _evaluate_expr_on_arrays(expr, arrays, n, bars=bars, community_provider=community_provider)
    except Exception:
        return []


def evaluate_custom_indicator(spec: Any, bars: Any, community_provider: Any = None) -> Dict[str, List[Optional[float]]]:
    """计算自定义指标：返回 ``{formula.name: [与 bars 等长, float|None]}``；**不抛异常**。

    * v5.0：若 spec 为 Pine（``engine=="pine"`` 或含非空 ``pine_code``）→ 分派 pine_engine，返回
      ``{plot_title: 数组}``（normalize 已按 plot 声明合成 formulas，键与 plot 标题一致）。
    * 普通 formula spec：``bars`` 可传 K 线 dict 列表（图表直接传 ``_klines``）、list/tuple、位置数组、
      列式映射；表达式可含 ``community(...)``（默认自动加载社区指标库）。
    * 每条公式独立 try：表达式非法/求值异常 → 该公式返回 ``[None] * n``（保持长度与 key），
      不影响同指标其它公式；warmup、除零、非有限结果均为 ``None``。
    * ``spec`` 非 dict 或没有 formulas 数组 → ``{}``；永远不抛异常。
    """
    try:
        if not isinstance(spec, dict):
            return {}
        if is_pine_indicator(spec):
            from . import pine_engine as _pine_engine
            return _pine_engine.evaluate_pine_indicator(spec, bars)
        formulas = spec.get("formulas")
        if not isinstance(formulas, (list, tuple)):
            return {}
        arrays, n = _bars_to_arrays(bars)
        if arrays is None:
            arrays = {key: [] for key in _VARIABLES}
            n = 0
        result: Dict[str, List[Optional[float]]] = {}
        for formula in formulas:
            if not isinstance(formula, dict):
                continue
            raw_name = formula.get("name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                continue
            result[raw_name.strip()] = _evaluate_expr_on_arrays(
                formula.get("expr"), arrays, n, bars=bars, community_provider=community_provider
            )
        return result
    except Exception:
        return {}
