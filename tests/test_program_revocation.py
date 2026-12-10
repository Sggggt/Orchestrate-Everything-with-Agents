"""No-model stdio processes lose revoked filesystem grants before update returns."""

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

from model_support import register_model
from oea import AgentDefinition, Execution, Model, ProjectWorkspace, RunConfiguration, RunSpec, Tools, Workspace
from oea.contracts.errors import RuntimeFault
from oea.contracts.applications import ExecutionScope
from oea.runtime.host import Host
from oea.runtime.context import RunContext
from oea.storage.persistence import one, rows
from oea.workspace.scopes import NativeScopes, retains_filesystem
from oea.workspace.environment import ExecutionEnvironment, WorkspacePaths

PROGRAM = '''import json,os,sys,time
from pathlib import Path
describe=json.loads(sys.stdin.readline())
print(json.dumps({'jsonrpc':'2.0','id':describe['id'],'result':{'agent_id':sys.argv[1],'protocol_version':'8.0'}}),flush=True)
execute=json.loads(sys.stdin.readline())['params']['input']
target,ready,release=map(Path,(execute['target'],execute['ready'],execute['release']))
if not execute.get('skip_write'): target.write_text('before',encoding='utf-8')
ready.write_text(str(os.getpid()))
while not release.exists(): time.sleep(.01)
if not execute.get('skip_write'): target.write_text('after',encoding='utf-8')
print(json.dumps({'jsonrpc':'2.0','id':'boundary','method':'run.boundary','params':{'result':{'text':'finished'}}}),flush=True)
sys.stdin.readline()
'''


class ProgramRevocationTests(unittest.IsolatedAsyncioTestCase):
    sandbox = "trusted"

    async def asyncSetUp(self):
        self.temporary=tempfile.TemporaryDirectory(prefix="oea-program-permissions-")
        self.root=Path(self.temporary.name)
        self.host=await Host(self.root / "state",allow_commands=True).__aenter__()
        self.host.model_api=type("NoModel",(),{"complete":lambda *args,**kwargs: (_ for _ in ()).throw(AssertionError("No model is permitted"))})()
        self.model_ref=await register_model(self.host,Model())

    async def asyncTearDown(self):
        await self.host.aclose()
        self.temporary.cleanup()

    async def program(self,identity="p",*,hold=False,skip_write=False,project_id=None):
        project_id=project_id or identity
        folder=self.root / project_id;folder.mkdir(exist_ok=project_id!=identity)
        script=folder / "program.py";script.write_text(PROGRAM,encoding="utf-8")
        project=await self.host.projects.get(project_id) if project_id!=identity else await self.host.projects.create(identity,project_id=identity,folder=folder,workspace=ProjectWorkspace(write_scope="project"))
        await self.host.agents.save(AgentDefinition(id=identity,name=identity,project_id=project_id,model_ref=self.model_ref,
            tools=Tools(local=("exec_command","write_stdin")),workspace=Workspace(sandbox=self.sandbox,read_scope="configured"),execution=Execution(program=(sys.executable,"-B",str(script),identity),program_uses_model=False)))
        session=await self.host.sessions.create(project_id);instance=await self.host.instances.create(session["id"],identity)
        work=self.host.root / "workspaces" / instance["id"]
        target=folder / "target.txt";target.write_text("before",encoding="utf-8")
        payload={"target":str(target),"ready":str(work / "ready"),"release":str(work / "release"),"skip_write":skip_write}
        if hold:
            with patch.object(self.host,"launch"):
                run=await self.host.runs.submit(RunSpec(instance_id=instance["id"],input=payload,idempotency_key="work"))
        else:
            run=await self.host.runs.submit(RunSpec(instance_id=instance["id"],input=payload,idempotency_key="work"))
        return project,run,target,Path(payload["ready"]),Path(payload["release"])

    async def ready(self,run,path):
        async with asyncio.timeout(10):
            while not path.exists():
                state=await self.host.runs.get(run.id)
                self.assertNotIn(state["state"],{"failed","needs_review","completed"},state)
                await asyncio.sleep(.01)
        return next(ticket for ticket in self.host.native_scopes.tickets.values() if ticket.get("program_context") and ticket["program_context"].run["id"]==run.id)

    async def stopped(self,run,ticket,target,release):
        self.assertIsNotNone(ticket["process"].returncode)
        self.assertTrue(ticket["process"].permission_changed)
        if hasattr(ticket["process"],"terminal"): self.assertTrue(ticket["process"].terminal["process_stopped"])
        release.write_text("continue")
        async with asyncio.timeout(10):
            while (await self.host.runs.get(run.id))["state"] in {"accepted","running"}: await asyncio.sleep(.01)
        actions=await self.host.store.call(lambda db:rows(db,"SELECT result_json FROM actions WHERE run_id=? AND name='_oea_program'",(run.id,)))
        result=json.loads(actions[0]["result_json"])
        self.assertEqual(result["termination"],"permission_changed");self.assertTrue(result["process_stopped"])
        self.assertEqual(target.read_text(encoding="utf-8"),"before")

    async def test_project_to_empty_custom_write_stops_original_program(self):
        project,run,target,ready,release=await self.program()
        ticket=await self.ready(run,ready)
        await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"])
        await self.stopped(run,ticket,target,release)

    async def test_folder_change_stops_original_program_but_not_another_project(self):
        project,run,target,ready,release=await self.program()
        _,other,_,other_ready,other_release=await self.program("q")
        ticket=await self.ready(run,ready);unrelated=await self.ready(other,other_ready)
        folder=self.root / "replacement";folder.mkdir()
        await self.host.projects.update("p","p",folder=folder,expected_revision=project["revision"])
        await self.stopped(run,ticket,target,release)
        self.assertIsNone(unrelated["process"].returncode)
        other_release.write_text("continue")
        self.assertEqual((await self.host.runs.result(other.id,timeout=10)).text,"finished")

    async def test_expansion_keeps_program_launched_with_a_narrower_environment(self):
        project,run,_,ready,release=await self.program(hold=True,skip_write=True)
        narrow=await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"])
        self.host.launch(run.id);ticket=await self.ready(run,ready)
        await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="project"),expected_revision=narrow["revision"])
        self.assertIsNone(ticket["process"].returncode)
        release.write_text("continue")
        self.assertEqual((await self.host.runs.result(run.id,timeout=10)).text,"finished")

    async def test_revocation_waits_for_inflight_launch_and_confirms_its_stop(self):
        project,run,target,_,release=await self.program(hold=True)
        entered,proceed=asyncio.Event(),asyncio.Event()
        original=asyncio.create_subprocess_exec
        async def delayed(*args,**kwargs):
            entered.set();await proceed.wait();return await original(*args,**kwargs)
        if self.sandbox == "native":
            from oea.workspace import native
            original=native.spawn;location="oea.workspace.native.spawn"
        else: location="asyncio.create_subprocess_exec"
        with patch(location,side_effect=delayed):
            self.host.launch(run.id);await asyncio.wait_for(entered.wait(),10)
            ticket=next(value for value in self.host.native_scopes.tickets.values() if value["kind"]=="program")
            changing=asyncio.create_task(self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"]))
            await asyncio.sleep(.03);self.assertFalse(changing.done());proceed.set();await changing
        await self.stopped(run,ticket,target,release)

    async def test_name_change_keeps_program_and_new_deny_stops_only_its_agent(self):
        _,run,target,ready,release=await self.program()
        _,other,_,other_ready,other_release=await self.program("other",project_id="p")
        ticket=await self.ready(run,ready);unrelated=await self.ready(other,other_ready)
        row=await self.host.agents.get("p")
        definition=AgentDefinition.model_validate(row["definition"])
        renamed=await self.host.agents.save(definition.model_copy(update={"name":"Renamed"}),expected_revision=row["revision"])
        self.assertIsNone(ticket["process"].returncode)
        excluded=self.root / "new-exclusion";excluded.mkdir()
        await self.host.agents.save(definition.model_copy(update={"workspace":definition.workspace.model_copy(update={"denied_directories":(excluded,)})}),expected_revision=renamed["revision"])
        await self.stopped(run,ticket,target,release)
        self.assertIsNone(unrelated["process"].returncode)
        other_release.write_text("continue")
        self.assertEqual((await self.host.runs.result(other.id,timeout=10)).text,"finished")

    async def test_disabled_or_changed_program_identity_keeps_original_stop_receipt(self):
        for case in ("disabled","identity"):
            with self.subTest(case=case):
                _,run,target,ready,release=await self.program(case)
                ticket=await self.ready(run,ready)
                row=await self.host.agents.get(case);definition=AgentDefinition.model_validate(row["definition"])
                changes={"enabled":False} if case=="disabled" else {"execution":definition.execution.model_copy(update={"program":(*definition.execution.program,"changed")})}
                await self.host.agents.save(definition.model_copy(update=changes),expected_revision=row["revision"])
                await self.stopped(run,ticket,target,release)
                await self.host.revalidate_commands(agent_id=case)
                actions=await self.host.store.call(lambda db:rows(db,"SELECT id,result_json FROM actions WHERE run_id=? AND name='_oea_program'",(run.id,)))
                self.assertEqual(len(actions),1)
                self.assertEqual(json.loads(actions[0]["result_json"])["termination"],"permission_changed")

    async def test_change_during_preparation_is_resolved_before_program_registration(self):
        project,run,target,ready,release=await self.program(hold=True,skip_write=True)
        entered,proceed=asyncio.Event(),asyncio.Event();original=self.host.native_scopes.prepare
        async def delayed(paths,identity):
            if run.id in self.host.active and not entered.is_set():
                entered.set();await proceed.wait()
            return await original(paths,identity)
        with patch.object(self.host.native_scopes,"prepare",side_effect=delayed):
            self.host.launch(run.id);await asyncio.wait_for(entered.wait(),10)
            await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"])
            proceed.set();ticket=await self.ready(run,ready)
        self.assertEqual(ticket["settings"].write_scope,"configured")
        self.assertNotIn(str(target.parent),ticket["policy"]["readwrite"])
        release.write_text("continue")
        self.assertEqual((await self.host.runs.result(run.id,timeout=10)).text,"finished")
        self.assertEqual(target.read_text(encoding="utf-8"),"before")

    async def test_change_during_transition_wait_is_resolved_before_registration(self):
        project,run,target,ready,release=await self.program(hold=True,skip_write=True)
        waiting=asyncio.Event()
        class TransitionFuture(asyncio.Future):
            def add_done_callback(self,callback,*,context=None):
                waiting.set()
                return super().add_done_callback(callback,context=context)
        future=TransitionFuture()
        transition=((target.parent / "new-private",),future,"another-instance")
        self.host.native_scopes.transitions.append(transition)
        self.host.launch(run.id)
        await asyncio.wait_for(waiting.wait(),10)
        self.assertFalse(any(value.get("program_context") for value in self.host.native_scopes.tickets.values()))
        await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"])
        self.host.native_scopes.transitions.remove(transition);future.set_result(None)
        ticket=await self.ready(run,ready)
        self.assertEqual(ticket["settings"].write_scope,"configured")
        self.assertNotIn(str(target.parent),ticket["policy"]["readwrite"])
        release.write_text("continue")
        self.assertEqual((await self.host.runs.result(run.id,timeout=10)).text,"finished")

    async def command_context(self):
        project,run,target,_,_=await self.program(hold=True)
        def claimed(db):
            db.execute("UPDATE runs SET state='running' WHERE id=?",(run.id,))
            db.execute("UPDATE instances SET active_run_id=? WHERE id=?",(run.id,run.instance_id))
            return one(db,"SELECT * FROM runs WHERE id=?",(run.id,)),one(db,"SELECT * FROM instances WHERE id=?",(run.instance_id,))
        record,instance=await self.host.store.call(claimed,transaction=True)
        definition=RunConfiguration.model_validate_json(record["config_json"])
        paths=WorkspacePaths.prepare(definition.workspace,instance["id"],run.id,self.host.root,protect=lambda value:self.host.protect_workspace(value,instance["id"]))
        self.host.active[run.id]=RunContext(self.host,record,instance,definition,paths)
        return project,run,target

    async def test_command_revocation_waits_for_original_startup_and_owner_stop(self):
        project,run,target=await self.command_context()
        entered,proceed=asyncio.Event(),asyncio.Event()
        if self.sandbox=="native":
            from oea.workspace import native
            original=native.spawn;location="oea.workspace.native.spawn"
        else: original=asyncio.create_subprocess_exec;location="asyncio.create_subprocess_exec"
        async def delayed(*args,**kwargs):entered.set();await proceed.wait();return await original(*args,**kwargs)
        with patch(location,side_effect=delayed):
            launching=asyncio.create_task(self.host.tools.invoke(run.id,"exec_command",{"argv":[sys.executable,"-B","-c","import time;print('started',flush=True);time.sleep(60)"],"yield_time_ms":0},"pending-command"))
            await asyncio.wait_for(entered.wait(),10)
            changing=asyncio.create_task(self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"]))
            await asyncio.sleep(.03);self.assertFalse(changing.done());proceed.set()
            started=await launching;await changing
        observed=await self.host.command_sessions.observe(run.id,{"command_session_id":started["command_session_id"]})
        self.assertTrue(observed["process_stopped"]);self.assertEqual(observed["termination"],"permission_changed")
        self.assertEqual(target.read_text(encoding="utf-8"),"before")

    async def test_command_preparation_refreshes_scope_and_original_record(self):
        project,run,target=await self.command_context()
        entered,proceed=asyncio.Event(),asyncio.Event();original=self.host.native_scopes.prepare
        async def delayed(paths,identity):entered.set();await proceed.wait();return await original(paths,identity)
        with patch.object(self.host.native_scopes,"prepare",side_effect=delayed):
            launching=asyncio.create_task(self.host.tools.invoke(run.id,"exec_command",{"argv":[sys.executable,"-B","-c","print('fresh')"],"yield_time_ms":1000},"fresh-command"))
            await asyncio.wait_for(entered.wait(),10)
            await self.host.projects.update("p","p",workspace=ProjectWorkspace(write_scope="configured"),expected_revision=project["revision"])
            proceed.set();result=await launching
        while result["state"]=="running":result=await self.host.command_sessions.observe(run.id,{"command_session_id":result["command_session_id"],"yield_time_ms":1000})
        current=ExecutionEnvironment(*(await self.host.resolve_workspace(run.id)))
        self.assertEqual(result["environment"]["revision"],current.describe()["revision"])
        self.assertEqual(result["exit_code"],0,result);self.assertIn("fresh",result["stdout"])
        self.assertEqual(target.read_text(encoding="utf-8"),"before")


@unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"),"Native component is not configured")
class NativeProgramRevocationTests(ProgramRevocationTests):
    sandbox="native"
    async def asyncSetUp(self):
        native=patch("oea.workspace.native.executable",return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]));native.start();self.addCleanup(native.stop)
        await super().asyncSetUp()


class EnvironmentContainmentTests(unittest.TestCase):
    def test_more_specific_denies_and_write_to_read_are_reductions(self):
        root=Path(tempfile.gettempdir()).resolve()
        before={"readonly":[],"readwrite":[str(root)],"denied":[]}
        after={**before,"denied":[str(root / "private")]}
        self.assertFalse(retains_filesystem(before,after));self.assertTrue(retains_filesystem(after,before))
        readonly={"readonly":[str(root)],"readwrite":[],"denied":[]}
        self.assertFalse(retains_filesystem(before,readonly));self.assertTrue(retains_filesystem(readonly,before))


class ApplicationProgramScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_unconfirmed_command_launch_is_not_reported_as_revoked(self):
        scopes=NativeScopes(SimpleNamespace())
        context=SimpleNamespace(instance={"agent_id":"worker","project_id":"p"},scope=ExecutionScope())
        ready=asyncio.get_running_loop().create_future();ready.set_result(None)
        ticket={"command_context":context,"ready":ready,"stopped":False}
        scopes.tickets[ready]=ticket
        with self.assertRaises(RuntimeFault) as failed:
            await scopes.wait_command_launches(project_id="p")
        self.assertEqual(failed.exception.code,"PRIVATE_WORKSPACE_UNAVAILABLE")
        self.assertFalse(ticket["stopped"]);self.assertIn(ready,scopes.tickets)

    async def test_application_and_binding_filters_do_not_touch_other_stdio_owners(self):
        root=Path(tempfile.gettempdir()).resolve()
        paths=WorkspacePaths(None,root,root / "output")
        before=Workspace(sandbox="native",read_scope="configured",environment_mode="isolated",network="allow").resolved()
        after=before.model_copy(update={"network":"deny"})
        definition=AgentDefinition(id="worker",name="Worker",execution=Execution(program=("program",),program_uses_model=False))
        contexts=[]
        for identity,scope in (("one",ExecutionScope(source="application",app_id="app",binding_id="first",conversation_id="c")),
                               ("two",ExecutionScope(source="application",app_id="app",binding_id="second",conversation_id="c")),
                               ("platform",ExecutionScope())):
            contexts.append(SimpleNamespace(instance={"id":identity,"agent_id":"worker","project_id":"p"},run={"id":identity},scope=scope,definition=definition,current_definition=lambda:definition))
        requested=[]
        async def resolve(run_id):requested.append(run_id);return paths,after
        scopes=NativeScopes(SimpleNamespace(definitions={"worker":definition},resolve_workspace=resolve))
        for context in contexts:
            scopes.tickets[context.run["id"]]={"program_context":context,"settings":before,"environment_revision":"old","policy":ExecutionEnvironment(paths,before).filesystem_policy(),"user_denied":()}
        stopped=[]
        async def stop(ticket):stopped.append(ticket["program_context"].run["id"])
        with patch.object(scopes,"stop",side_effect=stop):
            await scopes.revalidate_programs(app_id="app",binding_id="first")
        self.assertEqual(requested,["one"]);self.assertEqual(stopped,["one"])
