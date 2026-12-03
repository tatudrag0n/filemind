"""フォルダ監視デーモン (新規ファイルを自動整理)."""

from __future__ import annotations

import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import folder_of, state_dir
from .executor import apply_plan
from .llm import LocalLLM
from .planner import Plan, PlanItem, _dest_path, decide
from .scanner import enrich, iter_files
from .state import Store


def _log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def run_watch(
    roots: Iterable[str | Path],
    cfg: dict,
    ai_mode: str = "auto",
    interval: int | None = None,
    settle: int | None = None,
    dry_run: bool = False,
    once: bool = False,
    recursive: bool = False,
) -> int:
    cfg = dict(cfg)
    watch_cfg = cfg.get("watch", {})
    interval = int(interval or watch_cfg.get("interval", 20))
    settle = int(settle or watch_cfg.get("settle_seconds", 5))
    root_list = [Path(r).expanduser().resolve() for r in roots]
    for root in root_list:
        if not root.exists():
            _log(f"スキップ: {root} が存在しません")
    root_list = [r for r in root_list if r.exists()]

    journal_dir = state_dir(cfg)
    store = Store(journal_dir / "filemind.db")
    llm = None if ai_mode == "off" else LocalLLM(cfg)

    stop = {"flag": False}

    def _handle(signum, _frame):
        stop["flag"] = True
        _log(f"停止要求 (signal {signum})。次の周期で終了します")

    try:
        signal.signal(signal.SIGINT, _handle)
        signal.signal(signal.SIGTERM, _handle)
    except (ValueError, OSError):
        pass

    status = llm.status() if llm else {"detail": "AI無効"}
    _log(f"監視開始: {', '.join(str(r) for r in root_list)}")
    _log(f"AI: {status.get('detail', 'n/a')} / interval={interval}s settle={settle}s recursive={recursive}")

    while not stop["flag"]:
        items: list[PlanItem] = []
        seen_updates: list[tuple[str, float, int]] = []

        for root in root_list:
            for f in iter_files(root, cfg, recursive=recursive):
                if store.is_seen(str(f.path), f.mtime):
                    continue
                age = time.time() - f.mtime
                if age < settle:
                    continue  # まだ書き込み中の可能性
                try:
                    enrich(f, cfg)
                    decision = decide(f, cfg, llm, ai_mode)
                    dest = _dest_path(f, decision.category, cfg, None, root)
                    if dest.parent.resolve() == f.path.parent.resolve():
                        action = "keep"
                    elif decision.category == "_Unsorted":
                        action = "review"
                    else:
                        action = "move"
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
                    seen_updates.append((str(f.path), f.mtime, f.size))
                except Exception as exc:  # noqa: BLE001 - 監視は止めない
                    _log(f"判定失敗 {f.path.name}: {type(exc).__name__}: {exc}")

        todo = [i for i in items if i.action == "move"]
        if todo:
            plan = Plan(roots=[str(r) for r in root_list], items=items)
            if dry_run:
                for item in todo:
                    _log(f"[dry-run] {item.name} -> {folder_of(cfg, item.category)}/ ({item.source}, {item.confidence:.2f})")
            else:
                result = apply_plan(plan, cfg, store, dry_run=False)
                for item in todo:
                    _log(f"移動 {item.name} -> {item.category}/  [{item.source} {item.confidence:.2f}]")
                if result.errors:
                    _log(f"エラー {result.errors}件 (journal: {result.journal})")
        elif once:
            _log("新規ファイルはありません")

        if not dry_run:
            for path, mtime, size in seen_updates:
                store.mark_seen(path, mtime, size)
            store.prune_seen()

        if once:
            break
        # 中断可能な sleep
        deadline = time.time() + interval
        while time.time() < deadline and not stop["flag"]:
            time.sleep(min(1.0, max(0.05, deadline - time.time())))

    store.close()
    _log("監視を終了しました")
    return 0
