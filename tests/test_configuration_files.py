"""TOML edits retain typed workspace semantics and use the shared operation registry."""

from pathlib import Path
import tempfile
import unittest

from oea.catalog.configuration_files import ConfigurationFiles
from oea.contracts.configuration import Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host


class ConfigurationFileTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_workspace_roundtrip_preserves_hidden_fields_and_inheritance(self):
        original = Workspace(shell=("shell","-c"), environment={"CUSTOM":"preserved"},
                             shared_changes=False, command_output_bytes=32768)
        rendered = await ConfigurationFiles.render("workspace",original.model_dump(mode="json"))
        self.assertEqual(rendered["filename"],"config.toml")
        self.assertIn("[workspace]",rendered["content"])
        self.assertNotIn("write_scope =",rendered["content"])
        parsed = await ConfigurationFiles.parse("workspace",rendered["content"])
        self.assertEqual(Workspace.model_validate(parsed["value"]),original)

    async def test_comments_literal_paths_and_explicit_empty_write_list(self):
        source = "# A local edit\n[workspace]\nwrite_scope='configured'\nwritable_directories=[]\nreferences=['C:\\Example\\input']\nnetwork='allow'\n"
        parsed = await ConfigurationFiles.parse("workspace",source)
        self.assertEqual(parsed["value"]["write_scope"],"configured")
        self.assertEqual(parsed["value"]["writable_directories"],[])
        self.assertEqual(parsed["value"]["references"],[str(Path(r"C:\Example\input"))])

    async def test_invalid_toml_and_fields_are_reported_without_source_values(self):
        for source in ("[workspace]\nnetwork = [", "[workspace]\nunknown='private-input'", "[workspace]\nnetwork='private-input'"):
            with self.subTest(source=source), self.assertRaises(RuntimeFault) as failed:
                await ConfigurationFiles.parse("workspace",source)
            self.assertEqual(failed.exception.code,"INVALID_REQUEST")
            self.assertNotIn("private-input",str(failed.exception.as_dict()))

    async def test_project_contract_rejects_agent_only_options(self):
        with self.assertRaises(RuntimeFault):
            await ConfigurationFiles.parse("project_workspace","[workspace]\ninherit_project=false\n")

    async def test_format_operations_do_not_save_or_expand_project_permissions(self):
        with tempfile.TemporaryDirectory(prefix="oea-config-file-") as directory:
            async with Host(Path(directory) / "state") as host:
                project = await host.projects.create("Example",project_id="example")
                rendered = await host.registry.call("configuration.render",{"kind":"project_workspace","value":project["workspace"]})
                parsed = await host.registry.call("configuration.parse",{"kind":"project_workspace","content":rendered["content"].replace('write_scope = "configured"','write_scope = "project"')})
                self.assertEqual(parsed["value"]["write_scope"],"project")
                self.assertEqual((await host.projects.get("example"))["workspace"]["write_scope"],"configured")
