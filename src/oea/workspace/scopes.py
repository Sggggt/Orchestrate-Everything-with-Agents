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


class NativeScope:
    def __init__(self, owner, instance_id):
        self.owner, self.instance_id = owner, instance_id

    def refresh(self, paths):
        return self.owner.host.protect_workspace(paths, self.instance_id)

    def physical(self, roots):
        return tuple(root for root in roots if root in self.owner.physical)

    async def spawn(self, environment, launch, kind):
        owner = self.owner
        await owner.prepare(environment.paths, self.instance_id)
        while True:
            environment = replace(environment, paths=self.refresh(environment.paths))
            policy = environment.filesystem_policy()
            waiting = [future for roots, future, identity in owner.transitions if identity != self.instance_id and any(covers(policy, root) for root in roots)]
            if not waiting:
                break
            await asyncio.gather(*(asyncio.shield(future) for future in waiting))
        ready = asyncio.get_running_loop().create_future()
        ticket = {"policy": policy, "ready": ready, "kind": kind, "instance_id": self.instance_id}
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

    def initialize(self):
        roots = (*self.host.protected_storage_roots, *(root for roots in self.host.private_workspace_roots.values() for root in roots))
        self.physical = {root for root in roots if root.exists()}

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
