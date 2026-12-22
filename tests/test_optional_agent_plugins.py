"""Build the optional plugins in a clean directory and exercise the packaged interfaces."""

import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from oea import RuntimeFault, __version__
from oea.runtime.host import Host
from scripts.build_agent_plugins import build, build_archive


def load_entry(path, name):
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)])
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {name: module}):
        spec.loader.exec_module(module)
    return module


class OptionalAgentPlugins(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "plugins"
        build(self.output)

    def test_release_archive_contains_exact_installable_outputs(self):
        path = self.root / "plugins.zip"
        build_archive(path)
        with ZipFile(path) as archive:
            expected = {p.relative_to(self.output).as_posix(): p.read_bytes()
                        for p in self.output.rglob("*") if p.is_file()}
            self.assertEqual(set(archive.namelist()), set(expected))
            for name, content in expected.items():
                self.assertEqual(archive.read(name), content)

    async def test_zip_installation_and_isolated_provider_imports(self):
        host = await self.enterAsyncContext(Host(self.root / "state"))
        claude = host.providers.registry["claude-code"]
        packages = self.output / "packages"
        for product in ("deepseek-harness", "hermes"):
            archive, = packages.glob(f"provider-{product}-*.zip")
            with ZipFile(archive) as package:
                self.assertIsNone(package.testzip())
                self.assertIn("LICENSE", package.namelist())
            result = await host.plugins.install(str(archive), "install-" + product)
            self.assertTrue(result["enabled"])
            entry = host.providers.registry[product]
            plugin = load_entry(entry.root / "provider.py", "oea_provider")
            self.assertTrue(entry.spec.isolated)
            self.assertTrue(issubclass(plugin.Provider, plugin.ACP))
            self.assertTrue((entry.root / "adapter/bridge.py").is_file())
        self.assertEqual(claude, host.providers.registry["claude-code"])

    async def test_hermes_checks_cwd_before_reopening_an_unlisted_empty_session(self):
        archive, = (self.output / "packages").glob("provider-hermes-*.zip")
        with ZipFile(archive) as package:
            package.extractall(self.root)
        module = load_entry(self.root / "provider.py", "oea_provider")
        provider = module.Provider(project="example", provider="hermes", directory=self.root,
                                   emit=AsyncMock(), executable=())
        self.addAsyncCleanup(provider.close)
        provider.capabilities = {"loadSession": True, "sessionCapabilities": {"list": {}}}
        db = sqlite3.connect(self.root / "state.db")
        try:
            with db:
                db.execute("CREATE TABLE sessions(id TEXT, cwd TEXT, source TEXT, message_count INTEGER)")
                db.executemany("INSERT INTO sessions VALUES(?, ?, 'acp', ?)", [
                    ("empty", str(self.root), 0), ("other", str(self.output), 0), ("unlisted", str(self.root), 1)])
        finally:
            db.close()
        with patch.dict("os.environ", HERMES_HOME=str(self.root)):
            with patch.object(provider, "rpc") as rpc:
                rpc.request = AsyncMock(return_value={"sessions": []})
                await provider.check_session("empty")
                for tid in ("other", "unlisted", "missing"):
                    with self.assertRaises(RuntimeFault) as fault:
                        await provider.check_session(tid)
                    self.assertEqual(fault.exception.code, "NOT_FOUND")

    def test_client_packages_and_harness_install_preserve_custom_patches(self):
        clients = self.output / "clients"
        claude = json.loads((clients / "claude-code/oea/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
        hermes = json.loads((clients / "hermes/oea/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual((claude["version"], hermes["version"]), (__version__, __version__))
        for name in ("claude-code", "deepseek-harness", "hermes"):
            skill = clients / name / "oea/skills/orchestrate-everything-with-agents"
            for doc in ("SKILL.md", "workflows/collaboration.md", "references/protocol.md"):
                self.assertTrue((skill / doc).is_file())
        installer = load_entry(self.output / "install_harness.py", "install_harness")
        home = self.root / "harness"
        profile = home / "profiles/desktop/cordis.patch.yml"
        profile.parent.mkdir(parents=True)
        client = clients / "deepseek-harness/oea"
        with patch.object(installer.shutil, "which", return_value=sys.executable):
            profile.write_text("- id: custom\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                installer.install(home, client)
            self.assertEqual(profile.read_text(encoding="utf-8"), "- id: custom\n")
            self.assertFalse((home / "skills").exists())
            profile.write_text("[]\n", encoding="utf-8")
            installer.install(home, client)
            installer.install(home, client)
            entry, = json.loads(profile.read_text(encoding="utf-8"))
            self.assertEqual(entry["insert"][0]["config"]["command"], sys.executable)
            self.assertTrue((home / "skills/orchestrate-everything-with-agents/SKILL.md").is_file())
        with self.assertRaises(FileExistsError):
            build(self.output)
