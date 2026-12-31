"""Read-only project review against an isolated synthetic Git repository."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from oea.contracts.configuration import ProjectWorkspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.workspace.environment import WorkspacePaths
from oea.workspace.git_review import inspect_changes, FILE_LIMIT, PATCH_LIMIT


@unittest.skipUnless(shutil.which("git"), "Git is unavailable")
class GitReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root / "review project"
        self.project.mkdir()
        self.git("init", "--initial-branch=main")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", *args], env=env, cwd=self.project, capture_output=True, check=True)

    def inspect(self, section=None, path=None, denied=()):
        with tempfile.TemporaryDirectory(dir=self.root) as scratch:
            paths = WorkspacePaths(self.project, Path(scratch), Path(scratch) / "outputs", denied_directories=denied)
            return inspect_changes({"section": section, "path": path, "git": shutil.which("git")}, paths)

    def save(self):
        self.git("add", ".")
        self.git("-c", "user.name=Reviewer", "-c", "user.email=review@example.org", "commit", "-m", "Initial")
        self.git("pack-refs", "--all")

    def test_staged_and_unstaged_are_independent_and_names_are_literal(self):
        name = "-example[1] 代码.py"
        source = self.project / name
        source.write_bytes(b"base\n")
        (self.project / "before").write_bytes(b"rename\n")
        (self.project / "remove").write_bytes(b"remove\n")
        self.save()
        self.git("mv", "before", "after")
        source.write_bytes(b"index\n")
        (self.project / "remove").unlink()
        self.git("add", ".")
        source.write_bytes(b"working copy\nsecond\n")
        (self.project / "new").write_bytes(b"new")
        index = self.project / ".git/index"
        previous = index.stat().st_mtime_ns, index.read_bytes()
        page = self.inspect()
        self.assertEqual(page["branch"], "main")
        by_name = {(item["section"], item["path"]): item for item in page["items"]}
        self.assertEqual(by_name["staged", "after"]["from"], "before")
        self.assertEqual(by_name["staged", "remove"]["status"], "D")
        self.assertEqual(by_name["staged", name]["added"], 1)
        self.assertEqual(by_name["unstaged", name]["added"], 2)
        self.assertEqual(by_name["untracked", "new"]["status"], "?")
        self.assertIn("-base\n+index", self.inspect("staged", name)["patch"])
        self.assertIn("-index\n+working copy", self.inspect("unstaged", name)["patch"])
        self.assertIn("-remove", self.inspect("staged", "remove")["patch"])
        self.assertEqual(self.inspect("staged", "after")["state"], "metadata")
        self.assertEqual(previous, (index.stat().st_mtime_ns, index.read_bytes()))

    def test_unborn_branch_and_no_arbitrary_file_read(self):
        (self.project / ".gitignore").write_bytes(b"ignored\n")
        (self.project / ".git/info/exclude").write_bytes(b"local\n")
        for name in ("ignored", "local", "new", "restricted"):
            (self.project / name).write_bytes(b"sample\n")
        denied = (self.project / "restricted",)
        self.assertEqual({item["path"] for item in self.inspect(denied=denied)["items"]}, {".gitignore", "new"})
        for path in ("ignored", "local", "restricted"):
            self.assertEqual(self.inspect("untracked", path, denied)["state"], "changed")
        self.git("add", "new", "restricted")
        self.assertEqual(self.inspect("untracked", "new")["state"], "changed")
        self.assertEqual(self.inspect("staged", "restricted", denied)["state"], "changed")
        self.assertIn("+sample", self.inspect("staged", "new")["patch"])

    def test_external_commands_never_run_and_non_text_files_have_no_patch(self):
        source = self.project / "sample.txt"
        source.write_bytes(b"initial\n")
        self.save()
        (self.project / ".gitattributes").write_bytes(b"*.txt filter=review diff=review\n")
        for name in ("diff.external", "filter.review.clean", "diff.review.textconv", "core.fsmonitor"):
            self.git("config", name, "echo invoked > review-marker")
        source.write_bytes(b"latest\n")
        (self.project / "binary").write_bytes(b"\0\xff")
        (self.project / "large").write_bytes(b"x" * (PATCH_LIMIT + 1))
        self.assertIn("+latest", self.inspect("unstaged", "sample.txt")["patch"])
        self.assertFalse((self.project / "review-marker").exists())
        self.assertEqual(self.inspect("untracked", "large"), {"state": "large"})
        self.assertEqual(self.inspect("untracked", "binary"), {"state": "binary"})
        shutil.move(self.project / ".git", self.root / "metadata")
        self.assertEqual(self.inspect()["state"], "not_git")

    def test_index_blob_size_is_independent_of_worktree_size(self):
        target = self.project / "tracked"
        target.write_bytes(b"x" * (FILE_LIMIT + 1))
        self.git("add", "tracked")
        target.write_bytes(b"small\n")
        self.assertEqual(self.inspect("staged", "tracked"), {"state": "large"})
        target.write_bytes(b"\0binary")
        self.git("add", "tracked")
        self.assertEqual(self.inspect("staged", "tracked"), {"state": "binary"})

    async def test_only_current_projects_and_native_execution(self):
        async with Host(self.root / "state") as host:
            await host.projects.create("Review", project_id="p", folder=self.project)
            call = host.registry.call
            self.assertTrue(host.registry.describe("projects.git_review")["read_only"])
            for entry in ("../sibling", ".git/config", str(self.project), "a//b", "a/../b"):
                with self.assertRaises(RuntimeFault) as caught:
                    await call("projects.git_review", {"project_id": "p", "path": entry, "section": "untracked"})
                self.assertEqual(caught.exception.code, "INVALID_REQUEST")
            with self.assertRaises(RuntimeFault):
                await call("projects.git_review", {"project_id": "p"}, origin_peer_id="other")
            with self.assertRaises(RuntimeFault) as caught:
                await call("projects.git_review", {"project_id": "p"}, provider_thread_id="thread")
            self.assertEqual(caught.exception.code, "PERMISSION_DENIED")
            with patch("oea.workspace.native.executable", side_effect=RuntimeFault("SANDBOX_UNAVAILABLE", "Unavailable")):
                with self.assertRaises(RuntimeFault) as caught:
                    await call("projects.git_review", {"project_id": "p"})
                self.assertEqual(caught.exception.code, "SANDBOX_UNAVAILABLE")
            async def change_folder(request):
                replacement = self.root / "replacement"
                replacement.mkdir()
                project = await host.projects.get("p")
                await host.projects.update("p", "Review", folder=replacement, expected_revision=project["revision"])
                return {"state": "ready", "items": []}

            with patch("oea.workspace.environment.ExecutionEnvironment.observe_files", side_effect=change_folder):
                with self.assertRaises(RuntimeFault) as caught:
                    await call("projects.git_review", {"project_id": "p"})
                self.assertEqual(caught.exception.code, "REVISION_CONFLICT")
            self.assertFalse(list((host.root / "workspaces").glob("review-*")))

    @unittest.skipUnless(os.getenv("OEA_TEST_NATIVE_COMPONENT"), "Native component is not configured")
    async def test_native_git_read_rechecks_grants_and_ignores_project_commands(self):
        private = self.project / "private"
        private.mkdir()
        (private / "hidden").write_bytes(b"hidden\n")
        (self.project / "example").write_bytes(b"visible\n")
        self.git("config", "--unset", "core.autocrlf")
        self.git("add", ".")
        settings = ProjectWorkspace(denied_directories=(private,), environment={"PATH": str(private)},
                                    write_scope="project", network="allow")
        with patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])):
            async with Host(self.root / "state") as host:
                await host.projects.create("Review", project_id="p", folder=self.project, workspace=settings)
                page = await host.registry.call("projects.git_review", {"project_id": "p"})
                self.assertEqual([item["path"] for item in page["items"]], ["example"])
                file = await host.projects.git_review("p", section="staged", path="example")
                self.assertIn("+visible", file["patch"])
                self.assertFalse(list((host.root / "workspaces").glob("review-*")))
