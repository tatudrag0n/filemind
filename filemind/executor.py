"""plan の実行と undo."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .config import folder_of, state_dir
from .planner import Plan, PlanItem
from .scanner import sha256_of
from .state import Store


@dataclass
class ApplyResult:
    run_id: int | None
    moved: int = 0
    skipped: int = 0
    duplicates: int = 0
    errors: int = 0
    items: list[dict] = field(default_factory=list)
    journal: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "moved": self.moved,
            "skipped": self.skipped,
            "duplicates": self.duplicates,
            "errors": self.errors,
            "items": self.items,
            "journal": self.journal,
        }


def unique_path(dst: Path) -> Path:
    """既存ファイルと衝突しない名前を返す: name (1).ext"""
    if not dst.exists():
        return dst
    stem, suffix = dst.stem, dst.suffix
    for i in range(1, 1000):
        candidate = dst.with_name(f"{stem} ({i}){suffix}")
        if not candidate.exists():
            return candidate
    timestamp = datetime.now().strftime("%H%M%S")
    return dst.with_name(f"{stem}_{timestamp}{suffix}")


def _journal_path(cfg: dict, run_id: int | None) -> Path:
    journal_dir = state_dir(cfg) / "journal"
    journal_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return journal_dir / f"run-{run_id or 0}-{stamp}.jsonl"


def _append_jsonl(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _duplicates_dir(item: PlanItem, cfg: dict, base_root: Path | None = None) -> Path:
    name = cfg.get("paths", {}).get("trash_duplicates")
    target_root = cfg.get("paths", {}).get("target_root")
    if target_root:
        base = Path(target_root).expanduser()
    elif base_root is not None:
        base = Path(base_root)
    else:
        base = Path(item.dest).parent
    return base / str(name)


def apply_plan(
    plan: Plan,
    cfg: dict,
    store: Store,
    dry_run: bool = True,
    copy: bool = False,
    on_progress: Callable[[PlanItem, str], None] | None = None,
) -> ApplyResult:
    """plan を実行する。dry_run=True では何も動かさない。"""
    todo = [i for i in plan.items if i.action == "move"]
    result = ApplyResult(run_id=None)
    result.skipped = len(plan.items) - len(todo)

    if dry_run:
        for item in todo:
            entry = {"src": item.src, "dst": item.dest, "category": item.category, "op": "plan"}
            result.items.append(entry)
            if on_progress:
                on_progress(item, "dry-run")
        return result

    run_id = store.start_run("copy" if copy else "move", plan.roots, note=f"items={len(plan.items)}")
    result.run_id = run_id
    journal = _journal_path(cfg, run_id)
    result.journal = str(journal)

    dup_cfg = cfg.get("paths", {}).get("trash_duplicates")
    moves = 0
    errors = 0
    dups = 0

    for item in todo:
        src = Path(item.src)
        try:
            if not src.exists():
                store.add_action(run_id, "move", str(src), item.dest, "error", "元ファイルが見つかりません", category=item.category)
                _append_jsonl(journal, {"ts": datetime.now().isoformat(timespec="seconds"), "op": "move", "src": str(src), "dst": item.dest, "status": "error", "why": "missing"})
                errors += 1
                if on_progress:
                    on_progress(item, "error")
                continue

            file_hash = sha256_of(src)
            existing = store.find_hash(file_hash)
            if existing and Path(existing["path"]) != src:
                if dup_cfg:
                    dup_dir = _duplicates_dir(item, cfg, Path(plan.roots[0]) if plan.roots else None)
                    dup_dir.mkdir(parents=True, exist_ok=True)
                    dst = unique_path(dup_dir / src.name)
                    shutil.move(str(src), str(dst))
                    store.add_action(run_id, "duplicate", str(src), str(dst), "ok", f"重複: {existing['path']}", file_hash, item.category)
                    _append_jsonl(journal, {"ts": datetime.now().isoformat(timespec="seconds"), "op": "duplicate", "src": str(src), "dst": str(dst), "hash": file_hash})
                    dups += 1
                    if on_progress:
                        on_progress(item, "duplicate")
                else:
                    store.add_action(run_id, "skip", str(src), None, "ok", f"重複のため据え置き: {existing['path']}", file_hash, item.category)
                    _append_jsonl(journal, {"ts": datetime.now().isoformat(timespec="seconds"), "op": "skip", "src": str(src), "why": "duplicate"})
                    result.skipped += 1
                    if on_progress:
                        on_progress(item, "skip")
                continue

            dest = Path(item.dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest = unique_path(dest)

            if copy:
                shutil.copy2(str(src), str(dest))
            else:
                shutil.move(str(src), str(dest))

            store.add_action(run_id, "copy" if copy else "move", str(src), str(dest), "ok", item.reason, file_hash, item.category)
            store.add_hash(file_hash, str(dest), item.size)
            store.forget_seen(str(src))
            _append_jsonl(
                journal,
                {
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "op": "copy" if copy else "move",
                    "src": str(src),
                    "dst": str(dest),
                    "category": item.category,
                    "source": item.source,
                    "confidence": round(item.confidence, 3),
                    "reason": item.reason,
                    "hash": file_hash,
                },
            )
            moves += 1
            result.items.append({"src": str(src), "dst": str(dest), "category": item.category, "op": "move" if not copy else "copy"})
            if on_progress:
                on_progress(item, "ok")
        except (OSError, shutil.Error) as exc:
            errors += 1
            store.add_action(run_id, "move", str(item.src), item.dest, "error", str(exc)[:300], category=item.category)
            _append_jsonl(journal, {"ts": datetime.now().isoformat(timespec="seconds"), "op": "move", "src": str(src), "dst": item.dest, "status": "error", "why": str(exc)[:300]})
            result.items.append({"src": str(item.src), "op": "move", "status": "error", "error": str(exc)[:300]})
            if on_progress:
                on_progress(item, "error")

    store.finish_run(run_id, len(plan.items), moves, result.skipped, errors)
    result.moved = moves
    result.duplicates = dups
    result.errors = errors
    return result


def undo_run(store: Store, run_id: int | None = None, dry_run: bool = False) -> dict[str, Any]:
    """直前 (または指定) の実行を取り消す。"""
    if run_id is None:
        row = store.last_run()
        if not row:
            return {"ok": False, "error": "取り消せる実行がありません"}
        run_id = int(row["id"])
    else:
        row = store.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return {"ok": False, "error": f"run {run_id} が見つかりません"}

    if row["undone"]:
        return {"ok": False, "error": f"run {run_id} は既に取り消し済みです"}

    actions = [
        a for a in store.run_actions(run_id)
        if a["op"] in {"move", "duplicate", "copy"} and a["status"] == "ok"
    ]
    restored = 0
    failed = 0
    details: list[dict] = []

    for action in reversed(actions):
        src = Path(action["src"]) if action["src"] else None
        dst = Path(action["dst"]) if action["dst"] else None
        if not src or not dst:
            continue
        record = {"src": str(src), "dst": str(dst), "op": action["op"]}
        if not dst.exists():
            record["status"] = "missing"
            failed += 1
            details.append(record)
            continue
        if src.exists():
            record["status"] = "conflict"
            failed += 1
            details.append(record)
            continue
        if dry_run:
            record["status"] = "dry-run"
            restored += 1
            details.append(record)
            continue
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            if action["hash"]:
                store.forget_hash(action["hash"])
            store.set_action_status(int(action["id"]), "undone")
            record["status"] = "restored"
            restored += 1
        except (OSError, shutil.Error) as exc:
            record["status"] = "error"
            record["error"] = str(exc)[:300]
            failed += 1
        details.append(record)

    if not dry_run:
        store.mark_run_undone(run_id)
    return {
        "ok": True,
        "run_id": run_id,
        "restored": restored,
        "failed": failed,
        "dry_run": dry_run,
        "details": details,
    }


def ensure_category_dirs(plan: Plan, cfg: dict) -> list[str]:
    """plan に必要なフォルダを先に作る (dry-run では作らない)."""
    created: list[str] = []
    for item in plan.moves:
        parent = Path(item.dest).parent
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
            created.append(str(parent))
    return created


def describe_categories_for_ui(cfg: dict) -> list[dict]:
    return [
        {"name": c["name"], "folder": folder_of(cfg, c["name"]), "description": c.get("description", "")}
        for c in cfg.get("categories", [])
    ]
