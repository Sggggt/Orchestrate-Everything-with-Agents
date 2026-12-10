"""CLI client installation preserves profiles and installs native plugin resources."""

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from oea import __version__

from oea.contracts.errors import RuntimeFault
from oea.interfaces.cli import main, parser
from oea.interfaces.clients import install_integration


class InstallIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-client-install-")
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        self.oea = self.home / ".oea"
        self.codex = self.home / ".codex"
        self.antigravity = self.home / ".gemini/config"
        self.home_patch = patch("pathlib.Path.home", return_value=self.home)
        self.environment_patch = patch.dict(os.environ, {"OEA_HOME": str(self.oea), "CODEX_HOME": str(self.codex)})
        self.home_patch.start()
        self.environment_patch.start()
        self.addCleanup(self.home_patch.stop)
        self.addCleanup(self.environment_patch.stop)

    def test_cli_installs_codex_without_starting_host_and_preserves_disabled_preferences(self):
        self.codex.mkdir()
        original = '# user comment\nmodel="chosen"\n[plugins."oea@oea"]\nenabled=false\n[plugins."oea@oea".mcp_servers.oea]\ndisabled_tools=["platform_call"]\n[mcp_servers.other]\ncommand="other"\n'
        config = self.codex / "config.toml"
        config.write_text(original, encoding="utf-8")
        output = io.StringIO()
        with patch("oea.runtime.host.Host.__aenter__", side_effect=AssertionError("No Host may be opened")), contextlib.redirect_stdout(output):
            self.assertEqual(main(["install-integration", "--client", "codex"]), 0)
        receipt = json.loads(output.getvalue())
        self.assertTrue(receipt["installed"])
        self.assertFalse(receipt["enabled"])
        plugin = Path(receipt["plugin_path"])
        self.assertEqual(plugin, self.codex / "plugins/cache/oea/oea" / __version__)
        self.assertTrue((plugin / "skills/orchestrate-everything-with-agents/SKILL.md").is_file())
        saved = tomllib.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(saved["model"], "chosen")
        self.assertEqual(saved["mcp_servers"]["other"]["command"], "other")
        self.assertIn("# user comment", config.read_text(encoding="utf-8"))
        self.assertEqual(saved["plugins"]["oea@oea"]["mcp_servers"]["oea"]["disabled_tools"], ["platform_call"])
        source = Path(saved["marketplaces"]["oea"]["source"])
        catalog = json.loads((source / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(catalog["plugins"][0]["name"], "oea")
        server = json.loads((plugin / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["oea"]
        self.assertFalse(Path(server["command"]).is_absolute())
        self.assertTrue((Path(server["env"]["PATH"]) / server["command"]).is_file())
        self.assertEqual(server["args"], ["mcp", "--data-dir", str(self.oea / "data")])
        self.assertFalse((self.oea / "data/oea.sqlite").exists())
        before = config.read_bytes()
        repeated = install_integration("codex")
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["backup_paths"], [])
        self.assertEqual(config.read_bytes(), before)

    def test_existing_custom_plugin_requires_explicit_replace_and_is_backed_up(self):
        first = install_integration("codex")
        plugin = Path(first["plugin_path"])
        custom = plugin / "skills/orchestrate-everything-with-agents/SKILL.md"
        custom.write_text("User customization", encoding="utf-8")
        config = self.codex / "config.toml"
        original = config.read_bytes()
        with self.assertRaises(RuntimeFault) as error:
            install_integration("codex")
        self.assertEqual(error.exception.code, "INTEGRATION_CONFLICT")
        self.assertEqual(custom.read_text(encoding="utf-8"), "User customization")
        self.assertEqual(config.read_bytes(), original)
        replaced = install_integration("codex", replace=True)
        backups = [Path(path) for path in replaced["backup_paths"]]
        self.assertTrue(any((path / "skills/orchestrate-everything-with-agents/SKILL.md").read_text(encoding="utf-8") == "User customization" for path in backups if path.is_dir()))
        self.assertNotEqual(custom.read_text(encoding="utf-8"), "User customization")

    def test_replace_migrates_legacy_oea_only_and_preserves_the_original_files(self):
        self.codex.mkdir()
        config = self.codex / "config.toml"
        original = 'model="chosen"\n[mcp_servers.oea]\ncommand="oea"\nargs=["mcp"]\n[mcp_servers.keep]\ncommand="keep"\n'
        config.write_text(original, encoding="utf-8")
        skill = self.codex / "skills/orchestrate-everything-with-agents"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("Private local instructions", encoding="utf-8")
        with self.assertRaises(RuntimeFault):
            install_integration("codex")
        result = install_integration("codex", replace=True)
        saved = tomllib.loads(config.read_text(encoding="utf-8"))
        self.assertNotIn("oea", saved["mcp_servers"])
        self.assertIn("keep", saved["mcp_servers"])
        self.assertFalse(skill.exists())
        self.assertTrue(any(Path(path).is_file() and Path(path).read_text(encoding="utf-8") == original for path in result["backup_paths"]))
        self.assertTrue(any(Path(path).is_dir() and (Path(path) / "SKILL.md").is_file() for path in result["backup_paths"]))

    def test_antigravity_installs_to_discovery_path_and_preserves_global_config(self):
        self.antigravity.mkdir(parents=True)
        config = self.antigravity / "mcp_config.json"
        original = json.dumps({"mcpServers": {"keep": {"command": "other"}}}).encode()
        config.write_bytes(original)
        result = install_integration("antigravity", data_dir=self.home / "custom-state")
        plugin = Path(result["plugin_path"])
        self.assertEqual(plugin, self.antigravity / "plugins/oea")
        self.assertTrue((plugin / "skills/orchestrate-everything-with-agents/SKILL.md").is_file())
        self.assertEqual(config.read_bytes(), original)
        server = json.loads((plugin / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["oea"]
        self.assertEqual(server["args"][-1], str(self.home / "custom-state"))
        manifest = plugin / "plugin.json"
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["disabled"] = True
        manifest.write_text(json.dumps(value), encoding="utf-8")
        install_integration("antigravity", replace=True)
        self.assertTrue(json.loads(manifest.read_text(encoding="utf-8"))["disabled"])

    def test_config_write_failure_restores_profile_and_removes_new_plugin_files(self):
        self.codex.mkdir()
        config = self.codex / "config.toml"
        original = b'model="chosen"\n'
        config.write_bytes(original)
        with patch("oea.interfaces.clients.atomic_write", side_effect=OSError("Synthetic write failure")):
            with self.assertRaises(OSError):
                install_integration("codex")
        self.assertEqual(config.read_bytes(), original)
        self.assertFalse((self.codex / "plugins/cache/oea/oea" / __version__).exists())
        self.assertFalse((self.oea / "client-plugins/codex").exists())

    def test_invalid_config_and_host_state_target_are_rejected_without_replacing_files(self):
        self.codex.mkdir()
        config = self.codex / "config.toml"
        config.write_text("invalid = [", encoding="utf-8")
        with self.assertRaises(RuntimeFault):
            install_integration("codex")
        self.assertEqual(config.read_text(encoding="utf-8"), "invalid = [")
        with patch.dict(os.environ, {"CODEX_HOME": str(self.oea / "data")}):
            with self.assertRaises(RuntimeFault) as error:
                install_integration("codex")
        self.assertEqual(error.exception.code, "INVALID_CLIENT_CONFIG")

    def test_locked_profile_returns_actionable_error_and_rolls_back_owned_changes(self):
        self.codex.mkdir()
        config = self.codex / "config.toml"
        original = b'model="chosen"\n'
        config.write_bytes(original)
        with patch("oea.interfaces.clients.atomic_write", side_effect=PermissionError("Profile is in use")):
            with self.assertRaises(RuntimeFault) as error:
                install_integration("codex")
        self.assertEqual(error.exception.code, "CLIENT_PROFILE_UNAVAILABLE")
        self.assertEqual(config.read_bytes(), original)
        self.assertFalse((self.codex / "plugins/cache/oea/oea" / __version__).exists())
        self.assertFalse((self.oea / "client-plugins/codex").exists())

    def test_legacy_local_cache_is_backed_up_before_using_the_versioned_cache(self):
        old = self.codex / "plugins/cache/oea/oea/local"
        old.mkdir(parents=True)
        (old / "plugin.json").write_text('{"name":"oea","version":"previous"}',encoding="utf-8")
        with self.assertRaises(RuntimeFault) as conflict:
            install_integration("codex")
        self.assertEqual(conflict.exception.code,"INTEGRATION_CONFLICT")
        self.assertTrue(old.is_dir())
        result = install_integration("codex",replace=True)
        self.assertEqual(Path(result["plugin_path"]).name,__version__)
        self.assertFalse(old.exists())
        self.assertTrue(any(Path(path).is_dir() and (Path(path) / "plugin.json").is_file()
                            and json.loads((Path(path) / "plugin.json").read_text(encoding="utf-8"))["version"] == "previous"
                            for path in result["backup_paths"]))
    def test_cli_rejects_removed_split_installation_commands(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for command in ("export-skill", "export-integration"):
                with self.assertRaises(SystemExit):
                    parser().parse_args([command, "--output", str(self.home / "old-export")])
