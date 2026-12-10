"""Host development defaults and explicit filesystem restrictions share a policy."""

from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oea.contracts.applications import ApplicationGrant, ExecutionScope
from oea.contracts.configuration import AgentDefinition, ProjectWorkspace, Workspace, Manager, manager_snapshot
from oea.applications.execution import assemble
from oea.contracts.errors import RuntimeFault
from oea.workspace.environment import WorkspacePaths, ExecutionEnvironment, intersect_workspace


class HostEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-environment-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.state = self.root / "state"
        self.settings = Workspace(sandbox="trusted").resolved()
        self.paths = WorkspacePaths.prepare(self.settings, "one", "run", self.state)

    def test_defaults_read_host_but_only_write_private_directories(self):
        outside = self.root / "source.txt"
        self.assertEqual((self.settings.read_scope, self.settings.environment_mode, self.settings.network), ("host", "host", "allow"))
        self.assertEqual(self.settings.write_scope, "configured")
        self.assertEqual(self.paths.resolve(str(outside)), outside)
        with self.assertRaises(RuntimeFault):
            self.paths.resolve(str(outside), write=True)
        self.paths.resolve("result.txt", write=True)
        with self.assertRaises(RuntimeFault):
            self.paths.resolve(str(self.state / "oea.sqlite"))
        other = WorkspacePaths.prepare(self.settings, "two", "run", self.state)
        with self.assertRaises(RuntimeFault):
            self.paths.resolve(str(other.work_dir / "private.txt"))

    def test_project_write_scope_is_explicit_and_excludes_other_write_directories(self):
        project, extra = self.root / "project", self.root / "extra"
        project.mkdir()
        settings = Workspace(project=project, write_scope="project", writable_directories=(extra,), sandbox="trusted").resolved()
        paths = WorkspacePaths.prepare(settings, "writer", "run", self.state)
        self.assertEqual(paths.resolve(str(project / "source.txt"), write=True), project / "source.txt")
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(extra / "result.txt"), write=True)
        self.assertEqual(settings.writable_directories, (extra,))
        self.assertEqual(paths.writable_directories, ())

    def test_project_write_requires_a_bound_project(self):
        with self.assertRaises(RuntimeFault) as failed:
            WorkspacePaths.prepare(Workspace(write_scope="project").resolved(), "writer", "run", self.state)
        self.assertEqual(failed.exception.code, "WORKSPACE_UNAVAILABLE")

    def test_explicit_custom_write_scope_can_clear_inherited_writes(self):
        defaults = ProjectWorkspace(write_scope="project", writable_directories=(self.root / "shared",))
        inherited = Workspace().resolved(defaults)
        self.assertEqual(inherited.write_scope, "project")
        explicit = Workspace(write_scope="configured").resolved(defaults)
        self.assertEqual(explicit.write_scope, "configured")
        self.assertEqual(explicit.writable_directories, ())
        legacy = Workspace.model_validate({"writable_directories": []}).resolved(ProjectWorkspace(writable_directories=(self.root / "shared",)))
        self.assertEqual(legacy.writable_directories, (self.root / "shared",))

    def test_changing_write_mode_intersects_the_original_scope(self):
        project = self.root / "project"
        project.mkdir()
        selected = project / "selected"
        before = Workspace(project=project, write_scope="project", sandbox="trusted").resolved()
        paths = WorkspacePaths.prepare(before, "writer", "run", self.state)
        after = before.model_copy(update={"write_scope":"configured", "writable_directories":(selected,)})
        narrowed, _ = intersect_workspace(paths, before, after)
        self.assertEqual(narrowed.resolve(str(selected / "allowed.txt"),write=True), selected / "allowed.txt")
        with self.assertRaises(RuntimeFault):
            narrowed.resolve(str(project / "other.txt"),write=True)
        original = WorkspacePaths.prepare(after,"other","run",self.state)
        retained, _ = intersect_workspace(original,after,before)
        with self.assertRaises(RuntimeFault):
            retained.resolve(str(project / "other.txt"),write=True)

    def test_raw_legacy_workspace_retains_explicit_write_directories(self):
        custom = self.root / "custom"
        paths = WorkspacePaths.prepare(Workspace(writable_directories=(custom,),sandbox="trusted"),"legacy","run",self.state)
        self.assertEqual(paths.resolve(str(custom / "result.txt"),write=True),custom / "result.txt")

    def test_application_grants_intersect_active_project_writes(self):
        project, extra = self.root / "project", self.root / "inactive-extra"
        source = AgentDefinition(id="worker",name="Worker",workspace=Workspace(project=project,read_scope="configured",write_scope="project",writable_directories=(extra,)))
        grant = ApplicationGrant(workspace=Workspace(inherit_project=False,references=(extra,),writable_directories=(project / "allowed",extra)))
        effective = assemble(source,grant,ProjectWorkspace(),None)
        self.assertEqual(effective.workspace.writable_directories,(project / "allowed",))
        self.assertEqual(effective.workspace.references,())
        with self.assertRaises(ValueError):
            ApplicationGrant(workspace=Workspace(inherit_project=False,write_scope="project"))

    def test_deny_is_shared_by_file_resolver_and_native_request(self):
        blocked = self.root / "blocked"
        paths = replace(self.paths, writable_directories=(blocked / "child",), denied_directories=(blocked,))
        for write in (False, True):
            with self.assertRaises(RuntimeFault):
                paths.resolve(str(blocked / "child" / "data"), write=write)
        policy = ExecutionEnvironment(paths, self.settings).filesystem_policy(())
        self.assertIn(str(blocked), policy["denied"])
        self.assertNotIn(str(blocked / "child"), policy["readwrite"])
        self.assertIn(str(self.state), policy["denied"])
        self.assertIn(str(self.paths.work_dir), policy["readwrite"])

    def test_revocation_intersects_modes_and_unions_denies(self):
        current = self.settings.model_copy(update={"read_scope": "configured", "environment_mode": "isolated", "network": "deny", "denied_directories": (self.root / "blocked",)})
        paths, settings = intersect_workspace(self.paths, self.settings, current)
        self.assertEqual((settings.read_scope, settings.environment_mode, settings.network), ("configured", "isolated", "deny"))
        self.assertFalse(any(self.root.is_relative_to(root) for root in paths.readable_roots))
        self.assertEqual(paths.denied_directories, (self.root / "blocked",))
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(self.root / "source"))

    def test_host_sdk_configuration_and_private_cache_without_controller_secrets(self):
        environment = ExecutionEnvironment(self.paths, self.settings)
        with patch.dict(os.environ, {"HOME": str(self.root), "JAVA_HOME": str(self.root / "jdk"), "LD_LIBRARY_PATH": str(self.root / "lib"), "OPENAI_API_KEY": "secret", "MCP_TOKEN": "secret", "OEA_TOKEN": "secret"}):
            variables = environment.variables()
        self.assertEqual(variables["HOME"], str(self.root))
        self.assertEqual(variables["LD_LIBRARY_PATH"], str(self.root / "lib"))
        self.assertEqual(variables["JAVA_HOME"], str(self.root / "jdk"))
        self.assertTrue(Path(variables["PIP_CACHE_DIR"]).is_relative_to(self.paths.work_dir))
        self.assertFalse({"OPENAI_API_KEY", "MCP_TOKEN", "OEA_TOKEN"} & variables.keys())
        explicit = ExecutionEnvironment(self.paths, self.settings.model_copy(update={"environment": {"JAVA_HOME": "custom"}}))
        self.assertEqual(explicit.variables()["JAVA_HOME"], "custom")

    def test_application_and_manager_do_not_inherit_host_defaults(self):
        definition = AgentDefinition(id="worker", name="Worker", manager=Manager())
        grant = ApplicationGrant(workspace=Workspace(inherit_project=False))
        effective = assemble(definition, grant, ProjectWorkspace(), None)
        self.assertEqual((effective.workspace.read_scope, effective.workspace.environment_mode, effective.workspace.network), ("configured", "isolated", "deny"))
        scope = ExecutionScope(source="application", app_id="app", binding_id="binding", conversation_id="conversation")
        paths = WorkspacePaths.prepare(effective.workspace, "app-instance", "run", self.state, scope=scope)
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(self.root / "source"))
        self.assertEqual(paths.readable_roots, ())
        manager = manager_snapshot(definition)
        self.assertEqual((manager.workspace.read_scope, manager.workspace.environment_mode, manager.workspace.network), ("configured", "isolated", "deny"))
        self.assertFalse(manager.tools.local)
        with self.assertRaises(ValueError):
            ApplicationGrant(workspace=Workspace(inherit_project=False, read_scope="host"))

    def test_linux_root_policy_preserves_private_virtual_filesystems(self):
        paths = replace(self.paths, readable_roots=(Path("/"),))
        with patch("oea.workspace.environment.sys.platform", "linux"), patch("oea.workspace.environment.linux_host_mounts", return_value=(Path("/usr"), Path("/home"))):
            policy = ExecutionEnvironment(paths, self.settings).filesystem_policy(())
        self.assertNotIn(str(Path("/")), policy["readonly"])
        self.assertNotIn(str(Path("/proc")), policy["readonly"])
        self.assertNotIn(str(Path("/dev")), policy["readonly"])
        self.assertIn(str(Path("/usr")), policy["readonly"])

    def test_linux_host_mounts_delegate_only_readable_traversable_top_level_entries(self):
        from oea.workspace.environment import linux_host_mounts
        directories = {name:self.root / name for name in ("usr","lost+found","root","no-traverse","execute-only","proc","dev","sys")}
        for path in directories.values():
            path.mkdir()
        readable,blocked = self.root / "readable.txt",self.root / "blocked.txt"
        readable.write_bytes(b"public")
        blocked.write_bytes(b"private")
        granted = {directories["usr"]:os.R_OK | os.X_OK,directories["no-traverse"]:os.R_OK,
                   directories["execute-only"]:os.X_OK,readable:os.R_OK}
        entries = (*directories.values(),readable,blocked)
        explicit, runtime, denied = (self.root / name for name in ("configured","runtime","excluded"))
        paths = replace(self.paths,readable_roots=(Path("/"),),reference_dirs=(explicit,),denied_directories=(denied,))
        linux_host_mounts.cache_clear()
        self.addCleanup(linux_host_mounts.cache_clear)
        with patch.object(Path,"iterdir",return_value=iter(entries)) as listed,patch("oea.workspace.environment.os.access",side_effect=lambda path,mode: granted.get(path,0) & mode == mode) as access,patch("oea.workspace.environment.sys.platform","linux"):
            self.assertEqual(linux_host_mounts(),(directories["usr"],readable))
            policy = ExecutionEnvironment(paths,self.settings).filesystem_policy((str(runtime),))
        self.assertEqual(listed.call_count,1)
        self.assertEqual(access.call_count,7)
        self.assertIn(str(directories["usr"]),policy["readonly"])
        self.assertIn(str(readable),policy["readonly"])
        for name in ("lost+found","root","no-traverse","execute-only","proc","dev","sys"):
            self.assertNotIn(str(directories[name]),policy["readonly"])
        self.assertNotIn(str(blocked),policy["readonly"])
        self.assertIn(str(explicit),policy["readonly"])
        self.assertIn(str(runtime),policy["readonly"])
        self.assertIn(str(denied),policy["denied"])

    def test_read_scope_intersection_retains_only_current_read_grants(self):
        source = self.root / "reference"
        narrowed = self.settings.model_copy(update={"read_scope":"configured", "references":(source,)})
        paths, settings = intersect_workspace(self.paths, self.settings, narrowed)
        self.assertEqual(paths.resolve(str(source / "file.txt")), source / "file.txt")
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(source / "file.txt"), write=True)
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(self.root / "other.txt"))
        restricted = Workspace(read_scope="configured", references=(source,)).resolved()
        old_paths = WorkspacePaths.prepare(restricted, "one", "run", self.state)
        paths, settings = intersect_workspace(old_paths, restricted, self.settings)
        self.assertEqual(paths.resolve(str(source / "file.txt")), source / "file.txt")
        with self.assertRaises(RuntimeFault):
            paths.resolve(str(self.root / "other.txt"))

    def test_configured_policy_does_not_require_redundant_state_deny(self):
        host_policy = ExecutionEnvironment(self.paths, self.settings).filesystem_policy(())
        self.assertIn(str(self.state), host_policy["denied"])
        configured = Workspace(read_scope="configured", environment_mode="isolated").resolved()
        paths = WorkspacePaths.prepare(configured, "one", "run", self.state)
        policy = ExecutionEnvironment(paths, configured).filesystem_policy(())
        self.assertNotIn(str(self.state), policy["denied"])
        grant = ApplicationGrant().workspace
        scope = ExecutionScope(source="application", app_id="app", binding_id="binding", conversation_id="conversation")
        paths = WorkspacePaths.prepare(grant, "app-instance", "run", self.state, scope=scope)
        policy = ExecutionEnvironment(paths, grant).filesystem_policy(())
        self.assertNotIn(str(self.state), policy["denied"])
