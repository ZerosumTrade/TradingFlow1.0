"""Native UI async lifecycle, Pine handshake and stale-data regression tests."""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget

from tradingflow.native import bridge, pine_drawings
from tradingflow.native.chart import MarketChart, _data_status


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _pump_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if predicate():
            return True
        time.sleep(0.005)
    return False


def test_run_async_owner_destroy_cancels_callback_and_pending(qt_app):
    owner = QWidget()
    gate = threading.Event()
    called = []
    bridge.run_async(gate.wait, on_ok=lambda _v: called.append(True), owner=owner)
    assert bridge.pending_async_count() == 1
    owner.deleteLater()
    assert _pump_until(lambda: bridge.pending_async_count() == 0)
    gate.set()
    assert _pump_until(lambda: not bridge._TASKS)
    assert called == []


def test_shutdown_async_cancels_running_and_queued_callbacks(qt_app):
    gate = threading.Event()
    called = []
    started = threading.Event()

    def blocking_job():
        started.set()
        gate.wait(2.0)
        return 1

    bridge.run_async(blocking_job, on_ok=lambda _v: called.append("running"))
    assert started.wait(1.0)
    bridge.run_async(lambda: 2, on_ok=lambda _v: called.append("queued"))
    bridge.shutdown_async(timeout_ms=0)
    assert bridge.pending_async_count() == 0
    gate.set()
    assert _pump_until(lambda: not bridge._TASKS)
    assert called == []


def test_offline_and_stale_badges_keep_legacy_payload_compatible():
    assert _data_status({"simulated": False}, "live", "15m") == ("实时", "live")
    assert _data_status({"simulated": True}, "live", "15m") == ("Paper 模拟", "paper")
    assert _data_status({"mode": "backtest"}, "backtest", "15m") == ("回测", "backtest")
    assert _data_status({"simulated": False, "offline": True}, "live", "15m") == ("离线缓存", "warn")
    assert _data_status({"simulated": False, "stale": True}, "live", "15m") == ("数据延迟", "warn")
    assert _data_status({"cache_age_ms": 3_000_000}, "live", "15m") == ("数据延迟", "warn")
    assert _data_status({"last_ok_ms": (time.time() - 3600.0) * 1000.0}, "live", "15m") == ("数据延迟", "warn")
    assert _data_status({"last_ok_ms": (time.time() + 60.0) * 1000.0}, "live", "15m") == ("实时", "live")


def test_chart_emits_offline_payload_and_badge(qt_app):
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    chart._symbol = "BTC-USDT-SWAP"
    chart._mode = "live"
    try:
        payload = {
            "klines": [{"time": 1_700_000_000_000, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}],
            "simulated": False, "source": "cache", "offline": True, "stale": True,
            "cache_age_ms": 5000, "last_ok_ms": 4000,
        }
        chart._on_kline_ok(1, payload, _force=True)
        assert chart._kline_badge() == ("离线缓存", "warn")
        emitted = chart._data_payload("kline")
        assert emitted["status"] == "离线缓存" and emitted["offline"] is True and emitted["stale"] is True
        assert emitted["cache_age_ms"] == 5000 and emitted["last_ok_ms"] == 4000
        offline_key = chart._base_frame_key()
        live_payload = dict(payload, offline=False, stale=False, cache_age_ms=0, last_ok_ms=None)
        chart._on_kline_ok(2, live_payload, _force=True)
        assert chart._kline_badge() == ("实时", "live")
        assert chart._base_frame_key() != offline_key
    finally:
        chart.stop()


class _FakeProc:
    def __init__(self, args=()):
        self.alive = True
        self.terminated = False
        self.joined = False
        self.args = tuple(args)

    def start(self):
        return None

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminated = True
        self.alive = False

    def join(self, _timeout):
        self.joined = True


class _FakeListener:
    def __init__(self):
        self.closed = False
        self.nonblocking = False

    def setsockopt(self, *_args):
        return None

    def bind(self, _addr):
        return None

    def listen(self, _n):
        return None

    def getsockname(self):
        return ("127.0.0.1", 12345)

    def setblocking(self, value):
        self.nonblocking = value

    def accept(self):
        raise BlockingIOError()

    def close(self):
        self.closed = True


class _FakeConn:
    def __init__(self):
        self.sent = []
        self.raw_sent = []
        self.recv_data = b""
        self.closed = False
        self.timeout = None

    def settimeout(self, _timeout):
        self.timeout = _timeout

    def setblocking(self, value):
        self.timeout = 0.0 if not value else None

    def setsockopt(self, *_args):
        return None

    def recv(self, size):
        if not self.recv_data:
            return b""
        data = self.recv_data[:size]
        self.recv_data = self.recv_data[size:]
        return data

    def sendall(self, data):
        self.raw_sent.append(bytes(data))

    def close(self):
        self.closed = True


def _auth_frame(token):
    from tradingflow.native.pine_worker import AUTH_HEADER

    raw = token.encode("ascii")
    return AUTH_HEADER.pack(len(raw)) + raw


def _starting_fake_pine_chart(qt_app, monkeypatch):
    """Create a chart with a spawned fake worker that has not authenticated yet."""
    import multiprocessing
    import select
    from tradingflow.native import pine_worker

    conn = _FakeConn()

    class _Listener(_FakeListener):
        def accept(self):
            return conn, ("127.0.0.1", 12345)

    listener = _Listener()

    class _Ctx:
        @staticmethod
        def Process(target, args, daemon):
            assert target is pine_worker.worker_main
            assert daemon is True
            return _FakeProc(args=args)

    monkeypatch.setattr(multiprocessing, "get_context", lambda _name: _Ctx())
    monkeypatch.setattr("socket.socket", lambda *_args, **_kwargs: listener)
    monkeypatch.setattr(pine_worker, "send_msg", lambda _conn, msg: conn.sent.append(msg))
    monkeypatch.setattr(
        select,
        "select",
        lambda readable, _w, _x, _timeout: ([conn], [], []) if conn.recv_data else ([], [], []),
    )
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    assert chart._ensure_pine_proc() is True
    return chart, chart._pine_proc, conn, listener


def _authenticate_fake_pine(chart, conn):
    conn.recv_data = _auth_frame(chart._pine_proc_auth_token)
    assert chart._poll_pine_start() is True
    assert chart._pine_proc_authenticated is True


def test_pine_handshake_is_nonblocking_and_timeout_terminates(qt_app, monkeypatch):
    import multiprocessing

    proc = _FakeProc()
    listener = _FakeListener()

    class _Ctx:
        @staticmethod
        def Process(target, args, daemon):
            assert args[0] == 12345 and len(args) == 2 and daemon is True
            assert isinstance(args[1], str) and len(args[1]) >= 32
            proc.args = tuple(args)
            return proc

    monkeypatch.setattr(multiprocessing, "get_context", lambda _name: _Ctx())
    monkeypatch.setattr("socket.socket", lambda *_args, **_kwargs: listener)
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    try:
        started = time.perf_counter()
        assert chart._ensure_pine_proc() is True
        elapsed = time.perf_counter() - started
        assert elapsed < 0.05
        assert chart._pine_proc is proc and chart._pine_proc_starting is True
        assert listener.nonblocking is False
        deferred = {"token": "t", "item": {}, "bars_copy": [], "data_key": ("k",), "closed_key": None}
        chart._pine_proc_deferred = [deferred]
        fallback = []
        monkeypatch.setattr(chart, "_pine_run_pool", lambda *args: fallback.append(args) or True)
        chart._pine_proc_started_at -= 4.0
        assert chart._poll_pine_start() is True
        assert chart._pine_proc_disabled is True
        assert proc.terminated is True and proc.joined is True
        assert listener.closed is True
        assert chart._pine_proc_pending == {}
        assert chart._pine_proc_deferred == []
        assert chart._pine_proc_auth_token == ""
        assert fallback == [({}, [], "t", ("k",), None)]
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_deferred_eval_dispatches_after_async_handshake(qt_app, monkeypatch):
    import multiprocessing
    from tradingflow.native import pine_worker

    proc = _FakeProc()
    conn = _FakeConn()

    class _Listener(_FakeListener):
        def accept(self):
            return conn, ("127.0.0.1", 12345)

    listener = _Listener()

    class _Ctx:
        @staticmethod
        def Process(target, args, daemon):
            return proc

    monkeypatch.setattr(multiprocessing, "get_context", lambda _name: _Ctx())
    monkeypatch.setattr("socket.socket", lambda *_args, **_kwargs: listener)
    monkeypatch.setattr(pine_worker, "send_msg", lambda _conn, msg: conn.sent.append(msg))
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    try:
        bars = [{"time": 1, "close": 2.0}]
        assert chart._pine_schedule("t", {"name": "pine"}, 0, bars, ("k",), None) is True
        assert conn.sent == [] and chart._pine_proc_starting is True
        import select

        conn.recv_data = _auth_frame(chart._pine_proc_auth_token)
        monkeypatch.setattr(select, "select", lambda *_args: ([conn], [], []))
        assert chart._poll_pine_start() is True
        assert chart._pine_proc_authenticated is True, (chart._pine_proc_disabled, chart._pine_proc_auth_buf, conn.recv_data)
        assert conn.sent == [("eval", 1, {"name": "pine"}, bars)]
        assert conn.raw_sent == [b"\x01"]
        assert chart._pine_proc_pending[1]["token"] == "t"
        assert chart._pine_proc_timer.isActive() is True
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_auth_helpers_never_unpickle(monkeypatch):
    from tradingflow.native import pine_worker

    class _Sock:
        def __init__(self):
            self.data = _auth_frame("capability") + b"\x01"
            self.sent = []

        def gettimeout(self):
            return None

        def settimeout(self, _timeout):
            return None

        def recv(self, size):
            data = self.data[:size]
            self.data = self.data[size:]
            return data

        def sendall(self, data):
            self.sent.append(bytes(data))

    sock = _Sock()
    monkeypatch.setattr(pine_worker.pickle, "loads", lambda *_args: pytest.fail("认证阶段不得 pickle.loads"))
    pine_worker.send_auth_token(sock, "capability")
    assert sock.sent == [_auth_frame("capability")]
    assert pine_worker.recv_auth_token(sock) == "capability"
    pine_worker.wait_for_auth_ack(sock)


def test_worker_main_authenticates_before_reading_pickle_messages(monkeypatch):
    from tradingflow.native import pine_worker

    events = []

    class _Conn:
        def gettimeout(self):
            return None

        def settimeout(self, _timeout):
            return None

        def setsockopt(self, *_args):
            return None

        def sendall(self, data):
            events.append(("auth", bytes(data)))

        def recv(self, _size):
            events.append(("ack",))
            return b"\x01"

        def close(self):
            events.append(("close",))

    monkeypatch.setattr("socket.create_connection", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr(
        pine_worker,
        "recv_msg",
        lambda *_args, **_kwargs: events.append(("message",)) or ("quit",),
    )
    monkeypatch.setattr(pine_worker.pickle, "loads", lambda *_args: pytest.fail("认证完成前不得 pickle.loads"))
    pine_worker.worker_main(12345, "capability")
    assert events == [("auth", _auth_frame("capability")), ("ack",), ("message",), ("close",)]


def test_pine_handshake_rejects_bad_token_before_unpickle(qt_app, monkeypatch):
    from tradingflow.native import pine_worker

    chart, proc, conn, listener = _starting_fake_pine_chart(qt_app, monkeypatch)
    fallback = []

    def run_pool(_item, _bars, token, _data_key, _closed_key):
        fallback.append(token)
        chart._pine_eval_pending.pop(token, None)
        return True

    monkeypatch.setattr(chart, "_pine_run_pool", run_pool)
    monkeypatch.setattr(
        pine_worker,
        "recv_msg",
        lambda *_args, **_kwargs: pytest.fail("token 校验前不得读取 pickle 消息"),
    )
    try:
        assert chart._pine_schedule("t0", {"id": "p0"}, 0, [], ("k0",), None)
        assert chart._pine_schedule("t1", {"id": "p1"}, 1, [], ("k1",), None)
        conn.recv_data = _auth_frame("wrong-capability")
        assert chart._poll_pine_start() is True
        assert chart._pine_proc_disabled is True
        assert chart._pine_proc_authenticated is False
        assert chart._pine_proc_pending == {}
        assert chart._pine_proc_deferred == []
        assert chart._pine_eval_pending == {}
        assert proc.terminated is True and proc.joined is True
        assert listener.closed is True and conn.closed is True
        assert conn.sent == [] and conn.raw_sent == []
        assert fallback == ["t0", "t1"]
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_handshake_accepts_fragmented_token(qt_app, monkeypatch):
    chart, _proc, conn, _listener = _starting_fake_pine_chart(qt_app, monkeypatch)
    try:
        assert chart._pine_schedule("t", {"id": "p"}, 0, [], ("k",), None)
        frame = _auth_frame(chart._pine_proc_auth_token)
        conn.recv_data = frame[:1]
        assert chart._poll_pine_start() is False
        assert chart._pine_proc_starting is True
        assert chart._pine_proc_authenticated is False
        assert conn.sent == []
        conn.recv_data = frame[1:]
        assert chart._poll_pine_start() is True
        assert chart._pine_proc_authenticated is True
        assert conn.sent == [("eval", 1, {"id": "p"}, [])]
        assert conn.raw_sent == [b"\x01"]
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_multiple_pending_drains_all_responses(qt_app, monkeypatch):
    import select
    from tradingflow.native import pine_worker

    chart, _proc, conn, _listener = _starting_fake_pine_chart(qt_app, monkeypatch)
    _authenticate_fake_pine(chart, conn)
    seen = []

    def on_ok(token, _data_key, _closed_key, _bars, _res):
        chart._pine_eval_pending.pop(token, None)
        seen.append(token)

    monkeypatch.setattr(chart, "_on_pine_eval_ok", on_ok)
    try:
        for index in range(3):
            assert chart._pine_schedule("t%d" % index, {"id": "p%d" % index}, index, [], ("k%d" % index,), None)
        assert sorted(chart._pine_proc_pending) == [1, 2, 3]
        messages = [
            ("ok", 3, {"id": "p2"}, {"value": 2}),
            ("ok", 1, {"id": "p0"}, {"value": 0}),
            ("ok", 2, {"id": "p1"}, {"value": 1}),
        ]
        monkeypatch.setattr(pine_worker, "recv_msg", lambda *_args, **_kwargs: messages.pop(0))
        monkeypatch.setattr(
            select,
            "select",
            lambda *_args: ([conn], [], []) if messages else ([], [], []),
        )
        chart._poll_pine_proc()
        assert seen == ["t2", "t0", "t1"]
        assert chart._pine_proc_pending == {}
        assert chart._pine_eval_pending == {}
        assert chart._pine_proc_timer.isActive() is False
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_request_timeout_cleans_only_expired_requests(qt_app, monkeypatch):
    import select

    chart, _proc, conn, _listener = _starting_fake_pine_chart(qt_app, monkeypatch)
    _authenticate_fake_pine(chart, conn)
    fallback = []
    monkeypatch.setattr(
        chart,
        "_pine_run_pool",
        lambda _item, _bars, token, _data_key, _closed_key: fallback.append(token) or True,
    )
    monkeypatch.setattr(select, "select", lambda *_args: ([], [], []))
    try:
        assert chart._pine_schedule("t0", {"id": "p0"}, 0, [], ("k0",), None)
        assert chart._pine_schedule("t1", {"id": "p1"}, 1, [], ("k1",), None)
        chart._pine_proc_pending[1]["ts"] -= 26.0
        chart._poll_pine_proc()
        assert sorted(chart._pine_proc_pending) == [2]
        assert fallback == ["t0"], (chart._stopped, chart._pine_proc_pending, chart._pine_eval_pending)
        assert set(chart._pine_eval_pending) == {"t1"}
        chart._pine_proc_pending[2]["ts"] -= 26.0
        chart._poll_pine_proc()
        assert chart._pine_proc_pending == {}
        assert chart._pine_eval_pending == {}
        assert chart._pine_proc_timer.isActive() is False
        assert fallback == ["t0", "t1"], (chart._stopped, chart._pine_proc_pending, chart._pine_eval_pending)
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_worker_failure_falls_back_all_pending(qt_app, monkeypatch):
    import select
    from tradingflow.native import pine_worker

    chart, proc, conn, _listener = _starting_fake_pine_chart(qt_app, monkeypatch)
    _authenticate_fake_pine(chart, conn)
    fallback = []

    def run_pool(_item, _bars, token, _data_key, _closed_key):
        fallback.append(token)
        chart._pine_eval_pending.pop(token, None)
        return True

    monkeypatch.setattr(chart, "_pine_run_pool", run_pool)
    monkeypatch.setattr(select, "select", lambda *_args: ([conn], [], []))
    monkeypatch.setattr(pine_worker, "recv_msg", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("broken")))
    try:
        assert chart._pine_schedule("t0", {"id": "p0"}, 0, [], ("k0",), None)
        assert chart._pine_schedule("t1", {"id": "p1"}, 1, [], ("k1",), None)
        chart._poll_pine_proc()
        assert chart._pine_proc_pending == {}
        assert chart._pine_eval_pending == {}
        assert chart._pine_proc_timer.isActive() is False
        assert chart._pine_proc_disabled is True
        assert proc.terminated is True and proc.joined is True
        assert conn.closed is True
        assert fallback == ["t0", "t1"]
        assert all(msg[0] == "eval" for msg in conn.sent)
    finally:
        chart._shutdown_pine_proc()
        chart.stop()


def test_pine_real_tcp_worker_authenticates_and_handles_queue(qt_app, monkeypatch):
    """Real loopback TCP smoke test: capability auth + two queued evaluations."""
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    seen = {}

    def on_ok(token, _data_key, _closed_key, _bars, result):
        chart._pine_eval_pending.pop(token, None)
        seen[token] = result

    monkeypatch.setattr(chart, "_on_pine_eval_ok", on_ok)
    code = '//@version=6\nindicator("TCP Queue")\nint acc = 0\nfor i = 0 to 2\n    acc += i\nplot(acc, title="Acc")\n'
    bars = [
        {"time": 1, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 1.0},
        {"time": 2, "open": 1.5, "high": 2.5, "low": 1.0, "close": 2.0, "volume": 1.0},
        {"time": 3, "open": 2.0, "high": 3.0, "low": 1.5, "close": 2.5, "volume": 1.0},
    ]
    proc = None
    try:
        assert chart._pine_schedule("t0", {"id": "pine_tcp_0", "name": "TCP0", "pine_code": code}, 0, bars, ("k",), None)
        assert chart._pine_schedule("t1", {"id": "pine_tcp_1", "name": "TCP1", "pine_code": code}, 1, bars, ("k",), None)
        proc = chart._pine_proc
        assert proc is not None

        def step():
            if chart._pine_proc_starting:
                chart._poll_pine_start()
            elif chart._pine_proc_conn is not None:
                chart._poll_pine_proc()
            return len(seen) == 2 and not chart._pine_proc_pending

        assert _pump_until(step, timeout=10.0), (
            seen,
            chart._pine_proc_starting,
            chart._pine_proc_disabled,
            chart._pine_proc_pending,
            chart._pine_eval_pending,
            proc.is_alive(),
        )
        assert set(seen) == {"t0", "t1"}
        assert seen["t0"][1]["Acc"] == [3.0, 3.0, 3.0]
        assert seen["t1"][1]["Acc"] == [3.0, 3.0, 3.0]
        assert chart._pine_eval_pending == {}
    finally:
        chart._shutdown_pine_proc()
        chart.stop()
        if proc is not None:
            proc.join(1.0)
            assert not proc.is_alive()


def test_pine_pool_fallback_returns_snapshot_to_main_thread(qt_app, monkeypatch):
    chart = MarketChart(None)
    chart.stop()
    chart._stopped = False
    chart._pine_proc_disabled = True
    seen = []
    monkeypatch.setattr("tradingflow.native.chart._eval_pine_full_job", lambda item, bars: ({"id": "p"}, {"n": len(bars)}))
    monkeypatch.setattr(chart, "_on_pine_eval_ok", lambda *args: seen.append(args))
    try:
        bars = [{"time": 1, "close": 2.0}]
        assert chart._pine_run_pool({}, bars, "t", ("k",), None) is True
        assert _pump_until(lambda: bool(seen))
        assert seen[0][0] == "t" and seen[0][3] == bars and seen[0][4][1] == {"n": 1}
    finally:
        chart.stop()


def test_pine_table_geometry_is_cached_and_invalidated_on_content_change(qt_app):
    item = {
        "columns": 2, "rows": 1, "position": "top_right",
        "cells": [{"column": 0, "row": 0, "text": "A"}, {"column": 1, "row": 0, "text": "B"}],
    }
    first = pine_drawings._table_geom(item, {})
    for _ in range(100):
        assert pine_drawings._table_geom(item, {}) is first
    assert pine_drawings.pine_table_metrics([{"drawings": {"tables": [item]}}], {})[0]["width"] == first["tw"]
    item["cells"][0]["text"] = "much longer dashboard label"
    changed = pine_drawings._table_geom(item, {})
    assert changed is not first and changed["tw"] > first["tw"]
