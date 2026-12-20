"""FileMind CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import default_config_path, effective_watch, load_config, state_dir, write_default_config
from .executor import apply_plan, undo_run
from .llm import LocalLLM, active_model_label, list_models, resolve_model_spec
from .paths import platform_summary, setup_console
from .planner import Plan, build_plan, summarize_plan
from .state import Store
from .watcher import run_watch


def _store_path(cfg: dict) -> Path:
    return state_dir(cfg) / "filemind.db"


def _resolve_roots(cfg: dict, args) -> list[str]:
    if getattr(args, "paths", None):
        return list(args.paths)
    return effective_watch(cfg)


def _check_roots(roots: list[str]) -> int:
    """Return 2 (and explain) if any target folder does not exist.

    A missing folder must not look like an empty plan (0件, exit 0):
    that reads as "nothing happens" to a first-time user.
    """
    missing = [r for r in roots if not Path(r).expanduser().exists()]
    for r in missing:
        print(f"対象フォルダが存在しません: {Path(r).expanduser()}", file=sys.stderr)
        print("パスを確認するか、フォルダを作成してから再実行してください。", file=sys.stderr)
    return 2 if missing else 0


def _prepare_cfg(args) -> dict:
    cfg = load_config(getattr(args, "config", None))
    model_spec = getattr(args, "model", None)
    return resolve_model_spec(cfg, model_spec)


def cmd_init(args) -> int:
    path = write_default_config(args.config, force=args.force)
    print(f"設定ファイル: {path}")
    print("paths.watch に対象フォルダを書いてください（空ならOS既定のダウンロードを使用）")
    return 0


def cmd_models(args) -> int:
    cfg = load_config(args.config)
    rows = list_models(cfg, probe=not args.no_probe)
    default_id = (cfg.get("model", {}) or {}).get("default")
    if args.json:
        print(json.dumps({"default": default_id, "models": rows}, ensure_ascii=False, indent=2))
        return 0
    print(f"{'':2} {'ID':<26} {'PROVIDER':<8} {'MODEL':<26} 状態")
    for row in rows:
        mark = "*" if row["id"] == default_id else " "
        if not row.get("probed", True):
            state = "未確認 (--no-probe)"
        elif row.get("available"):
            state = "利用可"
            if row.get("loaded"):
                state += " / ロード済"
        else:
            state = "未接続"
        print(f"{mark:2} {row['id']:<26} {row['provider']:<8} {row['name']:<26} {state}")
    print("\n使い方: python -m filemind --model <ID> plan")
    print("        python -m filemind --model ollama:qwen2.5:3b plan   (provider:model 形式)")
    print("        FILEMIND_MODEL 環境変数でも指定可")
    return 0


def cmd_doctor(args) -> int:
    cfg = _prepare_cfg(args)
    print(f"FileMind {__version__}")
    print(f"環境: {platform_summary()}")
    print(f"設定: {cfg.get('_config_path', '(既定値)')}")
    print(f"モデル指定: {active_model_label(cfg)}")

    if args.ai == "off":
        # AIなし確認では接続を試みない（未接続表示で不安にさせない）
        status = {"provider": "none", "available": True, "detail": "AI無効 (--ai off)。ルールのみで動作します"}
        print(f"AI: {status['detail']}")
    else:
        llm = LocalLLM(cfg)
        status = llm.status()
        print(f"AI: provider={status.get('provider')} available={status.get('available')}")
        print(f"    {status.get('detail')}")
        for extra in status.get("backends", []):
            print(f"    - {extra.get('provider')}: {extra.get('detail')}")

    if not status.get("available") and args.ai != "off":
        print("次の一手:")
        print("    AIなしでまず試す: python -m filemind plan --ai off <対象フォルダ>")
        print("    AIを使う: Ollama / Strata 等のローカルAIサーバーを起動してから doctor を再実行")
    print("モデル状態:")
    for row in list_models(cfg, probe=args.ai != "off"):
        if row["provider"] == "none":
            state = "利用可（AIなし・ルールのみ）"
        elif not row.get("probed", True):
            state = "未確認（--ai off）"
        elif row.get("loaded"):
            state = "利用可（ロード済）"
        elif row.get("available"):
            state = "接続可（モデル未取得）"
        else:
            state = "未接続"
        print(f"    [{state}] {row['id']:<26} {row['name']} ({row['provider']})")
    roots = _resolve_roots(cfg, args)
    if not roots:
        print("監視フォルダ: (未設定) -- paths.watch を設定するか引数で指定してください")
    for root in roots:
        p = Path(root).expanduser()
        if p.exists():
            print(f"監視フォルダ: OK {p}")
        else:
            print(f"監視フォルダ: NG {p}（存在しません。フォルダを作るか、引数か paths.watch で指定してください）")
    print(f"状態ディレクトリ: {state_dir(cfg)}")
    print(f"カテゴリ数: {len(cfg.get('categories', []))} / ルール数: {len(cfg.get('rules', []))}")
    return 0 if status.get("available") or args.ai == "off" else 1


def cmd_plan(args) -> int:
    cfg = _prepare_cfg(args)
    roots = _resolve_roots(cfg, args)
    if not roots:
        print("対象フォルダがありません。引数か config の paths.watch を指定してください", file=sys.stderr)
        return 2
    rc = _check_roots(roots)
    if rc:
        return rc

    llm = None if args.ai == "off" else LocalLLM(cfg)
    plan = build_plan(
        roots,
        cfg,
        ai_mode=args.ai,
        recursive=not args.no_recursive,
        llm=llm,
    )
    if args.json:
        print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(summarize_plan(plan))
    if args.out:
        path = plan.save(args.out)
        print(f"\n計画を保存: {path}")
    return 0


def cmd_apply(args) -> int:
    cfg = _prepare_cfg(args)
    if args.plan:
        plan = Plan.load(args.plan)
    else:
        roots = _resolve_roots(cfg, args)
        if not roots:
            print("対象フォルダがありません。引数か config の paths.watch を指定してください", file=sys.stderr)
            return 2
        llm = None if args.ai == "off" else LocalLLM(cfg)
        plan = build_plan(roots, cfg, ai_mode=args.ai, recursive=not args.no_recursive, llm=llm)

    dry_run = not args.yes
    if dry_run and not args.dry_run:
        print("※ 何も移動していません。実行するには --yes を付けてください。\n")

    with Store(_store_path(cfg)) as store:
        result = apply_plan(plan, cfg, store, dry_run=dry_run, copy=args.copy)

    print(summarize_plan(plan))
    print()
    if dry_run:
        print(f"[dry-run] 移動予定 {len(result.items)}件 (実行は --yes)")
    else:
        print(f"完了 run#{result.run_id}: 移動 {result.moved} / 重複 {result.duplicates} / スキップ {result.skipped} / エラー {result.errors}")
        print(f"journal: {result.journal}")
        if result.moved:
            print(f"取り消す場合: python -m filemind undo --run {result.run_id}")
    return 0


def cmd_undo(args) -> int:
    cfg = load_config(args.config)
    with Store(_store_path(cfg)) as store:
        if args.list:
            rows = store.runs(limit=20)
            if not rows:
                print("実行履歴がありません")
                return 0
            print(f"{'ID':>4} {'開始':<20} {'mode':<6} {'移動':>4} {'err':>4} undone")
            for row in rows:
                print(
                    f"{row['id']:>4} {(row['started'] or '')[:19]:<20} {(row['mode'] or ''):<6} "
                    f"{row['moved']:>4} {row['errors']:>4} {'yes' if row['undone'] else ''}"
                )
            return 0
        result = undo_run(store, run_id=args.run, dry_run=args.dry_run)
    if not result.get("ok"):
        print(result.get("error", "失敗"), file=sys.stderr)
        return 1
    verb = "戻す予定" if result["dry_run"] else "戻した"
    print(f"run#{result['run_id']}: {verb} {result['restored']}件 / 失敗 {result['failed']}件")
    for detail in result["details"][:40]:
        print(f"  {detail['status']:<9} {Path(detail['dst']).name} -> {detail['src']}")
    return 0


def cmd_watch(args) -> int:
    cfg = _prepare_cfg(args)
    roots = _resolve_roots(cfg, args)
    if not roots:
        print("対象フォルダがありません。引数か config の paths.watch を指定してください", file=sys.stderr)
        return 2
    rc = _check_roots(roots)
    if rc:
        return rc
    return run_watch(
        roots,
        cfg,
        ai_mode=args.ai,
        interval=args.interval,
        settle=args.settle,
        dry_run=args.dry_run,
        once=args.once,
        recursive=not args.no_recursive,
    )


def cmd_serve(args) -> int:
    cfg = _prepare_cfg(args)
    from .web import serve

    roots = _resolve_roots(cfg, args)
    return serve(cfg, roots, host=args.host, port=args.port, ai_mode=args.ai, open_browser=args.open)


def cmd_stats(args) -> int:
    cfg = load_config(args.config)
    with Store(_store_path(cfg)) as store:
        stats = store.stats()
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        print("\n直近の実行:")
        for row in store.runs(limit=10):
            print(f"  #{row['id']} {(row['started'] or '')[:19]} 移動{row['moved']} エラー{row['errors']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    # サブコマンド側の既定値が本体側の指定を上書きしないよう SUPPRESS を使う
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="設定ファイルのパス")
    common.add_argument("--model", default=argparse.SUPPRESS, help="使うモデル (preset ID / provider:model / モデル名)")

    parser = argparse.ArgumentParser(
        prog="filemind",
        description="ローカルAI (Strata / Ollama) で動く自動ファイル整理ツール",
    )
    parser.add_argument("--version", action="version", version=f"FileMind {__version__}")
    parser.add_argument("--config", default=None, help="設定ファイルのパス")
    parser.add_argument("--model", default=None, help="使うモデル (preset ID / provider:model / モデル名)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="既定の設定ファイルを書き出す", parents=[common])
    p_init.add_argument("--force", action="store_true", help="既存ファイルを上書き")
    p_init.set_defaults(func=cmd_init)

    p_models = sub.add_parser("models", help="利用可能なモデル一覧", parents=[common])
    p_models.add_argument("--json", action="store_true")
    p_models.add_argument("--no-probe", action="store_true", help="実際の接続確認をしない")
    p_models.set_defaults(func=cmd_models)

    p_doc = sub.add_parser("doctor", help="環境チェック (AI接続・モデル・フォルダ・DB)", parents=[common])
    p_doc.add_argument("paths", nargs="*", help="確認するフォルダ")
    p_doc.add_argument("--ai", choices=["auto", "always", "off"], default="auto")
    p_doc.set_defaults(func=cmd_doctor)

    p_plan = sub.add_parser("plan", help="移動計画を作る (何も動かさない)", parents=[common])
    p_plan.add_argument("paths", nargs="*")
    p_plan.add_argument("--ai", choices=["auto", "always", "off"], default="auto")
    p_plan.add_argument("--no-recursive", action="store_true", help="サブフォルダを対象外にする")
    p_plan.add_argument("--json", action="store_true", help="JSONで出力")
    p_plan.add_argument("--out", default=None, help="計画をJSONで保存")
    p_plan.set_defaults(func=cmd_plan)

    p_apply = sub.add_parser("apply", help="計画を実行する (既定はdry-run)", parents=[common])
    p_apply.add_argument("paths", nargs="*")
    p_apply.add_argument("--plan", default=None, help="保存済みの計画JSONを使う")
    p_apply.add_argument("--ai", choices=["auto", "always", "off"], default="auto")
    p_apply.add_argument("--no-recursive", action="store_true")
    p_apply.add_argument("--yes", action="store_true", help="実際に移動する")
    p_apply.add_argument("--dry-run", action="store_true", help="明示的にdry-run")
    p_apply.add_argument("--copy", action="store_true", help="移動ではなくコピー")
    p_apply.set_defaults(func=cmd_apply)

    p_undo = sub.add_parser("undo", help="直前の実行を取り消す", parents=[common])
    p_undo.add_argument("--run", type=int, default=None, help="取り消すrun id")
    p_undo.add_argument("--list", action="store_true", help="実行履歴を表示")
    p_undo.add_argument("--dry-run", action="store_true")
    p_undo.set_defaults(func=cmd_undo)

    p_watch = sub.add_parser("watch", help="フォルダを監視して自動整理", parents=[common])
    p_watch.add_argument("paths", nargs="*")
    p_watch.add_argument("--ai", choices=["auto", "always", "off"], default="auto")
    p_watch.add_argument("--interval", type=int, default=None, help="監視間隔(秒)")
    p_watch.add_argument("--settle", type=int, default=None, help="書き込み完了を待つ秒数")
    p_watch.add_argument("--dry-run", action="store_true")
    p_watch.add_argument("--once", action="store_true", help="1回だけ走査して終了")
    p_watch.add_argument("--no-recursive", action="store_true")
    p_watch.set_defaults(func=cmd_watch)

    p_serve = sub.add_parser("serve", help="ブラウザUIを起動", parents=[common])
    p_serve.add_argument("paths", nargs="*")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--ai", choices=["auto", "always", "off"], default="auto")
    p_serve.add_argument("--open", action="store_true", help="ブラウザを開く")
    p_serve.set_defaults(func=cmd_serve)

    p_stats = sub.add_parser("stats", help="統計と実行履歴", parents=[common])
    p_stats.set_defaults(func=cmd_stats)

    return parser


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.config is None:
        default_path = default_config_path()
        args.config = str(default_path) if default_path.exists() else None
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n中断しました", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
