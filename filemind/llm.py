"""ローカルLLMクライアント.

対応バックエンド:
  - strata : Strata ローカルサーバ (OpenAI互換 /v1/chat/completions, 既定 127.0.0.1:8080)
  - ollama : Ollama (/api/chat, 既定 127.0.0.1:11434)
  - openai : 任意のOpenAI互換サーバ (LM Studio / vLLM など)

provider: auto のときは上から順に接続を試し、最初に応答したものを使う。
モデルは config の presets / `--model` / 環境変数 FILEMIND_MODEL で切り替える。
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .config import category_names
from .net import HttpError, get_json, post_json
from .rules import describe_categories
from .scanner import IMAGE_EXTS, FileInfo

VISION_MAX_BYTES = 2_000_000

DEFAULT_BASE_URLS = {
    "strata": "http://127.0.0.1:8080/v1",
    "ollama": "http://127.0.0.1:11434",
    "openai": "http://127.0.0.1:1234/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "vllm": "http://127.0.0.1:8000/v1",
}

KNOWN_PROVIDERS = set(DEFAULT_BASE_URLS) | {"auto", "none"}

SYSTEM_PROMPT = (
    "あなたはファイル整理アシスタントです。与えられたファイル情報を見て、"
    "もっとも適切なカテゴリを候補から1つだけ選びます。"
    "必ずJSONオブジェクトのみを出力し、説明文やコードフェンスは付けません。"
)

_PROBE_CACHE: dict[str, tuple[float, dict]] = {}
_PROBE_RETRY_SECONDS = 10.0


def _build_prompt(f: FileInfo, cfg: dict) -> str:
    parts = [
        "【候補カテゴリ】",
        describe_categories(cfg),
        "",
        "【ファイル情報】",
        f"名前: {f.name}",
        f"拡張子: {f.ext or '(なし)'}",
        f"サイズ: {f.size_human}",
        f"更新日時: {f.mtime_iso}",
    ]
    if f.extra.get("dimensions"):
        parts.append(f"画像サイズ: {f.extra['dimensions']}")
    if f.text:
        snippet = re.sub(r"\s+", " ", f.text)[:800]
        parts.append(f"内容の抜粋: {snippet}")
    parts += [
        "",
        "【出力形式】",
        '{"category": "候補の名前", "confidence": 0.0から1.0, "reason": "日本語で40文字以内", "tags": ["短いタグ"], "suggested_name": null}',
        "",
        "category は候補の中から必ず1つ選んでください。",
        "どれにも当てはまらない場合は \"_Unsorted\" を選んでください。",
    ]
    return "\n".join(parts)


def parse_json_loose(text: str) -> dict | None:
    """LLM出力からJSONを取り出す (コードフェンス・前後のゴミを許容)."""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*", "", text.strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    data = json.loads(text[start : i + 1])
                    if isinstance(data, dict):
                        return data
                except json.JSONDecodeError:
                    start = -1
    return None


@dataclass
class LLMResult:
    category: str
    confidence: float
    reason: str
    tags: list[str] = field(default_factory=list)
    suggested_name: str | None = None


@dataclass
class Backend:
    provider: str
    name: str
    base_url: str
    api_key: str = ""
    timeout: int = 120
    keep_alive: str = "10m"
    model_candidates: list[str] = field(default_factory=list)

    def label(self) -> str:
        return f"{self.provider}:{self.name}"


# --------------------------------------------------------------------------
# エンドポイントの探索とモデル一覧
# --------------------------------------------------------------------------
def _friendly_probe_error(base_url: str, exc: Exception) -> str:
    """接続失敗を、初見でも次の一手が分かる文にする（生の例外文字列を出さない）。"""
    text = str(exc).lower()
    status = getattr(exc, "status", None)
    if status:
        return f"接続不可: {base_url} が HTTP {status} を返しました（URLとモデル名を確認してください）"
    if any(
        marker in text
        for marker in (
            "connection refused",
            "failed to establish",
            "errno 111",
            "winerror 10061",
            "actively refused",
        )
    ):
        return f"接続不可: {base_url} に接続できません（ローカルAIサーバーが起動していない可能性）"
    if "timed out" in text or "timeout" in text:
        return f"接続不可: {base_url} が応答しません（タイムアウト。サーバーの起動状態を確認してください）"
    return f"接続不可: {base_url} に接続できませんでした（{type(exc).__name__}）"


def probe_endpoint(provider: str, base_url: str, timeout: float = 4) -> dict:
    """バックエンドが生きているか + 載っているモデル一覧.

    成功は長めにキャッシュし、失敗は _PROBE_RETRY_SECONDS で再試行する
    （サーバを後から起動しても「未接続」のまま固まらないように）。
    """
    key = f"{provider}|{base_url}"
    cached = _PROBE_CACHE.get(key)
    if cached is not None:
        stamp, info = cached
        if info.get("available") or (time.monotonic() - stamp) < _PROBE_RETRY_SECONDS:
            return info
    info: dict[str, Any]
    try:
        if provider == "ollama":
            body = get_json(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
            models = [m.get("name") for m in (body or {}).get("models", []) if m.get("name")]
            info = {"available": True, "models": models, "detail": f"{base_url} ({len(models)} models)"}
        else:
            body = get_json(f"{base_url.rstrip('/')}/models", timeout=timeout)
            data = body.get("data", []) if isinstance(body, dict) else []
            models = [m.get("id") for m in data if isinstance(m, dict) and m.get("id")]
            info = {"available": True, "models": models, "detail": f"{base_url} ({len(models)} models)"}
    except Exception as exc:  # noqa: BLE001 - HttpError も含め、表示は平易な文に統一する
        info = {"available": False, "models": [], "detail": _friendly_probe_error(base_url, exc)}
    _PROBE_CACHE[key] = (time.monotonic(), info)
    return info


def clear_probe_cache() -> None:
    _PROBE_CACHE.clear()


def preset_by_id(cfg: dict, preset_id: str) -> dict | None:
    for preset in (cfg.get("model", {}) or {}).get("presets", []) or []:
        if str(preset.get("id")) == str(preset_id):
            return preset
    return None


def _apply_preset(cfg: dict, preset: dict) -> dict:
    out = copy.deepcopy(cfg)
    model = out.setdefault("model", {})
    model["provider"] = preset.get("provider", model.get("provider", "auto"))
    model["name"] = preset.get("name", model.get("name"))
    base = preset.get("base_url") or DEFAULT_BASE_URLS.get(str(model["provider"]), model.get("base_url"))
    model["base_url"] = base
    if preset.get("api_key") is not None:
        model["api_key"] = preset["api_key"]
    model["active_preset"] = preset.get("id")
    return out


def resolve_model_spec(cfg: dict, spec: str | None = None) -> dict:
    """モデル指定を解決して設定のコピーを返す.

    spec の書式:
      None / "" / "default"   -> config の model.default（無ければ現状）
      "inkling"               -> presets の id
      "ollama:qwen2.5:3b"     -> provider:model
      "qwen2.5:3b"            -> モデル名のみ（provider は現状維持/auto）

    環境変数 FILEMIND_MODEL / FILEMIND_PROVIDER / FILEMIND_BASE_URL が最優先。
    """
    out = _resolve_model_spec_inner(cfg, spec)
    model = out.setdefault("model", {})
    env_provider = os.environ.get("FILEMIND_PROVIDER", "").strip()
    env_base = os.environ.get("FILEMIND_BASE_URL", "").strip()
    if env_provider:
        model["provider"] = env_provider
    if env_base:
        model["base_url"] = env_base
    return out


def _resolve_model_spec_inner(cfg: dict, spec: str | None = None) -> dict:
    out = copy.deepcopy(cfg)
    model = out.setdefault("model", {})
    spec = (spec or "").strip() or os.environ.get("FILEMIND_MODEL", "").strip()

    if not spec or spec in {"default", "auto-default"}:
        default_id = model.get("default")
        preset = preset_by_id(cfg, default_id) if default_id else None
        return _apply_preset(cfg, preset) if preset else out

    preset = preset_by_id(cfg, spec)
    if preset:
        return _apply_preset(cfg, preset)

    provider, sep, rest = spec.partition(":")
    if sep and provider.lower() in KNOWN_PROVIDERS:
        model["provider"] = provider.lower()
        model["name"] = rest or model.get("name")
        model["base_url"] = DEFAULT_BASE_URLS.get(provider.lower(), model.get("base_url"))
        model.pop("active_preset", None)
        return out

    # モデル名だけの指定
    model["name"] = spec
    if model.get("provider") in {None, "", "auto"}:
        model["provider"] = "auto"
    model.pop("active_preset", None)
    return out


def list_models(cfg: dict, probe: bool = True) -> list[dict]:
    """選択可能なモデル一覧 (presets + 実際に載っているモデル)."""
    model_cfg = cfg.get("model", {}) or {}
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for preset in model_cfg.get("presets", []) or []:
        provider = str(preset.get("provider", "auto"))
        name = str(preset.get("name", ""))
        base_url = str(preset.get("base_url") or DEFAULT_BASE_URLS.get(provider, ""))
        available = False
        loaded = False
        detail = ""
        if probe and provider != "none" and base_url:
            info = probe_endpoint(provider, base_url)
            available = bool(info["available"])
            loaded = name in (info.get("models") or [])
            detail = info.get("detail", "")
        rows.append(
            {
                "id": str(preset.get("id")),
                "label": str(preset.get("label") or f"{provider}:{name}"),
                "provider": provider,
                "name": name,
                "base_url": base_url,
                "available": available or provider == "none",
                "loaded": loaded,
                "detail": detail,
                "source": "preset",
                "probed": probe,
            }
        )
        seen.add((provider, name))

    if probe:
        endpoints = {(str(model_cfg.get("provider", "auto")), str(model_cfg.get("base_url", "")))}
        for fb in model_cfg.get("fallbacks", []) or []:
            endpoints.add((str(fb.get("provider", "ollama")), str(fb.get("base_url", ""))))
        for preset in model_cfg.get("presets", []) or []:
            endpoints.add((str(preset.get("provider")), str(preset.get("base_url") or DEFAULT_BASE_URLS.get(str(preset.get("provider")), ""))))
        for provider, base_url in endpoints:
            if provider in {"auto", "none"} or not base_url:
                continue
            info = probe_endpoint(provider, base_url)
            if not info["available"]:
                continue
            for name in info.get("models") or []:
                if (provider, name) in seen:
                    continue
                seen.add((provider, name))
                rows.append(
                    {
                        "id": f"{provider}:{name}",
                        "label": f"{name} ({provider})",
                        "provider": provider,
                        "name": name,
                        "base_url": base_url,
                        "available": True,
                        "loaded": True,
                        "detail": info.get("detail", ""),
                        "source": "discovered",
                        "probed": True,
                    }
                )
    return rows


def active_model_label(cfg: dict) -> str:
    model = cfg.get("model", {}) or {}
    preset = model.get("active_preset")
    name = model.get("name", "?")
    provider = model.get("provider", "auto")
    return f"{name} [{provider}]" + (f" preset={preset}" if preset else "")


# --------------------------------------------------------------------------
# クライアント
# --------------------------------------------------------------------------
def backends_from_config(cfg: dict) -> list[Backend]:
    model_cfg = cfg.get("model", {}) or {}
    provider = str(model_cfg.get("provider", "auto")).lower()
    if provider == "none":
        return []

    def _api_key(spec: dict) -> str:
        env_name = spec.get("api_key_env")
        if env_name and os.environ.get(str(env_name)):
            return os.environ[str(env_name)]
        return str(spec.get("api_key", "") or "")

    primary = Backend(
        provider=provider,
        name=str(model_cfg.get("name", "inkling-2-mini-sq-10")),
        base_url=str(model_cfg.get("base_url") or DEFAULT_BASE_URLS.get(provider, "")).rstrip("/"),
        api_key=_api_key(model_cfg),
        timeout=int(model_cfg.get("timeout", 120)),
        keep_alive=str(model_cfg.get("keep_alive", "10m")),
        model_candidates=[str(m) for m in model_cfg.get("model_candidates", []) or []],
    )
    out = [primary]
    for spec in model_cfg.get("fallbacks", []) or []:
        fb_provider = str(spec.get("provider", "ollama")).lower()
        out.append(
            Backend(
                provider=fb_provider,
                name=str(spec.get("name", "qwen2.5:3b")),
                base_url=str(spec.get("base_url") or DEFAULT_BASE_URLS.get(fb_provider, "")).rstrip("/"),
                api_key=_api_key(spec),
                timeout=int(spec.get("timeout", model_cfg.get("timeout", 120))),
                keep_alive=str(spec.get("keep_alive", model_cfg.get("keep_alive", "10m"))),
                model_candidates=[str(m) for m in spec.get("model_candidates", []) or []],
            )
        )
    return out


class LocalLLM:
    """使えるローカルLLMを1つ選んで分類する。全滅したら None を返し上位がフォールバックする。"""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.backends = backends_from_config(cfg)
        self.active: Backend | None = None
        self.last_error: str | None = None
        self.calls = 0
        self.failures = 0

    # ---- 状態 ---------------------------------------------------------
    def _probe(self, b: Backend) -> dict:
        info = probe_endpoint(b.provider, b.base_url)
        if not info["available"]:
            return {"provider": b.provider, "available": False, "detail": info.get("detail", "接続不可")}
        if b.provider == "ollama":
            models = info.get("models") or []
            ok = any(m == b.name or m == f"{b.name}:latest" for m in models)
            return {
                "provider": "ollama",
                "available": ok,
                "detail": f"{b.base_url} {b.name}" + ("" if ok else " (未取得: ollama pull)"),
                "models": models,
            }
        return {"provider": b.provider, "available": True, "detail": f"{b.base_url} {b.name}", "models": info.get("models") or []}

    def status(self) -> dict[str, Any]:
        details = []
        chosen = None
        for b in self.backends:
            info = self._probe(b)
            entry = {"provider": b.provider, "name": b.name, "base_url": b.base_url, **info}
            details.append(entry)
            if info.get("available") and chosen is None:
                chosen = b
        if chosen is not None:
            self.active = chosen
        primary = details[0] if details else {"provider": "none", "available": False, "detail": "AI無効"}
        return {
            "provider": primary.get("provider"),
            "available": bool(chosen),
            "detail": (f"{chosen.provider} / {chosen.name}" if chosen else primary.get("detail", "利用可能なローカルAIがありません")),
            "model": chosen.name if chosen else primary.get("name"),
            "backends": details,
        }

    def available(self) -> bool:
        return bool(self.status().get("available"))

    # ---- 推論 ---------------------------------------------------------
    def classify(self, f: FileInfo, cfg: dict | None = None) -> LLMResult | None:
        cfg = cfg or self.cfg
        if self.active is None:
            self.status()
        order = ([self.active] if self.active else []) + [b for b in self.backends if b is not self.active]
        prompt = _build_prompt(f, cfg)
        image_b64 = self._image_payload(f, cfg)
        for backend in order:
            if backend is None:
                continue
            try:
                raw = self._chat(backend, prompt, image_b64)
            except HttpError as exc:
                self.failures += 1
                self.last_error = f"{backend.provider}: 接続エラー {exc}"
                continue
            except Exception as exc:  # noqa: BLE001
                self.failures += 1
                self.last_error = f"{backend.provider}: {type(exc).__name__}: {exc}"
                continue

            self.calls += 1
            result = self._to_result(raw, cfg)
            if result is not None:
                self.active = backend
                return result
            self.last_error = f"{backend.provider}: JSON解釈失敗"
        return None

    def _image_payload(self, f: FileInfo, cfg: dict) -> str | None:
        """画像ならbase64で渡す (vision対応モデルのときだけ有効)."""
        if not cfg.get("ai", {}).get("vision", True):
            return None
        if f.ext not in IMAGE_EXTS or f.size > VISION_MAX_BYTES:
            return None
        try:
            return base64.b64encode(f.path.read_bytes()).decode("ascii")
        except OSError:
            return None

    def _to_result(self, raw: str, cfg: dict) -> LLMResult | None:
        data = parse_json_loose(raw)
        if not data:
            return None
        allowed = category_names(cfg) + ["_Unsorted"]
        category = str(data.get("category", "")).strip()
        if category not in allowed:
            for cand in allowed:
                if cand.lower() == category.lower():
                    category = cand
                    break
            else:
                return None
        try:
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.6))))
        except (TypeError, ValueError):
            confidence = 0.6
        tags = data.get("tags") or []
        if not isinstance(tags, list):
            tags = [str(tags)]
        suggested = data.get("suggested_name")
        if not isinstance(suggested, str) or not suggested.strip():
            suggested = None
        return LLMResult(
            category=category,
            confidence=confidence,
            reason=str(data.get("reason", ""))[:200] or "ローカルAI判定",
            tags=[str(t).strip()[:24] for t in tags][:5],
            suggested_name=suggested.strip() if suggested else None,
        )

    def _chat(self, b: Backend, prompt: str, image_b64: str | None = None) -> str:
        if b.provider == "ollama":
            return self._ollama_chat(b, prompt, image_b64)
        return self._openai_chat(b, prompt, image_b64)

    def _openai_chat(self, b: Backend, prompt: str, image_b64: str | None = None) -> str:
        headers: dict[str, str] = {}
        if b.api_key:
            headers["Authorization"] = f"Bearer {b.api_key}"
        if image_b64:
            user_content: Any = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]
        else:
            user_content = prompt
        candidates = [b.name] + [m for m in b.model_candidates if m != b.name]
        last_error: Exception | None = None
        for model in candidates:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0,
                "max_tokens": 220,
                "stream": False,
            }
            try:
                body = post_json(f"{b.base_url}/chat/completions", payload, timeout=b.timeout, headers=headers)
            except HttpError as exc:
                if exc.status in (400, 404, 422) and model != candidates[-1]:
                    last_error = exc
                    continue
                raise
            try:
                return body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise HttpError(f"想定外の応答形式: {str(body)[:200]}") from exc
        if last_error:
            raise last_error
        raise HttpError("応答を得られませんでした")

    def _ollama_chat(self, b: Backend, prompt: str, image_b64: str | None = None) -> str:
        message: dict[str, Any] = {"role": "user", "content": prompt}
        if image_b64:
            message["images"] = [image_b64]
        payload = {
            "model": b.name,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, message],
            "stream": False,
            "format": "json",
            "keep_alive": b.keep_alive,
            "options": {"temperature": 0, "num_predict": 220, "num_ctx": 4096},
        }
        body = post_json(f"{b.base_url}/api/chat", payload, timeout=b.timeout)
        return (body.get("message") or {}).get("content", "")
