# FileMind — ローカルAIで動く自動ファイル管理

> **FileMind** is a local-first AI file organizer for Windows / Linux / macOS. It reads a chaotic folder (like `Downloads`), shows you a move plan first, and can undo everything after applying. It never deletes files and never sends anything to the cloud — classification runs on your own local LLM (Ollama / Strata / any OpenAI-compatible server on `127.0.0.1`).

![CI](https://github.com/tatudrag0n/filemind/actions/workflows/ci.yml/badge.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

**触れるデモ:** [docs/demo/index.html](docs/demo/index.html) をブラウザで開くと、plan → 除外 → apply → undo の流れを疑似実行で体験できます（実ファイルは変更しません）。デモページの形は GPT-6.3 Astra（Arena経由）がダミーデータ指定で生成し、FileMind 向けに適応・検証したものです。

`Downloads` みたいなカオスなフォルダを、**完全ローカル**のAIが読んで分類・移動するツール。
**Windows / Linux / macOS** で同じ設定・同じコマンドが動く。

判定は「決定論的ルール → ローカルLLM → 拡張子 → キーワード」の順で、**実行前に計画を確認**でき、
実行後は **`undo` で全件戻せる**。削除は一切しない（重複は `_Duplicates/` へ隔離）。

- AI: **Strata の `inkling-2-mini-sq-10`**（既定）／ Ollama ／ 任意のOpenAI互換サーバ。**モデルは差し替え可能**
- 依存: 実質ゼロ。PyYAML が無ければ `config.json`、`requests` が無ければ `urllib` で動く
- 通信: すべて `127.0.0.1`。クラウドに何も送らない

---

## 1. インストールと、まずAIなしで試す

ローカルAIの用意は後回しで構いません。決定論ルールと拡張子だけでも `plan`（移動計画の表示。何も動きません）は試せます。

```bash
git clone https://github.com/tatudrag0n/filemind
cd filemind
python -m filemind doctor --ai off ~/Downloads   # 環境チェック（AIなし）
python -m filemind plan --ai off ~/Downloads     # 計画を見る（何も動かない）
```

対象フォルダは自分の環境に合わせて変えてください。計画の見え方が分かったら、設定とAIを足します。

```bash
python -m filemind init          # config.yaml を生成
python -m filemind doctor        # AI接続込みの環境チェック
```

- Windows: `python` / Linux・macOS: `python3`（以下 `python` と書きます）
- 推奨パッケージ（無くても動く）: `pip install pyyaml requests` ／ 画像サイズは `Pillow`、PDF本文は `pypdf`

## 2. ローカルAIを用意する（任意・精度を上げたいとき）

AIが無くてもルール／拡張子／キーワードで分類できます。以下は、決められないファイルをAIに判定させたい場合の準備です。

### A. Strata（既定・高精度／画像対応）

```powershell
# Windows
strata serve --profile "C:\Users\<you>\AppData\Local\Strata\install\strata-inkling-2-mini-sq-10.json"
```

```bash
# Linux / macOS（profile のパスは自分の環境に合わせる）
strata serve --profile ~/.local/share/Strata/install/strata-inkling-2-mini-sq-10.json
```

`http://127.0.0.1:8080/v1` で OpenAI 互換 API が立ちます。

### B. Ollama（軽量・導入が簡単）

```bash
ollama pull qwen2.5:3b      # または llama3.2:3b / gemma3:4b
ollama serve                # 既に常駐していれば不要
```

`http://127.0.0.1:11434` を使用。`--model qwen3b` のようにプリセットで切り替えます。

### C. その他のOpenAI互換サーバ（LM Studio / vLLM など）

```bash
python -m filemind --model openai:<model-name> --config my.yaml plan
# my.yaml の model.base_url を http://127.0.0.1:1234/v1 などに設定
```

## 3. モデルの選び方

```bash
python -m filemind models                 # 使えるモデル一覧（接続確認つき）
python -m filemind models --json          # 機械可読
```

```
   ID                         PROVIDER MODEL                      状態
*  inkling                    strata   inkling-2-mini-sq-10       利用可 / ロード済
   qwen3b                     ollama   qwen2.5:3b                 未接続
   llama32                    ollama   llama3.2:3b                未接続
   gemma3                     ollama   gemma3:4b                  未接続
   off                        none     none                       利用可
```

指定方法は4通り（優先順位は上が強い）:

| 方法 | 例 |
|---|---|
| 環境変数 | `FILEMIND_MODEL=qwen3b` / `FILEMIND_PROVIDER=ollama` / `FILEMIND_BASE_URL=http://127.0.0.1:11434` |
| CLI 引数 | `--model qwen3b`、`--model ollama:qwen2.5:3b`、`--model inkling-2-mini-sq-10` |
| config.yaml | `model.default: qwen3b`（起動時の既定） |
| Web UI | 画面上部のセレクトで選択 |

`--model` はサブコマンドの前でも後でも効きます。独自モデルは `model.presets` に追記:

```yaml
model:
  default: inkling
  presets:
    - id: mymodel
      label: 自前モデル (Ollama)
      provider: ollama
      name: my-custom:latest
      base_url: http://127.0.0.1:11434
```

## 4. 使い方

```bash
python -m filemind plan  --ai always          # 計画を見る（何も動かない）
python -m filemind apply --yes                # 実行（--yes が無いと dry-run）
python -m filemind undo                       # 直前の実行を取り消す
python -m filemind watch --ai auto            # 常駐して新規ファイルを自動整理
python -m filemind serve --open               # Webダッシュボード (127.0.0.1:8765)
```

Windows は `filemind.cmd`、Linux/macOS は `./filemind.sh` でも同じです（引数そのまま）。

### 常駐させる

**Windows（タスクスケジューラ）**

```powershell
.\deploy\register-task.ps1                  # 10分ごとに1回走査
.\deploy\register-task.ps1 -IntervalMinutes 5 -Model qwen3b
.\deploy\register-task.ps1 -Remove
```

**Linux（systemd ユーザーサービス）**

```bash
mkdir -p ~/.config/systemd/user
cp deploy/filemind-watch.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now filemind-watch
journalctl --user -u filemind-watch -f
```

## 5. 判定のしくみ

| 段 | 何をする | 確信度 |
|---|---|---|
| 1. rule | `config.yaml` の `rules`（拡張子・正規表現・サイズ） | 0.90 |
| 2. AI | ローカルLLMがファイル名＋本文＋画像から1カテゴリ選択 | モデル申告値 |
| 3. heuristic | 拡張子→カテゴリの静的対応表 | 0.60 |
| 4. fallback | キーワード一致 | 〜0.75 |
| 5. review | 決められない → `_Unsorted`（**動かさず要確認**） | 0.20 |

- `min_confidence`（既定0.55）未満は `review` 扱いで動かさない
- ルールとAIが一致したら確信度を加点（`rule+ai`）
- 画像は vision 入力（対応モデルのみ）、テキスト/Office/PDFは本文抽出、未知拡張子はテキスト嗅ぎ

## 6. 安全設計

- **plan と apply が分離**。`apply` は既定 dry-run で、`--yes` が無いと動かない
- **全操作を journal（JSONL）と sqlite に記録** → `undo --run N` で逆再生
- **削除しない**。重複は SHA-256 で検出して `_Duplicates/` に退避
- **名前衝突は `name (1).ext`** に退避（上書きしない）
- `*.tmp` `*.part` `~$*` などの書きかけ・隠しファイルは無視
- 状態は `safety.journal_dir`（既定 `.filemind/`）、`FILEMIND_HOME` で上書き可

## 7. 設定（config.yaml）

```yaml
model:
  default: inkling          # 起動時のプリセット
  presets: [...]            # 追加モデルはここへ

paths:
  watch: [~/Downloads]      # ~ は両OSで展開される
  target_root: null         # 別ドライブに整理したいとき
  trash_duplicates: _Duplicates

categories:                 # 名前 / フォルダ / 説明 / 拡張子
  - name: Documents
    folder: 01_Documents
    description: 文書・資料・契約書・請求書・レポート
    extensions: [.pdf, .docx, .txt, .md]

rules:                      # AIより先に効く決定論ルール
  - match: {ext: [.exe, .msi]}
    category: Installers

ai:
  enabled: true
  mode: auto                # auto | always | off
  min_confidence: 0.55
  vision: true
  max_chars: 1500
```

`paths.watch` が空なら、OSごとの「ダウンロード」を自動で使います。

## 8. OSごとのメモ

- **Windows**: パスは `C:\...` でも `~/Downloads` でも可。コンソールは UTF-8 に自動設定
- **Linux**: 素の `python3` で動作（PyYAML/requests 無しでも urllib + JSON設定で可）。`chmod +x filemind.sh` を推奨
- **macOS**: `~/Downloads`、`~/Library/Application Support/FileMind` を自動使用
- **WSL**: WSL から Windows 側の `127.0.0.1:8080` には届きません。`FILEMIND_BASE_URL=http://<WindowsホストIP>:8080/v1` を設定するか、WSL 内に Ollama を入れて `--model qwen3b` を使ってください

## 9. テスト

```bash
python -m unittest discover -s tests -v
```

41件（plan / apply / undo / 重複 / 衝突 / journal / 安全 / モデル選択 / OS差分 / CLI解析 / doctor表示）。
Windows と WSL(Ubuntu) の両方で実行確認済み。

## 10. コマンド一覧

| コマンド | 説明 |
|---|---|
| `init` | 既定の `config.yaml` を書き出す |
| `models` | 利用可能なモデル一覧（`--json` / `--no-probe`） |
| `doctor` | AI接続・モデル・対象フォルダ・DBを点検 |
| `plan [dirs]` | 移動計画を作る（`--json` / `--out plan.json`） |
| `apply [--plan plan.json] [--yes] [--copy]` | 実行。`--yes` 無しは dry-run |
| `undo [--run N] [--list]` | 取り消し・履歴表示 |
| `watch [dirs]` | 常駐監視（`--once` で単発） |
| `serve` | Webダッシュボード |
| `stats` | 累計・カテゴリ別・履歴 |

## 11. 既知の制限

- PDF本文の抽出は `pypdf` を入れた場合のみ
- 画像の内容判定は vision 対応モデルのみ
- ネットワークドライブやOneDriveのオンデマンドファイルは実体取得に時間がかかる
- リネームは `rename.enabled: true` のときだけ（既定は名前を変えない）
