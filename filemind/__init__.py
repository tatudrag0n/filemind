"""FileMind - ローカルAIで動く自動ファイル整理ツール.

設計方針:
  - ローカルLLM (Ollama / OpenAI互換) だけを使う。クラウド送信なし。
  - 決定論的ルール → AI → 拡張子ヒューリスティック の三段構え。
  - 実行は必ず plan -> apply。全操作を journal + sqlite に記録し undo 可能。
  - 削除は一切しない (重複は _Duplicates/ へ移動)。
"""

__version__ = "0.2.0"
__all__ = ["__version__"]
