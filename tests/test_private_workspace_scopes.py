"""Private directory publication waits for actual overlapping process stops."""

import asyncio
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from oea.contracts.configuration import Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths
from oea.workspace.scopes import NativeScopes, covers


class PrivatePolicyTests(unittest.TestCase):
    def test_sibling_temp_is_authorized_before_any_directory_is_created(self):
        with tempfile.TemporaryDirectory(prefix="oea-private-prepare-") as temporary:
            root = Path(temporary)
            paths = WorkspacePaths.for_instance(Workspace().resolved(),"instance","run",root / "state")
            blocked = root / "blocked"
            paths = replace(paths,temp_dir=blocked,private_directories=(blocked,))
            with self.assertRaises(RuntimeFault):
                paths.materialize()
            self.assertFalse(paths.work_dir.exists())
            self.assertFalse(blocked.exists())

    def test_scope_uses_effective_runtime_roots_and_more_specific_denies(self):
        root = Path(tempfile.gettempdir()).resolve()
        private = root / "runtime/private"
        policy = {"readonly":[str(root / "runtime")],"readwrite":[],"denied":[]}
        self.assertTrue(covers(policy, private))
        policy["denied"] = [str(private)]
        self.assertFalse(covers(policy, private))
        policy["readwrite"] = [str(private / "permitted")]
        self.assertTrue(covers(policy, private))


class PrivateStopProofTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_root_exit_without_terminal_proof_remains_unknown(self):
        scope = NativeScopes(SimpleNamespace())
        async def exited():
            return 0
        process = SimpleNamespace(wait=exited,terminal=None,returncode=0)
        ready = asyncio.get_running_loop().create_future()
        ready.set_result(process)
        ticket = {"process":process}
        scope.tickets[ready] = ticket
        await scope.finished(ready,ticket)
        self.assertFalse(ticket["stopped"])
        self.assertIn(ready,scope.tickets)

    async def test_trusted_root_exit_finishes_owned_tree_before_retirement(self):
        scope = NativeScopes(SimpleNamespace())
        proof = []
        async def exited():
            return 0
        async def stopped():
            proof.append("tree_stopped")
        process = SimpleNamespace(wait=exited,returncode=0)
        tree = SimpleNamespace(stop=stopped,close=lambda:proof.append("tree_closed"))
        ready = asyncio.get_running_loop().create_future()
        ready.set_result(process)
        ticket = {"process":process,"tree":tree}
        scope.tickets[ready] = ticket
        await scope.finished(ready,ticket)
        self.assertEqual(proof,["tree_stopped","tree_closed"])
        self.assertNotIn(ready,scope.tickets)


@unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Native component is not configured")
class NativePrivateScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-private-scope-")
        self.root = Path(self.temporary.name)
        self.native = patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]))
        self.native.start()
        self.host = await Host(self.root / "state").__aenter__()
        self.settings = Workspace(sandbox="native").resolved()
        self.paths = self.host.protect_workspace(WorkspacePaths.prepare(self.settings,"reader","run",self.host.root),"reader")
        self.processes = []

    async def asyncTearDown(self):
        for process in self.processes:
            await process.stop()
        await self.host.aclose()
        self.native.stop()
        self.temporary.cleanup()

    def peer(self, base=None):
        settings = self.settings.model_copy(update={"work":base or self.root / "external"})
        return self.host.protect_workspace(WorkspacePaths.for_instance(settings,"peer","run",self.host.root),"peer")

    async def launch(self, code, *, kind="command", environment=None):
        process, _ = await (environment or ExecutionEnvironment(self.paths,self.settings)).spawn([sys.executable,"-B","-c",code],self.paths.work_dir,kind=kind)
        self.processes.append(process)
        return process

    async def test_missing_logical_private_and_backup_roots_do_not_break_native_launch(self):
        peer = self.peer()
        backup = self.root / "missing-backup"
        self.host.remember_workspace("peer",peer.as_dict())
        self.host.protected_storage_roots = (backup,)
        paths = self.host.protect_workspace(self.paths,"reader")
        for root in (peer.work_dir,backup):
            with self.assertRaises(RuntimeFault):
                paths.resolve(str(root / "secret"))
            self.assertNotIn(str(root),ExecutionEnvironment(paths,self.settings).filesystem_policy()["denied"])
        process = await self.launch("print('native-ready')")
        output,error,_ = await asyncio.gather(process.stdout.read(),process.stderr.read(),process.wait())
        self.assertEqual(process.returncode,0,error)
        self.assertIn(b"native-ready",output)
        self.assertFalse(peer.work_dir.exists())
        self.assertFalse(backup.exists())

    async def test_managed_restore_stops_command_before_private_material_exists(self):
        peer = self.peer()
        self.host.remember_workspace("peer",peer.as_dict())
        process = await self.launch("import time; print('running',flush=True); time.sleep(30)")
        self.assertEqual(await process.stdout.readline(),b"running\r\n" if os.name == "nt" else b"running\n")
        await self.host.native_scopes.prepare(peer,"peer")
        self.assertTrue(process.terminal["process_stopped"])
        self.assertEqual(process.terminal["termination"],"cancelled")
        self.assertTrue(process.permission_changed)
        secret = peer.work_dir / "secret.txt"
        secret.write_text("private",encoding="utf-8")
        probe = await self.launch("from pathlib import Path\ntry: Path("+repr(str(secret))+").read_text()\nexcept OSError: print('denied')\nelse: raise AssertionError('private read')")
        output,error,_ = await asyncio.gather(probe.stdout.read(),probe.stderr.read(),probe.wait())
        self.assertEqual(probe.returncode,0,error)
        self.assertIn(b"denied",output)

    async def test_stdio_scope_stops_and_short_worker_finishes_before_restore(self):
        peer = self.peer()
        program = await self.launch("import time; print('program',flush=True); time.sleep(30)",kind="program")
        await program.stdout.readline()
        await self.host.native_scopes.prepare(peer,"peer")
        self.assertTrue(program.permission_changed)
        self.assertTrue(program.terminal["process_stopped"])
        other = self.host.protect_workspace(WorkspacePaths.for_instance(self.settings.model_copy(update={"work":self.root / "second"}),"other","run",self.host.root),"other")
        worker = await self.launch("import time; print('file',flush=True); time.sleep(.4)",kind="file")
        await worker.stdout.readline()
        pending = asyncio.create_task(self.host.native_scopes.prepare(other,"other"))
        await asyncio.sleep(.05)
        self.assertFalse(other.work_dir.exists())
        await pending
        self.assertTrue(worker.terminal["process_stopped"])
        self.assertIsNone(worker.terminal["termination"])
        self.assertEqual(worker.returncode,0)
        self.assertTrue(other.work_dir.exists())

    async def test_launch_already_entering_native_boundary_is_stopped_before_restore(self):
        from oea.workspace import native
        peer = self.peer()
        entered,release = asyncio.Event(),asyncio.Event()
        original = native.spawn
        async def delayed(*args,**kwargs):
            entered.set()
            await release.wait()
            return await original(*args,**kwargs)
        with patch("oea.workspace.native.spawn",side_effect=delayed):
            launching = asyncio.create_task(self.launch("import time; time.sleep(30)"))
            await entered.wait()
            restoring = asyncio.create_task(self.host.native_scopes.prepare(peer,"peer"))
            await asyncio.sleep(.05)
            self.assertFalse(peer.work_dir.exists())
            release.set()
            process = await launching
            await restoring
        self.assertTrue(process.terminal["process_stopped"])
        self.assertTrue(peer.work_dir.exists())

    async def test_configured_scope_revokes_automatic_runtime_read_coverage(self):
        runtime = self.root / "runtime"
        runtime.mkdir()
        roots = ExecutionEnvironment.runtime_dirs()
        configured = self.settings.model_copy(update={"read_scope":"configured"})
        environment = ExecutionEnvironment(self.paths,configured)
        with patch.object(ExecutionEnvironment,"runtime_dirs",return_value=(*roots,str(runtime))):
            process = await self.launch("import time; print('runtime',flush=True); time.sleep(30)",environment=environment)
            await process.stdout.readline()
            peer = self.peer(runtime)
            await self.host.native_scopes.prepare(peer,"peer")
        self.assertTrue(process.permission_changed)
        self.assertTrue(process.terminal["process_stopped"])

    async def test_new_launch_waits_for_publication_then_receives_current_deny(self):
        peer = self.peer()
        process = await self.launch("import time; print('ready',flush=True); time.sleep(30)")
        await process.stdout.readline()
        entered,release = asyncio.Event(),asyncio.Event()
        original = self.host.native_scopes.stop
        async def delayed(ticket):
            entered.set()
            await release.wait()
            await original(ticket)
        with patch.object(self.host.native_scopes,"stop",side_effect=delayed):
            restoring = asyncio.create_task(self.host.native_scopes.prepare(peer,"peer"))
            await entered.wait()
            launching = asyncio.create_task(self.launch("print('after-publication')"))
            await asyncio.sleep(.05)
            self.assertFalse(launching.done())
            self.assertFalse(peer.work_dir.exists())
            release.set()
            await restoring
            current = await launching
        output,error,_ = await asyncio.gather(current.stdout.read(),current.stderr.read(),current.wait())
        self.assertEqual(current.returncode,0,error)
        self.assertIn(b"after-publication",output)
        ticket = next((value for value in self.host.native_scopes.tickets.values() if value.get("process") is current),None)
        if ticket is not None:
            self.assertIn(str(peer.work_dir),ticket["policy"]["denied"])

    async def test_failed_stop_does_not_publish_or_permanently_gate_late_real_stop(self):
        peer = self.peer()
        process = await self.launch("import time; print('ready',flush=True); time.sleep(30)")
        await process.stdout.readline()
        with patch.object(self.host.native_scopes,"stop",side_effect=RuntimeFault("SANDBOX_CONTROL_LOST","Stop has no receipt")):
            with self.assertRaises(RuntimeFault):
                await self.host.native_scopes.prepare(peer,"peer")
        self.assertFalse(peer.work_dir.exists())
        self.assertFalse(self.host.native_scopes.transitions)
        self.assertTrue(self.host.native_scopes.tickets)
        await process.stop()
        await asyncio.gather(*tuple(self.host.native_scopes.watchers))
        await self.host.native_scopes.prepare(peer,"peer")
        self.assertTrue(peer.work_dir.exists())
        self.assertFalse(self.host.native_scopes.transitions)

    async def test_ambiguous_launch_failure_retains_original_ticket(self):
        environment = ExecutionEnvironment(self.paths,self.settings)
        for failure in (TimeoutError("no launch receipt"),asyncio.CancelledError()):
            async def uncertain(*args):
                raise failure
            with self.assertRaises(type(failure)):
                await self.paths.native_scope.spawn(environment,uncertain,"command")
        self.assertEqual(len(self.host.native_scopes.tickets),2)
        peer = self.peer()
        with self.assertRaises(RuntimeFault) as fault:
            await self.host.native_scopes.prepare(peer,"peer")
        self.assertEqual(fault.exception.code,"PRIVATE_WORKSPACE_UNAVAILABLE")
        self.assertFalse(peer.work_dir.exists())
        self.assertFalse(self.host.native_scopes.transitions)

    async def test_deeper_business_write_cannot_reopen_private_or_user_denied_parent(self):
        parent = self.root / "blocked"
        nested = parent / "nested"
        nested.mkdir(parents=True)
        marker = nested / "marker.txt"
        marker.write_text("private",encoding="utf-8")
        for reason in ("private","user"):
            if reason == "private":
                self.host.remember_workspace("peer",{"work_dir":str(parent)})
                self.host.native_scopes.physical.add(parent)
                paths = replace(self.paths,writable_directories=(nested,))
                paths = self.host.protect_workspace(paths,"reader")
            else:
                self.host.private_workspace_roots.pop("peer",None)
                paths = replace(self.paths,writable_directories=(nested,),denied_directories=(parent,))
            environment = ExecutionEnvironment(paths,self.settings)
            self.assertNotIn(str(nested),environment.filesystem_policy()["readwrite"])
            code = "from pathlib import Path\np=Path("+repr(str(marker))+")\nfor op in (lambda: p.read_text(),lambda: p.write_text('changed')):\n try: op()\n except OSError: print('denied')\n else: raise AssertionError('reopened deny')"
            process = await self.launch(code,environment=environment)
            output,error,_ = await asyncio.gather(process.stdout.read(),process.stderr.read(),process.wait())
            self.assertEqual(process.returncode,0,error)
            self.assertEqual(output.count(b"denied"),2)
            self.assertEqual(marker.read_text(),"private")
