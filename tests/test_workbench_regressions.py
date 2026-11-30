"""Workbench credentials, configuration preservation and migration rollback."""

from contextlib import asynccontextmanager, closing
import json
from pathlib import Path
import sqlite3
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipInfo

import httpx

from oea import Model
from oea.contracts.errors import RuntimeFault
from oea.interfaces.clients import configure_client, merge_codex_toml, merge_antigravity_json
from oea.migration.settings import migrate_settings
from oea.plugins.packages import extract_archive
from oea.runtime.host import Host
import test_client_integrations as fixtures
from test_model_api import Stream


class ConfigurationMergeTests(unittest.TestCase):
    def test_quoted_and_inline_toml_keep_custom_settings_and_other_services(self):
        samples = ['# keep this comment\n[mcp_servers."oea"]\ncommand="old"\nargs=[]\ntool_timeout_sec=321\n[mcp_servers.oea.env]\nCUSTOM="keep"\n[mcp_servers.other]\ncommand="other"\n',
                   'mcp_servers = {oea={command="old",args=[],tool_timeout_sec=321,env={CUSTOM="keep"}},other={command="other"}}\n']
        entry = {"command": "/runtime/oea", "args": ["mcp", "--data-dir", "/state"]}
        for sample in samples:
            with self.subTest(sample=sample):
                merged, _ = merge_codex_toml(sample, entry)
                settings = tomllib.loads(merged)["mcp_servers"]
                self.assertEqual(settings["oea"]["tool_timeout_sec"], 321)
                self.assertEqual(settings["oea"]["env"]["CUSTOM"], "keep")
                self.assertEqual(settings["oea"]["args"], entry["args"])
                self.assertEqual(settings["other"]["command"], "other")
                if sample.startswith("#"):
                    self.assertIn("# keep this comment", merged)

    def test_json_merge_preserves_environment_and_replaces_connection_only(self):
        original = {"mcpServers": {"oea": {"url": "https://example.invalid/mcp", "env": {"CUSTOM": "keep"}, "timeout": 100}, "other": {"command": "other"}}}
        merged, _ = merge_antigravity_json(json.dumps(original), {"command": "oea", "args": ["mcp"]})
        value = json.loads(merged)["mcpServers"]
        self.assertEqual(value["oea"]["env"], {"CUSTOM": "keep"})
        self.assertEqual(value["oea"]["timeout"], 100)
        self.assertNotIn("url", value["oea"])
        self.assertEqual(value["other"], original["mcpServers"]["other"])

    def test_archive_expansion_is_rejected_before_extracting(self):
        entry = ZipInfo("large.bin")
        entry.file_size = 201 * 1024 * 1024
        class Archive:
            def infolist(self): return [entry]
            def extractall(self, target): raise AssertionError("Oversized archives must not be extracted")
        with self.assertRaises(RuntimeFault):
            extract_archive(Archive(), Path("package"))


class WorkbenchBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-workbench-")
        self.root = Path(self.temporary.name)
        self.host = await Host(self.root / "state").__aenter__()

    async def asyncTearDown(self):
        await self.host.aclose()
        self.temporary.cleanup()

    async def test_stored_key_is_not_sent_to_a_changed_provider_origin(self):
        profile = await self.host.model_profiles.save("Example", Model(base_url="https://example.invalid/v1", model="example"))
        await self.host.model_profiles.set_credential(profile["id"], "synthetic-key", profile["revision"])
        with patch.object(self.host.transport, "borrow", side_effect=AssertionError("No request may borrow a connection")):
            with self.assertRaises(RuntimeFault) as caught:
                await self.host.model_profiles.fetch_remote_models("openai", "https://other.invalid/v1", model_ref=profile["id"])
        self.assertEqual(caught.exception.code, "CREDENTIAL_ENDPOINT_MISMATCH")

    async def test_provider_model_response_is_bounded(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Stream([b"x" * (2 * 1024 * 1024 + 1)]))))
        self.addAsyncCleanup(client.aclose)
        @asynccontextmanager
        async def borrow(base_url): yield client
        with patch.object(self.host.transport, "borrow", borrow):
            with self.assertRaises(RuntimeFault) as caught:
                await self.host.model_profiles.fetch_remote_models("openai", "https://example.invalid/v1", api_key="synthetic-key")
        self.assertEqual(caught.exception.code, "MODEL_LIST_TOO_LARGE")

    async def test_changed_endpoint_unbinds_old_key_without_rewriting_prior_versions(self):
        profile = await self.host.model_profiles.save("Example", Model(base_url="https://example.invalid/v1", model="example"))
        secured = await self.host.model_profiles.set_credential(profile["id"], "synthetic-key", profile["revision"])
        reference = self.host.model_profiles.lookup(profile["id"])["config_json"]
        changed = await self.host.model_profiles.save("Example", Model(base_url="https://other.invalid/v1", model="example"), id=profile["id"], expected_revision=secured["revision"])
        self.assertFalse(changed["has_credential"])
        self.assertIsNotNone(json.loads(reference)["credential_ref"])

    async def test_client_config_targets_this_host_and_keeps_verified_backup(self):
        target = self.root / "client" / "config.toml"
        target.parent.mkdir()
        original = '[mcp_servers.oea]\ncommand="old"\nargs=[]\ntool_timeout_sec=321\n'
        target.write_text(original, encoding="utf-8")
        result = await configure_client(self.host, "codex", "apply", target_path=target)
        entry = tomllib.loads(target.read_text())["mcp_servers"]["oea"]
        self.assertEqual(entry["args"], ["mcp", "--data-dir", str(self.host.root)])
        self.assertTrue(Path(entry["command"]).is_absolute())
        self.assertEqual(entry["tool_timeout_sec"], 321)
        self.assertEqual(Path(result["backup_path"]).read_text(), original)
        repeated = await configure_client(self.host, "codex", "apply", target_path=target)
        self.assertIsNone(repeated["backup_path"])

    async def test_failed_integrity_check_rolls_back_migration(self):
        await self.host.aclose()
        source = self.root / "migration-source"
        fixtures.ClientIntegrationTests().state(source)
        from oea.migration.settings import rename_configurations
        def broken(db):
            result = rename_configurations(db)
            db.execute("INSERT INTO mcp_catalogs VALUES('missing',1,'[]',1)")
            return result
        with patch("oea.migration.settings.rename_configurations", broken):
            with self.assertRaises(RuntimeFault) as caught:
                migrate_settings(source, apply=True, backup_dir=self.root / "backup")
        self.assertEqual(caught.exception.code, "MIGRATION_REFERENCE_INVALID")
        with closing(sqlite3.connect(source / "oea.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM mcp_catalogs").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM mcp_servers WHERE json_type(config_json,'$.expose_to_codex') IS NOT NULL").fetchone()[0], 2)

    async def test_conflicting_plugin_receipts_are_retained_when_migration_rolls_back(self):
        await self.host.aclose()
        source = self.root / "migration-conflict"
        fixtures.ClientIntegrationTests().state(source)
        with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
            db.executemany("INSERT INTO plugin_intents VALUES(?,?,?,?,?,1)", [
                ("", "controller", "plugin-install:shared", "one", '{"id":"first"}'),
                ("project", "controller", "plugin-install:shared", "two", '{"id":"second"}'),
            ])
        with self.assertRaises(RuntimeFault) as caught:
            migrate_settings(source, apply=True, backup_dir=self.root / "conflict-backup")
        self.assertEqual(caught.exception.code, "MIGRATION_INTENT_CONFLICT")
        with closing(sqlite3.connect(source / "oea.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM plugin_intents").fetchone()[0], 2)
            self.assertIn("expose_to_codex", db.execute("SELECT config_json FROM mcp_servers LIMIT 1").fetchone()[0])

    async def test_failed_copy_migration_cannot_mark_partial_target_usable(self):
        from oea.migration.settings import PRE_GLOBAL_CAPABILITIES_SCHEMA
        from oea.migration.upgrade import upgrade_state
        await self.host.aclose()
        source, target = self.root / "copy-source", self.root / "copy-target"
        fixtures.ClientIntegrationTests().state(source)
        (source / "material.txt").write_text("synthetic material", encoding="utf-8")
        with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
            db.execute("UPDATE metadata SET value=? WHERE key='schema_sha256'", (PRE_GLOBAL_CAPABILITIES_SCHEMA,))
        with patch("oea.migration.upgrade.shutil.copyfile", side_effect=OSError("simulated copy failure")):
            with self.assertRaises(OSError):
                upgrade_state(source, target=target, apply=True)
        with closing(sqlite3.connect(target / "oea.sqlite")) as db:
            self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["schema_sha256"], "migration-incomplete")
