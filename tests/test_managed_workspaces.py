"""Private directories belong to instances and follow their lifecycle."""

import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError

from model_support import register_model
from oea import AgentDefinition, Model, ProjectWorkspace, RunSpec, Workspace
from oea.contracts.errors import RuntimeFault
from oea.migration.workspaces import migrate_workspaces
from oea.runtime.host import Host
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths
from test_entrypoints import TextModel


class ManagedWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.root / "state"
        async with Host(self.state, model_api=TextModel()) as host:
            await host.projects.create("Project", project_id="p")
            ref = await register_model(host, Model(base_url="https://example.invalid", model="fixture"))
            await host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=ref))
            self.session = (await host.sessions.create("p"))["id"]
            self.used, self.unused = [(await host.instances.create(self.session, "worker", name=name))["id"]
                                      for name in ("first", "second")]
            self.directory = self.state / "workspaces" / self.used
            self.assertFalse(self.directory.exists())
            await self.run_task(host)
            self.assertTrue(self.directory.is_dir())
            self.assertFalse((self.state / "workspaces" / self.unused).exists())

    async def run_task(self, host):
        run = await host.runs.submit(RunSpec(instance_id=self.used, input="Check", idempotency_key=uuid4().hex))
        self.assertEqual((await host.runs.result(run.id, timeout=10)).text, "Done")

    def external(self):
        old = self.root / "legacy" / self.used
        old.parent.mkdir()
        self.directory.rename(old)
        with sqlite3.connect(self.state / "oea.sqlite") as db:
            db.execute("UPDATE projects SET workspace_json=json_set(workspace_json,'$.work',?)", (str(old.parent),))
            db.execute("UPDATE agent_definitions SET config_json=json_set(config_json,'$.workspace.work',?)",
                       (str(old.parent),))
            db.execute("UPDATE instances SET workspace_json=replace(workspace_json,?,?) WHERE id=?",
                       (json.dumps(str(self.directory))[1:-1], json.dumps(str(old))[1:-1], self.used))
        db.close()
        return old

    async def test_copy_archive_restore_remove_preserves_original_and_unused_instance(self):
        old = self.external()
        (old / "note").write_text("retained")
        with sqlite3.connect(self.state / "oea.sqlite") as db:
            db.execute("UPDATE sessions SET archived=1")
        db.close()
        backup = self.root / "backup"
        with self.assertRaisesRegex(RuntimeFault, "migrate-workspaces"):
            async with Host(self.state):
                self.fail("An external work root still requires migration")
        report = migrate_workspaces(self.state)
        self.assertEqual((report["instances"], report["copied"], report["archived"]), (1, 1, 1))
        self.assertFalse((self.state / "archive").exists())
        migrate_workspaces(self.state, backup_dir=backup, apply=True)
        self.assertTrue((backup / "oea.sqlite").is_file())
        self.assertFalse(migrate_workspaces(self.state)["changed"])
        self.assertEqual((self.state / "archive/workspaces" / self.used / "note").read_text(), "retained")
        async with Host(self.state, model_api=TextModel()) as host:
            self.assertNotIn("work", (await host.projects.get("p"))["workspace"])
            await host.sessions.set_archived(self.session, "p", False)
            self.assertEqual((self.directory / "note").read_text(), "retained")
            self.assertFalse((self.state / "workspaces" / self.unused).exists())
            await self.run_task(host)
            revision = (await host.agents.get("worker"))["revision"]
            await host.agents.set_archived("worker", "p", revision, True)
            await host.agents.remove("worker", "p", revision + 1)
        self.assertFalse(self.directory.exists())
        self.assertFalse((self.state / "archive/workspaces" / self.used).exists())
        self.assertEqual((old / "note").read_text(), "retained")
        self.assertFalse(migrate_workspaces(self.state)["changed"])

    async def test_missing_parent_is_not_recreated_and_later_runs_repair_only_private_files(self):
        old = self.external()
        shutil.rmtree(old.parent)
        report = migrate_workspaces(self.state, backup_dir=self.root / "backup", apply=True)
        self.assertEqual(report["rebuilt"], 1)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertFalse(old.parent.exists())
        self.directory.rmdir()
        async with Host(self.state, model_api=TextModel()) as host:
            await self.run_task(host)
            self.assertTrue(self.directory.is_dir())
            self.assertFalse(old.parent.exists())
            self.assertFalse(host.private_workspace_roots)

    async def test_conflicting_target_is_never_overwritten(self):
        old = self.external()
        self.directory.mkdir()
        (self.directory / "note").write_text("other")
        with self.assertRaisesRegex(RuntimeFault, "differ"):
            migrate_workspaces(self.state, backup_dir=self.root / "backup", apply=True)
        self.assertTrue(old.exists())
        self.assertEqual((self.directory / "note").read_text(), "other")

    async def test_user_configuration_cannot_override_private_root(self):
        for model in (Workspace, ProjectWorkspace):
            self.assertNotIn("work", model.model_json_schema()["properties"])
            with self.assertRaises(ValidationError):
                model(work=self.root / "outside")
        async with Host(self.state):
            with self.assertRaises(RuntimeFault):
                migrate_workspaces(self.state, backup_dir=self.root / "backup", apply=True)
        self.assertFalse((self.root / "backup").exists())

    @unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Native component required")
    async def test_workspace_removed_between_native_commands(self):
        self.enterContext(patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])))
        settings = Workspace().resolved()
        paths = WorkspacePaths.prepare(settings, self.used, "next", self.state)
        env = ExecutionEnvironment(paths, settings)
        for _ in range(2):
            process, _tree = await env.spawn([sys.executable, "-B", "-c",
                "from pathlib import Path;import os;print(Path(os.environ['OEA_OUTPUT_DIR']).is_dir())"],
                paths.work_dir)
            out = await process.stdout.read()
            self.assertEqual(await process.wait(), 0)
            self.assertEqual(out.strip(), b"True")
            shutil.rmtree(self.directory)
