"""完整 Pine 评估子进程（v5.2 性能）：独立进程执行 2s+ 的 SMC/Pine 评估，避免 GIL 拖慢 120fps UI。

* 由 ``MarketChart`` 以 ``multiprocessing.get_context("spawn")`` 启动；子进程连接父进程
  ``127.0.0.1`` 临时端口的本地 TCP（sandbox 下 NamedPipe 可能被禁；loopback TCP 可用）；
* 连接后先发送一次性 capability token 并等待父进程确认，成功前不收发 ``pickle`` 消息；
* 消息为 ``pickle`` + 4 字节长度前缀；不访问 Qt / UI；
* 打包（PyInstaller）时入口需调用 ``multiprocessing.freeze_support()``（已加在 main.py）。
"""
from __future__ import annotations

import pickle
import socket
import struct
from typing import Any


AUTH_HEADER = struct.Struct(">H")
AUTH_OK = b"\x01"
MAX_AUTH_TOKEN_BYTES = 256


def _recv_exact(sock: socket.socket, size: int, timeout: float) -> bytes:
    old = sock.gettimeout()
    try:
        sock.settimeout(timeout)
        buf = bytearray()
        while len(buf) < size:
            chunk = sock.recv(size - len(buf))
            if not chunk:
                raise EOFError("认证连接已关闭")
            buf.extend(chunk)
        return bytes(buf)
    finally:
        try:
            sock.settimeout(old)
        except Exception:
            pass


def send_auth_token(sock: socket.socket, token: str) -> None:
    """发送原始长度前缀 token；不使用 pickle，也不记录 token。"""
    raw = str(token or "").encode("ascii")
    if not raw or len(raw) > MAX_AUTH_TOKEN_BYTES:
        raise ValueError("Pine capability token 非法")
    sock.sendall(AUTH_HEADER.pack(len(raw)) + raw)


def recv_auth_token(sock: socket.socket, timeout: float = 3.0) -> str:
    """读取原始 capability token；仅用于认证阶段，绝不调用 pickle.loads。"""
    header = _recv_exact(sock, AUTH_HEADER.size, timeout)
    size = AUTH_HEADER.unpack(header)[0]
    if size <= 0 or size > MAX_AUTH_TOKEN_BYTES:
        raise ValueError("Pine capability token 长度非法")
    return _recv_exact(sock, size, timeout).decode("ascii")


def wait_for_auth_ack(sock: socket.socket, timeout: float = 3.0) -> None:
    if _recv_exact(sock, 1, timeout) != AUTH_OK:
        raise PermissionError("Pine capability token 校验失败")


def send_msg(sock: socket.socket, obj: Any) -> None:
    data = pickle.dumps(obj, protocol=4)
    sock.sendall(struct.pack(">I", len(data)) + data)


def recv_msg(sock: socket.socket, timeout: float = 0.08) -> Any:
    """读取一条完整消息；连接断开返回 None；超时抛 socket.timeout。"""
    old = sock.gettimeout()
    try:
        sock.settimeout(timeout)
        hdr = b""
        while len(hdr) < 4:
            chunk = sock.recv(4 - len(hdr))
            if not chunk:
                return None
            hdr += chunk
        n = struct.unpack(">I", hdr)[0]
        if n <= 0 or n > 64 * 1024 * 1024:
            return None
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(min(262144, n - len(buf)))
            if not chunk:
                return None
            buf.extend(chunk)
        return pickle.loads(bytes(buf))
    finally:
        try:
            sock.settimeout(old)
        except Exception:
            pass


def worker_main(port: int, token: str) -> None:
    conn: Any = None
    try:
        conn = socket.create_connection(("127.0.0.1", int(port)), timeout=15.0)
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        # 父进程 accept 后的第一批字节必须是 token；确认前不读取任何 pickle 消息。
        send_auth_token(conn, token)
        wait_for_auth_ack(conn, timeout=3.0)
        from .chart import _eval_pine_full_job
    except Exception:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass
        return
    while True:
        try:
            msg = recv_msg(conn, timeout=3600.0)
        except (EOFError, OSError):
            break
        except Exception:
            break
        if msg is None:
            break
        if not isinstance(msg, tuple) or not msg:
            break
        if msg[0] == "quit":
            break
        if msg[0] == "eval":
            try:
                seq, item, bars = msg[1], msg[2], msg[3]
            except Exception:
                continue
            try:
                res = _eval_pine_full_job(item, bars)
            except Exception:
                res = None
            try:
                if isinstance(res, tuple) and len(res) == 2:
                    send_msg(conn, ("ok", seq, res[0], res[1]))
                else:
                    send_msg(conn, ("err", seq))
            except Exception:
                break
    try:
        conn.close()
    except Exception:
        pass
