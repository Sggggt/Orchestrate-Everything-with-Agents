"""Worker-only protocol fixture. The fake CLI never contacts a vendor."""

import json

from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.cli import messages
from .base import Provider as Conversation


class Provider(Conversation):
    choices = {"model": ("base", "advanced"), "reasoning": ("low", "high"),
               "permission": ("read-only", "workspace-write"), "review": ("ask", "never")}

    async def bind_workspace(self, environment):
        self.environment = environment
        observed = await self.workspace_call("describe")
        if observed["project_dir"] != environment["project_dir"]:
            raise RuntimeFault("REVISION_CONFLICT", "Workspace changed during startup")
        try:
            await self.workspace_call("invoke", action_id="startup", tool="exec_command", arguments={})
        except RuntimeFault as error:
            if error.code != "PERMISSION_DENIED":
                raise
        else:
            raise RuntimeFault("PROVIDER_ERROR", "Startup must be read-only")
        self.overrides = {}
        routes = dict.fromkeys(("files", "commands", "network", "tools", "instructions", "children"), "project")
        return {"build": "fixture-v1", "account": "synthetic", "write": False, "confirm": True, "reload": True,
                "routes": dict(routes, background="disabled")}

    async def workspace_reload(self, thread_id, environment):
        if self.threads[thread_id].running:
            raise RuntimeFault("PROVIDER_BUSY", "The active turn still owns its catalog")
        self.environment = environment
        return {"reloaded": True}

    async def workspace_controls(self, thread_id):
        options = [{"id": key, "name": key.title(), "value": self.overrides.get(key, values[0]),
                    "choices": [{"id": v, "name": v} for v in values], "editable": True,
                    "effect": "immediate", "inherited": key not in self.overrides}
                   for key, values in self.choices.items()]
        return {"options": options, "write": self.overrides.get("permission") == "workspace-write",
                "confirm": self.overrides.get("review") != "never"}

    async def workspace_configure(self, thread_id, changes):
        for key, value in changes.items():
            if value is None:
                self.overrides.pop(key, None)
            else:
                self.overrides[key] = value
        return await self.workspace_controls(thread_id)

    async def dispatch_workspace(self, params):
        action = params.pop("action")
        if action == "environment":
            return self.environment
        try:
            return await self.workspace_call(action, **params)
        except RuntimeFault as error:
            return {"error": error.code}

    async def sequence(self, requests):
        results = []
        for params in requests:
            # Reuse only identifiers returned by earlier steps of this synthetic turn.
            for name, path in params.pop("references", {}).items():
                value = results
                for key in path:
                    value = value[key]
                params.get("arguments", params)[name] = value
            results.append(await self.dispatch_workspace(params))
        return results

    async def send(self, thread_id, text, images=()):
        if not text.startswith(("{", "[")):
            return await super().send(thread_id, text, images)
        request = json.loads(text)
        result = (await self.sequence(request) if isinstance(request, list)
                  else await self.dispatch_workspace(request))
        thread = self.threads[thread_id]
        thread.items.extend(messages("user", text))
        thread.items.extend(messages("assistant", json.dumps(result)))
        await thread.changed()
        return {"state": "completed"}
