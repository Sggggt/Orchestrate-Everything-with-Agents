"""Registration deletion withdraws grants while retaining original evidence."""

import asyncio
import os
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest

from model_support import register_model

from oea import AgentDefinition, Completion, MCPServer, Model, RunSpec, SkillSource
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.storage.persistence import one, rows


class ModelFixture:
    async def complete(self, model, messages, **options):
        return Completion(text="Complete", usage={"prompt_tokens": 20, "completion_tokens": 2})


class RegistrationRemovalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-remove-")
        self.root = Path(self.temporary.name)
        self.host = await Host(self.root / "state", model_api=ModelFixture()).__aenter__()
        for project in ("p", "q"):
            await self.host.projects.create(project, project_id=project)
        self.session = await self.host.sessions.create("p")
        self.definition = AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=await register_model(self.host, Model(base_url="https://model.invalid/v1", model="fixture")))
        await self.host.agents.save(self.definition)

    async def asyncTearDown(self):
        await self.host.aclose()
        self.temporary.cleanup()

    async def test_agent_removal_hides_registration_and_preserves_completed_history_after_restart(self):
        instance = await self.host.instances.create(self.session["id"], "worker")
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Inspect", idempotency_key="work"))
        await self.host.runs.result(run.id, timeout=5)
        directory = self.host.root / "workspaces" / instance["id"]
        archived = self.host.root / "archive" / "workspaces" / instance["id"]
        self.assertTrue(directory.is_dir())
        with self.assertRaises(RuntimeFault) as active:
            await self.host.agents.remove("worker", "p", 1)
        self.assertEqual(active.exception.code, "AGENT_NOT_ARCHIVED")
        await self.host.agents.set_archived("worker", "p", 1, True)
        self.assertTrue(archived.is_dir())
        receipt = await self.host.registry.call("agents.remove", {"agent_id": "worker", "project_id": "p", "expected_revision": 2})
        self.assertFalse(directory.exists() or archived.exists())
        self.assertTrue(receipt["removed"])
        self.assertEqual((await self.host.agents.list("p"))["items"], [])
        self.assertNotIn("worker", self.host.definitions)
        self.assertEqual((await self.host.runs.result(run.id)).text, "Complete")
        again = await self.host.agents.remove("worker", "p", 2)
        self.assertTrue(again["reused"])
        with self.assertRaises(RuntimeFault) as denied:
            await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="New work", idempotency_key="new"))
        self.assertEqual(denied.exception.code, "INSTANCE_REMOVED")
        with self.assertRaises(RuntimeFault) as resurrect:
            await self.host.agents.save(self.definition, expected_revision=3)
        self.assertEqual(resurrect.exception.code, "AGENT_REMOVED")
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=ModelFixture()).__aenter__()
        self.assertNotIn("worker", self.host.definitions)
        self.assertEqual((await self.host.agents.list("p"))["items"], [])
        self.assertTrue((await self.host.agents.list("p", include_removed=True))["items"][0]["definition"]["removed"])
        self.assertEqual((await self.host.runs.result(run.id)).text, "Complete")
        self.assertEqual((await self.host.instances.list(self.session["id"]))["items"], [])

    async def test_overlapping_archives_restore_only_after_both_owners_return(self):
        session = self.session["id"]
        instance = await self.host.instances.create(session, "worker")
        directory = self.host.root / "workspaces" / instance["id"]
        archived = self.host.root / "archive" / "workspaces" / instance["id"]
        directory.mkdir(parents=True)
        (directory / "note").write_text("retained")
        await self.host.sessions.set_archived(session, "p", True)
        await self.host.agents.set_archived("worker", "p", 1, True)
        self.assertFalse(directory.exists())
        self.assertTrue(archived.is_dir())
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=ModelFixture()).__aenter__()
        await self.host.sessions.set_archived(session, "p", False)
        self.assertFalse(directory.exists())
        self.assertEqual((await self.host.instances.list(session))["items"], [])
        self.assertEqual((await self.host.agents.list("p", archived=True))["items"][0]["revision"], 2)
        await self.host.agents.set_archived("worker", "p", 2, False)
        self.assertEqual((directory / "note").read_text(), "retained")
        await self.host.agents.set_archived("worker", "p", 3, True)
        await self.host.sessions.set_archived(session, "p", True)
        await self.host.agents.set_archived("worker", "p", 4, False)
        self.assertFalse(directory.exists())
        self.assertTrue(archived.exists())
        await self.host.registry.call("sessions.delete", {"session_id": session, "project_id": "p"})
        self.assertFalse(archived.exists())
        self.assertTrue((await self.host.sessions.delete(session, "p"))["reused"])
        self.assertEqual((await self.host.sessions.list("p"))["items"], [])
        with self.assertRaises(RuntimeFault):
            await self.host.sessions.set_archived(session, "p", False)

    async def test_failed_move_rolls_back_and_preserves_both_copies(self):
        session = self.session["id"]
        instance = await self.host.instances.create(session, "worker")
        directory = self.host.root / "workspaces" / instance["id"]
        archived = self.host.root / "archive" / "workspaces" / instance["id"]
        for path in (directory, archived):
            path.mkdir(parents=True)
        with self.assertRaises(RuntimeFault) as conflict:
            await self.host.sessions.set_archived(session, "p", True)
        self.assertEqual(conflict.exception.code, "WORKSPACE_CONFLICT")
        self.assertFalse((await self.host.sessions.get(session))["archived"])
        self.assertTrue(directory.is_dir() and archived.is_dir())
        for project in ("p", "q"):
            with self.assertRaises(RuntimeFault):
                await self.host.sessions.delete(session, project)
        self.assertTrue(directory.is_dir() and archived.is_dir())

    async def test_project_purges_only_owned_managed_directories_after_commit(self):
        session = self.session["id"]
        owned = await self.host.instances.create(session, "worker")
        other = await self.host.sessions.create("p")
        second = await self.host.instances.create(other["id"], "worker")
        base = self.host.root / "workspaces"
        untouched = base / "unrelated"
        for identity in (owned["id"], second["id"], untouched.name):
            (base / identity).mkdir(parents=True)
        await self.host.sessions.set_archived(session, "p", True)
        archive = self.host.root / "archive" / "workspaces" / owned["id"]
        self.assertTrue(archive.is_dir())
        with patch("oea.workspace.lifecycle.shutil.rmtree", side_effect=PermissionError()):
            with self.assertRaises(RuntimeFault) as pending:
                await self.host.projects.delete("p", "p", "cleanup")
        self.assertEqual(pending.exception.code, "WORKSPACE_CLEANUP_PENDING")
        self.assertTrue(archive.is_dir() and (base / second["id"]).is_dir())
        await self.host.aclose()
        self.host = await Host(self.root / "state", model_api=ModelFixture()).__aenter__()
        self.assertTrue((await self.host.projects.delete("p", "p", "cleanup"))["deleted"])
        self.assertFalse(archive.exists() or (base / second["id"]).exists())
        self.assertTrue(untouched.exists())

    async def test_interrupted_archive_reverses_earlier_renames(self):
        session = self.session["id"]
        workspaces = []
        for name in ("first", "second"):
            instance = await self.host.instances.create(session, "worker", name=name)
            directory = self.host.root / "workspaces" / instance["id"]
            directory.mkdir(parents=True)
            workspaces.append(directory)
        rename = Path.rename
        def move(source, target):
            if source == workspaces[1]:
                raise PermissionError()
            return rename(source, target)
        with patch.object(Path, "rename", move):
            with self.assertRaises(RuntimeFault) as busy:
                await self.host.sessions.set_archived(session, "p", True)
        self.assertEqual(busy.exception.code, "WORKSPACE_BUSY")
        self.assertFalse((await self.host.sessions.get(session))["archived"])
        self.assertTrue(all(path.is_dir() for path in workspaces))
        await self.host.sessions.set_archived(session, "p", True)
        self.assertFalse(any(path.exists() for path in workspaces))

    async def test_disabled_agent_restores_disabled_and_preserves_extra_write_directory(self):
        from oea import Workspace
        directory = self.root / "external"
        directory.mkdir()
        definition = self.definition.model_copy(update={"workspace": Workspace(writable_directories=(directory,))})
        await self.host.agents.save(definition, expected_revision=1)
        instance = await self.host.instances.create(self.session["id"], "worker")
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Inspect", idempotency_key="external"))
        await self.host.runs.result(run.id, timeout=5)
        note = directory / "note"
        note.write_text("keep")
        await self.host.agents.save(definition.model_copy(update={"enabled": False}), expected_revision=2)
        await self.host.agents.set_archived("worker", "p", 3, True)
        self.assertEqual(len((await self.host.agents.list("p", archived=True))["items"]), 1)
        restored = await self.host.agents.set_archived("worker", "p", 4, False)
        self.assertFalse(restored["enabled"])
        await self.host.instances.remove(instance["id"], "p")
        await self.host.projects.delete("p", "p", "external")
        self.assertEqual(note.read_text(), "keep")

    async def test_managed_ancestor_link_cannot_redirect_cleanup(self):
        instance = await self.host.instances.create(self.session["id"], "worker")
        outside = self.root / "outside"
        target = outside / instance["id"]
        target.mkdir(parents=True)
        link = self.host.root / "workspaces"
        link.mkdir(exist_ok=True)
        link.rmdir()
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            # Windows can restrict creation of symbolic links. Exercise a real junction.
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        try:
            with self.assertRaises(RuntimeFault) as failure:
                await self.host.instances.remove(instance["id"], "p")
            self.assertEqual(failure.exception.code, "WORKSPACE_CLEANUP_PENDING")
            self.assertTrue(target.is_dir())
        finally:
            if link.is_junction():
                link.rmdir()
            else:
                link.unlink()
        await self.host.instances.remove(instance["id"], "p")
        self.assertTrue(target.is_dir())

    async def test_wrong_project_or_revision_does_not_remove_agent(self):
        for project, revision, code in (("q", 1, "PERMISSION_DENIED"), ("p", 0, "REVISION_CONFLICT")):
            with self.assertRaises(RuntimeFault) as rejected:
                await self.host.agents.remove("worker", project, revision)
            self.assertEqual(rejected.exception.code, code)
        self.assertFalse((await self.host.agents.get("worker"))["definition"]["removed"])
        self.assertEqual((await self.host.agents.get("worker"))["revision"], 1)

    async def test_waiting_work_blocks_agent_deletion_until_actual_cancellation(self):
        class WaitingModel:
            async def complete(self, model, messages, **options):
                return Completion(tool_calls=({"id": "wait", "type": "function", "function": {"name": "wait_for_input", "arguments": '{"mode":"agent","recipient_consumer_id":"test-controller","prompt":"Continue"}'}},),
                                  finish_reason="tool_calls", usage={"prompt_tokens": 20, "completion_tokens": 3})
        self.host.model_api = WaitingModel()
        instance = await self.host.instances.create(self.session["id"], "worker")
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"], input="Wait", idempotency_key="waiting"))
        async with asyncio.timeout(5):
            while True:
                changed = self.host.run_signal(run.id)
                if (await self.host.runs.get(run.id))["state"] == "waiting":
                    break
                await changed.wait()
        with self.assertRaises(RuntimeFault) as busy:
            await self.host.agents.remove("worker", "p", 1)
        self.assertEqual(busy.exception.code, "AGENT_IN_USE")
        self.assertEqual(busy.exception.details["id"], run.id)
        await self.host.runs.cancel(run.id)
        async with asyncio.timeout(5):
            while (await self.host.runs.get(run.id))["state"] != "cancelled":
                await self.host.run_signal(run.id).wait()
        await self.host.agents.set_archived("worker", "p", 1, True)
        self.assertTrue((await self.host.agents.remove("worker", "p", 2))["removed"])

    async def test_missing_skill_source_can_be_removed_and_original_body_is_retained(self):
        source = self.root / "skill"
        source.mkdir()
        (source / "SKILL.md").write_text("Read the evidence.", encoding="utf-8")
        await self.host.skills.register(SkillSource(id="guide", project_id="p", path=source))
        (source / "SKILL.md").unlink()
        source.rmdir()
        removed = await self.host.registry.call("skills.remove", {"skill_id": "guide", "project_id": "p", "expected_revision": 1})
        self.assertTrue(removed["removed"])
        self.assertEqual([row for row in (await self.host.skills.list("p"))["items"] if row["definition"]["project_id"] == "p"], [])
        self.assertNotIn("guide", self.host.skills.definitions)
        self.assertEqual((await self.host.skills.body("guide", 1))["body"], "Read the evidence.")
        again = await self.host.skills.remove("guide", "p", 1)
        self.assertTrue(again["reused"])
        self.assertEqual(again["revision"], 2)
        self.assertEqual(await self.host.store.call(lambda db: one(db, "SELECT COUNT(*) AS n FROM events WHERE kind='skill.removed'")["n"]), 1)

    async def test_mcp_removal_does_not_start_missing_service_and_replays_original_revision(self):
        await self.host.mcp.save(MCPServer(id="service", command=("not-installed-program",), source_directory=self.root / "missing-source"))
        removed = await self.host.registry.call("mcp.remove", {"server_id": "service", "expected_revision": 1})
        self.assertTrue(removed["definition"]["removed"])
        self.assertEqual((await self.host.mcp.list())["items"], [])
        self.assertEqual(self.host.mcp.connections, {})
        self.assertEqual(await self.host.mcp.remove("service", 1), removed)
        self.assertEqual((await self.host.mcp.list(include_removed=True))["items"][0]["revision"], 2)
        events = await self.host.store.call(lambda db: rows(db, "SELECT data_json FROM events WHERE kind='mcp.saved' ORDER BY position"))
        self.assertIn('"removed":true', events[-1]["data_json"])

    async def test_removed_metadata_cannot_be_written_through_save(self):
        with self.assertRaises(RuntimeFault):
            await self.host.agents.save(self.definition.model_copy(update={"removed": True, "enabled": False}))
        self.assertEqual((await self.host.agents.get("worker"))["revision"], 1)
