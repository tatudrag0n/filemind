"""走査結果から移動計画 (plan) を組み立てる."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .config import folder_of
from .llm import LocalLLM
from .rules import Decision, evaluate_rules, heuristic_decision, keyword_scores
from .scanner import FileInfo, enrich, iter_files

SLUG_RE = re.compile(r"[^\w\u3040-\u30ff\u4e00-\u9fff\-.]+")

_MONTH = {f"{m:02d}": m for m in range(1, 13)}


@dataclass
class PlanItem:
    src: str
    name: str
    size: int
    ext: str
    category: str
    dest: str
    action: str            # move | keep | review | skip
    source: str            # rule | ai | heuristic | fallback
    confidence: float
    reason: str
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "src": self.src,
            "name": self.name,
            "size": self.size,
            "ext": self.ext,
            "category": self.category,
            "dest": self.dest,
            "action": self.action,
            "source": self.source,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
            "tags": self.tags,
        }


@dataclass
class Plan:
    roots: list[str]
    items: list[PlanItem]
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    ai_status: dict[str, Any] = field(default_factory=dict)

    @property
    def moves(self) -> list[PlanItem]:
        return [i for i in self.items if i.action == "move"]

    def stats(self) -> dict[str, Any]:
        by_action: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        by_source: dict[str, int] = {}
        for item in self.items:
            by_action[item.action] = by_action.get(item.action, 0) + 1
            by_source[item.source] = by_source.get(item.source, 0) + 1
            if item.action == "move":
                by_cat[item.category] = by_cat.get(item.category, 0) + 1
        return {
            "total": len(self.items),
            "moves": len(self.moves),
            "by_action": by_action,
            "by_category": dict(sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)),
            "by_source": by_source,
            "bytes": sum(i.size for i in self.moves),
            "created_at": self.created_at,
            "roots": self.roots,
            "ai": self.ai_status,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "created_at": self.created_at,
            "roots": self.roots,
            "stats": self.stats(),
            "items": [i.to_dict() for i in self.items],
        }

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: str | Path) -> "Plan":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items = [PlanItem(**item) for item in data.get("items", [])]
        return cls(
            roots=data.get("roots", []),
            items=items,
            created_at=data.get("created_at", ""),
            ai_status=data.get("stats", {}).get("ai", {}),
        )


def slugify(text: str, max_len: int = 40) -> str:
    text = SLUG_RE.sub("_", text.strip()).strip("_")
    text = re.sub(r"_+", "_", text)
    return text[:max_len] or "file"


def build_new_name(item_src: Path, category: str, template: str, f: FileInfo) -> str:
    ctx = {
        "date": datetime.fromtimestamp(f.mtime),
        "category": category,
        "ext": item_src.suffix.lower(),
        "stem": slugify(item_src.stem, 50),
        "slug": slugify(item_src.stem, 50),
    }
    try:
        name = template.format(**ctx)
    except (KeyError, ValueError):
        name = item_src.name
    # 拡張子を落とす書式ミスを救う
    if not Path(name).suffix and item_src.suffix:
        name += item_src.suffix.lower()
    return name


def _dest_path(f: FileInfo, category: str, cfg: dict, new_name: str | None, base_root: Path | None = None) -> Path:
    folder = folder_of(cfg, category)
    target_root = cfg.get("paths", {}).get("target_root")
    if target_root:
        base = Path(target_root).expanduser()
    elif base_root is not None:
        base = Path(base_root)
    else:
        base = Path(f.path).parent
    name = new_name or Path(f.path).name
    return base / folder / name


def decide(f: FileInfo, cfg: dict, llm: LocalLLM | None, ai_mode: str) -> Decision:
    """1ファイルの分類を決める: ルール -> AI -> 拡張子 -> キーワード -> _Unsorted."""
    rule_decision = evaluate_rules(f, cfg)

    if ai_mode != "always" and rule_decision:
        return rule_decision

    use_ai = llm is not None and ai_mode in {"auto", "always"} and cfg.get("ai", {}).get("enabled", True)
    if use_ai:
        result = llm.classify(f, cfg) if llm else None
        if result:
            if ai_mode == "auto" and rule_decision and result.category == rule_decision.category:
                # ルールとAIが一致したら確信度を上げる
                return Decision(
                    category=result.category,
                    source="rule+ai",
                    confidence=max(rule_decision.confidence, min(0.99, result.confidence + 0.1)),
                    reason=f"{rule_decision.reason} / AI同意: {result.reason}",
                    tags=result.tags,
                )
            return Decision(
                category=result.category,
                source="ai",
                confidence=result.confidence,
                reason=result.reason,
                tags=result.tags,
                suggested_name=result.suggested_name,
            )

    if rule_decision:
        return rule_decision

    heuristic = heuristic_decision(f, cfg)
    if heuristic:
        return heuristic

    scores = keyword_scores(f, cfg)
    if scores:
        cat, conf = scores[0]
        return Decision(category=cat, source="fallback", confidence=conf, reason="キーワード一致から推定")

    return Decision(category="_Unsorted", source="fallback", confidence=0.2, reason="判別できませんでした")


def build_plan(
    roots: Iterable[str | Path],
    cfg: dict,
    ai_mode: str = "auto",
    recursive: bool = True,
    llm: LocalLLM | None = None,
    progress=None,
) -> Plan:
    items: list[PlanItem] = []
    min_conf = float(cfg.get("ai", {}).get("min_confidence", 0.55))
    rename_cfg = cfg.get("rename", {})
    root_list = [str(Path(r).expanduser().resolve()) for r in roots]

    ai_status = llm.status() if llm else {"available": False, "detail": "AI未使用"}
    if ai_mode == "off":
        ai_status = {"available": False, "detail": "AI無効 (--ai off)"}
        llm = None
    elif not ai_status.get("available"):
        llm = None

    for root in root_list:
        root_path = Path(root)
        if not root_path.exists():
            continue
        for f in iter_files(root_path, cfg, recursive=recursive):
            enrich(f, cfg)
            decision = decide(f, cfg, llm, ai_mode)

            new_name = None
            if rename_cfg.get("enabled"):
                new_name = build_new_name(f.path, decision.category, rename_cfg.get("template", "{stem}{ext}"), f)
            elif decision.suggested_name and f.ext and decision.suggested_name.lower().endswith(f.ext):
                new_name = decision.suggested_name

            dest = _dest_path(f, decision.category, cfg, new_name, root_path)
            action = "move"
            if decision.category == "_Unsorted":
                action = "review"
            elif decision.confidence < min_conf and decision.source not in {"rule"}:
                action = "review"
            elif dest.resolve() == f.path.resolve() or dest.parent.resolve() == f.path.parent.resolve() and not new_name:
                action = "keep"

            items.append(
                PlanItem(
                    src=str(f.path),
                    name=f.name,
                    size=f.size,
                    ext=f.ext,
                    category=decision.category,
                    dest=str(dest),
                    action=action,
                    source=decision.source,
                    confidence=decision.confidence,
                    reason=decision.reason,
                    tags=decision.tags or [],
                )
            )
            if progress:
                progress(f, decision, len(items))

    return Plan(roots=root_list, items=items, ai_status=ai_status)


def summarize_plan(plan: Plan, max_rows: int = 200) -> str:
    stats = plan.stats()
    lines = [
        f"計画: {stats['total']}件 / 移動 {stats['moves']}件 / 要確認 {stats['by_action'].get('review', 0)}件"
        f" / そのまま {stats['by_action'].get('keep', 0)}件",
        f"対象: {', '.join(stats['roots']) or '(なし)'}",
        f"AI: {stats['ai'].get('detail', 'n/a')}",
        "",
    ]
    if stats["by_category"]:
        lines.append("カテゴリ内訳:")
        for cat, count in stats["by_category"].items():
            lines.append(f"  {cat:<16} {count:>4}件")
        lines.append("")
    if plan.items:
        lines.append(f"{'ACTION':<7} {'CATEGORY':<15} {'SRC':<40} -> DEST")
        for item in plan.items[:max_rows]:
            src = Path(item.src).name
            if len(src) > 38:
                src = src[:35] + "..."
            dest = str(Path(item.dest).parent.name)
            lines.append(f"{item.action:<7} {item.category:<15} {src:<40} -> {dest}/")
        if len(plan.items) > max_rows:
            lines.append(f"... 他 {len(plan.items) - max_rows} 件")
    return "\n".join(lines)
