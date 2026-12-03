"""AI バックエンドの疎通確認スクリプト."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from filemind.config import load_config
from filemind.llm import LocalLLM, _build_prompt
from filemind.scanner import FileInfo, enrich


def main() -> int:
    cfg = load_config(None)
    llm = LocalLLM(cfg)
    status = llm.status()
    print(json.dumps(status, ensure_ascii=False, indent=2))

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if not target or not target.exists():
        return 0

    stat = target.stat()
    f = FileInfo(
        path=target,
        name=target.name,
        ext=target.suffix.lower(),
        size=stat.st_size,
        mtime=stat.st_mtime,
        rel=target.name,
    )
    enrich(f, cfg)
    print("\n--- prompt ---")
    print(_build_prompt(f, cfg)[:1200])
    print("\n--- raw response ---")
    backend = llm.active or (llm.backends[0] if llm.backends else None)
    if backend is None:
        print("バックエンドなし")
        return 1
    raw = llm._chat(backend, _build_prompt(f, cfg))
    print(raw)
    print("\n--- parsed ---")
    result = llm.classify(f, cfg)
    print(json.dumps(result.__dict__ if result else None, ensure_ascii=False, indent=2))
    print("last_error:", llm.last_error)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
