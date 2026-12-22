"""Regression tests for local desktop workbench UI helpers."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import httpx

from oea import AgentDefinition, Model
from oea.contracts.applications import ApplicationBinding, ApplicationGrant, OAP_VERSION
from oea.contracts.configuration import PROTOCOL_VERSION
from oea.plugins.contracts import MCP_SCHEMA, PLUGIN_SCHEMA
from oea.runtime.host import Host
from oea.web.app import create_app


class LocalUIHelperTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-local-ui-")
        self.root = Path(self.temporary.name)
        self.state_dir = self.root / "state"
        self.external = self.root / "external"
        self.external.mkdir()
        self.host = Host(self.state_dir)
        await self.host.__aenter__()
        self.app = create_app(host=self.host)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.project = await self.host.projects.create("Workspace", project_id="p")
        self.headers = {
            "Authorization": "Bearer " + self.app.state.token,
            "X-OEA-Protocol-Version": PROTOCOL_VERSION,
        }
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://127.0.0.1:8890",
            headers=self.headers,
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        await self.host.aclose()
        self.temporary.cleanup()

    async def test_ui_routes_require_local_auth_and_picker_remembers_directory_only_on_select(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:8890") as raw:
            res = await raw.post("/api/ui/pick", json={"mode": "folder", "category": "test"})
            self.assertEqual(res.status_code, 401)

        chosen = self.external / "picked"
        chosen.mkdir()
        with patch("oea.web.local_ui.pick_local_path", return_value=None):
            cancelled = (await self.client.post("/api/ui/pick", json={"mode": "folder", "category": "workspace_dir"})).json()["result"]
            self.assertTrue(cancelled["cancelled"])
            self.assertIsNone(cancelled["path"])

        seen_initial = []

        def fake_pick(mode, **kwargs):
            seen_initial.append(kwargs.get("initial_dir"))
            return str(chosen)

        with patch("oea.web.local_ui.pick_local_path", side_effect=fake_pick):
            first = (await self.client.post("/api/ui/pick", json={"mode": "folder", "category": "workspace_dir"})).json()["result"]
            self.assertFalse(first["cancelled"])
            self.assertEqual(first["path"], str(chosen))
            await self.client.post("/api/ui/pick", json={"mode": "folder", "category": "workspace_dir"})
            self.assertEqual(seen_initial[1], str(chosen))

    async def test_plugin_inspect_upload_catalog_preview_and_export_zip(self):
        pkg = self.external / "sample-plugin"
        (pkg / "skills" / "helper").mkdir(parents=True)
        (pkg / "plugin.json").write_text(json.dumps({
            "$schema": PLUGIN_SCHEMA,
            "name": "sample-kit",
            "version": "1.2.0",
            "description": "Synthetic plugin package",
        }), encoding="utf-8")
        (pkg / "mcp.json").write_text(json.dumps({
            "$schema": MCP_SCHEMA,
            "mcpServers": {"docs": {"type": "streamable-http", "url": "https://docs.example.invalid/mcp"}},
        }), encoding="utf-8")
        (pkg / "skills" / "helper" / "SKILL.md").write_text("---\nname: helper\ndescription: Synthetic helper skill\n---\n# Helper\n", encoding="utf-8")

        folder_info = (await self.client.post("/api/ui/plugins/inspect", json={"source": str(pkg)})).json()["result"]
        self.assertEqual(folder_info["name"], "sample-kit")
        self.assertEqual(folder_info["version"], "1.2.0")
        self.assertEqual({c["kind"] for c in folder_info["components"]}, {"mcp", "skill"})

        zip_path = self.external / "sample-kit.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            for item in pkg.rglob("*"):
                if item.is_file():
                    archive.write(item, item.relative_to(pkg).as_posix())

        uploaded = (await self.client.post(
            "/api/ui/plugins/upload?filename=sample-kit.zip",
            content=zip_path.read_bytes(),
            headers={**self.headers, "Content-Type": "application/zip"},
        )).json()["result"]
        self.assertEqual(uploaded["preview"]["name"], "sample-kit")

        catalog_file = self.external / "catalog.json"
        catalog_file.write_text(json.dumps({
            "name": "Local Catalog",
            "plugins": [{"id": "sample-kit", "name": "sample-kit", "version": "1.2.0", "source": "sample-plugin"}],
        }), encoding="utf-8")
        catalog_info = (await self.client.post("/api/ui/plugins/inspect-catalog", json={"source": str(catalog_file)})).json()["result"]
        self.assertEqual(catalog_info["suggested_name"], "Local Catalog")
        self.assertEqual(catalog_info["entry_count"], 1)

        built = await self.host.plugins.build("exported-kit", [], [], "export-key-1", portable=True)
        save_dest = self.external / "out" / "exported-kit.zip"
        saved = (await self.client.post("/api/ui/plugins/export-zip", json={"path": built["path"], "save_to": str(save_dest)})).json()["result"]
        self.assertTrue(Path(saved["path"]).is_file())
        with zipfile.ZipFile(saved["path"]) as archive:
            self.assertIn("plugin.json", archive.namelist())

        download_res = await self.client.post("/api/ui/plugins/export-zip", json={"path": built["path"]})
        self.assertEqual(download_res.status_code, 200)
        self.assertEqual(download_res.headers["content-type"], "application/zip")

    async def test_mcp_local_inspect_json_client_import_and_config_merge(self):
        cfg_file = self.external / "client-mcp.json"
        cfg_file.write_text(json.dumps({
            "mcpServers": {
                "notes": {"url": "https://notes.example.invalid/mcp", "headers": {"Authorization": "Bearer secret-token-value"}},
                "oea": {"command": "oea", "args": ["mcp"]},
            }
        }), encoding="utf-8")
        candidates = (await self.client.post("/api/ui/mcp/client-candidates", json={
            "config_path": str(cfg_file),
        })).json()["result"]
        by_name = {item["name"]: item for item in candidates["items"]}
        self.assertTrue(by_name["notes"]["importable"])
        self.assertTrue(by_name["notes"]["has_credentials"])
        self.assertFalse(by_name["oea"]["importable"])

        imported = (await self.client.post("/api/ui/mcp/import-client", json={
            "config_path": str(cfg_file), "server_names": ["notes"],
        })).json()["result"]
        self.assertEqual(len(imported["imported"]), 1)
        self.assertNotIn("project_id", imported["imported"][0]["definition"])
        self.assertNotIn("secret-token-value", json.dumps(imported))

        local_preview = (await self.client.post("/api/ui/mcp/inspect-local", json={
            "path": str(cfg_file),
        })).json()["result"]
        self.assertEqual(local_preview["mode"], "mcp_servers_json")

    async def test_removed_client_configuration_install_route_is_unavailable(self):
        response = await self.client.post("/api/ui/clients/configure", json={"client": "codex", "action": "apply"})
        self.assertEqual(response.status_code, 404)

    async def test_installable_clients_and_discovery_follow_manifests(self):
        installed = (await self.client.get("/api/ui/clients")).json()["result"]["items"]
        clients = {row["id"]: row["name"] for row in installed}
        self.assertEqual(clients["codex"], "Codex")
        self.assertEqual(clients["antigravity"], "Antigravity")
        found = (await self.client.get("/api/ui/mcp/detect-clients")).json()["result"]["items"]
        self.assertTrue(set(clients) <= {row["id"] for row in found})

    async def test_provider_logos_require_an_enabled_revision_and_local_login(self):
        providers = (await self.client.post("/api/ui/conversation", json={
            "op": "provider.list", "args": {"project_id": "p"}})).json()["result"]["items"]
        for product in providers:
            asset = await self.client.get(product["logo"])
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.headers["content-type"], "image/png")
            self.assertTrue(asset.content.startswith(b"\x89PNG"))
        url = providers[0]["logo"]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=self.client.base_url) as guest:
            self.assertEqual((await guest.get(url)).status_code, 401)
        row = await self.host.plugins.get("provider-" + providers[0]["id"])
        await self.host.plugins.set_enabled(row["id"], False, row["revision"])
        self.assertEqual((await self.client.get(url)).status_code, 404)

    async def test_client_install_requires_management_auth_and_rejects_arbitrary_paths(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:8890") as raw:
            denied = await raw.post("/api/ui/clients/install", json={"client": "codex"})
            self.assertEqual(denied.status_code, 401)
        with patch("oea.web.local_ui.install_integration") as install:
            for body in ({"client": "other"}, {"client": "codex", "data_dir": str(self.external)}):
                response = await self.client.post("/api/ui/clients/install", json=body)
                self.assertEqual(response.status_code, 400)
            install.assert_not_called()

    async def test_client_install_uses_shared_installer_and_current_host_with_backed_up_replacement(self):
        profile = self.external / "profile"
        with patch("pathlib.Path.home", return_value=profile), patch.dict("os.environ", {
            "OEA_HOME": str(self.external / "oea-home"), "CODEX_HOME": str(profile / ".codex")
        }):
            for client in ("codex", "antigravity"):
                first = await self.client.post("/api/ui/clients/install", json={"client": client})
                self.assertEqual(first.status_code, 200)
                receipt = first.json()["result"]
                self.assertTrue(receipt["installed"])
                plugin = Path(receipt["plugin_path"])
                config = plugin / ("mcp.json" if client == "codex" else "mcp_config.json")
                server = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["oea"]
                self.assertEqual(server["args"], ["mcp", "--data-dir", str(self.host.root)])
                repeated = await self.client.post("/api/ui/clients/install", json={"client": client})
                self.assertTrue(repeated.json()["result"]["reused"])
                custom = plugin / "skills/orchestrate-everything-with-agents/SKILL.md"
                custom.write_text("Local customization", encoding="utf-8")
                conflict = await self.client.post("/api/ui/clients/install", json={"client": client})
                self.assertEqual(conflict.json()["error"]["code"], "INTEGRATION_CONFLICT")
                self.assertEqual(custom.read_text(encoding="utf-8"), "Local customization")
                replaced = await self.client.post("/api/ui/clients/install", json={"client": client, "replace": True})
                self.assertEqual(replaced.status_code, 200)
                backups = [Path(p) for p in replaced.json()["result"]["backup_paths"]]
                self.assertTrue(any((p / "skills/orchestrate-everything-with-agents/SKILL.md").read_text(encoding="utf-8") == "Local customization" for p in backups if p.is_dir()))

    async def test_skill_inspect_local_accepts_file_or_folder(self):
        skill_dir = self.external / "my-skill"
        (skill_dir / "references").mkdir(parents=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text("---\nname: demo-skill\ndescription: Synthetic skill description\n---\n# Demo\n", encoding="utf-8")
        (skill_dir / "references" / "guide.md").write_text("guide", encoding="utf-8")

        from_file = (await self.client.post("/api/ui/skills/inspect-local", json={"path": str(skill_md)})).json()["result"]
        self.assertEqual(from_file["name"], "demo-skill")
        self.assertEqual(from_file["directory"], str(skill_dir.resolve()))
        self.assertIn("references/guide.md", from_file["files"])

    async def test_application_status_reflects_real_oap_connection_and_rotation(self):
        profile = await self.host.model_profiles.save("Main", Model(base_url="https://model.invalid/v1", model="synthetic"))
        await self.host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=profile["id"]))
        created = await self.host.applications.create("Local Companion")
        app_id = created["application"]["id"]
        token = created["credential"]

        # 1. Before any binding -> pending_grant
        s1 = (await self.client.get(f"/api/ui/applications/{app_id}/status")).json()["result"]
        self.assertEqual(s1["status"], "pending_grant")
        self.assertEqual(s1["label"], "待授权")

        # 2. After binding -> pending_connection (NOT verified just because registered!)
        await self.host.applications.bind(ApplicationBinding(app_id=app_id, project_id="p", agent_id="worker", grant=ApplicationGrant()))
        s2 = (await self.client.get(f"/api/ui/applications/{app_id}/status")).json()["result"]
        self.assertEqual(s2["status"], "pending_connection")
        self.assertEqual(s2["label"], "待应用连接")

        # 3. After real OAP authenticated call -> verified
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://127.0.0.1:8890",
            headers={"Authorization": "Bearer " + token, "X-OAP-Version": OAP_VERSION},
        ) as oap_client:
            agents_res = await oap_client.get("/api/oap/v1/agents")
            self.assertEqual(agents_res.status_code, 200)

        s3 = (await self.client.get(f"/api/ui/applications/{app_id}/status")).json()["result"]
        self.assertEqual(s3["status"], "verified")
        self.assertEqual(s3["label"], "已验证接入")

        # 4. After key rotation -> returns to pending_connection until new key connects
        await self.host.applications.rotate_credential(app_id, expected_revision=created["application"]["revision"])
        s4 = (await self.client.get(f"/api/ui/applications/{app_id}/status")).json()["result"]
        self.assertEqual(s4["status"], "pending_connection")

        # 5. Writing app config file works outside host state
        cfg_dest = self.external / "app-cfg" / "oea-oap-connection.json"
        written = (await self.client.post("/api/ui/applications/write-config", json={
            "target_path": str(cfg_dest),
            "config": {"app_id": app_id, "protocol_version": "1.0"},
        })).json()["result"]
        self.assertTrue(Path(written["path"]).is_file())

    async def test_skills_mcp_and_plugins_scope_rules(self):
        from oea.contracts.errors import RuntimeFault
        await self.host.projects.create("Second Workspace", project_id="q")

        # 1. Skill defaults to global and can toggle to project-private via skills.set_scope
        skill_dir = self.external / "global-skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: shared-skill\ndescription: Global skill\n---\n# Shared\n", encoding="utf-8")
        reg_skill = await self.host.skills.register_directory(skill_dir)
        self.assertIsNone(reg_skill["definition"]["project_id"])

        # 2. MCP has no project_id field (always global)
        cfg_file = self.external / "global-mcp.json"
        cfg_file.write_text(json.dumps({
            "mcpServers": {"shared-mcp": {"url": "https://shared.example.invalid/mcp"}}
        }), encoding="utf-8")
        imported = (await self.client.post("/api/ui/mcp/import-client", json={
            "config_path": str(cfg_file), "server_names": ["shared-mcp"],
        })).json()["result"]
        self.assertEqual(len(imported["imported"]), 1)
        self.assertNotIn("project_id", imported["imported"][0]["definition"])

        # 3. Plugin has no project_id field (always global) and its owned skill is locked global
        pkg = self.external / "global-plugin"
        (pkg / "skills" / "kit-skill").mkdir(parents=True)
        (pkg / "plugin.json").write_text(json.dumps({
            "$schema": PLUGIN_SCHEMA,
            "name": "global-kit",
            "version": "1.0.0",
            "description": "Global synthetic plugin",
        }), encoding="utf-8")
        (pkg / "skills" / "kit-skill" / "SKILL.md").write_text("---\nname: kit-skill\ndescription: Kit skill\n---\n# Kit\n", encoding="utf-8")
        installed = await self.host.plugins.install(str(pkg), "global-kit-1")
        self.assertNotIn("project_id", installed)
        kit_skill_id = next(c["skill_id"] for c in installed["components"] if c["kind"] == "skill")

        self.assertIn("shared-mcp", {row["definition"]["id"] for row in (await self.host.mcp.list())["items"]})
        self.assertIn("global-kit", {row["id"] for row in (await self.host.plugins.list())["items"]})
        for scope in (None, "p", "q"):
            skill_ids = {row["definition"]["id"] for row in (await self.host.skills.list(scope))["items"]}
            self.assertIn("shared-skill", skill_ids)
            self.assertIn(kit_skill_id, skill_ids)

        # Standalone skill can switch to project-private "p" (hidden from "q" and global-only listing)
        scoped = await self.host.skills.set_scope("shared-skill", "p", reg_skill["revision"])
        self.assertEqual(scoped["definition"]["project_id"], "p")
        self.assertIn("shared-skill", {row["definition"]["id"] for row in (await self.host.skills.list("p"))["items"]})
        self.assertNotIn("shared-skill", {row["definition"]["id"] for row in (await self.host.skills.list("q"))["items"]})

        # Plugin-owned skill cannot become project-private
        with self.assertRaises(RuntimeFault) as locked:
            await self.host.skills.set_scope(kit_skill_id, "p", 1)
        self.assertEqual(locked.exception.code, "PERMISSION_DENIED")

        # Global build accepts global skills and rejects project-private skills
        with self.assertRaises(RuntimeFault):
            await self.host.plugins.build("bad-export", ["shared-mcp"], ["shared-skill"], "bad-export-1", portable=True)
        await self.host.skills.set_scope("shared-skill", None, scoped["revision"])
        built = await self.host.plugins.build("global-export", ["shared-mcp"], ["shared-skill"], "global-export-1", portable=True)
        self.assertTrue(Path(built["path"]).is_dir())
