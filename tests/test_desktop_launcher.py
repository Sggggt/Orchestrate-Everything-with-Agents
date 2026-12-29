"""Private desktop controls with a deterministic release service and provider."""

import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.client import Client
from oea.runtime.host import Host


with patch.object(sys, "path", [str(Path(__file__).parents[1] / "scripts/setup/launcher"), *sys.path]):
    import desktop_host
    import desktop_tray
    import desktop_update as update


class DesktopUpdates(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(folder).resolve()
        self.enterContext(patch.dict(os.environ, {"OEA_DESKTOP_UPDATES": "1"}))
        self.owner = desktop_host.Desktop(self.home, self.home / "data", os.getpid())
        self.owner.server = SimpleNamespace(should_exit=False)
        self.owner.tray = Mock()
        self.content = b"synthetic release" * 256
        self.version = "1.10.0"
        self.checksum = hashlib.sha256(self.content).hexdigest()
        self.redirect = "https://release-assets.githubusercontent.com/example"
        self.requests = []

    def acquire(self, platform="win32", current="1.9.8", *, duplicate=False, wrong=False):
        name = f"OEA-Setup-{self.version}-{update.PLATFORMS[platform]}"
        base = update.RELEASES + "/v" + self.version + "/"
        sums = f"{self.checksum}  {name}\n".encode() * (2 if duplicate else 1)

        def respond(request):
            self.requests.append(str(request.url))
            if request.url == update.LATEST:
                assets = [{"name": file, "size": len(content), "browser_download_url": base + file,
                           "digest": "sha256:" + hashlib.sha256(content).hexdigest()}
                          for file, content in ((name, self.content), ("SHA256SUMS", sums))]
                return httpx.Response(200, json={"tag_name": "v" + self.version, "draft": False,
                                                "prerelease": False, "assets": assets})
            if request.url == base + "SHA256SUMS":
                return httpx.Response(200, content=sums)
            if request.url == base + name:
                return httpx.Response(302, headers={"Location": self.redirect})
            self.assertEqual(str(request.url), self.redirect)
            return httpx.Response(200, content=self.content[::-1] if wrong else self.content)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            return update.acquire(client, self.home, current, platform, threading.Event(), Mock())

    def test_numerical_upgrade_and_verified_cache_for_both_targets(self):
        self.assertIsNone(self.acquire(current="1.10.0"))
        self.assertIsNone(self.acquire(current="2.0.0"))
        self.assertEqual(self.requests, [update.LATEST] * 2)
        for platform in update.PLATFORMS:
            package = self.acquire(platform)
            self.assertTrue(package.verified())
            self.assertEqual(package.path.name, f"OEA-Setup-{self.version}-{update.PLATFORMS[platform]}")
            count = len(self.requests)
            self.assertEqual(package, self.acquire(platform))
            self.assertEqual(len(self.requests) - count, 2)

    def test_ambiguous_digest_untrusted_redirect_and_corrupt_download_are_retryable(self):
        with self.assertRaises(ValueError):
            self.acquire(duplicate=True)
        with patch.object(self, "redirect", "https://example.invalid/other"):
            with self.assertRaises(ValueError):
                self.acquire()
        self.assertNotIn("https://example.invalid/other", self.requests)
        with self.assertRaises(ValueError):
            self.acquire(wrong=True)
        self.assertEqual(list(self.owner.cache.iterdir()), [])
        self.assertTrue(self.acquire().verified())

    def test_confirmation_busy_guard_rehash_and_setup_handoff(self):
        package = self.owner.setup = self.acquire()
        status = {"active_executions": 0, "active_artifact_uploads": 0, "runs": {}, "workflows": {}}
        tray = desktop_tray.Tray(self.owner)
        with patch.object(tray, "dialog", create=True, return_value=False), patch.object(self.owner, "perform") as perform:
            tray.select("install")
            perform.assert_not_called()
        with patch.object(desktop_host, "inspect_host", return_value=status), patch.object(update.subprocess, "Popen") as start:
            for key in ("active_executions", "active_artifact_uploads", "active_provider_executions", "active_provider_requests"):
                with patch.dict(status, {key: 1}):
                    self.owner.execute("quit")
                    self.owner.execute("install", package)
                    self.assertFalse(self.owner.server.should_exit)
            with patch.dict(status["runs"], {"accepted": 1}):
                self.owner.execute("install", package)
            package.path.write_bytes(b"changed")
            self.owner.execute("install", package)
            self.assertFalse(self.owner.server.should_exit)
            start.assert_not_called()
            package = self.owner.setup = self.acquire()
            start.side_effect = OSError()
            self.owner.execute("install", package)
            self.assertFalse(self.owner.server.should_exit)
            self.assertFalse(self.owner.exiting.locked())
            self.assertFalse(self.owner.lock.locked())
            start.side_effect = None
            start.reset_mock()
            self.owner.execute("install", package)
            self.owner.execute("install", package)
            self.assertTrue(self.owner.server.should_exit)
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0], [package.path, "--wait-for", str(os.getpid())])
            self.assertEqual(start.call_args.kwargs["env"]["OEA_HOME"], str(self.home))

    def test_check_failure_drops_pending_package_and_stays_retryable(self):
        package = self.owner.setup = self.acquire()
        with patch.object(update, "check", side_effect=[httpx.ConnectError("offline"), package, None]):
            self.owner.check(automatic=True)
            self.assertTrue(self.owner.check_failed)
            self.assertIsNone(self.owner.setup)
            self.assertFalse(self.owner.checking)
            self.assertFalse(self.owner.lock.locked())
            self.owner.check()
            self.assertFalse(self.owner.check_failed)
            self.assertIs(self.owner.setup, package)
            self.assertFalse(self.owner.last_check.exists())
            self.owner.check(automatic=True)
            self.assertTrue(self.owner.last_check.is_file())

    def test_disabled_or_headless_desktop_never_starts_a_check(self):
        with patch.dict(os.environ, {"OEA_DESKTOP_UPDATES": "0"}), patch("threading.Thread") as spawn:
            owner = desktop_host.Desktop(self.home, self.home / "data", os.getpid())
            owner.visible(Mock())
            self.assertNotIn("check", owner.menu())
            spawn.assert_not_called()
        with patch.object(desktop_tray, "graphical", return_value=False), patch("threading.Thread") as spawn:
            self.owner.ready(Mock())
            spawn.assert_called_once_with(target=self.owner.listen, daemon=True)
        self.owner.execute("toggle")
        self.assertTrue(desktop_host.Desktop(self.home, self.home / "data", os.getpid()).disabled.exists())


class ProviderShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_host_counts_provider_work_once_and_only_until_idle_or_terminal_receipt(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        host = await self.enterAsyncContext(Host(Path(root)))
        worker = Client(SimpleNamespace(spec=SimpleNamespace(id="sample")), ("project", 0, root), AsyncMock(),
                        SimpleNamespace(commands_enabled=True))
        worker.rpc = SimpleNamespace(reader=SimpleNamespace(done=lambda: False), request=AsyncMock(), close=AsyncMock())
        host.providers.clients["base"] = worker
        host.peers.projections.workers["projection"] = worker
        self.addCleanup(host.peers.projections.workers.clear)

        async def count():
            return (await host.status())["active_provider_executions"]

        idle = {"method": "event", "params": {"kind": "provider", "thread_id": "a", "turn_idle": True}}
        worker.rpc.request.return_value = {"state": "running"}
        await worker.call("send", "a")
        self.assertEqual(await count(), 1)
        await worker.receive(idle)
        self.assertEqual(await count(), 0)
        for state in ("failed", "cancelled", "interrupted"):
            worker.rpc.request.return_value = {"state": "waiting"}
            await worker.call("wake", "a")
            self.assertEqual(await count(), 1)
            worker.rpc.request.return_value = {"state": state}
            await worker.call("stop", "a")
            self.assertEqual(await count(), 0)
        worker.rpc.request.side_effect = RuntimeFault("PERMISSION_DENIED", "Rejected")
        with self.assertRaises(RuntimeFault):
            await worker.call("send", "a")
        self.assertEqual(await count(), 0)

        async def fast(*args):
            await worker.receive(idle)
            self.assertTrue(desktop_host.busy(await host.status()))
            return {"state": "running"}

        worker.rpc.request.side_effect = fast
        await worker.call("send", "a")
        self.assertFalse(desktop_host.busy(await host.status()))
        worker.rpc.request.side_effect = None
        worker.rpc.request.return_value = {"state": "running"}
        await worker.call("send", "a")
        await worker.close()
        self.assertEqual(await count(), 0)
        host.peers.projections.workers.clear()
        host.providers.clients.clear()
