"""FileMind のエンドツーエンドテスト (一時フォルダで実行).

実行: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from filemind.config import DEFAULT_CONFIG, load_config  # noqa: E402
from filemind.executor import apply_plan, undo_run  # noqa: E402
from filemind.planner import Plan, build_plan  # noqa: E402
from filemind.state import Store  # noqa: E402


def make_cfg(tmp: Path, **overrides) -> dict:
    import copy

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["paths"]["watch"] = [str(tmp / "inbox")]
    cfg["paths"]["target_root"] = None
    cfg["safety"]["journal_dir"] = str(tmp / ".filemind")
    cfg["ai"]["enabled"] = False
    cfg["model"]["provider"] = "none"
    cfg.update(overrides)
    return cfg


class TestFileMind(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.cfg = make_cfg(self.root)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _touch(self, name: str, content: bytes | str = b"data") -> Path:
        p = self.inbox / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            p.write_text(content, encoding="utf-8")
        else:
            p.write_bytes(content)
        return p

    # ---- plan ---------------------------------------------------------
    def test_plan_classifies_by_extension_without_ai(self) -> None:
        self._touch("report.pdf")
        self._touch("photo.jpg")
        self._touch("song.mp3")
        self._touch("setup.exe")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        by_name = {Path(i.name).name: i for i in plan.items}
        self.assertEqual(by_name["report.pdf"].category, "Documents")
        self.assertEqual(by_name["photo.jpg"].category, "Images")
        self.assertEqual(by_name["song.mp3"].category, "Audio")
        self.assertEqual(by_name["setup.exe"].category, "Installers")
        self.assertEqual(len(plan.moves), 4)

    def test_rule_beats_extension(self) -> None:
        self._touch("screenshot_2026.png")
        self._touch("請求書_2026_11.pdf")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        by_name = {i.name: i for i in plan.items}
        self.assertEqual(by_name["screenshot_2026.png"].source, "rule")
        self.assertEqual(by_name["請求書_2026_11.pdf"].source, "rule")
        self.assertEqual(by_name["請求書_2026_11.pdf"].category, "Documents")

    def test_plan_is_read_only(self) -> None:
        self._touch("a.txt")
        build_plan([self.inbox], self.cfg, ai_mode="off")
        self.assertTrue((self.inbox / "a.txt").exists())

    def test_unknown_extension_goes_to_review(self) -> None:
        self._touch("mystery.qqq")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        self.assertEqual(plan.items[0].category, "_Unsorted")
        self.assertEqual(plan.items[0].action, "review")
        self.assertEqual(len(plan.moves), 0)

    # ---- apply --------------------------------------------------------
    def test_apply_moves_files_into_category_folders(self) -> None:
        self._touch("report.pdf", b"%PDF-report")
        self._touch("photo.jpg", b"\xff\xd8photo")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        with Store(self.root / ".filemind" / "filemind.db") as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
        self.assertEqual(result.moved, 2)
        self.assertEqual(result.errors, 0)
        self.assertTrue((self.inbox / "01_Documents" / "report.pdf").exists())
        self.assertTrue((self.inbox / "04_Images" / "photo.jpg").exists())
        self.assertFalse((self.inbox / "report.pdf").exists())

    def test_dry_run_moves_nothing(self) -> None:
        self._touch("report.pdf")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        with Store(self.root / ".filemind" / "filemind.db") as store:
            result = apply_plan(plan, self.cfg, store, dry_run=True)
        self.assertEqual(result.moved, 0)
        self.assertTrue((self.inbox / "report.pdf").exists())

    def test_duplicates_are_quarantined_not_deleted(self) -> None:
        content = b"same-content"
        self._touch("one.txt", content)
        self._touch("two.txt", content)
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        with Store(self.root / ".filemind" / "filemind.db") as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
        self.assertEqual(result.moved, 1)
        self.assertEqual(result.duplicates, 1)
        dup_dir = self.inbox / "_Duplicates"
        self.assertTrue(dup_dir.exists())
        self.assertEqual(len(list(dup_dir.iterdir())), 1)
        # 元ファイルは消えていない（移動先にある）
        self.assertEqual(len(list((self.inbox / "01_Documents").iterdir())), 1)

    def test_name_collision_gets_suffix(self) -> None:
        self._touch("a.txt", b"first")
        (self.inbox / "01_Documents").mkdir()
        (self.inbox / "01_Documents" / "a.txt").write_bytes(b"existing")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        with Store(self.root / ".filemind" / "filemind.db") as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
        self.assertEqual(result.moved, 1)
        self.assertTrue((self.inbox / "01_Documents" / "a (1).txt").exists())
        self.assertEqual((self.inbox / "01_Documents" / "a.txt").read_bytes(), b"existing")

    # ---- undo ---------------------------------------------------------
    def test_undo_restores_original_locations(self) -> None:
        self._touch("report.pdf")
        self._touch("photo.jpg")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        db = self.root / ".filemind" / "filemind.db"
        with Store(db) as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
            undo = undo_run(store, run_id=result.run_id)
        self.assertTrue(undo["ok"])
        self.assertEqual(undo["restored"], 2)
        self.assertTrue((self.inbox / "report.pdf").exists())
        self.assertTrue((self.inbox / "photo.jpg").exists())
        self.assertFalse((self.inbox / "01_Documents" / "report.pdf").exists())

    def test_undo_twice_is_rejected(self) -> None:
        self._touch("report.pdf")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        db = self.root / ".filemind" / "filemind.db"
        with Store(db) as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
            undo_run(store, run_id=result.run_id)
            second = undo_run(store, run_id=result.run_id)
        self.assertFalse(second["ok"])

    # ---- plan file round-trip ----------------------------------------
    def test_plan_json_roundtrip(self) -> None:
        self._touch("report.pdf")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        path = self.root / "plan.json"
        plan.save(path)
        loaded = Plan.load(path)
        self.assertEqual(len(loaded.items), len(plan.items))
        self.assertEqual(loaded.items[0].category, plan.items[0].category)
        self.assertEqual(loaded.stats()["moves"], plan.stats()["moves"])

    # ---- safety -------------------------------------------------------
    def test_ignored_patterns_are_skipped(self) -> None:
        self._touch("download.tmp")
        self._touch("real.txt")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        names = [i.name for i in plan.items]
        self.assertIn("real.txt", names)
        self.assertNotIn("download.tmp", names)

    def test_journal_is_written(self) -> None:
        self._touch("report.pdf")
        plan = build_plan([self.inbox], self.cfg, ai_mode="off")
        with Store(self.root / ".filemind" / "filemind.db") as store:
            result = apply_plan(plan, self.cfg, store, dry_run=False)
        self.assertIsNotNone(result.journal)
        journal = Path(result.journal)
        self.assertTrue(journal.exists())
        lines = [json.loads(l) for l in journal.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["op"], "move")


if __name__ == "__main__":
    unittest.main()
