"""Inherited environment snapshots and current grants remain one execution contract."""

import asyncio
import sys
import tempfile
from pathlib import Path
import unittest

from model_support import register_model

from oea import AgentDefinition, Model, ProjectWorkspace, RunSpec, Tools, Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.workspace.environment import ExecutionEnvironment
from test_host import BarrierModel


class ProjectEnvironmentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.shared = self.root / "shared"
        self.shared.mkdir()
        self.model = BarrierModel()
        self.host = await Host(self.root / "state", allow_commands=True, model_api=self.model).__aenter__()
        await self.host.projects.create("Project", project_id="p", workspace=ProjectWorkspace(
            references=(self.shared,), writable_directories=(self.shared,), network="allow", environment={"SHARED_SETTING":"present"}))
        self.session = await self.host.sessions.create("p")

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    async def active(self, workspace=None):
        definition = AgentDefinition(id="worker", name="Worker", project_id="p",
            model_ref=await register_model(self.host, Model(base_url="https://model.invalid", model="test")), tools=Tools(local=("exec_command", "write_stdin")),
            workspace=workspace or Workspace(sandbox="trusted"))
        await self.host.agents.save(definition)
        instance = await self.host.instances.create(self.session["id"], "worker")
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Inspect environment", idempotency_key="once"))
        await asyncio.wait_for(self.model.ready.wait(), 5)
        return run, definition

    async def test_inherited_grants_and_network_are_snapshotted(self):
        run, _ = await self.active()
        paths, settings = await self.host.resolve_workspace(run.id)
        self.assertEqual(settings.network, "allow")
        self.assertEqual(settings.environment, {"SHARED_SETTING":"present"})
        self.assertEqual(paths.resolve(str(self.shared / "result.txt"), write=True), self.shared / "result.txt")
        self.assertFalse(settings.inherit_project)

    async def test_agent_can_disable_inheritance_and_choose_a_narrower_policy(self):
        run, _ = await self.active(Workspace(sandbox="trusted", inherit_project=False, network="deny"))
        paths, settings = await self.host.resolve_workspace(run.id)
        self.assertEqual(settings.network, "deny")
        self.assertEqual(settings.environment, {})
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(self.shared / "result.txt"), write=True)

    async def test_project_revocation_stops_original_command_without_replaying_it(self):
        run, _ = await self.active()
        paths, settings = await self.host.resolve_workspace(run.id)
        receipt = await self.host.command_sessions.start({"run_id":run.id, "action_id":"command-revocation",
            "arguments":{"argv":[sys.executable,"-B","-c","import time; print('original',flush=True); time.sleep(30)"],
                         "yield_time_ms":250}}, ExecutionEnvironment(paths, settings))
        self.assertEqual(receipt["state"], "running")
        project = await self.host.projects.get("p")
        await self.host.projects.update("p", "Project", workspace=ProjectWorkspace(), expected_revision=project["revision"])
        saved = await self.host.command_sessions.observe(run.id, {"command_session_id":receipt["command_session_id"]})
        self.assertTrue(saved["process_stopped"])
        self.assertEqual(saved["termination"], "permission_changed")
        self.assertIn("original", saved["stdout"])
        with self.assertRaises(RuntimeFault) as failure:
            await self.host.projects.update("p", "Project", workspace=ProjectWorkspace(), expected_revision=project["revision"])
        self.assertEqual(failure.exception.code, "REVISION_CONFLICT")

    async def test_host_modes_revocation_stops_original_command(self):
        run, _ = await self.active()
        paths, settings = await self.host.resolve_workspace(run.id)
        receipt = await self.host.command_sessions.start({"run_id":run.id, "action_id":"read-scope-revocation",
            "arguments":{"argv":[sys.executable,"-B","-c","import time; print('original',flush=True); time.sleep(30)"],
                         "yield_time_ms":250}}, ExecutionEnvironment(paths, settings))
        project = await self.host.projects.get("p")
        policy = ProjectWorkspace.model_validate(project["workspace"]).model_copy(update={"read_scope":"configured", "environment_mode":"isolated"})
        await self.host.projects.update("p", "Project", workspace=policy, expected_revision=project["revision"])
        saved = await self.host.command_sessions.observe(run.id, {"command_session_id":receipt["command_session_id"]})
        self.assertTrue(saved["process_stopped"])
        self.assertEqual(saved["termination"], "permission_changed")

    async def test_project_directory_binding_is_revisioned_and_revokes_old_commands(self):
        first, second = self.root / "first-project", self.root / "second-project"
        first.mkdir()
        second.mkdir()
        current = await self.host.projects.get("p")
        bound = await self.host.projects.update("p","Project",folder=first,workspace=ProjectWorkspace(write_scope="project"),expected_revision=current["revision"])
        run, _ = await self.active()
        paths, settings = await self.host.resolve_workspace(run.id)
        self.assertEqual(paths.resolve(str(first / "allowed.txt"),write=True), first / "allowed.txt")
        receipt = await self.host.command_sessions.start({"run_id":run.id,"action_id":"project-binding","arguments":{
            "argv":[sys.executable,"-B","-c","import time; time.sleep(30)"],"yield_time_ms":0}},ExecutionEnvironment(paths,settings))
        with self.assertRaises(RuntimeFault) as stale:
            await self.host.projects.update("p","Project",folder=second,expected_revision=current["revision"])
        self.assertEqual(stale.exception.code,"REVISION_CONFLICT")
        await self.host.projects.update("p","Project",folder=second,expected_revision=bound["revision"])
        observed = await self.host.command_sessions.observe(run.id,{"command_session_id":receipt["command_session_id"]})
        self.assertTrue(observed["process_stopped"])
        self.assertEqual(observed["termination"],"permission_changed")
        retained, _ = await self.host.resolve_workspace(run.id)
        with self.assertRaises(RuntimeFault):
            retained.resolve(str(second / "must-not-expand.txt"),write=True)

    async def second_run(self, definition):
        await self.host.agents.save(definition)
        instance = await self.host.instances.create(self.session["id"], definition.id, name="Second")
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Inspect environment", idempotency_key="second"))
        for _ in range(500):
            if run.id in self.host.active:
                return run
            await asyncio.sleep(.01)
        self.fail("Second run did not initialize")

    async def test_default_second_instance_does_not_stop_first_command(self):
        run, definition = await self.active()
        paths, settings = await self.host.resolve_workspace(run.id)
        receipt = await self.host.command_sessions.start({"run_id":run.id, "action_id":"parallel-default",
            "arguments":{"argv":[sys.executable,"-B","-c","import time; time.sleep(30)"], "yield_time_ms":0}}, ExecutionEnvironment(paths, settings))
        await self.second_run(definition.model_copy(update={"id":"second"}))
        saved = await self.host.command_sessions.observe(run.id, {"command_session_id":receipt["command_session_id"]})
        self.assertFalse(saved["process_stopped"])
        self.assertEqual(saved["state"], "running")
        self.assertEqual(self.host.private_workspace_roots, {})

    async def test_external_private_bindings_are_denied_across_instances(self):
        run, definition = await self.active(Workspace(sandbox="trusted", work=self.root / "first-base"))
        paths, settings = await self.host.resolve_workspace(run.id)
        receipt = await self.host.command_sessions.start({"run_id":run.id, "action_id":"new-private-boundary",
            "arguments":{"argv":[sys.executable,"-B","-c","import time; time.sleep(30)"], "yield_time_ms":0}}, ExecutionEnvironment(paths, settings))
        second = await self.second_run(definition.model_copy(update={"id":"second", "workspace":Workspace(sandbox="trusted", work=self.root / "second-base")}))
        first_paths, first_settings = await self.host.resolve_workspace(run.id)
        second_paths, second_settings = await self.host.resolve_workspace(second.id)
        for own, other, policy in ((first_paths, second_paths, first_settings), (second_paths, first_paths, second_settings)):
            with self.assertRaises(RuntimeFault):
                own.resolve(str(other.work_dir / "private.txt"))
            native = ExecutionEnvironment(own, policy).filesystem_policy(())
            self.assertNotIn(str(other.work_dir), str(own.as_dict()))
            self.assertIn(str(other.work_dir), native["denied"])
            self.assertIn(str(own.work_dir), native["readwrite"])
        saved = await self.host.command_sessions.observe(run.id, {"command_session_id":receipt["command_session_id"]})
        self.assertTrue(saved["process_stopped"])
        self.assertEqual(saved["termination"], "permission_changed")
