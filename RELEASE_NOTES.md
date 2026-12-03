# FileMind v0.2.0

ローカルAIで動く自動ファイル整理ツール。クラウドに何も送らず、`Downloads` のカオスを分類・移動します。
**Windows / Linux / macOS** 対応。移動は必ず「計画 → 実行 → 取り消し(undo)」の3段で、削除はしません。

## ハイライト

- **完全ローカル**: Strata（`inkling-2-mini-sq-10`）/ Ollama / 任意のOpenAI互換サーバ
- **モデル選択**: `--model qwen3b`、`--model ollama:qwen2.5:3b`、`FILEMIND_MODEL`、Web UI のセレクト
- **依存ゼロでも動く**: PyYAML が無ければ JSON 設定、`requests` が無ければ `urllib` を使用
- **安全設計**: plan / apply の分離、`--yes` が無いと dry-run、重複は `_Duplicates/` へ隔離、journal + sqlite で `undo` 可能
- **判定パイプライン**: 決定論ルール → ローカルLLM → 拡張子 → キーワード → `_Unsorted`（自動では動かさない）
- **画像も内容で判定**: vision 対応モデルならスクショ・写真をそのまま分類

## インストール

```bash
git clone https://github.com/tatudrag0n/filemind.git
cd filemind
python -m filemind init
python -m filemind doctor
```

推奨（無くても動く）: `pip install pyyaml requests`（画像サイズは `Pillow`、PDF本文は `pypdf`）

## ローカルAI

```bash
# Strata（既定）
strata serve --profile <strata-inkling-2-mini-sq-10.json>

# または Ollama
ollama pull qwen2.5:3b && ollama serve
python -m filemind --model qwen3b plan
```

## 使い方

```bash
python -m filemind models                    # 使えるモデル一覧
python -m filemind plan --ai always          # 計画を見る（何も動かない）
python -m filemind apply --yes               # 実行
python -m filemind undo                      # 取り消し
python -m filemind watch --ai auto           # 常駐して自動整理
python -m filemind serve --open              # Webダッシュボード (127.0.0.1:8765)
```

常駐: Windows は `deploy/register-task.ps1`、Linux は `deploy/filemind-watch.service`（systemd --user）。

## 検証

- テスト 39 件（plan / apply / undo / 重複 / 衝突 / journal / 安全 / モデル選択 / OS差分 / CLI解析）
- Windows（Python 3.14）と WSL Ubuntu（Python 3.14）で実行確認
- CI: Ubuntu / Windows / macOS × Python 3.10〜3.13

## 既知の制限

- PDF本文の抽出は `pypdf` 導入時のみ（無い場合はファイル名・メタ情報だけで判定）
- 画像の内容判定は vision 対応モデルのみ
- WSL から Windows 側の `127.0.0.1:8080` へは届かない（`FILEMIND_BASE_URL` で指定するか、WSL 内に Ollama を用意）

## ライセンス

MIT
