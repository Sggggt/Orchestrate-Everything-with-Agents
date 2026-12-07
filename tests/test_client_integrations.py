"""Client-neutral grants, offline migration and distributable configuration trees."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from oea.contracts.errors import RuntimeFault
from oea.interfaces.integration import stage_integration
from oea.mcp.upstream import MCPServer
from oea.migration.upgrade import upgrade_state
from oea.security.lock import WorkspaceLock


class ClientIntegrationTests(unittest.TestCase):
    def state(self, root):
        root.mkdir()
        schema = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v4.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(root / "oea.sqlite")) as db, db:
            db.executescript(schema)
            db.executemany("INSERT INTO metadata VALUES(?,?)", [("protocol_version", "4.0"), ("schema_revision", "8"),
                ("schema_sha256", hashlib.sha256(schema.encode()).hexdigest())])
            for identity, allowed in (("allowed", True), ("denied", False)):
                value = MCPServer(id=identity, command=("example",)).model_dump(mode="json")
                value.pop("expose_to_controller")
                value["expose_to_codex"] = allowed
                db.execute("INSERT INTO mcp_servers VALUES(?,?,7,1)", (identity, json.dumps(value)))
            db.execute("INSERT INTO events(kind,data_json,created_at) VALUES('original',?,1)",
                       (json.dumps({"definition": {"expose_to_codex": False}}),))

    def test_full_package_and_client_skill_exports_keep_their_native_layout(self):
        with tempfile.TemporaryDirectory(prefix="oea-integrations-") as directory:
            root = Path(directory)
            result = stage_integration(root / "package", client="antigravity")
            self.assertEqual(result["client"], "antigravity")
            package = root / "package"
            self.assertEqual(json.loads((package / "plugin.json").read_text())["name"], "oea")
            config = json.loads((package / "mcp_config.json").read_text())
            self.assertEqual(config["mcpServers"]["oea"]["args"], ["mcp"])
            self.assertTrue((package / "assets/logo.svg").is_file())
            self.assertTrue((package / "skills/orchestrate-everything-with-agents/workflows/mcp.md").is_file())
            with self.assertRaises(RuntimeFault):
                stage_integration(package, client="antigravity")


    def test_codex_export_is_an_installable_marketplace_with_one_mcp_and_skill(self):
        from oea import __version__
        with tempfile.TemporaryDirectory(prefix="oea-codex-plugin-") as directory:
            target = Path(directory) / "distribution"
            result = stage_integration(target, client="codex")
            catalog = json.loads((target / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
            plugin = target / catalog["plugins"][0]["source"]["path"]
            self.assertEqual(Path(result["plugin_path"]), plugin)
            self.assertFalse((target / "marketplace.json").exists())
            manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["version"], __version__)
            servers = json.loads((plugin / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]
            self.assertEqual(list(servers), ["oea"])
            self.assertEqual(servers["oea"]["type"], "stdio")
            self.assertEqual(servers["oea"]["args"], ["mcp"])
            self.assertTrue((plugin / "skills/orchestrate-everything-with-agents/SKILL.md").is_file())
            self.assertTrue((plugin / "LICENSE").is_file())
            self.assertEqual((plugin / "assets/logo.svg").read_bytes(), Path(__file__).parents[1].joinpath("src/oea/web/static/mark.svg").read_bytes())
            with self.assertRaises(RuntimeFault):
                stage_integration(target, client="codex")

    def test_rename_preserves_false_grants_revisions_and_other_records(self):
        with tempfile.TemporaryDirectory(prefix="oea-settings-") as directory:
            root = Path(directory)
            source, backup = root / "source", root / "backup"
            self.state(source)
            before = (source / "oea.sqlite").read_bytes()
            dry = upgrade_state(source, in_place=True)
            self.assertEqual(dry["mcp_settings_renamed"], 2)
            self.assertEqual((source / "oea.sqlite").read_bytes(), before)
            result = upgrade_state(source, in_place=True, apply=True, backup_dir=backup)
            self.assertTrue(result["applied"])
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, closing(sqlite3.connect(backup / "oea.sqlite")) as original:
                for identity, raw, revision, updated in db.execute("SELECT id,config_json,revision,updated_at FROM mcp_servers"):
                    saved = json.loads(raw)
                    self.assertEqual(saved["expose_to_controller"], identity == "allowed")
                    self.assertNotIn("expose_to_codex", saved)
                    self.assertEqual((revision, updated), (7, 1))
                    old = json.loads(original.execute("SELECT config_json FROM mcp_servers WHERE id=?", (identity,)).fetchone()[0])
                    self.assertEqual(old["expose_to_codex"], identity == "allowed")
                metadata = dict(db.execute("SELECT key,value FROM metadata"))
                self.assertEqual((metadata["protocol_version"], metadata["schema_revision"]), ("8.0", "13"))
                self.assertEqual(dict(original.execute("SELECT key,value FROM metadata"))["protocol_version"], "4.0")
                self.assertEqual(db.execute("SELECT * FROM events").fetchall(), original.execute("SELECT * FROM events").fetchall())
            again = upgrade_state(source, in_place=True, apply=True, backup_dir=backup)
            self.assertFalse(again["changed"])

    def test_conflicting_keys_and_live_host_are_rejected_before_mutation(self):
        with tempfile.TemporaryDirectory(prefix="oea-settings-lock-") as directory:
            root = Path(directory)
            source = root / "source"
            self.state(source)
            lock = WorkspaceLock(source)
            lock.acquire()
            try:
                with self.assertRaises(RuntimeFault) as error:
                    upgrade_state(source, in_place=True)
                self.assertEqual(error.exception.code, "MIGRATION_SOURCE_ACTIVE")
            finally:
                lock.release()
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                value = json.loads(db.execute("SELECT config_json FROM mcp_servers WHERE id='allowed'").fetchone()[0])
                value["expose_to_controller"] = False
                db.execute("UPDATE mcp_servers SET config_json=? WHERE id='allowed'", (json.dumps(value),))
            original = (source / "oea.sqlite").read_bytes()
            with self.assertRaises(RuntimeFault) as error:
                upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            self.assertEqual(error.exception.code, "MIGRATION_FIELD_CONFLICT")
            self.assertEqual((source / "oea.sqlite").read_bytes(), original)
            self.assertFalse((root / "backup").exists())

    def test_rev6_to_rev7_in_place_migration_globalizes_plugins_mcp_and_plugin_skills(self):
        from oea.migration.settings import PRE_GLOBAL_CAPABILITIES_SCHEMA
        from oea.skills.service import SkillSource

        with tempfile.TemporaryDirectory(prefix="oea-rev6-upgrade-") as directory:
            root = Path(directory)
            source, backup = root / "source", root / "backup"
            source.mkdir()
            skill_dir = root / "skills-src"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nBody", encoding="utf-8")
            rev7_schema = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v4.sql").read_text(encoding="utf-8")
            rev6_schema = rev7_schema[:rev7_schema.index("ALTER TABLE messages ADD COLUMN notify_only")].replace(
                "CREATE TABLE mcp_servers(id TEXT PRIMARY KEY,config_json TEXT NOT NULL,",
                "CREATE TABLE mcp_servers(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),config_json TEXT NOT NULL,",
            ).replace(
                "CREATE TABLE plugins(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,revision INTEGER NOT NULL,",
                "CREATE TABLE plugins(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,project_id TEXT REFERENCES projects(id),revision INTEGER NOT NULL,",
            )
            self.assertEqual(hashlib.sha256(rev6_schema.encode()).hexdigest(), PRE_GLOBAL_CAPABILITIES_SCHEMA)
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(rev6_schema)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [
                    ("protocol_version", "4.0"), ("schema_revision", "6"), ("schema_sha256", PRE_GLOBAL_CAPABILITIES_SCHEMA),
                ])
                db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1)")
                mcp_cfg = {"id": "svc", "project_id": "p", "command": ["example"], "expose_to_codex": True}
                db.execute("INSERT INTO mcp_servers VALUES('svc','p',?,1,1)", (json.dumps(mcp_cfg),))
                db.execute("INSERT INTO plugins VALUES('kit','kit','1.0.0','p',1,1,0,0,'local','{}',NULL,1)")
                db.execute("INSERT INTO plugin_components VALUES('kit','skill:bundled','skill','bundled','owned')")
                bundled_cfg = {"id": "bundled", "path": str(skill_dir), "project_id": "p", "plugin_owner": "kit", "name": "Bundled", "description": "d", "enabled": True}
                private_cfg = SkillSource(id="private", path=skill_dir, project_id="p", name="Private", description="d").model_dump(mode="json")
                db.execute("INSERT INTO skills VALUES('bundled','p',?,1,0,1)", (json.dumps(bundled_cfg),))
                db.execute("INSERT INTO skills VALUES('private','p',?,1,0,1)", (json.dumps(private_cfg),))

            dry = upgrade_state(source, in_place=True)
            self.assertTrue(dry["schema_changed"])
            self.assertEqual(dry["mcp_settings_renamed"], 1)
            self.assertEqual(dry["plugin_skills_globalized"], 1)

            applied = upgrade_state(source, in_place=True, apply=True, backup_dir=backup)
            self.assertTrue(applied["applied"])
            with closing(sqlite3.connect(source / "oea.sqlite")) as db:
                meta = dict(db.execute("SELECT key,value FROM metadata"))
                self.assertEqual((meta["protocol_version"], meta["schema_revision"]), ("8.0", "13"))
                from oea.migration.external_accounts import schema
                self.assertEqual(meta["schema_sha256"], schema()[1])
                self.assertNotIn("project_id", {row[1] for row in db.execute("PRAGMA table_info(mcp_servers)")})
                self.assertNotIn("project_id", {row[1] for row in db.execute("PRAGMA table_info(plugins)")})
                mcp_saved = json.loads(db.execute("SELECT config_json FROM mcp_servers WHERE id='svc'").fetchone()[0])
                self.assertNotIn("project_id", mcp_saved)
                self.assertTrue(mcp_saved["expose_to_controller"])
                bundled = db.execute("SELECT project_id,config_json FROM skills WHERE id='bundled'").fetchone()
                self.assertIsNone(bundled[0])
                self.assertIsNone(json.loads(bundled[1])["project_id"])
                private = db.execute("SELECT project_id FROM skills WHERE id='private'").fetchone()
                self.assertEqual(private[0], "p")
