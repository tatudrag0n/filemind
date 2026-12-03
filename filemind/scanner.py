"""フォルダ走査とテキスト抽出."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".log",
    ".ini", ".toml", ".xml", ".html", ".htm", ".py", ".js", ".ts", ".tsx", ".jsx",
    ".css", ".sh", ".ps1", ".bat", ".cmd", ".sql", ".rs", ".go", ".java", ".c",
    ".h", ".cpp", ".rb", ".php", ".tex", ".srt", ".vtt", ".env", ".cfg", ".conf",
}

OOXML_EXTS = {".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm"}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".avif"}


@dataclass
class FileInfo:
    path: Path
    name: str
    ext: str
    size: int
    mtime: float
    rel: str = ""
    text: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def mtime_iso(self) -> str:
        return datetime.fromtimestamp(self.mtime).strftime("%Y-%m-%d %H:%M")

    @property
    def date_str(self) -> str:
        return datetime.fromtimestamp(self.mtime).strftime("%Y-%m-%d")

    @property
    def size_human(self) -> str:
        n = float(self.size)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or unit == "TB":
                return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
            n /= 1024
        return f"{self.size}B"


def is_ignored(path: Path, root: Path, cfg: dict) -> bool:
    safety = cfg.get("safety", {})
    name = path.name
    lower = name.lower()

    for part in path.relative_to(root).parts[:-1]:
        if part in set(safety.get("ignore_dirs", [])):
            return True

    for pattern in safety.get("ignore_globs", []):
        if fnmatch.fnmatch(lower, pattern.lower()):
            return True

    ext = path.suffix.lower()
    if ext in {e.lower() for e in safety.get("ignore_ext", [])}:
        return True

    if name.startswith("~$") or name.startswith(".~lock"):
        return True
    return False


def iter_files(
    root: Path,
    cfg: dict,
    recursive: bool = True,
    include_hidden: bool = False,
) -> Iterator[FileInfo]:
    """root 配下のファイルを列挙する。"""
    root = root.resolve()
    limit = int(cfg.get("safety", {}).get("max_files", 20000))
    min_size = int(cfg.get("safety", {}).get("min_size", 1))
    count = 0

    if recursive:
        walker: Iterable = os.walk(root)
    else:
        walker = [(str(root), [], [p.name for p in root.iterdir() if p.is_file()])]

    for dirpath, dirnames, filenames in walker:
        current = Path(dirpath)
        ignore_dirs = set(cfg.get("safety", {}).get("ignore_dirs", []))
        dirnames[:] = [
            d for d in dirnames
            if not (include_hidden and d.startswith(".")) and d not in ignore_dirs
        ]
        for fname in filenames:
            if not include_hidden and fname.startswith("."):
                continue
            full = current / fname
            try:
                stat = full.stat()
            except OSError:
                continue
            if not full.is_file() or stat.st_size < min_size:
                continue
            if is_ignored(full, root, cfg):
                continue
            count += 1
            if count > limit:
                return
            yield FileInfo(
                path=full,
                name=full.name,
                ext=full.suffix.lower(),
                size=stat.st_size,
                mtime=stat.st_mtime,
                rel=str(full.relative_to(root)),
            )


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _read_text_file(path: Path, max_chars: int) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp932", "latin-1"):
        try:
            with path.open("r", encoding=enc, errors="strict") as fh:
                return fh.read(max_chars)
        except (UnicodeDecodeError, OSError):
            continue
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            return fh.read(max_chars)
    except OSError:
        return ""


def _read_ooxml(path: Path, max_chars: int) -> str:
    """docx/xlsx/pptx から本文テキストを雑に抜く (依存なし)."""
    chunks: list[str] = []
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            targets = [n for n in names if n.startswith("word/") or n.startswith("xl/") or n.startswith("ppt/")]
            targets = [n for n in targets if n.endswith(".xml")][:20]
            for name in targets:
                try:
                    raw = zf.read(name).decode("utf-8", errors="ignore")
                except (KeyError, OSError):
                    continue
                raw = re.sub(r"<[^>]+>", " ", raw)
                raw = re.sub(r"\s+", " ", raw).strip()
                if raw:
                    chunks.append(raw)
                if sum(len(c) for c in chunks) > max_chars:
                    break
    except (zipfile.BadZipFile, OSError):
        return ""
    return " ".join(chunks)[:max_chars]


def _read_pdf(path: Path, max_chars: int) -> str:
    try:
        import pypdf  # type: ignore
    except ImportError:
        return ""
    try:
        reader = pypdf.PdfReader(str(path))
        out: list[str] = []
        for page in reader.pages[:5]:
            out.append(page.extract_text() or "")
            if sum(len(o) for o in out) > max_chars:
                break
        return re.sub(r"\s+", " ", " ".join(out))[:max_chars]
    except Exception:  # noqa: BLE001 - 壊れたPDFは読めなくてよい
        return ""


def _sniff_text(path: Path, max_chars: int) -> str:
    """拡張子が未知でも、テキストらしければ中身を読む."""
    try:
        if path.stat().st_size > 512 * 1024:
            return ""
        raw = path.read_bytes()[: max_chars * 4]
    except OSError:
        return ""
    if not raw:
        return ""
    if b"\x00" in raw[:1024]:
        return ""
    for enc in ("utf-8", "cp932", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return ""
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    if printable / max(1, len(text)) < 0.85:
        return ""
    return re.sub(r"\s+", " ", text)[:max_chars]


def extract_text(path: Path, max_chars: int = 1500) -> str:
    """ファイルから分類用のテキストを取り出す。取れなければ空文字。"""
    ext = path.suffix.lower()
    if max_chars <= 0:
        return ""
    if ext in TEXT_EXTS:
        return _read_text_file(path, max_chars)
    if ext in OOXML_EXTS:
        return _read_ooxml(path, max_chars)
    if ext == ".pdf":
        return _read_pdf(path, max_chars)
    if ext in IMAGE_EXTS:
        return ""
    return _sniff_text(path, max_chars)


def enrich(fileinfo: FileInfo, cfg: dict) -> FileInfo:
    """テキスト抽出と画像サイズなど補助情報を付ける。"""
    ai_cfg = cfg.get("ai", {})
    fileinfo.text = extract_text(fileinfo.path, int(ai_cfg.get("max_chars", 1500)))

    if fileinfo.ext in IMAGE_EXTS:
        try:
            from PIL import Image

            with Image.open(fileinfo.path) as im:
                fileinfo.extra["dimensions"] = f"{im.width}x{im.height}"
                fileinfo.extra["mode"] = im.mode
        except Exception:  # noqa: BLE001 - 画像が壊れていても続行
            pass
    return fileinfo
