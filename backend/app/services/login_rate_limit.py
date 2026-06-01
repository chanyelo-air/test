"""登录失败限速（内存滑动窗口，按 IP + 用户名）。"""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

_WINDOW_SECONDS = 300
_MAX_FAILURES = 10

_lock = Lock()
_failures: dict[str, list[float]] = defaultdict(list)


def _key(client_ip: str, username: str) -> str:
    return f"{client_ip}:{username.strip().lower()}"


def is_login_allowed(client_ip: str, username: str) -> bool:
    now = time.time()
    k = _key(client_ip, username)
    with _lock:
        recent = [t for t in _failures[k] if now - t < _WINDOW_SECONDS]
        _failures[k] = recent
        return len(recent) < _MAX_FAILURES


def record_login_failure(client_ip: str, username: str) -> None:
    with _lock:
        _failures[_key(client_ip, username)].append(time.time())


def clear_login_failures(client_ip: str, username: str) -> None:
    with _lock:
        _failures.pop(_key(client_ip, username), None)
