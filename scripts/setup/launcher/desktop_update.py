"""Download only the current platform's stable Setup from the official release."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import tempfile

import httpx


REPO = "Sggggt/Orchestrate-Everything-with-Agents"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases/download"
CDN = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
PLATFORMS = {"win32": "windows-x64.exe", "linux": "linux-x86_64.run"}


def chunks(client, url, limit):
    for _ in range(4):
        with client.stream("GET", url, follow_redirects=False) as response:
            if response.is_redirect and url != LATEST:
                target = response.next_request.url
                if target.scheme != "https" or target.host not in CDN or target.port is not None or target.userinfo:
                    raise ValueError("Unexpected release redirect")
                url = str(target)
                continue
            response.raise_for_status()
            for block in response.iter_bytes(256 * 1024):
                limit -= len(block)
                if limit < 0:
                    raise ValueError("Unexpected download size")
                yield block
            return
    raise ValueError("Too many release redirects")


@dataclass(frozen=True)
class Setup:
    version: str
    path: Path
    size: int
    checksum: str

    def verified(self):
        if self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_size != self.size:
            return False
        with self.path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() == self.checksum

    def start(self, home, launcher_pid):
        # Called after consent, re-verification and the final live-work check.
        subprocess.Popen([self.path, "--wait-for", str(launcher_pid)], cwd=home,
                         env=dict(os.environ, OEA_HOME=str(home)), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def acquire(client, home, current, platform, cancelled, progress):
    release = json.loads(b"".join(chunks(client, LATEST, 1024 * 1024)))
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not re.fullmatch(r"v\d+\.\d+\.\d+", tag, flags=re.ASCII):
        raise ValueError("Not a stable release")
    version = tag[1:]
    if tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
        return None
    name = f"OEA-Setup-{version}-{PLATFORMS[platform]}"
    base = f"{RELEASES}/{tag}/"

    def asset(filename):
        matches = [item for item in release["assets"] if item["name"] == filename]
        if len(matches) != 1 or matches[0]["browser_download_url"] != base + filename:
            raise ValueError("Missing or unexpected release asset")
        return matches[0]

    entry = asset(name)
    manifest = asset("SHA256SUMS")
    raw = b"".join(chunks(client, base + "SHA256SUMS", 64 * 1024))
    if manifest.get("digest") and manifest["digest"] != "sha256:" + hashlib.sha256(raw).hexdigest():
        raise ValueError("Unexpected release manifest")
    hashes = [line.split()[0] for line in raw.decode("ascii").splitlines()
              if re.fullmatch(r"[0-9a-f]{64}\s+\*?" + re.escape(name), line)]
    if len(hashes) != 1 or entry.get("digest") and entry["digest"] != "sha256:" + hashes[0]:
        raise ValueError("Missing or inconsistent Setup checksum")
    size = entry["size"]
    if type(size) is not int or not 0 < size <= 2**31:
        raise ValueError("Invalid Setup size")
    directory = home / "cache" / "desktop-updates"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.resolve() != directory:
        raise ValueError("Use a local update cache")
    setup = Setup(version, directory / name, size, hashes[0])
    if setup.verified():
        return setup
    progress(version)
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        partial = Path(staging) / name
        digest = hashlib.sha256()
        with partial.open("xb") as out:
            for block in chunks(client, base + name, size):
                if cancelled.is_set():
                    raise InterruptedError("Download cancelled")
                out.write(block)
                digest.update(block)
        if partial.stat().st_size != size or digest.hexdigest() != setup.checksum:
            raise ValueError("Unexpected Setup contents")
        partial.chmod(0o700)
        partial.replace(setup.path)
    return setup


def check(home, current, platform, cancelled, progress):
    with httpx.Client(headers={"User-Agent": f"OEA-Desktop/{current}"}, timeout=30) as client:
        return acquire(client, home, current, platform, cancelled, progress)
