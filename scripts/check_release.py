"""Check distributable files, Git index boundaries and public documentation links."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".git"}
LOCAL_REGISTRIES = {"skills", "mcp"}
LOCAL_DOCUMENTS = {"AGENTS.md", "PROJECT_SPEC.md"}
RETIRED_PATHS = {"src/ma_runtime", "agent", "src/oea/a2a.py", "src/oea/context.py", "src/oea/execution.py", "src/oea/workflows.py"}
GENERATED = {
    "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "dist", "build", "target", "runtime-data", ".runtime",
    ".oea", ".multi-agent", "env", ".tox", ".nox", ".hypothesis",
    ".ipynb_checkpoints", ".nyc_output", "coverage", "htmlcov", ".cache",
    "test-results", "playwright-report", "blob-report", ".idea", ".vscode",
    "output", "tmp", "temp", "reports", "screenshots", "recordings", "captures",
    ".agents", ".codex", ".claude", ".cursor", ".gradle", ".kotlin",
}
PRIVATE_ROOTS = {
    "data", "state", "workspace", "artifacts", "staging", "backups", "logs",
    "profiles", "notes", "plans", "handoffs",
}
RUNTIME_FILES = {
    "client-token", "client.json", "runtime-config.json", "secrets.enc", "mobile-pair.enc", "peer-keys.enc", "peer.key",
    "vault.key", "host.lock",
}
ARTIFACT_PATTERNS = (
    "*.sqlite*", "*.db", "*.db-*", "*.log", "*.log.*", "*.har", "*.pem",
    "*.key", "*.p12", "*.pfx", "*.p8", "*.webm", "*.trace", "*.zip",
    "*.tar", "*.tar.gz", "*.tgz", "*.7z", "*.rar", "*.pyc", "*.pyo",
    "*.bak", "*.orig", "*.rej", "*.local.md", "*.swp", "*.swo", "*~",
    "*.exe", "*.dll", "*.so", "*.rlib", "*.rmeta", "*.o", "*.obj", "*.a", "*.pdb", "*.whl",
    "*.apk", "*.aab", "*.idsig", "*.jks", "*.keystore", "local.properties",
)
TEST_DATA_SUFFIXES = {".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml", ".yaml", ".yml",
                      ".parquet", ".arrow", ".feather", ".pkl", ".pickle", ".npy", ".npz", ".xls", ".xlsx"}
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".css", ".svg", ".html", ".md", ".toml", ".yaml", ".yml", ".txt", ".ps1", ".cmd", ".sql",
                 ".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".xml", ".ini", ".cfg", ".env", ".ipynb", ".rs", ".go", ".lock",
                 ".gradle", ".kt", ".kts", ".properties"}
PRIVATE = {
    "personal Windows path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!Public\b|<)[^\\/\s\"']+", re.I),
    "personal Unix path": re.compile(r"/(?:home|Users)/[a-zA-Z0-9_.-]+/"),
    "private key": re.compile(r"-----BEGIN (?:RSA |DSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "provider credential": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{32,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,}|(?:AKIA|ASIA)[A-Z0-9]{16}|glpat-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{20,})\b"),
    "private service address": re.compile(r"\b(?:https?|ssh|postgres(?:ql)?|mysql|mongodb)://(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?=[:/\s\"']|$)", re.I),
}
CREDENTIAL_URL = re.compile(r"\b(?:https?|ssh|postgres(?:ql)?|mysql|mongodb(?:\+srv)?)://[^\s/\"'<>:]+:[^\s/\"'<>@]+@[^\s/\"'<>\x60]+")
ROLE_METAPHORS = re.compile(r"\u7ecf\u7406|\u8001\u677f|\u4e3b\u63a7|\u5458\u5de5|\u96c7\u5458|\u90e8\u95e8")
INSTANCE_ID = re.compile(r"\b(?:prj|wf|wfr|ses|thr|tsk|run|msg|art)_[0-9a-f]{32}\b", re.I)


def artifact_reason(relative: Path):
    """Identify state even when copied into a directory with an arbitrary name."""
    value = relative.as_posix()
    if any(value == retired or value.startswith(retired + "/") for retired in RETIRED_PATHS):
        return "retired runtime entry point"
    directories = relative.parts[:-1]
    name = relative.name.lower()
    if relative.as_posix() in LOCAL_DOCUMENTS or relative.parts[0] in LOCAL_REGISTRIES:
        return "local-only documentation or integration"
    if (GENERATED.intersection(directories)
            or any(part.startswith((".venv", ".playwright")) for part in directories)
            or relative.parts[0] in PRIVATE_ROOTS):
        return "generated or private directory"
    if name in RUNTIME_FILES or any(
        name.startswith(base + ".") and name.endswith(".new") for base in RUNTIME_FILES
    ):
        return "runtime state or credential file"
    if any(fnmatchcase(name, pattern) for pattern in ARTIFACT_PATTERNS):
        return "generated or private artifact"
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "environment file"
    if relative.parts[0] == "tests" and relative.suffix.lower() in TEST_DATA_SUFFIXES:
        return "fixed test input or generated result; generate it outside the source tree"
    return None


def content_issues(value: str, *, skill=False):
    """Return categories only, never credential values or private path contents."""
    issues = [label for label, pattern in PRIVATE.items() if pattern.search(value)]
    if ROLE_METAPHORS.search(value):
        issues.append("noncanonical role terminology")
    for match in CREDENTIAL_URL.finditer(value):
        try:
            host = (urlsplit(match.group()).hostname or "").lower()
        except ValueError:
            host = ""
        if host not in {"example.com", "example.org", "example.net"} and not host.endswith((".invalid", ".example")):
            issues.append("credential in service URL")
            break
    if skill and INSTANCE_ID.search(value):
        issues.append("concrete workspace object ID in public skill")
    return issues


def local_link_issue(path: Path, target: str, root=ROOT):
    """Validate repository links and the stricter standalone Skill boundary."""
    parsed = urlsplit(target)
    relative = path.relative_to(root)
    skill = relative.parts[:1] == ("integrations",) and len(relative.parts) > 3
    if skill and (parsed.scheme == "file" or target.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", target)):
        return "local Skill link must be relative to its distributable directory"
    if parsed.scheme or not parsed.path or target.startswith("/"):
        return None
    resolved = (path.parent / unquote(parsed.path)).resolve()
    if skill:
        depth = relative.parts.index("skills") + 2 if "skills" in relative.parts else 3
        skill_root = root.joinpath(*relative.parts[:depth]).resolve()
        if not resolved.is_relative_to(skill_root):
            return "local Skill link escapes its distributable directory"
    if not resolved.is_relative_to(root) or not resolved.exists():
        return "broken local link"
    return None


def run_git(root, *arguments, check=True):
    # On Windows, restoring os.environ can lose empty values from the
    # process environment. Git requires every indexed config value.
    return subprocess.run(["git", *arguments], cwd=root, env=os.environ.copy(), check=check, capture_output=True)


def git_hygiene_issues(root=ROOT):
    """Check tracked names and root ignore rules, without inspecting Git history."""
    if not (root / ".git").exists():
        return []  # Source archives do not contain Git metadata.
    errors = []
    try:
        tracked = run_git(root, "ls-files", "-z").stdout
        ignored = run_git(root, "check-ignore", "-v", "--no-index", "--", *sorted(LOCAL_DOCUMENTS), check=False)
    except (OSError, subprocess.CalledProcessError):
        return ["Cannot verify Git index and root ignore rules"]
    for name in tracked.decode("utf-8").split("\0"):
        if name and (reason := artifact_reason(Path(name))):
            if reason == "retired runtime entry point" and not (root / name).exists():
                continue  # Pending tracked deletions are absent from the release tree.
            errors.append(f"Tracked {name}: {reason}")
    rules = {}
    for line in ignored.stdout.decode("utf-8").splitlines():
        declaration, name = line.split("\t", 1)
        origin, _, pattern = declaration.rsplit(":", 2)
        rules[name] = (origin, pattern)
    for name in LOCAL_DOCUMENTS:
        if rules.get(name) != (".gitignore", "/" + name):
            errors.append(f"{name} must be ignored by its root .gitignore rule")
    return errors


def archive_issues(path):
    """Check exact release contents, with one manifest-listed native component."""
    import hashlib
    import json
    import tarfile
    import zipfile
    errors = []
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            contents = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
        for asset in ("oea/web/static/vendor/katex/katex.mjs", "oea/web/static/vendor/katex/LICENSE.txt",
                      "oea/web/static/formula.mjs", "oea/web/static/history-window.mjs", "oea/web/static/transcript.css"):
            if asset not in contents:
                errors.append(f"{path.name}: missing conversation resource: {asset}")
        native = "oea/_native/"
        manifest_path = native + "manifest.json"
        if manifest_path not in contents:
            return [f"{path.name}: missing native runtime manifest"]
        manifest = json.loads(contents[manifest_path])
        if manifest.get("protocol") != 1 or manifest.get("sdk") != "1.0.1":
            errors.append(f"{path.name}: incorrect native protocol or SDK")
        expected_binary = "oea-sandbox.exe" if manifest.get("os") == "windows" else "oea-sandbox"
        if manifest.get("binary") != expected_binary:
            errors.append(f"{path.name}: unexpected native executable")
        allowed = {manifest_path}
        for item in [{"path":manifest["binary"],"sha256":manifest["sha256"]}, *manifest["licenses"]]:
            name = native + item["path"]
            allowed.add(name)
            if name not in contents or hashlib.sha256(contents[name]).hexdigest() != item["sha256"]:
                errors.append(f"{path.name}: native asset hash mismatch: {name}")
        if not manifest["licenses"] or any(name.startswith(native) and name not in allowed for name in contents):
            errors.append(f"{path.name}: native assets differ from the approved manifest")
    else:
        with tarfile.open(path) as archive:
            contents = {"/".join(member.name.split("/")[1:]): archive.extractfile(member).read()
                        for member in archive.getmembers() if member.isfile()}
        allowed = set()
        for required in ("native/sandbox/Cargo.toml", "native/sandbox/Cargo.lock", "scripts/build_native.py", "scripts/hatch_native.py",
                         "scripts/android_update.py", "mobile/app/src/main/res/xml/update_files.xml",
                         "mobile/app/src/main/java/org/oea/mobile/AppUpdates.kt",
                         "mobile/settings.gradle", "mobile/app/build.gradle", "mobile/app/proguard-rules.pro",
                         "mobile/app/src/main/AndroidManifest.xml", "mobile/app/src/main/assets/BouncyCastle-LICENSE.txt",
                         "mobile/app/src/main/assets/Iroh-LICENSE-APACHE.txt", "mobile/app/src/main/assets/Iroh-LICENSE-MIT.txt",
                         "mobile/app/src/main/assets/JNA-LICENSE-APACHE.txt",
                         "mobile/app/src/main/assets/LICENSE.txt", "mobile/app/src/main/assets/CommonMark-LICENSE.txt",
                         "mobile/app/src/main/assets/ComposeLatex-LICENSE.txt", "mobile/app/src/main/assets/KaTeX-LICENSE.txt",
                         "mobile/app/src/main/assets/ZXing-LICENSE.txt",
                         "mobile/app/src/main/assets/ZXing-NOTICE.txt"):
            if required not in contents:
                errors.append(f"{path.name}: missing source build input: {required}")
    wheel = path.suffix == ".whl"
    base = "oea-integrations" if wheel else "integrations"
    if f"{base}/catalog.json" not in contents:
        errors.append(f"{path.name}: missing integration catalog")
    else:
        catalog = json.loads(contents[f"{base}/catalog.json"])
        declared = set(catalog["providers"])
        for client in declared:
            prefix = f"{base}/{client}"
            for entry in ("provider/plugin.json", "provider/provider.py", "provider/logo.png", "provider/LOGO-LICENSE.txt"):
                if f"{prefix}/{entry}" not in contents:
                    errors.append(f"{path.name}: missing {prefix}/{entry}")
            manifest = contents.get(f"{prefix}/provider/plugin.json")
            if manifest and "client_integration" in json.loads(manifest)["extensions"]["org.oea"]:
                if f"{prefix}/oea/plugin.json" not in contents:
                    errors.append(f"{path.name}: missing bundled client {client}")
        if wheel:
            for name in contents:
                if name.startswith("oea/plugins/providers/") and name.count("/") > 3:
                    errors.append(f"{path.name}: product code in provider framework: {name}")
                if name.startswith(base + "/") and name != f"{base}/catalog.json" and name.split("/")[1] not in declared:
                    errors.append(f"{path.name}: undeclared integration: {name}")
        else:
            for name in ("scripts/build_agent_plugins.py", "integrations/acp/acp.py",
                         "integrations/claude-code/client/.claude-plugin/plugin.json",
                         "integrations/deepseek-harness/provider/provider.py", "integrations/hermes/provider/provider.py"):
                if name not in contents:
                    errors.append(f"{path.name}: missing integration source: {name}")
    skill_roots = {str(Path(name).parent).replace("\\", "/") for name in contents if Path(name).name == "SKILL.md"}
    for name, data in contents.items():
        relative = Path(name)
        if relative.name in LOCAL_DOCUMENTS:
            errors.append(f"{path.name}: local document included: {name}")
        reason = artifact_reason(relative)
        if reason and name not in allowed:
            errors.append(f"{path.name}: {name}: {reason}")
        if relative.suffix.lower() in TEXT_SUFFIXES:
            for issue in content_issues(data.decode("utf-8-sig"), skill=any(name.startswith(directory + "/") for directory in skill_roots)):
                errors.append(f"{path.name}: {name}: {issue} (value withheld)")
    return errors


def product_issues(version):
    """Verify package declarations without importing the runtime or invoking Gradle."""
    import json
    import tomllib

    errors = []
    for path, pattern in (
        ("src/oea/__init__.py", r'^__version__ = "([^"]+)"'),
        ("src/oea/workspace/native.py", r'^VERSION = "([^"]+)"'),
        ("mobile/app/build.gradle", r"""^\s*versionName ['"]([^'"]+)['"]"""),
    ):
        match = re.search(pattern, (ROOT / path).read_text(encoding="utf-8"), re.M)
        if not match or match.group(1) != version:
            errors.append(f"{path}: product version differs from pyproject.toml")
    host = (ROOT / "src/oea/web/mobile.py").read_text(encoding="utf-8")
    android = (ROOT / "mobile/app/src/main/java/org/oea/mobile/Protocol.kt").read_text(encoding="utf-8")
    protocol = re.search(r"^PROTOCOL = (\d+)$", host, re.M)
    client_version = re.search(r"^internal const val LINK_VERSION = (\d+)$", android, re.M)
    if not protocol or not client_version or protocol[1] != client_version[1]:
        errors.append("Host and Android direct-link protocol versions must match")
    native = ROOT / "native/sandbox"
    crate = tomllib.loads((native / "Cargo.toml").read_text(encoding="utf-8"))["package"]
    locked = tomllib.loads((native / "Cargo.lock").read_text(encoding="utf-8"))["package"]
    if crate["version"] != version or [p["version"] for p in locked if p["name"] == crate["name"]] != [version]:
        errors.append("Native crate or lock file does not match the product version")
    integrations = ROOT / "integrations"
    catalog = json.loads((integrations / "catalog.json").read_text(encoding="utf-8"))
    if any((ROOT / "src/oea/plugins/providers").glob("*/plugin.json")):
        errors.append("Product providers belong under integrations, outside the Host framework")
    declared = set()
    for client in catalog["providers"]:
        path = integrations / client / "provider/plugin.json"
        if not path.is_file():
            errors.append(f"{client}: missing bundled provider")
            continue
        manifest = json.loads(path.read_text(encoding="utf-8"))
        extension = manifest["extensions"]["org.oea"]
        provider = extension["agent_provider"]
        if (provider.get("protocol") != 2 or not provider.get("native_id") or provider.get("logo") != "logo.png"
                or not (path.parent / "logo.png").is_file() or not (path.parent / "LOGO-LICENSE.txt").is_file()):
            errors.append(f"{client}: missing native identity, logo or attribution")
        if (manifest["version"] != version or extension["agent_provider"]["id"] != client
                or manifest["name"] != "provider-" + client or not (path.parent / "provider.py").is_file()):
            errors.append(f"{client}: provider does not match its manifest or product version")
        if "client_integration" in extension:
            declared.add(client)
    if declared != {p.parent.parent.name for p in (ROOT / "integrations").glob("*/oea/plugin.json")}:
        errors.append("Client integrations and provider declarations differ")
    for client in declared:
        manifest = ROOT / "integrations" / client / "oea/plugin.json"
        if not manifest.is_file() or json.loads(manifest.read_text(encoding="utf-8"))["version"] != version:
            errors.append(f"{client}: integration does not match the product version")
    for manifest in integrations.glob("*/client/**/plugin.json"):
        if json.loads(manifest.read_text(encoding="utf-8"))["version"] != version:
            errors.append(f"{manifest.relative_to(ROOT)}: client version differs from pyproject.toml")
    if not (ROOT / "docs/releases" / f"{version}.md").is_file():
        errors.append("Release notes for this version are missing")
    assets = ROOT / "mobile/app/src/main/assets"
    if (assets / "LICENSE.txt").read_text(encoding="utf-8") != (ROOT / "LICENSE").read_text(encoding="utf-8"):
        errors.append("Android license must match the project license")
    return errors


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, action="append", default=[])
    parser.add_argument("--sdist", type=Path, action="append", default=[])
    args = parser.parse_args()
    errors = git_hygiene_issues()
    for archive in (*args.wheel, *args.sdist):
        errors.extend(archive_issues(archive))
    files = []
    # Prune Git rather than reading even ignored private history or hooks.
    import os
    for directory, children, names in os.walk(ROOT):
        children[:] = [name for name in children if name not in EXCLUDED and
                       not (Path(directory) == ROOT and name in LOCAL_REGISTRIES)]
        for name in names:
            if Path(directory) == ROOT and name in LOCAL_DOCUMENTS:
                continue
            files.append(Path(directory) / name)
    for path in files:
        relative = path.relative_to(ROOT)
        reason = artifact_reason(relative)
        if reason:
            errors.append(f"{relative}: {reason}")
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        value = path.read_text(encoding="utf-8-sig")
        for label in content_issues(value, skill=relative.parts[:1] == ("integrations",)):
            errors.append(f"{relative}: {label} (value withheld)")
        if path.suffix == ".md":
            # Exclude fenced code; examples can intentionally contain placeholder links.
            prose = re.sub(r"```.*?```", "", value, flags=re.S)
            targets = re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", prose)
            targets += re.findall(r"(?:src|href)=[\"']([^\"']+)[\"']", prose)
            for target in targets:
                target = target.strip().split(' "', 1)[0].strip("<>")
                issue = local_link_issue(path, target)
                if issue:
                    errors.append(f"{relative}: {issue} {target}")
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    errors.extend(product_issues(project["project"]["version"]))
    if project["project"].get("scripts") != {"oea": "oea.interfaces.cli:main"}:
        errors.append("Only the oea CLI entry point may be published")
    if project["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] != ["src/oea"]:
        errors.append("The wheel must contain only the oea package")
    for name in ("README.md", "README.zh-CN.md", "LICENSE", "CONTRIBUTING.md", "SECURITY.md", "docs/README.md"):
        if not (ROOT / name).is_file():
            errors.append(f"Missing {name}")
    logo = ROOT / "src/oea/web/static/mark.svg"
    marks = list((ROOT / "integrations").glob("*/oea/skills/orchestrate-everything-with-agents/assets/mark.svg"))
    if not logo.is_file() or not marks or any(logo.read_bytes() != mark.read_bytes() for mark in marks):
        errors.append("Skill logo must match the canonical frontend mark")
    if errors:
        print("\n".join(errors))
        return 1
    print(f"Public source checks passed ({len(files)} files; Git index checked when present, history excluded).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
