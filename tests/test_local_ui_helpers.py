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

        codex_toml = self.external / "config.toml"
        codex_toml.write_text('model = "default"\n\n[mcp_servers.other]\ncommand = "demo"\n', encoding="utf-8")
        applied = (await self.client.post("/api/ui/clients/configure", json={
            "client": "codex", "action": "apply", "target_path": str(codex_toml),
        })).json()["result"]
        self.assertEqual(applied["config_path"], str(codex_toml.resolve()))
        merged_text = codex_toml.read_text(encoding="utf-8")
        self.assertIn('[mcp_servers.other]', merged_text)
        self.assertIn('[mcp_servers.oea]', merged_text)

        ag_json = self.external / "mcp_config.json"
        ag_json.write_text(json.dumps({"mcpServers": {"keep": {"command": "echo"}}}), encoding="utf-8")
        await self.client.post("/api/ui/clients/configure", json={
            "client": "antigravity", "action": "apply", "target_path": str(ag_json),
        })
        merged_json = json.loads(ag_json.read_text(encoding="utf-8"))
        self.assertIn("keep", merged_json["mcpServers"])
        self.assertEqual(merged_json["mcpServers"]["oea"]["args"], ["mcp", "--data-dir", str(self.host.root)])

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
