"""Pine Script v6 旧子集解释器：词法 / 语法解析与静态分析（自 pine_engine 拆出）。

包含共享常量表、词法/逻辑行、表达式/语句解析器、``_Analyzer`` 与 prepare 缓存。
本模块不导入 :mod:`tradingflow.indicators.pine_engine`，可独立导入；公开入口仍是
:mod:`tradingflow.indicators.pine_engine`，由该模块完整回导这里的名字。
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

PINE_VERSION = "6"
# v5.2：解除代码字符数上限（0 = 不限；仅保留运行时间预算与宽松的结构上限，避免误输入/极端脚本耗尽资源）
PINE_MAX_CODE_LEN = 0
PINE_MAX_PLOTS = 6
PINE_MAX_PLOT_TITLE_LEN = 16
PINE_MAX_NAME_LEN = 24
PINE_MAX_INPUTS = 200
PINE_MAX_VARS = 5000
PINE_MAX_NODES = 200000
PINE_MAX_STATEMENTS = 20000
PINE_MAX_DEPTH = 80
PINE_MAX_BARS = 20000
PINE_MAX_HISTORY = 10000
PINE_TIME_BUDGET_SEC = 15.0
PINE_MAX_LINES = 20000

PALETTE = ("#F0B969", "#6DA9FF", "#C084FC", "#27C98C", "#F06468", "#E5B94E", "#22D3EE", "#F59E0B")
COLOR_MAP: Dict[str, str] = {
    "color.green": "#27C98C", "color.red": "#F06468", "color.orange": "#F0B969", "color.blue": "#6DA9FF",
    "color.purple": "#C084FC", "color.gray": "#8B93A7", "color.grey": "#8B93A7", "color.yellow": "#E5B94E",
    "color.white": "#FFFFFF", "color.black": "#000000", "color.silver": "#C0C0C0", "color.lime": "#00FF00",
    "color.aqua": "#00FFFF", "color.teal": "#008080", "color.navy": "#000080", "color.maroon": "#800000",
    "color.olive": "#808000", "color.fuchsia": "#FF00FF",
}
PLOT_STYLE_CONSTS = {"plot.style_line", "plot.style_histogram", "plot.style_cross", "plot.style_area", "plot.style_columns", "plot.style_stepline", "plot.style_circles"}
BUILTIN_SERIES = ("open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4")
INPUT_FUNCS = {"input.int": "int", "input.float": "float", "input.bool": "bool", "input.source": "source"}
NOOP_FUNCS = {"plotshape", "plotchar", "alertcondition", "fill", "bgcolor"}
TA_SIMPLE = {"sma", "ema", "rma", "wma", "highest", "lowest", "highestbars", "lowestbars", "stdev", "change", "roc", "rsi", "cum"}
TA_FUNCS = TA_SIMPLE | {"atr", "tr", "supertrend", "crossover", "crossunder", "cross", "barssince", "valuewhen"}
MATH_FUNCS = {"abs", "max", "min", "sqrt", "pow", "round", "floor", "ceil", "log", "log10", "sign"}
_TYPE_WORDS = {"float", "int", "bool", "string", "series", "simple", "const"}
_RESERVED = {"if", "else", "for", "while", "switch", "var", "and", "or", "not", "true", "false", "na", "import", "export", "method", "type", "library", "strategy"}
_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SLUG_RE = re.compile(r"[^a-z0-9_]+")


class PineSyntaxError(Exception):
    pass


class _RuntimeError(Exception):
    pass


# ===========================================================================
# 词法 / 逻辑行
# ===========================================================================
_NUM_RE = re.compile(r"(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_MULTI_OPS = (":=", "==", "!=", ">=", "<=", "=>", "+=", "-=", "*=", "/=")
_SINGLE_OPS = "+-*/%()[],?:><="
_CONT_END = {"+", "-", "*", "/", "%", "==", "!=", ">=", "<=", ">", "<", "?", ":", ",", "=", ":=", "and", "or", "not"}
_CONT_START = {"?", ":", "+", "-", "*", "/", "%", "==", "!=", ">=", "<=", ">", "<", "and", "or", ","}


def _lex_physical(raw: str, lineno: int) -> List[Tuple[str, Any, int]]:
    toks: List[Tuple[str, Any, int]] = []
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c in " \t":
            i += 1
            continue
        if raw.startswith("//", i):
            break
        if c == "#":
            m = re.match(r"#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}", raw[i:])
            if m:
                toks.append(("STRING", m.group(0), lineno))
                i += len(m.group(0))
                continue
        if c in ("'", '"'):
            quote = c
            i += 1
            buf: List[str] = []
            while i < n and raw[i] != quote:
                if raw[i] == "\\" and i + 1 < n:
                    nxt = raw[i + 1]
                    buf.append({"n": "\n", "t": "\t", "\\": "\\", quote: quote}.get(nxt, nxt))
                    i += 2
                else:
                    buf.append(raw[i])
                    i += 1
            if i >= n:
                raise PineSyntaxError("第 %d 行: 字符串未闭合" % lineno)
            i += 1
            toks.append(("STRING", "".join(buf), lineno))
            continue
        if c.isdigit() or (c == "." and i + 1 < n and raw[i + 1].isdigit()):
            m = _NUM_RE.match(raw, i)
            if not m:
                raise PineSyntaxError("第 %d 行: 数字格式非法" % lineno)
            text = m.group(0)
            try:
                val: Any = int(text) if ("." not in text and "e" not in text.lower()) else float(text)
            except Exception:
                raise PineSyntaxError("第 %d 行: 数字格式非法" % lineno)
            toks.append(("NUMBER", val, lineno))
            i = m.end()
            continue
        m = _NAME_RE.match(raw, i)
        if m:
            toks.append(("NAME", m.group(0), lineno))
            i = m.end()
            continue
        matched = False
        for op in _MULTI_OPS:
            if raw.startswith(op, i):
                toks.append(("OP", op, lineno))
                i += len(op)
                matched = True
                break
        if matched:
            continue
        if c in _SINGLE_OPS:
            toks.append(("OP", c, lineno))
            i += 1
            continue
        if c == ".":
            raise PineSyntaxError(
                "第 %d 行: 不支持的字符 '.'（成员/方法调用不在 Pine 子集：数组/UDT/用户函数、label.*/box.*/table.*/line.* 等完整 Pine 对象与绘图特性不支持；"
                "代码字符上限 v5.2 已解除，但该脚本仍需完整 Pine 支持）" % lineno
            )
        raise PineSyntaxError("第 %d 行: 不支持的字符 %r（仅支持 Pine v6 子集）" % (lineno, c))
    return toks


def _depth_delta(toks: Sequence[Tuple[str, Any, int]]) -> int:
    depth = 0
    for t in toks:
        if t[0] == "OP":
            if t[1] in ("(", "["):
                depth += 1
            elif t[1] in (")", "]"):
                depth -= 1
    return depth


def _ends_cont(toks: Sequence[Tuple[str, Any, int]], depth: int) -> bool:
    if depth > 0:
        return True
    if not toks:
        return False
    last = toks[-1]
    return (last[0] == "OP" and last[1] in _CONT_END) or (last[0] == "NAME" and last[1] in ("and", "or", "not"))


def _logical_lines(code: str) -> List[Tuple[int, List[Tuple[str, Any, int]], int]]:
    """按缩进与续行合并为逻辑行：[(indent, tokens, first_lineno), ...]。"""
    raw_lines = code.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[Tuple[int, List[Tuple[str, Any, int]], int]] = []
    buf: Optional[List[Tuple[str, Any, int]]] = None
    buf_indent = 0
    buf_line = 0
    prev_cont = False
    for lineno, raw in enumerate(raw_lines, 1):
        if not raw.strip() or raw.strip().startswith("//"):
            continue
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        indent = len(leading.replace("\t", "    "))
        toks = _lex_physical(raw, lineno)
        if not toks:
            continue
        depth = _depth_delta(toks)
        first = toks[0]
        starts_cont = (first[0] == "OP" and first[1] in _CONT_START) or (first[0] == "NAME" and first[1] in ("and", "or"))
        if buf is not None and (prev_cont or starts_cont):
            buf.extend(toks)
            prev_cont = _ends_cont(toks, depth)
        else:
            if buf is not None:
                out.append((buf_indent, buf, buf_line))
            buf = list(toks)
            buf_indent = indent
            buf_line = lineno
            prev_cont = _ends_cont(toks, depth)
    if buf is not None:
        out.append((buf_indent, buf, buf_line))
    return out


# ===========================================================================
# 表达式解析（递归下降 → dict AST）
# ===========================================================================
class _ExprParser:
    def __init__(self, toks: Sequence[Tuple[str, Any, int]], line: int = 0) -> None:
        self.toks = list(toks)
        self.p = 0
        self.line = line

    def peek(self, off: int = 0) -> Optional[Tuple[str, Any, int]]:
        idx = self.p + off
        return self.toks[idx] if idx < len(self.toks) else None

    def advance(self) -> Tuple[str, Any, int]:
        if self.p >= len(self.toks):
            raise PineSyntaxError("第 %d 行: 表达式意外结束" % self.line)
        t = self.toks[self.p]
        self.p += 1
        return t

    def at_end(self) -> bool:
        return self.p >= len(self.toks)

    def check_op(self, op: str) -> bool:
        t = self.peek()
        return bool(t and t[0] == "OP" and t[1] == op)

    def match_op(self, op: str) -> bool:
        if self.check_op(op):
            self.p += 1
            return True
        return False

    def expect_op(self, op: str) -> None:
        if not self.match_op(op):
            t = self.peek()
            raise PineSyntaxError("第 %d 行: 缺少 %r（当前 %r）" % (self.line, op, t[1] if t else "行尾"))

    def match_name(self, name: str) -> bool:
        t = self.peek()
        if t and t[0] == "NAME" and t[1] == name:
            self.p += 1
            return True
        return False

    def parse_full(self) -> Dict[str, Any]:
        node = self.parse_ternary()
        if not self.at_end():
            t = self.peek()
            raise PineSyntaxError("第 %d 行: 表达式后有多余内容 %r" % (self.line, t[1] if t else ""))
        return node

    def parse_ternary(self) -> Dict[str, Any]:
        line = self.peek()[2] if self.peek() else self.line
        cond = self.parse_or()
        if self.match_op("?"):
            a = self.parse_ternary()
            self.expect_op(":")
            b = self.parse_ternary()
            return {"t": "tern", "c": cond, "a": a, "b": b, "line": line}
        return cond

    def parse_or(self) -> Dict[str, Any]:
        left = self.parse_and()
        while self.match_name("or"):
            right = self.parse_and()
            left = {"t": "or", "l": left, "r": right, "line": left.get("line", self.line)}
        return left

    def parse_and(self) -> Dict[str, Any]:
        left = self.parse_not()
        while self.match_name("and"):
            right = self.parse_not()
            left = {"t": "and", "l": left, "r": right, "line": left.get("line", self.line)}
        return left

    def parse_not(self) -> Dict[str, Any]:
        t = self.peek()
        if t and t[0] == "NAME" and t[1] == "not":
            self.p += 1
            return {"t": "not", "e": self.parse_not(), "line": t[2]}
        return self.parse_comparison()

    def parse_comparison(self) -> Dict[str, Any]:
        left = self.parse_add()
        t = self.peek()
        if t and t[0] == "OP" and t[1] in (">", ">=", "<", "<=", "==", "!="):
            self.p += 1
            op = t[1]
            right = self.parse_add()
            return {"t": "cmp", "op": op, "l": left, "r": right, "line": left.get("line", t[2])}
        return left

    def parse_add(self) -> Dict[str, Any]:
        left = self.parse_mul()
        while True:
            t = self.peek()
            if t and t[0] == "OP" and t[1] in ("+", "-"):
                self.p += 1
                right = self.parse_mul()
                left = {"t": "bin", "op": t[1], "l": left, "r": right, "line": left.get("line", t[2])}
            else:
                return left

    def parse_mul(self) -> Dict[str, Any]:
        left = self.parse_unary()
        while True:
            t = self.peek()
            if t and t[0] == "OP" and t[1] in ("*", "/", "%"):
                self.p += 1
                right = self.parse_unary()
                left = {"t": "bin", "op": t[1], "l": left, "r": right, "line": left.get("line", t[2])}
            else:
                return left

    def parse_unary(self) -> Dict[str, Any]:
        t = self.peek()
        if t and t[0] == "OP" and t[1] in ("+", "-"):
            self.p += 1
            return {"t": "unary", "op": t[1], "e": self.parse_unary(), "line": t[2]}
        return self.parse_postfix()

    def parse_postfix(self) -> Dict[str, Any]:
        node = self.parse_primary()
        while True:
            if self.match_op("["):
                idx = self.parse_ternary()
                self.expect_op("]")
                node = {"t": "hist", "base": node, "idx": idx, "line": node.get("line", self.line)}
            elif self.peek() and self.peek()[0] == "OP" and self.peek()[1] == "(":
                if node.get("t") != "name":
                    raise PineSyntaxError("第 %d 行: 仅支持内置函数调用（不支持对表达式调用）" % node.get("line", self.line))
                args = self.parse_args()
                node = {"t": "call", "name": node["name"], "args": args, "line": node.get("line", self.line)}
            else:
                return node

    def parse_args(self) -> List[Dict[str, Any]]:
        self.expect_op("(")
        args: List[Dict[str, Any]] = []
        while not self.check_op(")"):
            name = None
            t0 = self.peek(0)
            t1 = self.peek(1)
            if t0 and t0[0] == "NAME" and t1 and t1[0] == "OP" and t1[1] == "=":
                name = t0[1]
                self.p += 2
            expr = self.parse_ternary()
            args.append({"name": name, "expr": expr})
            if self.match_op(","):
                if self.check_op(")"):
                    break
                continue
            break
        self.expect_op(")")
        return args

    def parse_primary(self) -> Dict[str, Any]:
        t = self.peek()
        if t is None:
            raise PineSyntaxError("第 %d 行: 表达式缺少操作数" % self.line)
        kind, value, lineno = t
        if kind == "NUMBER":
            self.p += 1
            return {"t": "num", "v": value, "line": lineno}
        if kind == "STRING":
            self.p += 1
            return {"t": "str", "v": value, "line": lineno}
        if kind == "OP" and value == "(":
            self.p += 1
            e = self.parse_ternary()
            self.expect_op(")")
            return e
        if kind == "NAME":
            self.p += 1
            if value == "true":
                return {"t": "bool", "v": True, "line": lineno}
            if value == "false":
                return {"t": "bool", "v": False, "line": lineno}
            if value == "na":
                nxt = self.peek()
                if nxt and nxt[0] == "OP" and nxt[1] == "(":
                    return {"t": "name", "name": "na", "line": lineno}  # na(x) 函数调用
                return {"t": "na", "line": lineno}
            if value in ("and", "or", "not", "if", "else", "var", "for", "while", "switch", "import", "export"):
                raise PineSyntaxError("第 %d 行: 此处不能使用关键字 %r" % (lineno, value))
            return {"t": "name", "name": value, "line": lineno}
        raise PineSyntaxError("第 %d 行: 不支持的表达式起始符号 %r" % (lineno, value))


def _parse_expr_tokens(toks: Sequence[Tuple[str, Any, int]], line: int) -> Dict[str, Any]:
    return _ExprParser(toks, line).parse_full()


# ===========================================================================
# 语句解析（缩进块）
# ===========================================================================
class _ScriptParser:
    def __init__(self, lines: List[Tuple[int, List[Tuple[str, Any, int]], int]]) -> None:
        self.lines = lines
        self.pos = 0
        self.variables: List[str] = []
        self.var_set: set = set()

    def _declare(self, name: str, is_var: bool) -> None:
        if name not in self.variables:
            self.variables.append(name)
        if is_var:
            self.var_set.add(name)

    def _expr_from(self, toks: Sequence[Tuple[str, Any, int]], line: int) -> Dict[str, Any]:
        if not toks:
            raise PineSyntaxError("第 %d 行: 缺少表达式" % line)
        return _parse_expr_tokens(toks, line)

    def parse(self) -> List[Dict[str, Any]]:
        if not self.lines:
            raise PineSyntaxError("Pine 代码为空")
        if self.lines[0][0] != 0:
            raise PineSyntaxError("第 %d 行: 顶层语句不应缩进" % self.lines[0][2])
        stmts = self._parse_block(0)
        if self.pos < len(self.lines):
            ind, toks, line = self.lines[self.pos]
            raise PineSyntaxError("第 %d 行: 缩进或语句结构非法（意外的缩进/多余的 else）" % line)
        return stmts

    def _parse_block(self, indent: int) -> List[Dict[str, Any]]:
        stmts: List[Dict[str, Any]] = []
        while self.pos < len(self.lines) and self.lines[self.pos][0] == indent:
            stmts.append(self._parse_statement(indent))
        return stmts

    def _block_after(self, parent_indent: int) -> List[Dict[str, Any]]:
        if self.pos < len(self.lines) and self.lines[self.pos][0] > parent_indent:
            block_indent = self.lines[self.pos][0]
            return self._parse_block(block_indent)
        return []

    def _parse_if_tail(self, cond: Dict[str, Any], line: int, indent: int) -> Dict[str, Any]:
        self.pos += 1
        then_block = self._block_after(indent)
        else_block: List[Dict[str, Any]] = []
        while self.pos < len(self.lines) and self.lines[self.pos][0] == indent:
            toks = self.lines[self.pos][1]
            if not (toks and toks[0][0] == "NAME" and toks[0][1] == "else"):
                break
            if len(toks) > 1 and toks[1][0] == "NAME" and toks[1][1] == "if":
                if len(toks) < 3:
                    raise PineSyntaxError("第 %d 行: else if 缺少条件" % toks[0][2])
                cond2 = self._expr_from(toks[2:], toks[0][2])
                nested = self._parse_if_tail(cond2, toks[0][2], indent)
                else_block = [nested]
                self.pos = self.pos
                return {"t": "if", "cond": cond, "then": then_block, "else": else_block, "line": line}
            if len(toks) > 1:
                raise PineSyntaxError("第 %d 行: else 后不支持表达式（仅 else / else if）" % toks[1][2])
            self.pos += 1
            else_block = self._block_after(indent)
            break
        return {"t": "if", "cond": cond, "then": then_block, "else": else_block, "line": line}

    def _parse_tuple_assign(self, toks: Sequence[Tuple[str, Any, int]], line: int) -> Dict[str, Any]:
        """解析 ``[a, b] = ta.supertrend(factor, atrPeriod)``（仅 2 个变量；右侧仅支持 ta.supertrend）。"""
        depth = 0
        close = -1
        for k, t in enumerate(toks):
            if t[0] == "OP" and t[1] == "[":
                depth += 1
            elif t[0] == "OP" and t[1] == "]":
                depth -= 1
                if depth == 0:
                    close = k
                    break
        if close < 0:
            raise PineSyntaxError("第 %d 行: 元组解构缺少 ]（应为 [a, b] = ta.supertrend(...)）" % line)
        inner = list(toks[1:close])
        names: List[str] = []
        expect_name = True
        for t in inner:
            if expect_name:
                if t[0] != "NAME":
                    raise PineSyntaxError("第 %d 行: 元组解构变量名非法 %r（应为 [a, b] = ...）" % (line, t[1]))
                nm = t[1]
                if "." in nm or not _ID_RE.match(nm) or nm in _RESERVED:
                    raise PineSyntaxError("第 %d 行: 元组解构变量名非法或与保留字冲突：%r" % (line, nm))
                names.append(nm)
                expect_name = False
            else:
                if t[0] == "OP" and t[1] == ",":
                    expect_name = True
                else:
                    raise PineSyntaxError("第 %d 行: 元组解构语法非法（应为 [a, b] = ...）" % line)
        if inner and expect_name:
            raise PineSyntaxError("第 %d 行: 元组解构语法非法（末尾多余的逗号）" % line)
        if len(names) != 2:
            raise PineSyntaxError("第 %d 行: 元组解构需要 2 个变量（当前 %d 个）；仅支持 [a, b] = ta.supertrend(...)" % (line, len(names)))
        if len(set(names)) != 2:
            raise PineSyntaxError("第 %d 行: 元组解构变量名重复：%r" % (line, names))
        rest = list(toks[close + 1:])
        if len(rest) < 2 or rest[0][0] != "OP" or rest[0][1] not in ("=", ":="):
            raise PineSyntaxError("第 %d 行: 元组解构缺少 =（应为 [a, b] = ta.supertrend(...)）" % line)
        expr = self._expr_from(rest[1:], line)
        if not (isinstance(expr, dict) and expr.get("t") == "call" and expr.get("name") == "ta.supertrend"):
            raise PineSyntaxError("第 %d 行: 元组解构右侧仅支持 ta.supertrend(factor, atrPeriod)（返回 (supertrend, direction)）" % line)
        for nm in names:
            self._declare(nm, False)
        self.pos += 1
        return {"t": "tup_assign", "names": names, "expr": expr, "line": line}

    def _parse_statement(self, indent: int) -> Dict[str, Any]:
        ind, toks, line = self.lines[self.pos]
        first = toks[0]
        if first[0] == "NAME":
            v = first[1]
            if v == "if":
                cond = self._expr_from(toks[1:], line)
                return self._parse_if_tail(cond, line, indent)
            if v == "else":
                raise PineSyntaxError("第 %d 行: else 没有对应的 if" % line)
            if v in ("for", "while", "switch"):
                raise PineSyntaxError("第 %d 行: 不支持 %r 语句（Pine v6 子集不含循环/switch）" % (line, v))
            if v in ("import", "export", "library", "strategy"):
                raise PineSyntaxError("第 %d 行: 不支持 %r（仅支持 indicator 指标脚本）" % (line, v))
        # ---- v5.1 元组解构：[a, b] = ta.supertrend(factor, atrPeriod)
        if first[0] == "OP" and first[1] == "[":
            return self._parse_tuple_assign(toks, line)
        # ---- var declaration / typed declaration / assignment
        is_var = False
        idx = 0
        if first[0] == "NAME" and first[1] == "var":
            is_var = True
            idx = 1
        if idx < len(toks) and toks[idx][0] == "NAME" and toks[idx][1] in _TYPE_WORDS:
            idx += 1
        if (
            idx + 1 < len(toks)
            and toks[idx][0] == "NAME"
            and toks[idx + 1][0] == "OP"
            and toks[idx + 1][1] in ("=", ":=")
        ):
            name = toks[idx][1]
            if "." in name or not _ID_RE.match(name) or name in _RESERVED:
                raise PineSyntaxError("第 %d 行: 变量名非法或与保留字冲突：%r" % (line, name))
            op = toks[idx + 1][1]
            expr = self._expr_from(toks[idx + 2:], line)
            self._declare(name, is_var)
            self.pos += 1
            return {"t": "assign", "name": name, "expr": expr, "is_var": is_var, "op": op, "line": line}
        if is_var:
            raise PineSyntaxError("第 %d 行: var 声明语法应为 `var [类型] name = expr`" % line)
        if idx != 0:
            # e.g. `float x` without assignment
            raise PineSyntaxError("第 %d 行: 语句语法非法（缺少赋值）" % line)
        expr = self._expr_from(toks, line)
        self.pos += 1
        return {"t": "expr", "expr": expr, "line": line}


# ===========================================================================
# 静态分析：校验 + 元数据（plots / inputs / indicator）
# ===========================================================================
def _arg_positional(args: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [a["expr"] for a in args if a.get("name") is None]


def _arg_named(args: Sequence[Dict[str, Any]], name: str) -> Optional[Dict[str, Any]]:
    for a in args:
        if a.get("name") == name:
            return a["expr"]
    return None


def _const_value(node: Any) -> Tuple[bool, Any]:
    """常量求值（仅数字/布尔/字符串/na/一元±；用于 input 默认值与参数校验）。"""
    if not isinstance(node, dict):
        return False, None
    t = node.get("t")
    if t in ("num", "str", "bool"):
        return True, node.get("v")
    if t == "na":
        return True, None
    if t == "unary" and node.get("op") in ("+", "-"):
        ok, v = _const_value(node.get("e"))
        if ok and isinstance(v, (int, float)) and not isinstance(v, bool):
            return True, (v if node["op"] == "+" else -v)
        return False, None
    return False, None


def _num_literal(node: Any) -> Tuple[bool, Optional[float]]:
    ok, v = _const_value(node)
    if ok and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
        return True, float(v)
    return False, None


def _is_int_literal(node: Any) -> bool:
    ok, v = _const_value(node)
    return ok and isinstance(v, int) and not isinstance(v, bool)


def _hex_color_from_node(node: Any) -> Tuple[bool, Optional[str]]:
    if not isinstance(node, dict):
        return False, None
    if node.get("t") == "name" and node.get("name") in COLOR_MAP:
        return True, COLOR_MAP[node["name"]]
    if node.get("t") == "str":
        s = str(node.get("v") or "").strip()
        if re.match(r"^#[0-9a-fA-F]{6}$", s):
            return True, s.upper()
        if re.match(r"^#[0-9a-fA-F]{3}$", s):
            return True, "#" + "".join(ch * 2 for ch in s[1:]).upper()
        return False, None
    return False, None


class _Analyzer:
    def __init__(self, parser: _ScriptParser, stmts: List[Dict[str, Any]], code: str) -> None:
        self.parser = parser
        self.stmts = stmts
        self.code = code
        self.errors: List[str] = []
        self.nodes = 0
        self.stmt_count = 0
        self.plots: List[Dict[str, Any]] = []
        self.inputs: List[Dict[str, Any]] = []
        self.indicator_meta: Dict[str, Any] = {}
        self.indicator_calls = 0
        self.variables = set(parser.variables)
        self.allowed_names = self.variables | set(BUILTIN_SERIES) | set(COLOR_MAP) | PLOT_STYLE_CONSTS

    def err(self, line: int, msg: str) -> None:
        if len(self.errors) < 40:
            self.errors.append(("第 %d 行: %s" % (line, msg)) if line else msg)

    def run(self) -> List[str]:
        try:
            self._block(self.stmts, 0)
        except RecursionError:
            self.err(0, "表达式/语句嵌套过深")
        except PineSyntaxError as exc:
            self.err(0, str(exc))
        if not self.plots and not self.errors:
            self.err(0, "至少需要 1 个 plot(...) 输出（最多 %d 个）" % PINE_MAX_PLOTS)
        if len(self.plots) > PINE_MAX_PLOTS:
            self.err(0, "plot 数量过多（%d 个，最多 %d 个）" % (len(self.plots), PINE_MAX_PLOTS))
        if len(self.variables) > PINE_MAX_VARS:
            self.err(0, "变量过多（%d 个，最多 %d 个）" % (len(self.variables), PINE_MAX_VARS))
        if self.stmt_count > PINE_MAX_STATEMENTS:
            self.err(0, "语句过多（%d 条，最多 %d 条）" % (self.stmt_count, PINE_MAX_STATEMENTS))
        if self.nodes > PINE_MAX_NODES:
            self.err(0, "表达式节点过多（%d 个，最多 %d 个）" % (self.nodes, PINE_MAX_NODES))
        if len(self.inputs) > PINE_MAX_INPUTS:
            self.err(0, "input 数量过多（%d 个，最多 %d 个）" % (len(self.inputs), PINE_MAX_INPUTS))
        return self.errors

    def _block(self, stmts: Sequence[Dict[str, Any]], depth: int) -> None:
        if depth > PINE_MAX_DEPTH:
            self.err(0, "语句嵌套过深（上限 %d 层）" % PINE_MAX_DEPTH)
            return
        for stmt in stmts:
            self.stmt_count += 1
            t = stmt.get("t")
            if t == "assign":
                self._expr(stmt["expr"], 0)
            elif t == "tup_assign":
                self._expr(stmt["expr"], 0)
            elif t == "expr":
                self._expr(stmt["expr"], 0)
            elif t == "if":
                self._expr(stmt["cond"], 0)
                self._block(stmt.get("then") or [], depth + 1)
                self._block(stmt.get("else") or [], depth + 1)

    def _expr(self, node: Any, depth: int) -> None:
        if not isinstance(node, dict):
            return
        self.nodes += 1
        if self.nodes > PINE_MAX_NODES:
            return
        if depth > PINE_MAX_DEPTH:
            self.err(node.get("line", 0), "表达式嵌套过深（上限 %d 层）" % PINE_MAX_DEPTH)
            return
        t = node.get("t")
        line = int(node.get("line") or 0)
        if t == "name":
            name = node.get("name")
            if name not in self.allowed_names:
                self.err(line, "未定义变量或名称：%s（仅支持内置 series、已赋值变量与 color/plot 常量）" % name)
        elif t == "call":
            self._call(node, depth, line)
        elif t == "hist":
            self._expr(node.get("base"), depth + 1)
            self._expr(node.get("idx"), depth + 1)
            idx = node.get("idx")
            if idx is not None and idx.get("t") not in ("num", "unary"):
                self.err(line, "历史引用 [n] 的 n 必须是整数常量")
            else:
                ok, val = _const_value(idx)
                if not ok or not isinstance(val, int) or isinstance(val, bool) or val < 0 or val > PINE_MAX_HISTORY:
                    self.err(line, "历史引用 [n] 需为 0–%d 的整数常量" % PINE_MAX_HISTORY)
        elif t == "unary":
            self._expr(node.get("e"), depth + 1)
        elif t in ("bin", "cmp", "and", "or"):
            self._expr(node.get("l"), depth + 1)
            self._expr(node.get("r"), depth + 1)
        elif t == "not":
            self._expr(node.get("e"), depth + 1)
        elif t == "tern":
            self._expr(node.get("c"), depth + 1)
            self._expr(node.get("a"), depth + 1)
            self._expr(node.get("b"), depth + 1)

    # ---- calls
    def _call(self, node: Dict[str, Any], depth: int, line: int) -> None:
        name = node.get("name")
        args = node.get("args") or []
        pos = _arg_positional(args)
        if name == "plot":
            self._plot(node, pos, line)
            return
        if name in INPUT_FUNCS:
            self._input(node, name, pos, line)
            return
        if name == "indicator":
            self._indicator(node, pos, line)
            return
        if name in NOOP_FUNCS:
            # 兼容 no-op 绘图/告警调用；参数不执行（安全），也不校验其内部表达式
            return
        if name in ("nz", "na"):
            for a in args:
                self._expr(a["expr"], depth + 1)
            if name == "na" and len(pos) != 1:
                self.err(line, "na(x) 需要 1 个参数")
            if name == "nz" and not (1 <= len(pos) <= 2) and _arg_named(args, "x") is None:
                self.err(line, "nz(x, fallback?) 需要 1–2 个参数")
            return
        if name.startswith("math."):
            fn = name[5:]
            if fn not in MATH_FUNCS:
                self.err(line, "不支持的 math 函数：%s（支持 %s）" % (name, ", ".join(sorted("math." + x for x in MATH_FUNCS))))
                return
            for a in args:
                self._expr(a["expr"], depth + 1)
            cnt = len(pos) + len([a for a in args if a.get("name") is not None])
            if fn in ("abs", "sqrt", "floor", "ceil", "log", "log10", "sign") and cnt != 1:
                self.err(line, "%s 需要 1 个参数" % name)
            elif fn in ("pow",) and len(pos) != 2:
                self.err(line, "math.pow 需要 2 个参数")
            elif fn in ("max", "min") and len(pos) < 2:
                self.err(line, "%s 需要至少 2 个参数" % name)
            elif fn == "round" and not (1 <= len(pos) <= 2):
                self.err(line, "math.round 需要 1–2 个参数")
            return
        if name.startswith("ta."):
            fn = name[3:]
            if fn not in TA_FUNCS:
                self.err(line, "不支持的 ta 函数：%s（支持 %s）" % (name, ", ".join(sorted("ta." + x for x in TA_FUNCS))))
                return
            for a in args:
                self._expr(a["expr"], depth + 1)
            need: Dict[str, Tuple[int, int]] = {
                "sma": (2, 2), "ema": (2, 2), "rma": (2, 2), "wma": (2, 2), "highest": (2, 2), "lowest": (2, 2),
                "highestbars": (2, 2), "lowestbars": (2, 2), "supertrend": (2, 2),
                "stdev": (2, 3), "atr": (1, 1), "rsi": (2, 2), "change": (1, 2), "roc": (1, 2),
                "crossover": (2, 2), "crossunder": (2, 2), "cross": (2, 2), "barssince": (1, 1), "valuewhen": (2, 3),
                "cum": (1, 1), "tr": (0, 1),
            }
            lo, hi = need.get(fn, (0, 99))
            if not (lo <= len(pos) <= hi):
                self.err(line, "%s 参数个数非法（当前 %d 个）" % (name, len(pos)))
            if fn == "supertrend" and len(pos) >= 2:
                f_node, p_node = pos[0], pos[1]
                if p_node is not None:
                    okc, cv = _const_value(p_node)
                    if okc and (not isinstance(cv, int) or isinstance(cv, bool) or cv < 1):
                        self.err(line, "ta.supertrend 的 atrPeriod 必须为正整数常量（或 input.int 等整数表达式）")
                if f_node is not None:
                    okc, cv = _const_value(f_node)
                    if okc and (isinstance(cv, bool) or not isinstance(cv, (int, float))):
                        self.err(line, "ta.supertrend 的 factor 必须为数字（数字常量/表达式/input.float 变量）")
            return
        self.err(line, "不支持的函数或调用：%s（Pine v6 子集不允许自定义函数/任意调用）" % name)

    def _indicator(self, node: Dict[str, Any], pos: List[Dict[str, Any]], line: int) -> None:
        args = node.get("args") or []
        self.indicator_calls += 1
        if self.indicator_calls > 1:
            self.err(line, "只允许一个 indicator(...) 声明")
            return
        # 参数表达式不执行；只静态提取 title/shorttitle/overlay
        title_node = _arg_named(args, "title") or (pos[0] if len(pos) >= 1 else None)
        short_node = _arg_named(args, "shorttitle") or (pos[1] if len(pos) >= 2 else None)
        overlay_node = _arg_named(args, "overlay") or (pos[2] if len(pos) >= 3 else None)
        title = None
        if title_node is not None:
            ok, v = _const_value(title_node)
            if not ok or not isinstance(v, str):
                self.err(line, "indicator 的标题必须为字符串常量")
            else:
                title = v.strip()
                if not title:
                    self.err(line, "indicator 标题不能为空")
        shorttitle = None
        if short_node is not None:
            ok, v = _const_value(short_node)
            if not ok or not isinstance(v, str):
                self.err(line, "indicator shorttitle 必须为字符串常量")
            else:
                shorttitle = v
        overlay = True
        if overlay_node is not None:
            ok, v = _const_value(overlay_node)
            if not ok or not isinstance(v, bool):
                self.err(line, "indicator overlay 必须为 true/false 常量")
            else:
                overlay = v
        self.indicator_meta = {"title": title, "shorttitle": shorttitle, "overlay": overlay, "line": line}

    def _input(self, node: Dict[str, Any], name: str, pos: List[Dict[str, Any]], line: int) -> None:
        typ = INPUT_FUNCS[name]
        args = node.get("args") or []
        default_node = _arg_named(args, "defval") or (pos[0] if len(pos) >= 1 else None)
        title_node = _arg_named(args, "title") or (pos[1] if len(pos) >= 2 else None)
        min_node = _arg_named(args, "minval") or (pos[2] if len(pos) >= 3 else None)
        max_node = _arg_named(args, "maxval") or (pos[3] if len(pos) >= 4 else None)
        step_node = _arg_named(args, "step") or (pos[4] if len(pos) >= 5 else None)
        idx = len(self.inputs)
        title = ""
        if title_node is not None:
            ok, v = _const_value(title_node)
            if not ok or not isinstance(v, str):
                self.err(line, "input 的标题必须为字符串常量")
            else:
                title = v.strip()
        if not title:
            title = "参数%d" % (idx + 1)
        default_val: Any = None
        if typ == "source":
            if default_node is None:
                self.err(line, "input.source 需要默认 series（如 close）")
            elif default_node.get("t") == "name" and default_node.get("name") in BUILTIN_SERIES:
                default_val = default_node["name"]
            else:
                self.err(line, "input.source 的默认值必须为内置 series（如 close/hl2）")
        elif default_node is None:
            self.err(line, "%s 需要默认值" % name)
        else:
            ok, v = _const_value(default_node)
            if not ok or v is None:
                self.err(line, "%s 的默认值必须为常量" % name)
            elif typ == "bool":
                if not isinstance(v, bool):
                    self.err(line, "input.bool 的默认值必须为 true/false")
                default_val = v
            elif typ == "int":
                okn, nv = _num_literal(default_node)
                if not okn or not _is_int_literal(default_node):
                    self.err(line, "input.int 的默认值必须为整数常量")
                default_val = int(nv) if okn else None
            elif typ == "float":
                okn, nv = _num_literal(default_node)
                if not okn:
                    self.err(line, "input.float 的默认值必须为有限数字常量")
                default_val = nv
        meta: Dict[str, Any] = {"name": "input%d" % (idx + 1), "title": title, "type": typ, "default": default_val}
        for key, nd in (("min", min_node), ("max", max_node), ("step", step_node)):
            if nd is not None:
                okn, nv = _num_literal(nd)
                if not okn:
                    self.err(line, "%s 的 %s 必须为有限数字常量" % (name, key))
                else:
                    meta[key] = nv
        if typ == "int":
            for key in ("min", "max", "step", "default"):
                if key in meta and meta[key] is not None:
                    if isinstance(meta[key], bool) or not float(meta[key]).is_integer():
                        self.err(line, "input.int 的 %s 必须为整数" % key)
                    else:
                        meta[key] = int(meta[key])
        if "min" in meta and "max" in meta and meta["min"] > meta["max"]:
            self.err(line, "%s 的 minval 不能大于 maxval" % name)
        node["input_index"] = idx
        self.inputs.append(meta)

    def _plot(self, node: Dict[str, Any], pos: List[Dict[str, Any]], line: int) -> None:
        args = node.get("args") or []
        idx = len(self.plots)
        series_node = _arg_named(args, "series") or (pos[0] if len(pos) >= 1 else None)
        if series_node is None:
            self.err(line, "plot 缺少 series 参数")
        else:
            self._expr(series_node, 0)
        title_node = _arg_named(args, "title")
        if title_node is None and len(pos) >= 2:
            title_node = pos[1]
        title: Optional[str] = None
        if title_node is not None:
            ok, v = _const_value(title_node)
            if not ok or not isinstance(v, str):
                self.err(line, "plot 的 title 必须为字符串常量")
            else:
                title = v.strip()
                if not title:
                    self.err(line, "plot title 不能为空")
                elif len(title) > PINE_MAX_PLOT_TITLE_LEN:
                    self.err(line, "plot title 过长（%r，上限 %d 字符）" % (title, PINE_MAX_PLOT_TITLE_LEN))
        if title is None:
            title = "plot%d" % (idx + 1)
        if any(p["title"] == title for p in self.plots):
            self.err(line, "plot title 重复：%r（每个 plot 的 title 必须唯一）" % title)
        color_node = _arg_named(args, "color")
        if color_node is None and len(pos) >= 3:
            color_node = pos[2]
        color: Optional[str] = None
        if color_node is not None:
            okc, hx = _hex_color_from_node(color_node)
            if not okc:
                self.err(line, "plot 的 color 仅支持 color.* 常量或 #RGB/#RRGGBB 字符串")
            else:
                color = hx
        wl_node = _arg_named(args, "linewidth")
        if wl_node is not None:
            okw, wv = _num_literal(wl_node)
            if not okw or wv is None or wv <= 0:
                self.err(line, "plot 的 linewidth 必须为正数字常量")
        # 其余命名/位置参数（style/offset/trackprice/...）为兼容而忽略
        node["plot_index"] = idx
        self.plots.append({"index": idx, "title": title, "color": color, "line": line})


# ===========================================================================
# prepare（解析 + 校验 + 元数据；按 code 缓存）
# ===========================================================================
@lru_cache(maxsize=64)
def _prepare_cached(code: str) -> Tuple[Optional[Dict[str, Any]], Tuple[str, ...]]:
    errors: List[str] = []
    if not isinstance(code, str) or not code.strip():
        return None, ("Pine 代码不能为空",)
    # v5.2：代码字符数上限已解除（PINE_MAX_CODE_LEN=0；保留可配置项以便未来按需设置安全阈值）
    if PINE_MAX_CODE_LEN and len(code) > PINE_MAX_CODE_LEN:
        return None, ("Pine 代码过长（%d 字符，上限 %d）" % (len(code), PINE_MAX_CODE_LEN),)
    # 版本声明（可选；出现则必须为 6）
    ver = re.search(r"//@version=(\d+)", code)
    if ver and ver.group(1) != PINE_VERSION:
        errors.append("第 %d 行: 仅支持 Pine Script v6（当前 //@version=%s）" % (code[: ver.start()].count("\n") + 1, ver.group(1)))
    try:
        lines = _logical_lines(code)
    except PineSyntaxError as exc:
        return None, tuple(errors + [str(exc)])
    except RecursionError:
        return None, tuple(errors + ["Pine 代码嵌套过深"])
    if len(lines) > PINE_MAX_LINES:
        return None, tuple(errors + ["Pine 代码行数过多（%d 行，上限 %d）" % (len(lines), PINE_MAX_LINES)])
    try:
        parser = _ScriptParser(lines)
        stmts = parser.parse()
    except PineSyntaxError as exc:
        return None, tuple(errors + [str(exc)])
    except RecursionError:
        return None, tuple(errors + ["Pine 代码嵌套过深"])
    except Exception as exc:  # 防御：解析器不应抛非预期异常
        return None, tuple(errors + ["Pine 代码解析失败：%s" % type(exc).__name__])
    analyzer = _Analyzer(parser, stmts, code)
    aerrs = analyzer.run()
    errors.extend(aerrs)
    if errors:
        return None, tuple(errors[:40])
    prepared = {
        "code": code,
        "stmts": stmts,
        "variables": list(parser.variables),
        "var_set": set(parser.var_set),
        "plots": analyzer.plots,
        "inputs": analyzer.inputs,
        "indicator": analyzer.indicator_meta,
    }
    return prepared, ()


__all__ = [
    "PINE_VERSION",
    "PINE_MAX_CODE_LEN",
    "PINE_MAX_PLOTS",
    "PINE_MAX_PLOT_TITLE_LEN",
    "PINE_MAX_NAME_LEN",
    "PINE_MAX_INPUTS",
    "PINE_MAX_VARS",
    "PINE_MAX_NODES",
    "PINE_MAX_STATEMENTS",
    "PINE_MAX_DEPTH",
    "PINE_MAX_BARS",
    "PINE_MAX_HISTORY",
    "PINE_TIME_BUDGET_SEC",
    "PINE_MAX_LINES",
    "PALETTE",
    "COLOR_MAP",
    "PLOT_STYLE_CONSTS",
    "BUILTIN_SERIES",
    "INPUT_FUNCS",
    "NOOP_FUNCS",
    "TA_SIMPLE",
    "TA_FUNCS",
    "MATH_FUNCS",
    "_TYPE_WORDS",
    "_RESERVED",
    "_ID_RE",
    "_SLUG_RE",
    "_NUM_RE",
    "_NAME_RE",
    "_MULTI_OPS",
    "_SINGLE_OPS",
    "_CONT_END",
    "_CONT_START",
    "PineSyntaxError",
    "_RuntimeError",
    "_lex_physical",
    "_depth_delta",
    "_ends_cont",
    "_logical_lines",
    "_ExprParser",
    "_parse_expr_tokens",
    "_ScriptParser",
    "_arg_positional",
    "_arg_named",
    "_const_value",
    "_num_literal",
    "_is_int_literal",
    "_hex_color_from_node",
    "_Analyzer",
    "_prepare_cached",
]
