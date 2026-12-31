"""Trusted file workload executed inside the command's native OS policy."""

import base64
import json
import hashlib
import os
from pathlib import Path
import sys

from oea.contracts.errors import RuntimeFault, require
from oea.workspace.environment import WorkspacePaths
from oea.workspace.patches import apply_patch
from oea.workspace.file_io import read_file, metadata, digest_file


def inspect_file(request, paths):
    path = paths.resolve(request["path"])
    try:
        with paths.open_read(str(path)) as source:
            before = os.fstat(source.fileno())
            require(before.st_size <= 50 * 1024 * 1024, "FILE_TOO_LARGE", "Candidate verification is limited to 50 MiB per file")
            fingerprint = hashlib.sha256()
            size = 0
            while chunk := source.read(65536):
                size += len(chunk)
                require(size <= 50 * 1024 * 1024, "FILE_TOO_LARGE", "Candidate verification is limited to 50 MiB per file")
                fingerprint.update(chunk)
            after = os.fstat(source.fileno())
            require(before.st_mtime_ns == after.st_mtime_ns and before.st_size == after.st_size == size,
                    "SOURCE_VERSION_CHANGED", "File changed while its content was being verified")
    except FileNotFoundError:
        return {"path": str(path), "exists": False}
    return {"path": str(path), "exists": True, "bytes": size, "modified_ns": after.st_mtime_ns,
            "sha256": fingerprint.hexdigest()}


def list_outputs(request, paths):
    relative = Path(request["directory"])
    require(not relative.is_absolute() and ".." not in relative.parts, "PERMISSION_DENIED", "Choose a relative output directory")
    directory = paths.resolve(str(paths.output_dir / relative))
    require(directory.is_relative_to(paths.output_dir), "PERMISSION_DENIED", "Candidate listing is limited to this run's output directory")
    if not directory.exists():
        return {"files": [], "directories": [], "cursor": None, "version": None, "truncated": False}
    before = directory.stat()
    version = hashlib.sha256(f"{before.st_dev}:{before.st_ino}:{before.st_mtime_ns}".encode()).hexdigest()
    require(not request.get("version") or request["version"] == version,
            "SOURCE_VERSION_CHANGED", "Output directory changed; read its first page again")
    entries = []
    truncated = False
    with os.scandir(directory) as iterator:
        for entry in iterator:
            if len(entries) == 1000:
                truncated = True
                break
            entries.append(entry)
    entries.sort(key=lambda entry: entry.name)
    offset, limit = request["cursor"], request["limit"]
    page = entries[offset:offset + limit]
    files, directories = [], []
    for entry in page:
        if entry.is_symlink() or Path(entry.path).is_junction():
            continue
        path = Path(entry.path)
        if entry.is_dir(follow_symlinks=False):
            directories.append(path.relative_to(paths.output_dir).as_posix())
        elif entry.is_file(follow_symlinks=False):
            info = entry.stat(follow_symlinks=False)
            files.append({"path": str(path), "name": entry.name, "bytes": info.st_size, "modified_ns": info.st_mtime_ns})
    require(directory.stat().st_mtime_ns == before.st_mtime_ns,
            "SOURCE_VERSION_CHANGED", "Output directory changed while it was being listed")
    return {"files": files, "directories": directories, "version": version, "version_scope": "directory_entries",
            "cursor": offset + len(page) if offset + len(page) < len(entries) else None,
            "truncated": truncated, "entry_limit": 1000}


def workspace_read(request, paths):
    path = paths.resolve(request["path"])
    kind = request["kind"]
    if kind == "canonicalize":
        return {"path": path.as_uri()}
    if kind == "getMetadata":
        try:
            info = path.stat()
        except FileNotFoundError:
            raise RuntimeFault("NOT_FOUND", "File not found") from None
        return {"isFile": path.is_file(), "isDirectory": path.is_dir(), "isSymlink": path.is_symlink(),
                "size": info.st_size, "modifiedAtMs": info.st_mtime_ns // 1000000,
                "createdAtMs": getattr(info, "st_birthtime_ns", 0) // 1000000}
    if kind == "readDirectory":
        entries = []
        with os.scandir(path) as listing:
            for item in listing:
                require(len(entries) < 1000, "RESULT_TOO_LARGE", "Use a narrower directory")
                if not item.is_symlink() and not Path(item.path).is_junction():
                    entries.append({"fileName": item.name, "isDirectory": item.is_dir(), "isFile": item.is_file()})
        return {"entries": entries}
    require(kind == "read", "INVALID_REQUEST", "Unknown read operation")
    offset = request.get("offset", 0)
    with paths.open_read(str(path)) as source:
        size = os.fstat(source.fileno()).st_size
        require(offset <= size, "INVALID_REQUEST", "Invalid file offset")
        source.seek(offset)
        chunk = source.read(192 * 1024)
        require(chunk or offset == size, "SOURCE_VERSION_CHANGED", "File changed")
        return {"data": base64.b64encode(chunk).decode(), "next_offset": offset + len(chunk) if offset + len(chunk) < size else None}


def main():
    try:
        request = json.loads(sys.stdin.buffer.readline())
        values = request["paths"]
        paths = WorkspacePaths(**{key: tuple(Path(path) for path in value) if isinstance(value, list)
                                  else Path(value) if value is not None else None for key, value in values.items()})
        if request["operation"] == "workspace_read":
            print(json.dumps(workspace_read(request, paths)))
        elif request["operation"] == "git_review":
            from oea.workspace.git_review import inspect_changes
            print(json.dumps(inspect_changes(request, paths), ensure_ascii=False))
        elif request["operation"] == "patch":
            print(json.dumps(apply_patch(request["arguments"], paths, baseline=request.get("baseline"), collect=request.get("collect", False)), ensure_ascii=False))
        elif request["operation"] == "file_snapshot":
            print(json.dumps(read_file(paths, request["path"], limit=request["limit"])))
        elif request["operation"] == "file_digest":
            print(json.dumps(digest_file(paths,request["path"])))
        elif request["operation"] == "file_metadata":
            values = []
            for value in request["file_paths"]:
                path = paths.resolve(value)
                try:
                    values.append(metadata(path.stat(),path=path))
                except FileNotFoundError:
                    values.append(metadata())
                except OSError:
                    values.append({"observation_error":"FILE_UNAVAILABLE"})
            print(json.dumps(values))
        elif request["operation"] in {"list_outputs", "inspect_file"}:
            function = list_outputs if request["operation"] == "list_outputs" else inspect_file
            print(json.dumps(function(request, paths), ensure_ascii=False))
        elif request["operation"] == "read":
            limit = request["max_bytes"]
            with paths.open_read(request["path"]) as source:
                before = metadata(os.fstat(source.fileno()),descriptor=source.fileno()) if request.get("capture_metadata") else None
                total = 0
                while chunk := source.read(min(65536, limit - total + 1)):
                    total += len(chunk)
                    require(total <= limit, "FILE_TOO_LARGE", "File exceeds the requested byte limit")
                    sys.stdout.buffer.write(chunk)
                if request.get("capture_metadata"):
                    after = metadata(os.fstat(source.fileno()),descriptor=source.fileno())
                    require(before == after,"SOURCE_VERSION_CHANGED","Image source changed while it was captured")
                    print(json.dumps({"file_metadata":after}),file=sys.stderr)
        else:
            raise RuntimeFault("INVALID_REQUEST", "Unknown internal file operation")
    except RuntimeFault as error:
        print(json.dumps(error.as_dict()), file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as error:
        print(json.dumps({"code": "FILE_UNAVAILABLE", "safe_message": str(error)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
