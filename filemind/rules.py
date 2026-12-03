"""決定論的ルール判定 (AIより先に評価する)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import extension_index
from .scanner import FileInfo


@dataclass
class Decision:
    category: str
    source: str            # rule | ai | heuristic | fallback
    confidence: float
    reason: str
    tags: list[str] | None = None
    suggested_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "source": self.source,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
            "tags": self.tags or [],
            "suggested_name": self.suggested_name,
        }


def _rule_matches(rule_match: dict, f: FileInfo) -> bool:
    """1つの match 条件を全部満たすか (AND)."""
    for key, value in rule_match.items():
        if key == "ext":
            exts = value if isinstance(value, list) else [value]
            if f.ext not in {str(e).lower() for e in exts}:
                return False
        elif key == "name_regex":
            if not re.search(str(value), f.name):
                return False
        elif key == "path_regex":
            if not re.search(str(value), f.rel or f.name):
                return False
        elif key == "size_gt_mb":
            if f.size <= float(value) * 1024 * 1024:
                return False
        elif key == "size_lt_kb":
            if f.size >= float(value) * 1024:
                return False
        elif key == "ext_not":
            exts = value if isinstance(value, list) else [value]
            if f.ext in {str(e).lower() for e in exts}:
                return False
        elif key == "text_regex":
            if not f.text or not re.search(str(value), f.text, re.IGNORECASE):
                return False
        else:
            return False
    return True


def evaluate_rules(f: FileInfo, cfg: dict) -> Decision | None:
    """設定の rules を上から順に評価し、最初に一致したものを返す。"""
    for rule in cfg.get("rules", []) or []:
        match = rule.get("match") or {}
        if not match:
            continue
        if _rule_matches(match, f):
            return Decision(
                category=rule.get("category", "Documents"),
                source="rule",
                confidence=float(rule.get("confidence", 0.9)),
                reason=rule.get("reason") or f"ルール一致: {match}",
            )
    return None


def heuristic_decision(f: FileInfo, cfg: dict) -> Decision | None:
    """拡張子だけで決める最終フォールバック。"""
    index = extension_index(cfg)
    cat = index.get(f.ext)
    if cat:
        return Decision(
            category=cat,
            source="heuristic",
            confidence=0.6,
            reason=f"拡張子 {f.ext or '(なし)'} から推定",
        )
    return None


def describe_categories(cfg: dict) -> str:
    lines = []
    for cat in cfg.get("categories", []):
        exts = " ".join(cat.get("extensions", [])[:12])
        lines.append(f"- {cat['name']}: {cat.get('description', '')} / 拡張子例: {exts}")
    return "\n".join(lines)


def keyword_scores(f: FileInfo, cfg: dict) -> list[tuple[str, float]]:
    """AIが使えない時のキーワード採点 (日本語・英語の部分一致)."""
    haystack = f"{Path(f.name).stem} {f.text[:1200]}".lower()
    scored: list[tuple[str, float]] = []
    for cat in cfg.get("categories", []):
        keywords = list(cat.get("keywords", []))
        keywords += [w for w in re.split(r"[^\w]+", cat.get("description", "")) if len(w) >= 2]
        hits = 0
        for kw in keywords:
            kw = str(kw).strip().lower()
            if len(kw) >= 2 and kw in haystack:
                hits += 1
        if hits:
            scored.append((cat["name"], min(0.75, 0.35 + 0.1 * hits)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored
