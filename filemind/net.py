"""HTTPヘルパー.

`requests` があれば使い、無ければ標準ライブラリ urllib で代替する
（Linux の素の python3 でも pip 無しで動かせるようにするため）。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

try:  # pragma: no cover - 環境依存
    import requests as _requests
except ImportError:  # pragma: no cover
    _requests = None

HAS_REQUESTS = _requests is not None


class HttpError(Exception):
    """HTTP 失敗。status が取れる場合は入れておく。"""

    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def _headers(headers: dict[str, str] | None) -> dict[str, str]:
    base = {"Accept": "application/json"}
    base.update(headers or {})
    return base


def get_json(url: str, timeout: float = 10, headers: dict[str, str] | None = None) -> Any:
    if _requests is not None:
        try:
            resp = _requests.get(url, timeout=timeout, headers=_headers(headers))
            resp.raise_for_status()
            return resp.json()
        except _requests.HTTPError as exc:
            raise HttpError(str(exc), status=exc.response.status_code if exc.response else None) from exc
        except _requests.RequestException as exc:
            raise HttpError(str(exc)) from exc

    req = urllib.request.Request(url, headers=_headers(headers), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - ローカル専用
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HttpError(str(exc), status=exc.code, body=exc.read().decode("utf-8", "ignore")) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise HttpError(str(exc)) from exc


def post_json(
    url: str,
    payload: dict[str, Any],
    timeout: float = 60,
    headers: dict[str, str] | None = None,
) -> Any:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    merged = {"Content-Type": "application/json", **_headers(headers)}

    if _requests is not None:
        try:
            resp = _requests.post(url, data=data, timeout=timeout, headers=merged)
            resp.raise_for_status()
            return resp.json()
        except _requests.HTTPError as exc:
            raise HttpError(
                str(exc),
                status=exc.response.status_code if exc.response else None,
                body=exc.response.text[:500] if exc.response is not None else "",
            ) from exc
        except _requests.RequestException as exc:
            raise HttpError(str(exc)) from exc

    req = urllib.request.Request(url, data=data, headers=merged, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - ローカル専用
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HttpError(str(exc), status=exc.code, body=exc.read().decode("utf-8", "ignore")) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise HttpError(str(exc)) from exc
