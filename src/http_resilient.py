"""Повторы HTTP при временных сбоях DNS и соединения (ConnectError, таймауты)."""
from __future__ import annotations

import time
from typing import Any

import httpx


def _httpx_timeout() -> httpx.Timeout:
    return httpx.Timeout(120.0, connect=60.0, pool=30.0)


def _client_kwargs() -> dict[str, Any]:
    return {
        "verify": True,
        "http2": False,
        "trust_env": True,
        "timeout": _httpx_timeout(),
    }


def request_with_retries(
    method: str,
    url: str,
    *,
    max_attempts: int = 8,
    **kwargs: Any,
) -> httpx.Response:
    """
    Повтор при ConnectError / ConnectTimeout / ReadTimeout / WriteTimeout / PoolTimeout.
    Пауза между попытками растёт (до ~25 с).
    """
    delay = 1.0
    last_err: Exception | None = None
    for attempt in range(max_attempts):
        try:
            with httpx.Client(**_client_kwargs()) as client:
                return client.request(method, url, **kwargs)
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.WriteTimeout,
            httpx.PoolTimeout,
        ) as e:
            last_err = e
            if attempt == max_attempts - 1:
                break
            time.sleep(min(delay, 25.0))
            delay = min(delay * 1.6, 25.0)
    assert last_err is not None
    raise last_err


def get_with_retries(url: str, **kwargs: Any) -> httpx.Response:
    return request_with_retries("GET", url, **kwargs)


def post_with_retries(url: str, **kwargs: Any) -> httpx.Response:
    return request_with_retries("POST", url, **kwargs)
