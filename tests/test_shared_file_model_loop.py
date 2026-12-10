"""Model-owned file errors and excerpts retain the single-source history contract."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from model_support import register_model
from oea import AgentDefinition, Completion, ContextPolicy, Model, ProjectWorkspace, RunSpec, Tools, Workspace
from oea.runtime.host import Host
from oea.storage.persistence import one, rows


class RepairingModel:
    def __init__(self,path):
        self.path = str(path)
        self.calls = 0
        self.summaries = 0
        self.requests = []
        self.ready,self.release = asyncio.Event(),asyncio.Event()

    async def complete(self,model,messages,**options):
        if any("Create a context checkpoint" in str(message.get("content","")) for message in messages):
            self.summaries += 1
            return Completion(text="program.py was created. Preserve its original managed receipts and continue reading it.",usage={"prompt_tokens":100,"completion_tokens":20})
        self.calls += 1
        self.requests.append(json.loads(json.dumps(messages)))
        if self.calls == 1:
            name,args = "edit_file",{"operation":"read","path":self.path}
        elif self.calls == 2:
            name,args = "apply_patch",{"operation":"add","path":self.path,"content":"print(37)\n" + "# source line\n"*600}
        elif self.calls == 3:
            name,args = "edit_file",{"operation":"read","path":self.path,"limit":32768}
        else:
            self.ready.set()
            await self.release.wait()
            return Completion(text="The program was created and its managed source was read.",usage={"prompt_tokens":100,"completion_tokens":10})
        call = {"id":"file-call-"+str(self.calls),"type":"function","function":{"name":name,"arguments":json.dumps(args)}}
        return Completion(tool_calls=(call,),finish_reason="tool_calls",usage={"prompt_tokens":100,"completion_tokens":20})


class SharedFileModelLoopTests(unittest.IsolatedAsyncioTestCase):
    sandbox,read_scope = "trusted","configured"

    async def test_model_recovers_file_error_and_next_request_reads_excerpt_without_double_source(self):
        with tempfile.TemporaryDirectory(prefix="oea-file-model-loop-") as temporary:
            root = Path(temporary)
            business = root / "business"
            business.mkdir()
            target = business / "program.py"
            model = RepairingModel(target)
            async with Host(root / "state",model_api=model) as host:
                if self.sandbox == "native":
                    for index in range(3):
                        host.remember_workspace("historical-"+str(index),{"work_dir":str(root / "absent" / str(index))})
                await host.projects.create("Example",project_id="p",folder=business,workspace=ProjectWorkspace(writable_directories=(business,)))
                await host.agents.save(AgentDefinition(id="worker",name="Worker",project_id="p",model_ref=await register_model(host,Model(base_url="https://model.invalid",model="fixture")),
                    workspace=Workspace(sandbox=self.sandbox,read_scope=self.read_scope,environment_mode="isolated"),
                    tools=Tools(local=("edit_file","apply_patch"),loading="eager"),context=ContextPolicy(input_tokens=16000,pressure=.25,recent_turns=1,memory_tokens=256,tool_inline_tokens=128)))
                session = await host.sessions.create("p")
                instance = await host.instances.create(session["id"],"worker")
                run = await host.runs.submit(RunSpec(instance_id=instance["id"],input="Create the program and read its source",idempotency_key="model-loop"))
                try:
                    async with asyncio.timeout(20):
                        while not model.ready.is_set():
                            value = await host.runs.get(run.id)
                            self.assertNotIn(value["state"],{"failed","needs_review","cancelled"},value)
                            await asyncio.sleep(.01)
                    self.assertTrue(target.exists())
                    self.assertGreaterEqual(model.calls,4)
                    self.assertTrue(any(message.get("role") == "tool" and "NOT_FOUND" in message.get("content","") for request in model.requests[1:] for message in request))
                    record = await host.store.call(lambda db:one(db,"SELECT * FROM workspace_file_reads WHERE instance_id=?",(instance["id"],)))
                    action = await host.store.call(lambda db:one(db,"SELECT operation_key FROM actions WHERE id=?",(record["action_id"],)))
                    conversation = await host.store.call(lambda db:one(db,"SELECT body_json,action_id,position FROM conversation WHERE id=?",(action["operation_key"],)))
                    self.assertIsNotNone(conversation["body_json"])
                    self.assertIsNone(conversation["action_id"])
                    # The same excerpt-only source can be retired using the
                    # original operation key, without adding a second source.
                    state = await host.store.call(lambda db:host.file_changes.checkpoint(db,instance["id"],conversation["position"],"Continue another task",0),transaction=True)
                    host.file_changes.checkpoint_committed(instance["id"],state)
                    self.assertFalse(state["active"])
                    invalid = await host.store.call(lambda db:rows(db,"SELECT id FROM conversation WHERE body_json IS NOT NULL AND action_id IS NOT NULL"))
                    self.assertEqual(invalid,[])
                finally:
                    model.release.set()
                result = await host.runs.result(run.id,timeout=10)
                self.assertEqual((await host.runs.get(run.id))["state"],"completed")
                self.assertEqual(result.text,"The program was created and its managed source was read.")
                # A later Run compacts an actual bounded history prefix while
                # preserving the earlier error, edit and excerpt sources.
                original = await host.store.call(lambda db:one(db,"SELECT * FROM runs WHERE id=?",(run.id,)))
                for index in range(130):
                    await host.contexts.append(original,instance,{"role":"user","content":"Synthetic earlier question "+str(index)},"question-"+str(index))
                    await host.contexts.append(original,instance,{"role":"assistant","content":"Synthetic confirmed answer "+str(index)},"answer-"+str(index))
                resumed = await host.runs.submit(RunSpec(instance_id=instance["id"],input="Continue using the preserved program receipt",idempotency_key="later-run"))
                await host.runs.result(resumed.id,timeout=20)
                self.assertEqual((await host.runs.get(resumed.id))["state"],"completed")
                self.assertGreater(model.summaries,0)


@unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"),"Native component is not configured")
class NativeSharedFileModelLoopTests(SharedFileModelLoopTests):
    sandbox,read_scope = "native","host"

    async def asyncSetUp(self):
        native = patch("oea.workspace.native.executable",return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]))
        native.start()
        self.addCleanup(native.stop)
