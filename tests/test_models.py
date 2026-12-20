"""モデル選択とOS差分のテスト."""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from filemind.config import DEFAULT_CONFIG, effective_watch, load_config, state_dir  # noqa: E402
from filemind.llm import list_models, parse_json_loose, preset_by_id, resolve_model_spec  # noqa: E402
from filemind.paths import data_dir, default_watch_dir, same_path  # noqa: E402


class TestModelSelection(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = copy.deepcopy(DEFAULT_CONFIG)
        self._saved_env = {k: os.environ.pop(k, None) for k in ("FILEMIND_MODEL", "FILEMIND_PROVIDER", "FILEMIND_BASE_URL")}

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    def test_default_uses_default_preset(self) -> None:
        cfg = resolve_model_spec(self.cfg)
        self.assertEqual(cfg["model"]["name"], "inkling-2-mini-sq-10")
        self.assertEqual(cfg["model"]["provider"], "strata")
        self.assertEqual(cfg["model"]["active_preset"], "inkling")

    def test_preset_id(self) -> None:
        cfg = resolve_model_spec(self.cfg, "qwen3b")
        self.assertEqual(cfg["model"]["provider"], "ollama")
        self.assertEqual(cfg["model"]["name"], "qwen2.5:3b")
        self.assertIn("11434", cfg["model"]["base_url"])

    def test_provider_model_spec(self) -> None:
        cfg = resolve_model_spec(self.cfg, "ollama:llama3.2:3b")
        self.assertEqual(cfg["model"]["provider"], "ollama")
        self.assertEqual(cfg["model"]["name"], "llama3.2:3b")
        self.assertIn("11434", cfg["model"]["base_url"])

    def test_bare_model_name(self) -> None:
        cfg = resolve_model_spec(self.cfg, "gemma3:4b")
        self.assertEqual(cfg["model"]["name"], "gemma3:4b")
        self.assertEqual(cfg["model"]["provider"], "auto")

    def test_off_preset_disables_ai(self) -> None:
        cfg = resolve_model_spec(self.cfg, "off")
        self.assertEqual(cfg["model"]["provider"], "none")

    def test_env_var_selects_model(self) -> None:
        os.environ["FILEMIND_MODEL"] = "qwen3b"
        cfg = resolve_model_spec(self.cfg)
        self.assertEqual(cfg["model"]["name"], "qwen2.5:3b")

    def test_env_overrides_provider_and_base_url(self) -> None:
        os.environ["FILEMIND_PROVIDER"] = "openai"
        os.environ["FILEMIND_BASE_URL"] = "http://127.0.0.1:9999/v1"
        cfg = resolve_model_spec(self.cfg, "qwen3b")
        self.assertEqual(cfg["model"]["provider"], "openai")
        self.assertEqual(cfg["model"]["base_url"], "http://127.0.0.1:9999/v1")

    def test_original_config_is_not_mutated(self) -> None:
        before = json.dumps(self.cfg, sort_keys=True, ensure_ascii=False)
        resolve_model_spec(self.cfg, "qwen3b")
        self.assertEqual(before, json.dumps(self.cfg, sort_keys=True, ensure_ascii=False))

    def test_preset_lookup(self) -> None:
        self.assertIsNotNone(preset_by_id(self.cfg, "inkling"))
        self.assertIsNone(preset_by_id(self.cfg, "nope"))

    def test_list_models_without_probe(self) -> None:
        rows = list_models(self.cfg, probe=False)
        ids = {r["id"] for r in rows}
        self.assertIn("inkling", ids)
        self.assertIn("qwen3b", ids)
        self.assertIn("off", ids)
        off = next(r for r in rows if r["id"] == "off")
        self.assertTrue(off["available"])

    def test_parse_json_loose_variants(self) -> None:
        self.assertEqual(parse_json_loose('```json\n{"category":"Documents"}\n```')["category"], "Documents")
        self.assertEqual(parse_json_loose('前置き {"category":"Audio","confidence":0.5} 後置き')["category"], "Audio")
        self.assertIsNone(parse_json_loose("JSONなし"))
        self.assertIsNone(parse_json_loose(""))

    def test_config_yaml_merges_presets(self) -> None:
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML なし")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            with path.open("w", encoding="utf-8") as fh:
                yaml.safe_dump({"model": {"default": "qwen3b"}}, fh, allow_unicode=True)
            cfg = load_config(path)
            self.assertEqual(cfg["model"]["default"], "qwen3b")
            self.assertGreaterEqual(len(cfg["model"]["presets"]), 3)

    def test_config_json_is_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"model": {"default": "qwen3b"}}), encoding="utf-8")
            cfg = load_config(path)
            self.assertEqual(cfg["model"]["default"], "qwen3b")


class TestPathsAndPlatform(unittest.TestCase):
    def test_data_dir_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FILEMIND_HOME"] = tmp
            try:
                self.assertEqual(str(data_dir()), str(Path(tmp)))
            finally:
                os.environ.pop("FILEMIND_HOME", None)

    def test_state_dir_creates_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            cfg["safety"]["journal_dir"] = str(Path(tmp) / "state")
            created = state_dir(cfg)
            self.assertTrue(created.exists())
            self.assertEqual(created.name, "state")

    def test_effective_watch_defaults_to_downloads(self) -> None:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["paths"]["watch"] = []
        watch = effective_watch(cfg)
        self.assertEqual(len(watch), 1)
        self.assertTrue(Path(watch[0]).is_absolute())

    def test_effective_watch_keeps_configured(self) -> None:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["paths"]["watch"] = ["/tmp/a", "/tmp/b"]
        # OSごとのパス表記差は pathlib に正規化させる
        self.assertEqual(effective_watch(cfg), [str(Path("/tmp/a")), str(Path("/tmp/b"))])

    def test_effective_watch_expands_home(self) -> None:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["paths"]["watch"] = ["~/Downloads"]
        watch = effective_watch(cfg)
        self.assertEqual(watch, [str(Path.home() / "Downloads")])
        self.assertNotIn("~", watch[0])

    def test_same_path(self) -> None:
        self.assertTrue(same_path(Path("."), Path("./")))
        self.assertFalse(same_path(Path("."), Path("..")))

    def test_default_watch_dir_never_falls_back_to_home(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with mock.patch("filemind.paths.Path.home", return_value=home):
                # Downloads が無くてもホーム直下を整理対象にしない
                self.assertEqual(default_watch_dir(), home / "Downloads")
                (home / "Downloads").mkdir()
                self.assertEqual(default_watch_dir(), home / "Downloads")


class TestCliParsing(unittest.TestCase):
    """--model / --config がサブコマンドの前後どちらでも効くこと."""

    def test_model_before_subcommand(self) -> None:
        from filemind.cli import build_parser

        args = build_parser().parse_args(["--model", "ollama:qwen2.5:3b", "plan"])
        self.assertEqual(args.model, "ollama:qwen2.5:3b")

    def test_model_after_subcommand(self) -> None:
        from filemind.cli import build_parser

        args = build_parser().parse_args(["plan", "--model", "qwen3b"])
        self.assertEqual(args.model, "qwen3b")

    def test_model_default_is_none(self) -> None:
        from filemind.cli import build_parser

        args = build_parser().parse_args(["plan"])
        self.assertIsNone(getattr(args, "model", None))

    def test_config_before_and_after(self) -> None:
        from filemind.cli import build_parser

        parser = build_parser()
        self.assertEqual(parser.parse_args(["--config", "a.yaml", "plan"]).config, "a.yaml")
        self.assertEqual(parser.parse_args(["plan", "--config", "b.yaml"]).config, "b.yaml")

    def test_subcommands_exist(self) -> None:
        from filemind.cli import build_parser

        parser = build_parser()
        for cmd in ("init", "models", "doctor", "plan", "apply", "undo", "watch", "serve", "stats"):
            with self.subTest(cmd=cmd):
                args = parser.parse_args([cmd])
                self.assertEqual(args.command, cmd)


class TestProbeCache(unittest.TestCase):
    """サーバを後から起動しても「未接続」で固まらないこと."""

    def test_connection_refused_is_explained_plainly(self) -> None:
        from unittest import mock

        from filemind import llm as mod

        mod.clear_probe_cache()
        raw = (
            "HTTPConnectionPool(host='127.0.0.1', port=8080): Max retries exceeded "
            "(Caused by NewConnectionError: [Errno 111] Connection refused)"
        )
        with mock.patch.object(mod, "get_json", side_effect=mod.HttpError(raw)):
            info = mod.probe_endpoint("strata", "http://127.0.0.1:8080/v1")
        self.assertFalse(info["available"])
        self.assertIn("起動していない可能性", info["detail"])
        self.assertNotIn("HTTPConnectionPool", info["detail"])
        self.assertNotIn("urllib3", info["detail"])

    def test_failed_probe_is_retried(self) -> None:
        from unittest import mock

        from filemind import llm as mod

        mod.clear_probe_cache()
        with mock.patch.object(mod, "get_json", side_effect=mod.HttpError("boom")):
            first = mod.probe_endpoint("strata", "http://127.0.0.1:1/v1")
        self.assertFalse(first["available"])

        # 直後はキャッシュ（まだ失敗のまま）
        with mock.patch.object(mod, "get_json", return_value={"data": [{"id": "m"}]}):
            second = mod.probe_endpoint("strata", "http://127.0.0.1:1/v1")
        self.assertFalse(second["available"])

        # 時間が経過すれば再試行して成功を拾う
        with mock.patch.object(mod.time, "monotonic", return_value=1e9):
            with mock.patch.object(mod, "get_json", return_value={"data": [{"id": "m"}]}):
                third = mod.probe_endpoint("strata", "http://127.0.0.1:1/v1")
        self.assertTrue(third["available"])
        self.assertEqual(third["models"], ["m"])


class TestDoctorOutput(unittest.TestCase):
    """未接続モデルが「使える」ように見えないこと、次の一手が出ること."""

    def test_doctor_labels_unconnected_models_and_next_step(self) -> None:
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock

        from filemind import cli

        rows = [
            {"id": "inkling", "provider": "strata", "name": "inkling-2-mini-sq-10",
             "available": False, "loaded": False},
            {"id": "off", "provider": "none", "name": "none",
             "available": True, "loaded": False},
        ]
        fake_llm = mock.Mock()
        fake_llm.status.return_value = {
            "provider": "strata",
            "available": False,
            "detail": "接続不可: http://127.0.0.1:8080/v1 に接続できません（ローカルAIサーバーが起動していない可能性）",
            "backends": [],
        }
        args = SimpleNamespace(config=None, model=None, paths=[], ai="auto")
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            cfg["paths"]["watch"] = [tmp]
            cfg["safety"]["journal_dir"] = str(Path(tmp) / ".filemind")
            with mock.patch.object(cli, "load_config", return_value=cfg), \
                 mock.patch.object(cli, "resolve_model_spec", side_effect=lambda c, s: c), \
                 mock.patch.object(cli, "LocalLLM", return_value=fake_llm), \
                 mock.patch.object(cli, "list_models", return_value=rows):
                with redirect_stdout(buf):
                    code = cli.cmd_doctor(args)
        out = buf.getvalue()
        self.assertEqual(code, 1)  # AI前提のdoctorは未接続を失敗として返す（従来通り）
        self.assertIn("[未接続] inkling", out)
        self.assertIn("[利用可（AIなし・ルールのみ）] off", out)
        self.assertIn("plan --ai off", out)
        self.assertNotIn("[x]", out)


if __name__ == "__main__":
    unittest.main()


class TestCheckRoots(unittest.TestCase):
    def test_missing_root_is_error_not_empty_plan(self) -> None:
        from filemind.cli import _check_roots
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(_check_roots([d]), 0)
            self.assertEqual(_check_roots([str(Path(d) / "nope")]), 2)
