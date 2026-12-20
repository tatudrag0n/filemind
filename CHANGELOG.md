# Changelog

## Unreleased

### Fixed
- `doctor` / `plan` の接続エラーが urllib3 等の生メッセージだったのを、原因と次の一手が分かる文に変更
- `doctor` のモデル一覧が未接続でも `[x]` 表示で使えるように見えたのを、`[未接続]` / `[利用可]` の明記に変更（AIなしの `off` も表示）
- 既定の監視フォルダが、ダウンロードフォルダが無い環境でホーム直下に落ちていたのを修正（ホーム全体が整理対象にならない）
- README のクイックスタートを「AIなしでまず `plan --ai off` を試す」順に変更

## v0.2.0 — 2026-12-03

Windows / Linux / macOS 対応と、ローカルモデルの選択機能。

### Added
- `filemind/paths.py`: OS ごとのデータ/設定ディレクトリ、既定のダウンロード探索、コンソール UTF-8 化
- `filemind/net.py`: `requests` が無い環境では `urllib` で代替（依存ゼロで動作）
- モデル選択の 4 経路: `model.presets` / `--model` / 環境変数（`FILEMIND_MODEL` など）/ Web UI
- `filemind models` コマンド（接続確認つき一覧、`--json` / `--no-probe`）
- `filemind.sh` / `start-ui.sh`（Linux・macOS 用ランチャー）
- `deploy/filemind-watch.service`（systemd user unit）、`deploy/register-task.ps1`（タスクスケジューラ）
- `paths.watch` の `~` 展開、空なら OS 既定のダウンロードフォルダを使用
- GitHub Actions CI（Ubuntu / Windows / macOS × Python 3.10〜3.13）

### Fixed
- argparse: サブコマンドの既定値が親パーサの `--model` / `--config` を上書きしていた
- モデル接続確認の失敗結果を永久キャッシュしていた（後から起動したサーバを拾えなかった）→ 失敗は 10 秒で再試行
- Windows のコンソールで日本語ファイル名が化ける問題
- `.cmd` ランチャーの日本語コメントが cmd.exe で誤爆する問題

### Changed
- 状態保存先を `state_dir()` に一本統合（`FILEMIND_HOME` で上書き可能）
- PyYAML 未導入時は `config.json` を読むフォールバックを追加

## v0.1.0 — 2026-12-01

最初の実装。

### Added
- `plan` / `apply` / `undo` / `watch` / `serve` / `doctor` / `stats` の CLI
- 判定パイプライン: 決定論ルール → ローカル LLM → 拡張子 → キーワード → `_Unsorted`
- Strata（OpenAI 互換）と Ollama のクライアント、vision 入力、テキスト/Office/PDF 抽出
- 安全設計: plan と apply の分離、既定 dry-run、削除なし、重複は `_Duplicates/`、journal + sqlite による undo
- Web ダッシュボード（127.0.0.1:8765、ループバック限定）
- テスト 13 件
