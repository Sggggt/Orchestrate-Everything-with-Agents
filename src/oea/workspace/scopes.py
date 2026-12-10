"""Synchronize private directory publication with owned process permissions."""

import asyncio
from dataclasses import replace
from pathlib import Path

from oea.contracts.errors import RuntimeFault, require


def covers(policy, root):
    """Whether this actual native policy can access any part of a new boundary."""
    allowed = tuple(Path(value) for value in (*policy["readonly"], *policy["readwrite"]))
    denied = tuple(Path(value) for value in policy["denied"])
    for path in allowed:
        if not (root.is_relative_to(path) or path.is_relative_to(root)):
            continue
        intersection = path if path.is_relative_to(root) else root
        # MXC permits a more-specific private work grant beneath state deny.
        if not any(intersection.is_relative_to(blocked) and len(blocked.parts) >= len(path.parts) for blocked in denied):
            return True
    return False


def retains_filesystem(before, after):
    """Compare the finite path boundaries, including more-specific exceptions."""
    def level(policy, path):
        matches = [(len(Path(root).parts), intent) for key, intent in (("readwrite",2),("readonly",1),("denied",0))
                   for root in policy[key] if path.is_relative_to(Path(root))]
        if not matches:
            return 0
        deepest = max(depth for depth,_ in matches)
        return min(intent for depth,intent in matches if depth == deepest)
    boundaries = {Path(root) for policy in (before,after) for roots in policy.values() for root in roots}
    return all(level(before,path) <= level(after,path) for path in boundaries)


class NativeScope:
    def __init__(self, owner, instance_id):
        self.owner, self.instance_id = owner, instance_id
        self.configuration_revision = owner.configuration_revision

    def refresh(self, paths):
        return self.owner.host.protect_workspace(paths, self.instance_id)

    def physical(self, roots):
        return tuple(root for root in roots if root in self.owner.physical)

    async def spawn(self, environment, launch, kind):
        owner = self.owner
        context = owner.host.active.get(environment.paths.output_dir.name) if kind in {"program","command"} else None
        revision = self.configuration_revision
        refreshed = False
        await owner.prepare(environment.paths, self.instance_id)
        while True:
            if context is not None and revision != owner.configuration_revision:
                from oea.stdio.agent import PROGRAM_TOOL
                await owner.host.authorize(context.run["id"],PROGRAM_TOOL if kind == "program" else "exec_command")
                paths,settings = await owner.host.resolve_workspace(context.run["id"])
                revision = paths.native_scope.configuration_revision
                environment = replace(environment,paths=paths,settings=settings)
                refreshed = True
                continue  # A configuration change during resolution invalidates that snapshot too.
            environment = replace(environment, paths=self.refresh(environment.paths))
            policy = environment.filesystem_policy()
            waiting = [future for roots, future, identity in owner.transitions if identity != self.instance_id and any(covers(policy, root) for root in roots)]
            if not waiting:
                break
            await asyncio.gather(*(asyncio.shield(future) for future in waiting))
        ready = asyncio.get_running_loop().create_future()
        ticket = {"policy": policy, "ready": ready, "kind": kind, "instance_id": self.instance_id}
        if kind == "program":
            ticket.update(program_context=context,
                          settings=environment.settings, user_denied=environment.paths.denied_directories,
                          environment_revision=environment.describe()["revision"])
        elif kind == "command":
            ticket["command_context"] = context
        owner.tickets[ready] = ticket
        try:
            process, tree = await launch(environment, policy)
        except BaseException as error:
            # Failed launches with no stopped receipt remain an unresolved
            # permission boundary, rather than being treated as stopped.
            known = isinstance(error, RuntimeFault) and (error.code in {"SANDBOX_UNAVAILABLE", "SANDBOX_VERSION_MISMATCH"} or error.details.get("process_stopped") is True or error.details.get("launch_accepted") is False)
            ticket["error"] = error
            ticket["stopped"] = known
            ready.set_result(None)
            if known:
                owner.tickets.pop(ready, None)
            raise
        ticket.update(process=process, tree=tree)
        if kind == "command" and refreshed:
            process.resolved_environment = environment.describe()
        ready.set_result(process)
        watcher = asyncio.create_task(owner.finished(ready, ticket))
        owner.watchers.add(watcher)
        watcher.add_done_callback(owner.watchers.discard)
        return process, tree


class NativeScopes:
    def __init__(self, host):
        self.host = host
        self.physical = set()
        self.tickets, self.transitions = {}, []
        self.watchers = set()
        self.configuration_revision = 0

    def initialize(self):
        roots = (*self.host.protected_storage_roots, *(root for roots in self.host.private_workspace_roots.values() for root in roots))
        self.physical = {root for root in roots if root.exists()}

    async def revalidate_programs(self, *, agent_id=None, project_id=None, app_id=None, binding_id=None):
        from oea.workspace.environment import ExecutionEnvironment
        for ticket in tuple(self.tickets.values()):
            context = ticket.get("program_context")
            if context is None or ticket.get("stopped") or (agent_id and context.instance["agent_id"] != agent_id) or (project_id and context.instance["project_id"] != project_id) or (app_id and context.scope.app_id != app_id) or (binding_id and context.scope.binding_id != binding_id):
                continue
            saved = self.host.definitions.get(context.instance["agent_id"])
            revoke = saved is None or not saved.enabled
            if not revoke:
                try:
                    current = context.current_definition()
                    paths, settings = await self.host.resolve_workspace(context.run["id"])
                    environment = ExecutionEnvironment(paths, settings)
                    revoke = current.execution.program != context.definition.execution.program
                    if not revoke and environment.describe()["revision"] != ticket["environment_revision"]:
                        before = ticket["settings"]
                        # SDK-added system read baselines are not all present in
                        # the request roots. A new explicit deny conservatively
                        # rebuilds only this owner's process permission boundary.
                        revoke = (before.network == "allow" and settings.network != "allow"
                                  or before.sandbox == "trusted" and settings.sandbox == "native"
                                  or before.environment_mode != "isolated" and settings.environment_mode == "isolated"
                                  or any(settings.environment.get(key) != value for key,value in before.environment.items())
                                  or any(not any(path.is_relative_to(root) for root in ticket["user_denied"]) for path in paths.denied_directories)
                                  or not retains_filesystem(ticket["policy"],environment.filesystem_policy()))
                except RuntimeFault as error:
                    if error.code not in {"PERMISSION_DENIED", "REQUIRED_SKILL_UNAVAILABLE", "STALE_RUN"}:
                        raise
                    revoke = True
            if revoke:
                await self.stop(ticket)

    async def wait_command_launches(self, *, agent_id=None, project_id=None, app_id=None, binding_id=None):
        for ticket in tuple(self.tickets.values()):
            context = ticket.get("command_context")
            if context is None or (agent_id and context.instance["agent_id"] != agent_id) or (project_id and context.instance["project_id"] != project_id) or (app_id and context.scope.app_id != app_id) or (binding_id and context.scope.binding_id != binding_id):
                continue
            # start() registers its owner without yielding after spawn returns.
            # Revalidation can then use the original command-session checks.
            await asyncio.shield(ticket["ready"])
            if not ticket.get("stopped") and ticket.get("process") is None:
                await self.stop(ticket)  # An unknown launch cannot prove revocation.

    async def finished(self, ready, ticket):
        try:
            await ticket["process"].wait()
            if hasattr(ticket["process"], "terminal"):
                require(ticket["process"].terminal is not None and ticket["process"].terminal.get("process_stopped") is True,
                        "PRIVATE_WORKSPACE_UNAVAILABLE", "Native execution has not confirmed its process tree stop")
            else:
                await ticket["tree"].stop()
                ticket["tree"].close()
            ticket["stopped"] = True
        except RuntimeFault as error:
            ticket["error"] = error
            ticket["stopped"] = error.details.get("process_stopped") is True
        finally:
            if ticket.get("stopped"):
                self.tickets.pop(ready, None)

    async def stop(self, ticket):
        await asyncio.shield(ticket["ready"])
        if ticket.get("stopped"):
            return
        process = ticket.get("process")
        require(process is not None, "PRIVATE_WORKSPACE_UNAVAILABLE", "A prior launch has no confirmed stopped receipt")
        if ticket["kind"] == "file":
            # File workers already have bounded workloads and keep their real
            # result/owned receipt; do not turn a short write into a replay.
            await process.wait()
            if not hasattr(process, "terminal"):
                await ticket["tree"].stop()
                ticket["tree"].close()
        else:
            process.permission_changed = True
            command = next((value for value in self.host.command_sessions.live.values() if value["process"] is process), None)
            if command is not None:
                await self.host.command_sessions.stop(command, "permission_changed")
            else:
                await ticket["tree"].stop()
                ticket["tree"].close()
        if hasattr(process, "terminal"):
            require(process.terminal is not None and process.terminal.get("process_stopped") is True, "PRIVATE_WORKSPACE_UNAVAILABLE", "Prior native execution has not confirmed its stop")
        else:
            require(process.returncode is not None, "PRIVATE_WORKSPACE_UNAVAILABLE", "Prior execution has not stopped")

    async def prepare(self, paths, instance_id):
        roots = tuple(root for root in (paths.work_dir, *((paths.temp_dir,) if paths.temp_dir else ())) if not root.is_relative_to(self.host.root))
        if not roots:
            return
        self.host.remember_workspace(instance_id, paths.as_dict())
        # Only the current instance's two private roots are checked, never a
        # historical directory scan or a per-command database query.
        present = {root for root in roots if root.exists()}
        self.physical.difference_update(set(roots) - present)
        for other_roots, pending, _ in tuple(self.transitions):
            if any(left.is_relative_to(right) or right.is_relative_to(left) for left in roots for right in other_roots):
                await asyncio.shield(pending)
        affected = tuple(ticket for ticket in self.tickets.values() if ticket["instance_id"] != instance_id and any(covers(ticket["policy"], root) for root in roots))
        if not affected and present == set(roots):
            self.physical.update(present)
            return
        future = asyncio.get_running_loop().create_future()
        transition = (roots, future, instance_id)
        self.transitions.append(transition)
        try:
            await asyncio.gather(*(self.stop(ticket) for ticket in affected))
            # No private material may be published before every affected
            # launch has either stopped or completed its short file workload.
            paths.materialize()
            self.physical.update(roots)
        except BaseException:
            # No material was published. Retain unresolved launch tickets for
            # the next preparation, without turning a failed attempt into a
            # permanent admission gate. Late real stop receipts can resolve it.
            self.physical.update(present)
            future.set_exception(RuntimeFault("PRIVATE_WORKSPACE_UNAVAILABLE", "Private workspace preparation did not confirm the previous permission boundary"))
            future.exception()
            raise
        else:
            future.set_result(None)
        finally:
            self.transitions.remove(transition)
