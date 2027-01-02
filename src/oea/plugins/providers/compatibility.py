"""Workspace binding checks shared by the Host and offline Setup (stdlib only)."""

import hashlib
import json
from pathlib import Path
import platform


def bundled_revision(manifest, revision, previous):
    """Keep the workspace revision only for a reviewed, packaging-only transition."""
    if (manifest["version"] == "5.2.4" and previous
            and json.loads(previous) == dict(manifest, version="5.2.3")):
        return revision - 1
    return revision


def accepts_build(declared, actual):
    """Initial negotiation can offer several builds. A saved session pins one."""
    return isinstance(actual, str) and bool(actual) and (
        actual in declared if isinstance(declared, list) else actual == declared)


def verified_package(root, expected, files=None):
    if expected is None:
        return False
    fingerprint = hashlib.sha256()
    for relative in sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()):
        path = root / relative
        if path.resolve() != path:
            return False
        data = path.read_bytes()
        if files is not None:
            files[relative] = data
        if path.suffix in {".py", ".txt", ".json", ".mjs"} or relative == "LICENSE":
            data = data.replace(b"\r\n", b"\n")
        fingerprint.update(relative.encode() + b"\0" + hashlib.sha256(data).digest())
    return fingerprint.hexdigest() == expected


def bindings(db, provider_id=None):
    """No project names, prompts, thread IDs, directories or accounts leave this query."""
    sql = """SELECT provider, json_extract(workspace_json,'$.build') AS build,
                    json_extract(workspace_json,'$.revision') AS revision, count(*) AS total
             FROM hosted_provider_projections WHERE local_project_id IS NULL
             AND workspace_json IS NOT NULL AND state IN ('active','signed_out')"""
    if provider_id is not None:
        sql += " AND provider=?"
    return list(db.execute(sql + " GROUP BY 1,2,3 ORDER BY 1,2,3", (provider_id,) if provider_id is not None else ()))


def assess(pin, revision, builds, *, target_build=None, replace_adapter=False):
    if not revision or pin["revision"] != revision or replace_adapter:
        return "adapter_changed"
    if not accepts_build(builds, pin["build"]):
        return "unsupported_build"
    if target_build is not None and pin["build"] != target_build:
        return "client_changed"
    return None


def setup_impact(db, bundled, digests):
    """Predict the target Host's first plugin refresh before moving any files."""
    affected = {}
    profiles = {}
    for pin in bindings(db):
        provider = pin["provider"]
        if provider not in profiles:
            row = db.execute("""SELECT p.*, v.manifest_json AS previous FROM plugins p
                LEFT JOIN plugin_versions v ON v.plugin_id=p.id AND v.revision=p.revision-1
                WHERE p.id=? AND p.enabled AND NOT p.removed""", ("provider-" + provider,)).fetchone()
            revision, builds = None, None
            if row and row["official"] and provider in bundled:
                manifest = bundled[provider]
                changing = manifest["version"] != row["version"]
                revision = bundled_revision(manifest, row["revision"] + int(changing),
                                            row["manifest_json"] if changing else row["previous"])
            elif row and not row["official"] and provider in digests and row["package_path"]:
                if verified_package(Path(row["package_path"]), digests[provider]):
                    manifest, revision = json.loads(row["manifest_json"]), row["revision"]
            if revision:
                spec = manifest["extensions"]["org.oea"]["agent_provider"]
                builds = spec.get("workspace", {}).get("builds", {}).get(platform.system())
            profiles[provider] = revision, builds
        if assess(pin, *profiles[provider]):
            affected[provider] = affected.get(provider, 0) + pin["total"]
    return affected
