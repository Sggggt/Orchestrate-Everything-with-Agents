"""Historical schema fingerprints and explicitly created storage copies remain protected."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from oea.contracts.configuration import Workspace
from oea.contracts.errors import RuntimeFault
from oea.migration.upgrade import upgrade_state
from oea.runtime.host import Host
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths


class SharedFileMigrationTests(unittest.IsolatedAsyncioTestCase):
    def source(self, root, revision):
        root.mkdir()
        text = Path(__file__).parents[1].joinpath("src/oea/migration/schema-v8-r15.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(root / "oea.sqlite")) as db,db:
            db.executescript(text)
            db.executemany("INSERT INTO metadata VALUES(?,?)",[("protocol_version","8.0"),("schema_revision",str(revision)),("schema_sha256",hashlib.sha256(text.encode()).hexdigest())])
            db.execute("INSERT INTO projects(id,name,created_at) VALUES('p','Example',1)")
            config = json.dumps({"id":"worker","name":"Worker","workspace":{"network":None}})
            db.execute("INSERT INTO agent_definitions VALUES('worker','p',?,1,1)",(config,))
            db.execute("INSERT INTO sessions(id,project_id,name,created_at) VALUES('s','p','Session',1)")
            db.execute("INSERT INTO instances(id,project_id,session_id,agent_id,name,role,config_json,workspace_json,created_at) VALUES('i','p','s','worker','Worker','main',?,'{}',1)",(config,))
            db.execute("INSERT INTO budgets(id,project_id,root_run_id,policy_json,created_at) VALUES('b','p','r','{}',1)")
            db.execute("INSERT INTO runs(id,instance_id,root_run_id,budget_id,state,input_json,idempotency_key,input_hash,model_role,created_at,updated_at,config_json) VALUES('r','i','r','b','needs_review','{}','intent','original-input','main',1,1,?)",(config,))
            db.execute("INSERT INTO actions(id,run_id,operation_key,name,input_hash,input_json,side_effects,state,created_at,updated_at) VALUES('a','r','effect','external.fixture','original-effect','{}','external','needs_review',1,1)")
        (root / "workspaces/i").mkdir(parents=True)
        (root / "workspaces/i/progress.txt").write_text("retained private work",encoding="utf-8")
        with closing(sqlite3.connect(root / "oea.sqlite")) as db,db:
            db.execute("UPDATE instances SET workspace_json=? WHERE id='i'",(json.dumps({"work_dir":str((root / "workspaces/i").resolve())}),))
        (root / "private.txt").write_text("synthetic-private-value",encoding="utf-8")
        with closing(sqlite3.connect(root / "graphs.sqlite")) as db,db:
            db.execute("CREATE TABLE retained_evidence(body TEXT)")
            db.execute("INSERT INTO retained_evidence VALUES('original checkpoint')")
        return root

    async def test_schema_sixteen_retains_accounts_without_inventing_threads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            current = Path(__file__).parents[1].joinpath("src/oea/storage/schema-v8.sql").read_text(encoding="utf-8")
            prior = current.split("ALTER TABLE external_accounts", 1)[0]
            with closing(sqlite3.connect(source / "oea.sqlite")) as db, db:
                db.executescript(prior)
                db.executemany("INSERT INTO metadata VALUES(?,?)", [
                    ("protocol_version", "8.0"), ("schema_revision", "16"),
                    ("schema_sha256", hashlib.sha256(prior.encode()).hexdigest())])
                db.execute("INSERT INTO external_accounts VALUES(1,'codex','Codex','Example',1)")
            report = upgrade_state(source, in_place=True, apply=True, backup_dir=root / "backup")
            self.assertEqual(report["schema_revision"], "17")
            self.assertFalse(upgrade_state(source)["changed"])
            async with Host(source) as host:
                self.assertEqual((await host.external_agents.list())["items"][0]["name"], "Example")
                count = await host.store.call(lambda db: db.execute(
                    "SELECT COUNT(*) AS n FROM provider_conversations").fetchone())
                self.assertEqual(count["n"], 0)

    async def test_old_fourteen_and_fifteen_copy_upgrade_preserves_unknown_facts(self):
        with tempfile.TemporaryDirectory(prefix="oea-shared-upgrade-") as temporary:
            root = Path(temporary)
            for revision in (14,15):
                source = self.source(root / ("source-"+str(revision)),revision)
                original = (source / "oea.sqlite").read_bytes()
                self.assertTrue(upgrade_state(source)["changed"])
                self.assertEqual((source / "oea.sqlite").read_bytes(),original)
                target = root / ("target-"+str(revision))
                upgrade_state(source,target=target,apply=True)
                self.assertEqual((source / "oea.sqlite").read_bytes(),original)
                self.assertEqual((source / "graphs.sqlite").read_bytes(),(target / "graphs.sqlite").read_bytes())
                with closing(sqlite3.connect(target / "oea.sqlite")) as db:
                    self.assertEqual(dict(db.execute("SELECT key,value FROM metadata"))["schema_revision"],"17")
                    self.assertEqual(db.execute("SELECT state,input_hash FROM runs").fetchone(),("needs_review","original-input"))
                    self.assertEqual(db.execute("SELECT state,input_hash FROM actions").fetchone(),("needs_review","original-effect"))
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM workspace_file_events").fetchone()[0],0)
                from oea.migration.workspaces import migrate_workspaces
                migrate_workspaces(target, apply=True, backup_dir=root / f"workspace-backup-{revision}")
                async with Host(target) as host:
                    settings = Workspace(sandbox="trusted").resolved()
                    paths = host.protect_workspace(WorkspacePaths.prepare(settings,"reader","run",host.root),"reader")
                    with self.assertRaises(RuntimeFault):
                        paths.resolve(str(source / "private.txt"))
                    self.assertIn(str(source.resolve()),ExecutionEnvironment(paths,settings).filesystem_policy(())["denied"])
                    retained = host.protect_workspace(WorkspacePaths.prepare(settings,"i","continued",host.root,binding={"work_dir":str(target / "workspaces/i")}),"i")
                    with self.assertRaises(RuntimeFault):
                        retained.resolve(str(source / "workspaces/i/progress.txt"))
                    with retained.open_read(str(target / "workspaces/i/progress.txt")) as stream:
                        self.assertEqual(stream.read(),b"retained private work")
                    with self.assertRaises(RuntimeFault):
                        retained.resolve(str(source / "private.txt"))

    async def test_in_place_backup_is_registered_and_not_readable(self):
        with tempfile.TemporaryDirectory(prefix="oea-backup-policy-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source",14)
            original = (source / "oea.sqlite").read_bytes()
            backup = root / "backup"
            upgrade_state(source,in_place=True,backup_dir=backup,apply=True)
            self.assertEqual((backup / "oea.sqlite").read_bytes(),original)
            async with Host(source) as host:
                settings = Workspace(sandbox="trusted").resolved()
                paths = host.protect_workspace(WorkspacePaths.prepare(settings,"reader","run",host.root),"reader")
                with self.assertRaises(RuntimeFault):
                    with paths.open_read(str(backup / "private.txt")):
                        self.fail("Backup bytes became readable")
                self.assertIn(str(backup.resolve()),ExecutionEnvironment(paths,settings).filesystem_policy(())["denied"])

    @unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"),"Native component is not configured")
    async def test_native_command_cannot_read_registered_backup(self):
        with tempfile.TemporaryDirectory(prefix="oea-native-backup-") as temporary:
            root = Path(temporary)
            source = self.source(root / "source",14)
            backup = root / "backup"
            upgrade_state(source,in_place=True,backup_dir=backup,apply=True)
            async with Host(source) as host:
                settings = Workspace().resolved()
                paths = host.protect_workspace(WorkspacePaths.prepare(settings,"reader","run",host.root),"reader")
                environment = ExecutionEnvironment(paths,settings)
                original = (backup / "private.txt").read_bytes()
                script = "from pathlib import Path;import errno,sys;\ntry: Path(sys.argv[1]).read_bytes()\nexcept OSError as error:\n assert error.errno in (errno.EACCES,errno.EPERM,errno.ENOENT),error\n print('denied')\nelse: raise AssertionError('backup became readable')"
                with patch("oea.workspace.native.executable",return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])):
                    process,_ = await environment.spawn([sys.executable,"-B","-c",script,str(backup / "private.txt")],paths.work_dir)
                    stdout,stderr,_ = await __import__("asyncio").gather(process.stdout.read(),process.stderr.read(),process.wait())
                self.assertEqual(process.returncode,0,stderr.decode(errors="replace"))
                self.assertEqual(stdout.strip(),b"denied")
                self.assertTrue((backup / "private.txt").is_file())
                self.assertEqual((backup / "private.txt").read_bytes(),original)
