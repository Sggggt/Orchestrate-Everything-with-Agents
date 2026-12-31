"""Real managed actions retain scoped baselines, conflict drafts and truthful writers."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from oea.workspace.environment import ExecutionEnvironment

from model_support import register_model
from oea import AgentDefinition, Communication, Model, ProjectWorkspace, RunSpec, Tools, Workspace, WorkflowBuilder
from oea.runtime.host import Host
from oea.storage.persistence import one, rows
from test_host import BarrierModel


READBACK_BARRIER = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from oea.workspace import patches, worker

original = patches.digest_file

def pause_before_readback(paths, path):
    signal = Path(path).with_suffix(".ready")
    signal.touch(exist_ok=False)
    deadline = time.monotonic() + 15
    while signal.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("No external writer")
        time.sleep(.01)
    return original(paths, path)

patches.digest_file = pause_before_readback
worker.main()
"""


class SharedFileTests(unittest.IsolatedAsyncioTestCase):
    sandbox = "trusted"
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-shared-files-")
        self.root = Path(self.temporary.name)
        self.business = self.root / "business"
        self.business.mkdir()
        self.path = self.business / "program.py"
        self.path.write_bytes(b"value = 'base'\n")
        self.model = BarrierModel()
        self.host = await Host(self.root / "state",model_api=self.model,allow_commands=True).__aenter__()
        await self.host.projects.create("Example",project_id="p",folder=self.business,
            workspace=ProjectWorkspace(writable_directories=(self.business,)))
        self.session = await self.host.sessions.create("p")
        self.reference = await register_model(self.host,Model(base_url="https://model.invalid",model="fixture"))
        self.count = 0

    async def asyncTearDown(self):
        self.model.release.set()
        await self.host.aclose()
        self.temporary.cleanup()

    async def active(self, name, *, writable=True, enabled=True, tools=None):
        workspace = Workspace(sandbox=self.sandbox,read_scope="configured",environment_mode="isolated",shared_changes=enabled)
        if not writable:
            workspace = Workspace(sandbox=self.sandbox,inherit_project=False,project=self.business,read_scope="configured",environment_mode="isolated",shared_changes=enabled)
        await self.host.agents.save(AgentDefinition(id=name,name=name,project_id="p",model_ref=self.reference,
            workspace=workspace,tools=Tools(local=tools if tools is not None else ("edit_file","apply_patch","exec_command","write_stdin","view_image")),
            communication=Communication(departments=("one","two"))))
        instance = await self.host.instances.create(self.session["id"],name)
        previous_calls = self.model.calls
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"],input="Inspect the shared program",idempotency_key="start"))
        for _ in range(500):
            if run.id in self.host.active and self.model.calls > previous_calls:
                return run
            await asyncio.sleep(.01)
        self.fail("Run did not initialize")

    async def invoke(self, run, operation, **args):
        self.count += 1
        return await self.host.tools.invoke(run.id,"edit_file",{"operation":operation,**args},"edit-"+str(self.count))

    async def test_read_only_read_records_baseline_without_target_write_or_backup(self):
        run = await self.active("one",writable=False)
        result = await self.invoke(run,"read",path=str(self.path))
        self.assertEqual(result["text"],"value = 'base'\n")
        record = await self.host.store.call(lambda db:one(db,"SELECT * FROM workspace_file_reads"))
        self.assertEqual(json.loads(record["baseline_json"])["sha256"],result["baseline"]["sha256"])
        self.assertFalse(self.host.file_changes.root.exists())
        opened = await self.invoke(run,"open",path=str(self.path))
        denied = await self.invoke(run,"write",draft_id=opened["draft_id"],content="new\n")
        self.assertEqual(denied["error"]["code"],"PERMISSION_DENIED")

    async def test_managed_patch_has_true_owner_and_stale_reader_keeps_conflict_draft(self):
        first, second = await self.active("one"), await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        result = await self.host.tools.invoke(first.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'first'"}]},"first-change")
        self.assertIn("file_event_id",result)
        facts = await self.host.file_changes.inspect(second.id)
        self.assertEqual(facts["items"][0]["writer"]["agent_id"],"one")
        event = await self.host.store.call(lambda db:one(db,"SELECT * FROM workspace_file_events"))
        self.assertEqual((event["run_id"],event["instance_id"]),(first.id,self.host.active[first.id].instance["id"]))
        conflict = await self.host.tools.invoke(second.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'second'"}]},"stale-change")
        self.assertEqual(conflict["error"]["code"],"FILE_BASELINE_CHANGED")
        self.assertEqual(self.path.read_text(),"value = 'first'\n")
        draft = await self.host.store.call(lambda db:one(db,"SELECT * FROM workspace_file_drafts WHERE id=?",(conflict["draft_id"],)))
        self.assertEqual(draft["status"],"conflicted")
        facts = await self.host.file_changes.inspect(second.id)
        self.assertEqual(facts["items"][0]["writer"]["agent_id"],"one")

    async def test_two_draft_commits_share_the_owned_receipt_boundary(self):
        first, second = await self.active("one"), await self.active("two")
        a = await self.invoke(first,"open",path=str(self.path))
        b = await self.invoke(second,"open",path=str(self.path))
        await self.invoke(first,"write",draft_id=a["draft_id"],hunks=[{"old_text":"'base'","new_text":"'first'"}])
        await self.invoke(second,"write",draft_id=b["draft_id"],hunks=[{"old_text":"'base'","new_text":"'second'"}])
        written, release = asyncio.Event(), asyncio.Event()
        finish = self.host.file_changes.finish
        async def pause(request,result):
            if request["run_id"] == first.id:
                written.set()
                await release.wait()
            return await finish(request,result)
        with patch.object(self.host.file_changes,"finish",pause):
            commit_a = asyncio.create_task(self.invoke(first,"commit",draft_id=a["draft_id"]))
            await asyncio.wait_for(written.wait(),5)
            commit_b = asyncio.create_task(self.invoke(second,"commit",draft_id=b["draft_id"]))
            check = asyncio.create_task(self.host.file_changes.inspect(second.id))
            await asyncio.sleep(.05)
            self.assertFalse(commit_b.done())
            release.set()
            result_a,result_b,facts = await asyncio.gather(commit_a,commit_b,check)
        self.assertEqual(result_a["status"],"committed")
        self.assertEqual(result_b["error"]["code"],"FILE_BASELINE_CHANGED")
        self.assertEqual(facts["items"][0]["writer"]["attribution"],"managed")
        events = await self.host.store.call(lambda db:rows(db,"SELECT * FROM workspace_file_events"))
        self.assertEqual(len(events),1)
        receipt = await self.host.store.call(lambda db:one(db,"SELECT state FROM actions WHERE id=?",(events[0]["action_id"],)))
        self.assertEqual(receipt["state"],"completed")

    async def test_shell_same_length_change_preserving_mtime_has_unknown_writer(self):
        first, second = await self.active("one"), await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        script = "import os;from pathlib import Path;p=Path(__import__('sys').argv[1]);s=p.stat();p.write_bytes(b\"value = 'else'\\n\");os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))"
        result = await self.host.tools.invoke(first.id,"exec_command",{"argv":[sys.executable,"-B","-c",script,str(self.path)],"yield_time_ms":10000},"shell-change")
        self.assertEqual(result["exit_code"],0)
        facts = await self.host.file_changes.inspect(second.id)
        self.assertTrue(facts["items"][0]["content_changed"])
        self.assertEqual(facts["items"][0]["writer"],{"attribution":"unknown"})
        again = await self.host.file_changes.inspect(second.id)
        self.assertEqual(facts,again)

    async def test_undo_is_new_conditional_action_and_does_not_restore_over_other_edits(self):
        run = await self.active("one")
        first = await self.host.tools.invoke(run.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'first'"}]},"change")
        undo = await self.invoke(run,"undo",event_id=first["file_event_id"])
        self.assertEqual(undo["reversed_event_id"],first["file_event_id"])
        self.assertEqual(self.path.read_text(),"value = 'base'\n")
        self.path.write_bytes(b"other work\n")
        denied = await self.invoke(run,"undo",event_id=first["file_event_id"])
        self.assertEqual(denied["error"]["code"],"FILE_BASELINE_CHANGED")
        self.assertEqual(self.path.read_bytes(),b"other work\n")

    async def test_no_observation_objects_and_disabled_tracking_do_no_probe_work(self):
        run = await self.active("one",enabled=False)
        with patch.object(self.host.store,"call",side_effect=AssertionError("No file-observation database read expected")):
            self.assertEqual(await self.host.file_changes.messages(run.id),[])

    async def test_private_drafts_and_disabled_observation_are_still_editable(self):
        run = await self.active("one",enabled=False)
        path = self.host.active[run.id].paths.work_dir / "hello.py"
        opened = await self.invoke(run,"open",path=str(path))
        await self.invoke(run,"write",draft_id=opened["draft_id"],content="print('你好')\n")
        result = await self.invoke(run,"commit",draft_id=opened["draft_id"])
        self.assertEqual(result["status"],"committed")
        self.assertEqual(path.read_text(encoding="utf-8"),"print('你好')\n")
        self.assertEqual((await self.invoke(run,"read",path=str(path)))["text"],"print('你好')\n")
        self.assertEqual(await self.host.store.call(lambda db:rows(db,"SELECT * FROM workspace_file_reads")),[])

    async def test_invisible_writer_has_no_event_handle_and_event_get_is_denied(self):
        first = await self.active("one")
        self.session = await self.host.sessions.create("p")
        second = await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        result = await self.host.tools.invoke(first.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'first'"}]},"hidden-change")
        facts = await self.host.file_changes.inspect(second.id)
        self.assertEqual(facts["items"][0]["writer"],{"attribution":"not_visible","reason":"outside_current_collaboration"})
        self.assertNotIn("event_id",facts["items"][0])
        denied = await self.invoke(second,"event",event_id=result["file_event_id"])
        self.assertEqual(denied["error"]["code"],"PERMISSION_DENIED")

    async def test_discarded_private_draft_copies_are_collected_by_reference(self):
        run = await self.active("one")
        opened = await self.invoke(run,"open",path=str(self.path))
        await self.invoke(run,"write",draft_id=opened["draft_id"],content="more\n")
        await self.invoke(run,"discard",draft_id=opened["draft_id"])
        # The baseline remains active until its existing context is checkpointed.
        await self.invoke(run,"read",path=str(self.path))
        async with asyncio.timeout(5):
            while self.host.file_changes.garbage:
                task = self.host.file_changes.gc_task
                if task is not None and not task.done():
                    await task
                else:
                    await asyncio.sleep(.01)
        self.assertEqual(list(self.host.file_changes.root.iterdir()),[])

    async def test_checkpoint_sleeps_archived_reads_but_preserves_unresolved_and_drafts(self):
        run = await self.active("one")
        await self.invoke(run,"read",path=str(self.path))
        instance = self.host.active[run.id].instance
        record = await self.host.store.call(lambda db:one(db,"SELECT * FROM workspace_file_reads"))
        def checkpoint(db):
            # A source action is ordinary immutable history, not a new watch list.
            db.execute("INSERT INTO conversation(id,instance_id,run_id,role,action_id,created_at) VALUES('file-read-history',?,?, 'tool',?,1)",(instance["id"],run.id,record["action_id"]))
            return self.host.file_changes.checkpoint(db,instance["id"],10**9,"Continue another part of the task",0)
        state = await self.host.store.call(checkpoint,transaction=True)
        self.host.file_changes.checkpoint_committed(instance["id"],state)
        self.assertFalse(state["active"])
        with patch.object(self.host.store,"call",side_effect=AssertionError("Dormant history must not be scanned")):
            self.assertEqual(await self.host.file_changes.messages(run.id),[])
        await self.invoke(run,"read",path=str(self.path))
        self.assertIn(instance["id"],self.host.file_changes.tracked)

    async def test_thousand_dormant_reads_do_not_expand_metadata_or_hash_work(self):
        run = await self.active("one")
        await self.invoke(run,"read",path=str(self.path))
        def history(db):
            record = one(db,"SELECT * FROM workspace_file_reads")
            for number in range(1000):
                path = str(self.business / ("historical-"+str(number)+".txt"))
                db.execute("INSERT INTO workspace_file_reads VALUES(?,?,?,?,?,?,?,?,?,?,NULL,0)",
                    (record["instance_id"],os.path.normcase(path),record["project_id"],record["scope_key"],path,run.id,record["action_id"],record["baseline_json"],record["current_json"],None))
        await self.host.store.call(history,transaction=True)
        from oea.workspace.file_io import authorized_metadata
        with patch("oea.workspace.file_io.authorized_metadata",wraps=authorized_metadata) as inspect_metadata, patch.object(ExecutionEnvironment,"observe_files",side_effect=AssertionError("Metadata-only checks must not start a native worker")), patch.object(self.host.file_changes,"snapshot",side_effect=AssertionError("Unchanged active file must not be hashed")):
            value = await self.host.file_changes.inspect(run.id)
        self.assertEqual(value["items"],[])
        self.assertEqual(inspect_metadata.call_count,1)
        self.assertEqual(len(await self.host.store.call(lambda db:self.host.file_changes.records(db,self.host.active[run.id].instance["id"]))),1)

    async def test_current_observations_are_persisted_and_stable_across_two_model_requests(self):
        run = await self.active("one")
        instance = self.host.active[run.id].instance
        await self.invoke(run,"read",path=str(self.path))
        self.model.release.set()
        await self.host.runs.result(run.id,timeout=10)
        self.path.write_bytes(b"external revision\n")
        observations = []
        for number in (2,3):
            self.model.release = asyncio.Event()
            before = self.model.calls
            next_run = await self.host.runs.submit(RunSpec(instance_id=instance["id"],input="Continue with the current shared file",idempotency_key="next-"+str(number)))
            async with asyncio.timeout(10):
                while self.model.calls == before:
                    await asyncio.sleep(.01)
            action = await self.host.store.call(lambda db:one(db,"SELECT input_json FROM actions WHERE run_id=? AND name='model.complete'",(next_run.id,)))
            projection = json.loads(action["input_json"])["projection"]
            current = projection["runtime_facts"]["model_observations"]
            self.assertTrue(any("Current shared-file observations" in message.get("content","") for message in current))
            observations.append(current)
            self.model.release.set()
            await self.host.runs.result(next_run.id,timeout=10)
        self.assertEqual(observations[0],observations[1])

    async def test_cross_workflow_node_event_details_are_rejected(self):
        await self.active("one")
        await self.active("two")
        builder = (WorkflowBuilder().node("start","start")
            .node("left","agent",agent_id="one",task="Inspect shared source")
            .node("right","agent",agent_id="two",task="Inspect shared source")
            .node("end","end",outputs={}).connect("start","left").connect("start","right").connect("left","end").connect("right","end"))
        definition = await self.host.workflows.create("p","Node scopes",builder.build())
        await self.host.registry.call("workflows.run",{"workflow_id":definition["id"],"inputs":{},"idempotency_key":"nodes","project_id":"p"},consumer_id="file-test",user_initiated=True)
        async with asyncio.timeout(15):
            while len([context for context in self.host.active.values() if context.scope.source == "workflow"]) < 2:
                await asyncio.sleep(.01)
        contexts = {context.instance["workflow_node_id"]:context for context in self.host.active.values() if context.scope.source == "workflow"}
        left,right = contexts["left"],contexts["right"]
        await self.host.tools.invoke(left.run["id"],"edit_file",{"operation":"read","path":str(self.path)},"node-read")
        changed = await self.host.tools.invoke(right.run["id"],"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'node'"}]},"node-write")
        denied = await self.host.tools.invoke(left.run["id"],"edit_file",{"operation":"event","event_id":changed["file_event_id"]},"node-event")
        self.assertEqual(denied["error"]["code"],"NOT_FOUND")
        facts = await self.host.file_changes.inspect(left.run["id"])
        self.assertEqual(facts["items"][0]["writer"],{"attribution":"unknown"})

    async def test_ungranted_partner_event_details_are_rejected_in_same_session(self):
        first,second = await self.active("one"),await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        definition = self.host.definitions["two"].model_copy(update={"communication":Communication()})
        await self.host.agents.save(definition,expected_revision=1)
        changed = await self.host.tools.invoke(first.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'next'"}]},"ungranted-event")
        facts = await self.host.file_changes.inspect(second.id)
        self.assertNotIn("event_id",facts["items"][0])
        denied = await self.invoke(second,"event",event_id=changed["file_event_id"])
        self.assertEqual(denied["error"]["code"],"PERMISSION_DENIED")

    async def test_pending_draft_reference_survives_other_owner_gc_and_then_auto_collects(self):
        first,second = await self.active("one"),await self.active("two")
        a = await self.invoke(first,"open",path=str(self.path))
        staged,release = asyncio.Event(),asyncio.Event()
        provider = self.host.tools.providers["edit_file"]
        invoke = provider.invoke
        async def pause(request):
            result = await invoke(request)
            if request["run_id"] == second.id and request["arguments"]["operation"] == "open":
                staged.set()
                await release.wait()
            return result
        with patch.object(provider,"invoke",pause):
            b_task = asyncio.create_task(self.invoke(second,"open",path=str(self.path)))
            await asyncio.wait_for(staged.wait(),5)
            await self.invoke(first,"discard",draft_id=a["draft_id"])
            await self.invoke(first,"read",path=str(self.path))
            self.assertTrue(list(self.host.file_changes.root.iterdir()))
            self.assertTrue(self.host.file_changes.garbage)
            release.set()
            b = await b_task
        retained = await self.invoke(second,"read",draft_id=b["draft_id"])
        self.assertEqual(retained["text"],"value = 'base'\n")
        await self.invoke(second,"discard",draft_id=b["draft_id"])
        await self.invoke(second,"read",path=str(self.path))
        async with asyncio.timeout(5):
            while self.host.file_changes.garbage:
                await asyncio.sleep(.01)
        self.assertEqual(list(self.host.file_changes.root.iterdir()),[])

    async def test_file_growth_hashes_only_changed_file_without_retaining_a_full_copy(self):
        run = await self.active("one")
        await self.invoke(run,"read",path=str(self.path))
        from oea.workspace.patches import PATCH_MAX_BYTES
        self.path.write_bytes(b"x"*(PATCH_MAX_BYTES+1))
        result = await self.host.file_changes.inspect(run.id)
        self.assertTrue(result["items"][0]["content_changed"])
        self.assertEqual(result["items"][0]["writer"],{"attribution":"unknown"})
        self.assertFalse(self.host.file_changes.root.exists())

    async def test_same_content_external_rewrite_does_not_reuse_old_managed_writer(self):
        first,second = await self.active("one"),await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        changed = await self.host.tools.invoke(first.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'next'"}]},"managed-before-external")
        known = await self.host.file_changes.inspect(second.id)
        self.assertEqual(known["items"][0]["writer"]["attribution"],"managed")
        info = self.path.stat()
        self.path.write_bytes(self.path.read_bytes())
        os.utime(self.path,ns=(info.st_atime_ns,info.st_mtime_ns))
        conflict = await self.host.tools.invoke(second.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'proposal'"}]},"conflict-after-external-rewrite")
        self.assertEqual(conflict["error"]["code"],"FILE_BASELINE_CHANGED")
        observed = await self.host.file_changes.inspect(second.id)
        self.assertEqual(observed["items"][0]["writer"],{"attribution":"unknown"})
        original = await self.invoke(second,"event",event_id=changed["file_event_id"])
        self.assertEqual(original["writer"]["action_id"],changed["file_event_id"].split(":file:")[0])

    async def test_read_returns_the_change_note_before_advancing_its_baseline(self):
        first,second = await self.active("one"),await self.active("two")
        before = await self.invoke(second,"read",path=str(self.path),limit=4)
        await self.host.tools.invoke(first.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'next'"}]},"change-before-next-page")
        after = await self.invoke(second,"read",path=str(self.path),offset=before["next_offset"],limit=4)
        self.assertTrue(after["cursor_reset"])
        self.assertEqual(after["changes_since_last_read"]["writer"]["agent_id"],"one")
        self.assertEqual((await self.host.file_changes.inspect(second.id))["items"],[])

    async def test_unchanged_read_pages_reuse_the_verified_fingerprint(self):
        run = await self.active("one")
        self.path.write_bytes(b"line\n"*10000)
        first = await self.invoke(run,"read",path=str(self.path),limit=32)
        with patch.object(self.host.file_changes,"snapshot",side_effect=AssertionError("Do not hash the full file again for its next page")):
            second = await self.invoke(run,"read",path=str(self.path),offset=first["next_offset"],limit=32)
        self.assertEqual(first["baseline"],second["baseline"])
        self.assertEqual(second["offset"],first["next_offset"])

    async def test_external_overwrite_between_atomic_write_and_readback_is_unknown(self):
        first,second = await self.active("one"),await self.active("two")
        await self.invoke(second,"read",path=str(self.path))
        from oea.workspace.patches import digest_file
        readbacks = []
        def overwrite(path):
            # Both the Win32 atomic_write and POSIX dir_fd/os.replace paths
            # reach this boundary after replacement and before stable readback.
            self.assertEqual(Path(path).read_bytes(),b"value = 'next'\n")
            Path(path).write_bytes(b"value = 'else'\n")
            readbacks.append(path)
        def overwrite_before_readback(paths,path):
            overwrite(path)
            return digest_file(paths,path)

        async def update():
            return await self.host.tools.invoke(first.id, "apply_patch", {
                "path": str(self.path), "operation": "update",
                "hunks": [{"old_text": "'base'", "new_text": "'next'"}]}, "overlapped-write")

        if self.sandbox == "native":
            # The worker is a separate interpreter. Pause that interpreter at
            # the same boundary and let the test process perform the overwrite.
            spawn = ExecutionEnvironment.spawn
            async def coordinate(env, argv, *args, **kwargs):
                if kwargs.get("kind") == "file":
                    argv = [*argv]
                    argv[argv.index("-c") + 1] = READBACK_BARRIER
                return await spawn(env, argv, *args, **kwargs)

            signal = self.path.with_suffix(".ready")
            with patch.object(ExecutionEnvironment, "spawn", coordinate):
                task = asyncio.create_task(update())
                try:
                    async with asyncio.timeout(15):
                        while not signal.exists() and not task.done():
                            await asyncio.sleep(.01)
                    if signal.exists():
                        overwrite(str(self.path))
                finally:
                    signal.unlink(missing_ok=True)
                    result = await task
        else:
            with patch("oea.workspace.patches.digest_file", side_effect=overwrite_before_readback):
                result = await update()
        self.assertEqual(readbacks,[str(self.path)])
        self.assertTrue(result["write_completed"])
        self.assertTrue(result["source_changed_after_write"])
        self.assertIn("draft_id",result)
        self.assertEqual(self.path.read_bytes(),b"value = 'else'\n")
        facts = await self.host.file_changes.inspect(second.id)
        self.assertEqual(facts["items"][0]["writer"],{"attribution":"unknown"})
        events = await self.host.store.call(lambda db:rows(db,"SELECT source,instance_id,after_json FROM workspace_file_events ORDER BY position"))
        self.assertEqual([event["source"] for event in events],["managed","metadata"])
        self.assertIsNotNone(events[0]["instance_id"])
        self.assertIsNone(events[1]["instance_id"])
        self.assertNotEqual(json.loads(events[0]["after_json"])["sha256"],json.loads(events[1]["after_json"])["sha256"])

    async def test_live_read_query_uses_active_index_without_scanning_dormant_history(self):
        run = await self.active("one")
        await self.invoke(run,"read",path=str(self.path))
        instance = self.host.active[run.id].instance["id"]
        def measure(db):
            steps = 0
            def progress():
                nonlocal steps
                steps += 1
                return False
            db.set_progress_handler(progress,1,id="file-query-budget")
            try:
                result = self.host.file_changes.records(db,instance)
            finally:
                db.set_progress_handler(None,id="file-query-budget")
            return steps,len(result)
        before = await self.host.store.call(measure)
        def historical(db):
            record = one(db,"SELECT * FROM workspace_file_reads")
            for number in range(1000):
                value = str(self.business / ("dormant-"+str(number)+".txt"))
                db.execute("INSERT INTO workspace_file_reads VALUES(?,?,?,?,?,?,?,?,?,?,NULL,0)",(instance,os.path.normcase(value),"p",record["scope_key"],value,run.id,record["action_id"],record["baseline_json"],record["current_json"],None))
            return rows(db,"EXPLAIN QUERY PLAN SELECT * FROM workspace_file_reads WHERE instance_id=? AND active=1",(instance,))
        plan = await self.host.store.call(historical,transaction=True)
        after = await self.host.store.call(measure)
        self.assertEqual((before[1],after[1]),(1,1))
        self.assertLessEqual(after[0],before[0]+20)
        self.assertTrue(any("workspace_reads_active" in record["detail"] and "active=?" in record["detail"] for record in plan),plan)

    async def test_pending_fact_survives_checkpoint_and_host_restart(self):
        run = await self.active("one")
        context = self.host.active[run.id]
        result = await self.invoke(run,"read",path=str(self.path))
        call = {"id":"checkpoint-file-read","type":"function","function":{"name":"edit_file","arguments":json.dumps({"operation":"read","path":str(self.path)})}}
        await self.host.contexts.append(context.run,context.instance,{"role":"assistant","content":"","tool_calls":[call]},"file-read-call")
        await self.host.contexts.tool_result(context.run,context.instance,context.definition.context.model_copy(update={"tool_inline_tokens":8}),call,result,action_key="edit-"+str(self.count))
        self.path.write_bytes(b"an external version\n")
        pending = await self.host.file_changes.inspect(run.id)
        self.assertEqual(pending["items"][0]["writer"],{"attribution":"unknown"})
        def checkpoint(db):
            through = one(db,"SELECT MAX(position) AS position FROM conversation WHERE instance_id=?",(context.instance["id"],))["position"]
            state = self.host.file_changes.checkpoint(db,context.instance["id"],through,"An input still requires review; continue the work",0)
            db.execute("INSERT INTO memories VALUES('file-memory',?,?,?,?,?,1)",(context.instance["id"],run.id,through,json.dumps(state["references"]),"An input still requires review; continue the work"))
            return state
        state = await self.host.store.call(checkpoint,transaction=True)
        self.assertTrue(state["active"])
        self.assertTrue(any(reference.startswith("active-file:") for reference in state["references"]))
        self.host.file_changes.checkpoint_committed(context.instance["id"],state)
        self.model.release.set()
        await self.host.runs.result(run.id,timeout=10)
        await self.host.aclose()
        self.model.release = asyncio.Event()
        before = self.model.calls
        self.host = await Host(self.root / "state",model_api=self.model,allow_commands=True).__aenter__()
        resumed = await self.host.runs.submit(RunSpec(instance_id=context.instance["id"],input="Continue after restart",idempotency_key="restart"))
        async with asyncio.timeout(10):
            while self.model.calls == before:
                await asyncio.sleep(.01)
        facts = await self.host.file_changes.inspect(resumed.id)
        self.assertEqual(facts["items"][0]["current"],pending["items"][0]["current"])

    async def test_project_deletion_retires_unknown_events_drafts_caches_and_exceptions(self):
        run = await self.active("one")
        context = self.host.active[run.id]
        await self.invoke(run,"read",path=str(self.path))
        self.path.write_bytes(b"external content\n")
        await self.host.file_changes.inspect(run.id)
        conflict = await self.host.tools.invoke(run.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'next'"}]},"delete-conflict")
        self.assertIn("draft_id",conflict)
        self.host.protected_storage_exceptions[context.instance["id"]] = (context.paths.work_dir,)
        await self.host.store.call(lambda db:db.execute("INSERT INTO metadata(key,value) VALUES('protected_storage_exceptions',?)",(json.dumps({context.instance["id"]:[str(context.paths.work_dir)]}),)),transaction=True)
        await self.host.projects.delete("p","Example","permanent-delete")
        values = await self.host.store.call(lambda db:[one(db,"SELECT COUNT(*) AS n FROM "+table)["n"] for table in ("workspace_file_reads","workspace_file_drafts","workspace_file_events")])
        self.assertEqual(values,[0,0,0])
        self.assertNotIn(context.instance["id"],self.host.file_changes.tracked)
        self.assertFalse(any(identity[0] == context.instance["id"] for identity in self.host.file_changes.baselines))
        self.assertFalse(any(identity[0] == context.instance["id"] for identity in self.host.file_changes.read_cache))
        self.assertNotIn(context.instance["id"],self.host.protected_storage_exceptions)
        protected = await self.host.store.call(lambda db:one(db,"SELECT value FROM metadata WHERE key='protected_storage_exceptions'"))
        self.assertEqual(json.loads(protected["value"]),{})
        async with asyncio.timeout(5):
            while self.host.file_changes.garbage:
                await asyncio.sleep(.01)
        self.assertEqual(list(self.host.file_changes.root.iterdir()),[])
        self.assertEqual(self.path.read_bytes(),b"external content\n")

    async def test_view_image_path_is_live_but_artifact_reference_stays_immutable(self):
        import struct,zlib
        def image(colour):
            def chunk(kind,data):
                return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
            return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(b"\0"+bytes(colour)))+chunk(b"IEND",b"")
        run = await self.active("one")
        path = self.business / "diagram.png"
        path.write_bytes(image((255,0,0)))
        result = await self.host.tools.invoke(run.id,"view_image",{"path":str(path)},"source-image")
        self.assertNotIn("isError",result,result)
        rows_before = await self.host.store.call(lambda db:rows(db,"SELECT path FROM workspace_file_reads"))
        self.assertEqual(rows_before,[{"path":str(path)}])
        path.write_bytes(image((0,0,255)))
        facts = await self.host.file_changes.inspect(run.id)
        self.assertTrue(facts["items"][0]["content_changed"])
        frozen = await self.host.tools.invoke(run.id,"view_image",{"artifact_id":result["artifact"]["id"]},"frozen-image")
        self.assertNotIn("isError",frozen,frozen)
        self.assertEqual(frozen["artifact"]["sha256"],result["artifact"]["sha256"])

    async def test_unmaterialized_proposal_is_recoverable_across_run_and_restart(self):
        run = await self.active("one")
        instance = self.host.active[run.id].instance
        await self.invoke(run,"read",path=str(self.path))
        self.path.write_bytes(b"value = 'other'\n")
        arguments = {"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'intent-中文'"}]}
        conflict = await self.host.tools.invoke(run.id,"apply_patch",arguments,"original-proposal")
        self.assertEqual(conflict["proposal_status"],"not_materialized")
        draft_id = conflict["draft_id"]
        denied = await self.invoke(run,"commit",draft_id=draft_id)
        self.assertEqual(denied["error"]["code"],"DRAFT_PROPOSAL_NOT_MATERIALIZED")
        await self.invoke(run,"write",draft_id=draft_id,content="")
        denied = await self.invoke(run,"commit",draft_id=draft_id)
        self.assertEqual(denied["error"]["code"],"DRAFT_PROPOSAL_NOT_MATERIALIZED")
        self.model.release.set()
        await self.host.runs.result(run.id,timeout=10)
        await self.host.aclose()
        self.model.release = asyncio.Event()
        self.host = await Host(self.root / "state",model_api=self.model,allow_commands=True).__aenter__()
        before = self.model.calls
        resumed = await self.host.runs.submit(RunSpec(instance_id=instance["id"],input="Recover the pending proposal",idempotency_key="recover-proposal"))
        async with asyncio.timeout(10):
            while self.model.calls == before:
                await asyncio.sleep(.01)
        pieces,offset = [],0
        while True:
            page = await self.invoke(resumed,"read",draft_id=draft_id,view="proposal",offset=offset,limit=13)
            self.assertEqual(page["proposal_status"],"not_materialized")
            self.assertEqual(page["proposal_action_id"],conflict["error"]["details"]["proposal_action_id"])
            pieces.append(page["text"])
            if page["next_offset"] is None:
                break
            offset = page["next_offset"]
        self.assertEqual(json.loads("".join(pieces)),arguments)
        await self.invoke(resumed,"write",draft_id=draft_id,hunks=[{"old_text":"'other'","new_text":"'intent-中文'"}])
        applied = await self.invoke(resumed,"commit",draft_id=draft_id)
        self.assertEqual(applied["status"],"committed")
        self.assertEqual(self.path.read_text(encoding="utf-8"),"value = 'intent-中文'\n")

    async def test_legacy_patch_and_shell_tools_can_use_an_explicit_current_revision(self):
        run = await self.active("one",tools=("apply_patch","exec_command","write_stdin"))
        await self.host.tools.invoke(run.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'first'"}]},"legacy-initial")
        script = "from pathlib import Path;import sys,hashlib;p=Path(sys.argv[1]);p.write_bytes(b\"value = 'other'\\n\");print(hashlib.sha256(p.read_bytes()).hexdigest())"
        reread = await self.host.tools.invoke(run.id,"exec_command",{"argv":[sys.executable,"-B","-c",script,str(self.path)],"yield_time_ms":10000},"legacy-shell-reread")
        self.assertEqual(reread["exit_code"],0)
        current_hash = reread["stdout"].strip()
        arguments = {"path":str(self.path),"operation":"update","hunks":[{"old_text":"'other'","new_text":"'merged'"}]}
        automatic = await self.host.tools.invoke(run.id,"apply_patch",arguments,"legacy-implicit-conflict")
        self.assertEqual(automatic["error"]["code"],"FILE_BASELINE_CHANGED")
        wrong = await self.host.tools.invoke(run.id,"apply_patch",{**arguments,"expected_sha256":"0"*64},"legacy-wrong-hash")
        self.assertEqual(wrong["error"]["code"],"REVISION_CONFLICT")
        self.assertEqual(self.path.read_bytes(),b"value = 'other'\n")
        applied = await self.host.tools.invoke(run.id,"apply_patch",{**arguments,"expected_sha256":current_hash},"legacy-explicit-revision")
        self.assertNotIn("isError",applied,applied)
        self.assertEqual(self.path.read_bytes(),b"value = 'merged'\n")
        self.assertNotIn("edit_file",self.host.active[run.id].tool_names())


@unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Native component is not configured")
class NativeSharedFileTests(SharedFileTests):
    sandbox = "native"

    async def asyncSetUp(self):
        native = patch("oea.workspace.native.executable",return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]))
        native.start()
        self.addCleanup(native.stop)
        await super().asyncSetUp()

    async def test_oap_cannot_get_platform_file_event_identity(self):
        from oea.contracts.applications import ApplicationBinding, ApplicationGrant, ApplicationRun, ConversationCreate
        ordinary = await self.active("one")
        registered = await self.host.applications.create("Application")
        app_id = registered["application"]["id"]
        binding = await self.host.applications.bind(ApplicationBinding(app_id=app_id,project_id="p",agent_id="one",grant=ApplicationGrant(
            tools=Tools(local=("edit_file",)),workspace=Workspace(inherit_project=False,read_scope="configured",environment_mode="isolated",network="deny",references=(self.business,),writable_directories=(self.business,)))))
        conversation = await self.host.oap.create_conversation(app_id,ConversationCreate(binding_id=binding["id"]),"application")
        before = self.model.calls
        application = await self.host.oap.submit(app_id,conversation["id"],ApplicationRun(input="Read the authorized shared source"),"read")
        async with asyncio.timeout(10):
            while application.id not in self.host.active or self.model.calls == before:
                await asyncio.sleep(.01)
        await self.invoke(application,"read",path=str(self.path))
        changed = await self.host.tools.invoke(ordinary.id,"apply_patch",{"path":str(self.path),"operation":"update","hunks":[{"old_text":"'base'","new_text":"'host'"}]},"platform-write")
        facts = await self.host.file_changes.inspect(application.id)
        self.assertEqual(facts["items"][0]["writer"],{"attribution":"unknown"})
        self.assertNotIn(ordinary.id,json.dumps(facts))
        denied = await self.invoke(application,"event",event_id=changed["file_event_id"])
        self.assertEqual(denied["error"]["code"],"NOT_FOUND")
        self.assertEqual(self.host.active[application.id].coordination_tools(),set())
