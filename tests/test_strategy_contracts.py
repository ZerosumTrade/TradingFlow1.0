"""Regression tests for shared strategy contracts and service boundaries."""
from __future__ import annotations

import copy
import inspect
from types import SimpleNamespace

import pytest

from tradingflow.backtest import optimization
from tradingflow.contracts.strategy import (
    MAX_OPTIMIZATION_TRIALS,
    MAX_PORTFOLIO_LEGS,
    MAX_REPLAY_EVENTS,
    POSITION_SIZE_PCT_UNIT,
    STRATEGY_OBJECTIVES,
    SearchSpaceError,
    expand_search_space_values,
    extract_search_space,
    resolve_strategy_scheme,
    validate_position_size_pct,
    validate_search_space,
)
from tradingflow.live.errors import LiveError
from tradingflow.services import ai_studio, strategy_ai


def scheme():
    return {
        "id": "contract_test",
        "name": "Contract test",
        "timeframe": "5m",
        "symbols": ["BTC-USDT-SWAP"],
        "factors": [
            {"id": "fast", "indicator": "ema", "params": {"period": 5, "source": "close"}},
            {"id": "slow", "indicator": "ema", "params": {"period": 20}},
        ],
        "signals": {"long_entry": {"left": "fast", "op": ">", "right": 0}},
    }


class SchemeController:
    def __init__(self, stored=None, errors=None):
        self.active_scheme_id = "contract_test"
        self.stored = stored or scheme()
        self.errors = list(errors or [])
        self.validated = []

    def get_scheme(self, scheme_id):
        assert scheme_id == self.active_scheme_id
        return {"scheme": copy.deepcopy(self.stored), "active_scheme_id": self.active_scheme_id}

    def validate_scheme(self, payload):
        self.validated.append(copy.deepcopy(payload))
        return {"valid": not self.errors, "errors": list(self.errors)}


def test_shared_limits_and_objectives_are_the_single_source_of_truth():
    assert optimization.OBJECTIVES is STRATEGY_OBJECTIVES
    assert optimization.MAX_TRIALS_LIMIT == MAX_OPTIMIZATION_TRIALS
    assert MAX_PORTFOLIO_LEGS == 8
    assert MAX_REPLAY_EVENTS == 200_000


def test_search_space_validation_normalises_values_without_mutating_input():
    raw = [
        {"factor_id": " fast ", "param": " period ", "values": [5, 5.0, 9]},
        {"factor_id": "slow", "param": "period", "values": [20]},
    ]
    original = copy.deepcopy(raw)
    dimensions = validate_search_space(scheme(), raw)
    assert dimensions == [
        {"factor_id": "fast", "param": "period", "values": [5, 9]},
        {"factor_id": "slow", "param": "period", "values": [20]},
    ]
    assert raw == original


@pytest.mark.parametrize(
    "space",
    [
        [],
        [{"factor_id": "ghost", "param": "period", "values": [1]}],
        [{"factor_id": "fast", "param": "ghost", "values": [1]}],
        [{"factor_id": "fast", "param": "period", "values": [True]}],
        [{"factor_id": "fast", "param": "period", "values": [float("inf")]}],
        [{"factor_id": "fast", "param": "period", "values": [1]}] * 2,
    ],
)
def test_search_space_validation_is_shared_with_optimization(space):
    with pytest.raises(SearchSpaceError):
        validate_search_space(scheme(), space)
    with pytest.raises(optimization.BacktestValidationError) as excinfo:
        optimization._validate_search_space(scheme(), space)
    assert excinfo.value.code == "OPTIMIZATION_INVALID"


def test_search_space_expansion_and_factor_extraction_are_pure():
    assert expand_search_space_values(5, 15, 5, integer=True) == [5, 10, 15]
    assert expand_search_space_values(0.1, 0.3, 0.1) == [0.1, 0.2, 0.3]
    with pytest.raises(SearchSpaceError, match="最多"):
        expand_search_space_values(1, 101, 1, integer=True)
    draft = scheme()
    draft["factors"][0]["search_space"] = {"period": {"min": 5, "max": 15, "step": 5}}
    original = copy.deepcopy(draft)
    entries, warnings = extract_search_space(draft)
    assert entries == [{"factor_id": "fast", "param": "period", "values": [5.0, 10.0, 15.0]}]
    assert warnings == []
    assert draft == original


def test_position_size_pct_remains_a_percentage_contract():
    assert POSITION_SIZE_PCT_UNIT == "percent"
    assert validate_position_size_pct(10.0) == 10.0
    assert validate_position_size_pct("10") == 10.0
    with pytest.raises(ValueError, match="百分比"):
        validate_position_size_pct(0.0)
    with pytest.raises(ValueError, match="百分比"):
        validate_position_size_pct(101.0)


def test_scheme_resolver_accepts_controller_protocol_and_does_not_mutate_payload():
    controller = SchemeController()
    payload = {"scheme_id": "contract_test"}
    resolved = resolve_strategy_scheme(controller, payload)
    assert resolved["id"] == "contract_test"
    assert payload == {"scheme_id": "contract_test"}
    assert controller.validated == [{"scheme": resolved}]


def test_scheme_resolver_checks_embedded_id_and_validation_errors():
    controller = SchemeController()
    draft = scheme()
    draft.pop("id")
    resolved = resolve_strategy_scheme(controller, {"scheme_id": "contract_test", "scheme": draft})
    assert resolved["id"] == "contract_test"
    assert "id" not in draft

    with pytest.raises(LiveError) as mismatch:
        resolve_strategy_scheme(controller, {"scheme_id": "other_id", "scheme": scheme()})
    assert mismatch.value.code == "INVALID_ARGUMENT"

    controller.errors = ["bad signal"]
    with pytest.raises(LiveError) as invalid:
        resolve_strategy_scheme(controller, {"scheme": scheme()})
    assert invalid.value.code == "SCHEME_INVALID"
    assert invalid.value.details == {"errors": ["bad signal"]}


def test_ai_studio_auto_entry_is_a_compatibility_wrapper(monkeypatch):
    calls = []

    def fake(controller, payload, *, chat_fn=None):
        calls.append((controller, payload, chat_fn))
        return {"ok": True, "wrapper": True}

    monkeypatch.setattr(strategy_ai, "auto_optimize_scheme", fake)
    controller = object()
    payload = {"scheme_id": "contract_test"}
    assert ai_studio.auto_optimize_scheme(controller, payload) == {"ok": True, "wrapper": True}
    assert calls == [(controller, payload, None)]
    assert ai_studio.STUDIO_AUTO_MAX_ROUNDS == strategy_ai.STUDIO_AUTO_MAX_ROUNDS
    assert not hasattr(ai_studio, "_auto_candidates")
    assert not hasattr(ai_studio, "_auto_request_proposal")


def test_strategy_service_ai_entry_delegates_to_extracted_workflow(monkeypatch):
    from tradingflow.services.strategy_service import StrategyService

    controller = object()
    payload = {"scheme_id": "contract_test"}
    calls = []

    def fake(actual_controller, actual_payload):
        calls.append((actual_controller, actual_payload))
        return {"ok": True, "delegated": True}

    monkeypatch.setattr(strategy_ai, "auto_optimize_scheme", fake)
    assert StrategyService(controller).ai_auto_optimize_strategy(payload) == {"ok": True, "delegated": True}
    assert calls == [(controller, payload)]


def test_controller_facade_delegates_strategy_methods():
    from tradingflow.services.controller import AppController

    calls = []
    service = SimpleNamespace(
        optimize_strategy=lambda payload: calls.append(("optimize", payload)) or {"ok": True},
        forward_validate_strategy=lambda payload: calls.append(("forward", payload)) or {"ok": True},
        run_portfolio_backtest=lambda payload: calls.append(("portfolio", payload)) or {"ok": True},
        run_event_replay=lambda payload: calls.append(("replay", payload)) or {"ok": True},
        ai_auto_optimize_strategy=lambda payload: calls.append(("ai", payload)) or {"ok": True},
    )
    controller = object.__new__(AppController)
    controller._strategy_service = service
    for method in (
        "optimize_strategy", "forward_validate_strategy", "run_portfolio_backtest",
        "run_event_replay", "ai_auto_optimize_strategy",
    ):
        assert getattr(controller, method)({"x": 1}) == {"ok": True}
    assert [name for name, _payload in calls] == [
        "optimize", "forward", "portfolio", "replay", "ai",
    ]
    assert "ai_studio" not in inspect.getsource(AppController.ai_auto_optimize_strategy)
