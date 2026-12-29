"""Pine 指标「参考默认」预设（不修改用户 Pine 源码，只作为输入覆盖的初始值）。

v5.2：用户提供的 SMC Marks 脚本的原始默认开关较保守（仅摆动结构/区间/仪表盘）；
按参考 TradingView 设置页，SMC 的参考默认应为：

* 开：Show HH / HL / LH / LL、Show BMS / CHoCH（原默认）、Show MBOS / iCHoCH（内部结构）、
  Show Order Blocks、Max Blocks Per Side = 5、Show Equal Highs / Lows、Show Trading Range；
* 关：Show Premium / Discount / Equilibrium、Show Fair Value Gaps、HOD / LOD、HOW / LOW、
  Show Fractals、Show SMC Glossary、Confirmed Swing Trend Background、Color Candles；
* 保留：Show Trend / Range Table = true（仪表盘 + 设置按钮入口）、Label Size = Small、
  Break Confirmation = Close、Mitigation = Close 等脚本原默认。

设置窗口「恢复默认设置」会重置到该预设（而不是脚本原始保守默认）；用户一次「应用/确定」后
预设会作为 ``input_values`` 写入 spec 持久化；没有 input_values 的旧 spec 在评估时也自动套用预设。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


SMC_PRESET: Dict[str, Any] = {
    "id": "smc_reference_defaults",
    "name": "SMC Marks · 参考默认开关",
    "note": "参考 LuxAlgo SMC 设置页：内部结构 / 摆动结构 / 订单块 / EQH·EQL 开启；"
            "Premium·Discount 区域、FVG、MTF 高低点、分形、Color Candles 默认关闭。",
    "requires": (
        "Continuation Label", "Show MBOS / iCHoCH", "Show Order Blocks",
        "Show Equal Highs / Lows", "Show Premium / Discount / Equilibrium",
        "Confirmed Swing Trend Background", "Show SMC Glossary",
    ),
    "overrides": {
        "Show HH / HL / LH / LL": True,
        "Show BMS / CHoCH": True,
        "Show MBOS / iCHoCH": True,
        "Show Trading Range": True,
        "Show Premium / Discount / Equilibrium": False,
        "Show Order Blocks": True,
        "Max Blocks Per Side": 5,
        "Show Fair Value Gaps": False,
        "Show Equal Highs / Lows": True,
        "Show HOD / LOD": False,
        "Show HOW / LOW": False,
        "Show Fractals": False,
        "Show Trend / Range Table": True,
        "Show SMC Glossary": False,
        "Confirmed Swing Trend Background": False,
    },
    "color_candles": False,
}

PINE_PRESETS: List[Dict[str, Any]] = [SMC_PRESET]


def pine_preset_for(spec: Any) -> Optional[Dict[str, Any]]:
    """根据归一化 spec（或 inputs 列表）识别应套用的参考预设；无匹配返回 None。"""
    inputs: Any = None
    if isinstance(spec, dict):
        inputs = spec.get("inputs")
    elif isinstance(spec, (list, tuple)):
        inputs = spec
    if not isinstance(inputs, (list, tuple)):
        return None
    titles = {str(x.get("title") or "") for x in inputs if isinstance(x, dict)}
    for ps in PINE_PRESETS:
        if all(req in titles for req in ps.get("requires") or ()):
            return ps
    return None


def preset_input_values(spec: Any, preset: Optional[Dict[str, Any]] = None) -> List[Any]:
    """返回与 ``spec["inputs"]`` 等长的预设覆盖列表（未覆盖位置为 None）。"""
    inputs = spec.get("inputs") if isinstance(spec, dict) else spec
    if not isinstance(inputs, (list, tuple)):
        return []
    ps = preset if isinstance(preset, dict) else pine_preset_for(spec)
    vals: List[Any] = [None] * len(inputs)
    if not isinstance(ps, dict):
        return vals
    overrides = ps.get("overrides") or {}
    for i, inp in enumerate(inputs):
        if not isinstance(inp, dict):
            continue
        title = str(inp.get("title") or "")
        if title in overrides:
            vals[i] = overrides[title]
    return vals


__all__ = ["PINE_PRESETS", "SMC_PRESET", "pine_preset_for", "preset_input_values"]
