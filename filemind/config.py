"""設定ファイルの読み込みと既定値."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

try:  # PyYAML は推奨だが必須にしない（素の python3 でも動かせるように）
    import yaml
except ImportError:  # pragma: no cover - 環境依存
    yaml = None

DEFAULT_CONFIG: dict[str, Any] = {
    "model": {
        "provider": "auto",            # auto | strata | ollama | openai | none
        "default": "inkling",          # 起動時に使うプリセットID
        "name": "inkling-2-mini-sq-10",  # Strata の OpenAI互換モデルID
        "base_url": "http://127.0.0.1:8080/v1",
        "api_key": "strata-local",     # ローカル専用のダミーキー
        "api_key_env": "FILEMIND_API_KEY",
        "model_candidates": ["inkling-2-mini-sq-10", "strata"],
        "timeout": 120,
        "keep_alive": "10m",
        "presets": [
            {
                "id": "inkling",
                "label": "Inkling2mini (Strata / 高精度・画像対応)",
                "provider": "strata",
                "name": "inkling-2-mini-sq-10",
                "base_url": "http://127.0.0.1:8080/v1",
                "api_key": "strata-local",
            },
            {
                "id": "qwen3b",
                "label": "Qwen2.5 3B (Ollama / 軽量・高速)",
                "provider": "ollama",
                "name": "qwen2.5:3b",
                "base_url": "http://127.0.0.1:11434",
            },
            {
                "id": "llama32",
                "label": "Llama 3.2 3B (Ollama / 軽量)",
                "provider": "ollama",
                "name": "llama3.2:3b",
                "base_url": "http://127.0.0.1:11434",
            },
            {
                "id": "gemma3",
                "label": "Gemma 3 4B (Ollama / 画像対応)",
                "provider": "ollama",
                "name": "gemma3:4b",
                "base_url": "http://127.0.0.1:11434",
            },
            {
                "id": "off",
                "label": "AIなし (決定論ルールのみ)",
                "provider": "none",
                "name": "none",
                "base_url": "",
            },
        ],
        "fallbacks": [
            {"provider": "ollama", "name": "qwen2.5:3b", "base_url": "http://127.0.0.1:11434"},
        ],
    },
    "paths": {
        "watch": [],
        "target_root": None,           # null なら元の場所で整理
        "trash_duplicates": "_Duplicates",
    },
    "categories": [
        {
            "name": "Documents",
            "folder": "01_Documents",
            "description": "文書・資料・契約書・請求書・レポート (PDF/Word/テキスト)",
            "extensions": [".pdf", ".doc", ".docx", ".rtf", ".odt", ".txt", ".md"],
        },
        {
            "name": "Spreadsheets",
            "folder": "02_Spreadsheets",
            "description": "表計算・CSV・集計データ",
            "extensions": [".xls", ".xlsx", ".xlsm", ".csv", ".ods", ".tsv"],
        },
        {
            "name": "Presentations",
            "folder": "03_Presentations",
            "description": "スライド・プレゼン資料",
            "extensions": [".ppt", ".pptx", ".odp", ".key"],
        },
        {
            "name": "Images",
            "folder": "04_Images",
            "description": "写真・スクリーンショット・画像素材・アイコン",
            "extensions": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".avif", ".tif", ".tiff"],
        },
        {
            "name": "Video",
            "folder": "05_Video",
            "description": "動画・録画・映像素材",
            "extensions": [".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v"],
        },
        {
            "name": "Audio",
            "folder": "06_Audio",
            "description": "音楽・音声・効果音・ボイスメモ",
            "extensions": [".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff"],
        },
        {
            "name": "Archives",
            "folder": "07_Archives",
            "description": "圧縮ファイル・バックアップ",
            "extensions": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"],
        },
        {
            "name": "Code",
            "folder": "08_Code",
            "description": "ソースコード・設定ファイル・スクリプト",
            "extensions": [".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".html", ".css", ".sh", ".ps1", ".rs", ".go", ".java", ".c", ".cpp", ".h", ".sql", ".toml", ".ini"],
        },
        {
            "name": "Installers",
            "folder": "09_Installers",
            "description": "インストーラ・実行ファイル・セットアップ用の配布物",
            "extensions": [".exe", ".msi", ".msix", ".appx", ".dmg", ".pkg", ".deb", ".rpm", ".apk"],
        },
        {
            "name": "Ebooks",
            "folder": "10_Ebooks",
            "description": "電子書籍・マニュアル",
            "extensions": [".epub", ".mobi", ".azw3", ".djvu", ".cbz", ".cbr"],
        },
        {
            "name": "Data",
            "folder": "11_Data",
            "description": "データセット・モデル・バイナリ・実験ログ",
            "extensions": [".parquet", ".dat", ".bin", ".safetensors", ".onnx", ".pkl", ".npy", ".npz", ".db", ".sqlite", ".log"],
        },
    ],
    "rules": [
        {"match": {"ext": [".exe", ".msi", ".msix"]}, "category": "Installers", "reason": "実行形式はインストーラ扱い"},
        {"match": {"name_regex": r"(?i)^(screenshot|スクリーンショット|画面収録)"}, "category": "Images", "reason": "スクリーンショット命名"},
        {"match": {"name_regex": r"(?i)^(screen ?record|録画)"}, "category": "Video", "reason": "画面録画の命名"},
        {"match": {"name_regex": r"(?i)(invoice|請求書|receipt|領収書)"}, "category": "Documents", "reason": "請求書・領収書の命名"},
        {"match": {"name_regex": r"(?i)(setup|installer|install)"}, "category": "Installers", "reason": "セットアップ用の命名"},
    ],
    "ai": {
        "enabled": True,
        "mode": "auto",                # auto = ルールで決まらない時だけ / always = 全件 / off
        "max_chars": 1500,
        "min_confidence": 0.55,
        "sample_for_rules": False,
    },
    "rename": {
        "enabled": False,
        "template": "{date:%Y-%m-%d}_{slug}{ext}",
    },
    "safety": {
        "dry_run_default": True,
        "journal_dir": ".filemind",
        "ignore_dirs": [".filemind", ".git", "node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"],
        "ignore_globs": ["*.tmp", "*.part", "*.crdownload", "*.partial", "~$*", ".~lock.*"],
        "ignore_ext": [".tmp", ".part", ".crdownload", ".partial", ".lock", ".swp"],
        "min_size": 1,
        "max_files": 20000,
    },
    "watch": {
        "interval": 20,
        "settle_seconds": 5,
    },
    "ui": {
        "host": "127.0.0.1",
        "port": 8765,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def default_config_path() -> Path:
    """設定ファイルの探索順: FILEMIND_CONFIG → プロジェクト直下 → OSの設定ディレクトリ."""
    env = os.environ.get("FILEMIND_CONFIG")
    if env:
        return Path(env).expanduser()
    local = Path(__file__).resolve().parent.parent / "config.yaml"
    if local.exists():
        return local
    from .paths import config_dir

    user_cfg = config_dir() / "config.yaml"
    return user_cfg if user_cfg.exists() else local


def state_dir(cfg: dict) -> Path:
    """状態保存ディレクトリ (DB・journal)。相対パスはカレント基準、空ならOS既定。"""
    raw = (cfg.get("safety", {}) or {}).get("journal_dir") or ""
    if not raw:
        from .paths import data_dir

        base = data_dir()
    else:
        base = Path(str(raw)).expanduser()
        if not base.is_absolute():
            base = Path.cwd() / base
    base.mkdir(parents=True, exist_ok=True)
    return base


def effective_watch(cfg: dict) -> list[str]:
    """paths.watch を ~ 展開して返す。空ならOS既定のダウンロードフォルダ。"""
    watch = [str(Path(str(p)).expanduser()) for p in (cfg.get("paths", {}) or {}).get("watch", []) or []]
    if watch:
        return watch
    from .paths import default_watch_dir

    return [str(default_watch_dir())]


def load_config(path: str | os.PathLike | None = None) -> dict[str, Any]:
    """設定を読む。ファイルが無ければ既定値だけ返す。YAML が無い環境では JSON も可。"""
    cfg_path = Path(path) if path else default_config_path()
    if not cfg_path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)

    text = cfg_path.read_text(encoding="utf-8")
    suffix = cfg_path.suffix.lower()

    if suffix == ".json":
        loaded = json.loads(text)
    elif yaml is not None:
        loaded = yaml.safe_load(text) or {}
    else:
        raise RuntimeError(
            f"PyYAML が入っていません ({cfg_path})。`pip install pyyaml` するか、"
            "同じ内容を config.json として保存してください。"
        )

    if not isinstance(loaded, dict):
        raise ValueError(f"設定ファイルの形式が不正です: {cfg_path}")
    cfg = _deep_merge(DEFAULT_CONFIG, loaded)
    cfg["_config_path"] = str(cfg_path)
    return cfg


def write_default_config(path: str | os.PathLike | None = None, force: bool = False) -> Path:
    cfg_path = Path(path) if path else default_config_path()
    if yaml is None and cfg_path.suffix.lower() != ".json":
        cfg_path = cfg_path.with_suffix(".json")
    if cfg_path.exists() and not force:
        return cfg_path
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("w", encoding="utf-8") as fh:
        if yaml is not None and cfg_path.suffix.lower() != ".json":
            yaml.safe_dump(DEFAULT_CONFIG, fh, allow_unicode=True, sort_keys=False)
        else:
            json.dump(DEFAULT_CONFIG, fh, ensure_ascii=False, indent=2)
    return cfg_path


def category_names(cfg: dict) -> list[str]:
    return [c["name"] for c in cfg.get("categories", [])]


def category_map(cfg: dict) -> dict[str, dict]:
    return {c["name"]: c for c in cfg.get("categories", [])}


def folder_of(cfg: dict, category: str) -> str:
    cat = category_map(cfg).get(category)
    if cat:
        return cat.get("folder") or category
    return category


def extension_index(cfg: dict) -> dict[str, str]:
    """拡張子 -> カテゴリ名."""
    index: dict[str, str] = {}
    for cat in cfg.get("categories", []):
        for ext in cat.get("extensions", []):
            index.setdefault(ext.lower(), cat["name"])
    return index
