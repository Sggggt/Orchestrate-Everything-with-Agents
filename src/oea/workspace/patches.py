"""Bounded context patches with compare-and-write ownership."""

import asyncio
import hashlib
import os
import stat
import uuid
from oea.contracts.errors import require, RuntimeFault
from oea.security.files import atomic_write
from oea.workspace.file_io import observed, same_revision, capture, metadata, digest_file

PATCH_MAX_BYTES = 8 * 1024 * 1024


class FileWrites:
    """Serialize only a shared file's compare-and-write boundary."""
    def __init__(self):
        self.entries = {}

    async def run(self, path, write, *, asynchronous=False):
        key = os.path.normcase(str(path))
        entry = self.entries.get(key)
        if entry is None:
            entry = self.entries[key] = {"lock": asyncio.Lock(), "users": 0}
        entry["users"] += 1
        async def execute():
            async with entry["lock"]:
                return await write() if asynchronous else await asyncio.to_thread(write)
        task = asyncio.create_task(execute())
        def finished(completed):
            # The worker retains ownership even if its consumer leaves.
            entry["users"] -= 1
            if not entry["users"]:
                self.entries.pop(key, None)
            if not completed.cancelled():
                completed.exception()
        task.add_done_callback(finished)
        return await asyncio.shield(task)


def patch_bytes(arguments, previous, *, inverse=False, previous_hash=None):
    operation, expected = arguments["operation"], arguments.get("expected_sha256")
    if expected is not None:
        require(previous is not None and (previous_hash or hashlib.sha256(previous).hexdigest()) == expected,
                "REVISION_CONFLICT", "The file changed since the expected revision")
    if operation == "add":
        require(previous is None, "PATCH_CONFLICT", "Add requires an absent file")
        data = arguments["content"].encode("utf-8")
        return (data, {"operation":"delete"}) if inverse else data
    if operation == "delete":
        require(previous is not None and expected is not None, "PATCH_CONFLICT", "Delete requires the current sha256")
        return (None, {"operation":"add"}) if inverse else None
    require(previous is not None, "PATCH_CONFLICT", "Update requires an existing file")
    if "replacement" in arguments:
        data = arguments["replacement"].encode("utf-8")
        return (data, {"operation":"reverse", "edits":[{"start":0,"remove":len(arguments["replacement"]),"text":previous.decode("utf-8")} ]}) if inverse else data
    text = previous.decode("utf-8")
    if operation == "reverse":
        reverse = []
        for edit in arguments["edits"]:
            if inverse:
                reverse.insert(0,{"start":edit["start"],"remove":len(edit["text"]),"text":text[edit["start"]:edit["start"]+edit["remove"]]})
            text = text[:edit["start"]] + edit["text"] + text[edit["start"]+edit["remove"]:]
        return (text.encode("utf-8"), {"operation":"reverse","edits":reverse}) if inverse else text.encode("utf-8")
    reverse = []
    for hunk in arguments["hunks"]:
        old = hunk["old_text"]
        require(old and text.count(old) == 1, "PATCH_CONFLICT", "Patch context must match exactly once")
        if inverse:
            reverse.insert(0,{"start":text.index(old),"remove":len(hunk["new_text"]),"text":old})
        text = text.replace(old, hunk["new_text"], 1)
    data = text.encode("utf-8")
    return (data,{"operation":"reverse","edits":reverse}) if inverse else data


def apply_patch(arguments, paths, *, baseline=None, collect=False):
    """Resolve once, then access relative to held directory handles on isolated hosts."""
    with paths.parent(arguments["path"], write=True, create=arguments["operation"] == "add") as (path, parent):
        info = after_info = None
        before_state = metadata()
        if parent is None:
            if path.exists():
                with path.open("rb") as source:
                    info = os.fstat(source.fileno())
                    before_state = metadata(info,descriptor=source.fileno()) if collect else None
                    previous = source.read(PATCH_MAX_BYTES + 1)
                    if collect:
                        require(before_state == metadata(os.fstat(source.fileno()),descriptor=source.fileno()),"SOURCE_VERSION_CHANGED","File changed while its patch baseline was read")
            else:
                previous = None
            require(previous is None or len(previous) <= PATCH_MAX_BYTES, "PATCH_TOO_LARGE", "Use a program to edit files larger than 8 MiB")
            before = observed(previous,state=before_state) if collect else None
            if baseline is not None and not same_revision(baseline, before):
                return {"path": str(path), "baseline_changed": True, "_capture": capture(before, before, previous, previous)}
            if collect:
                data, reverse = patch_bytes(arguments, previous, inverse=True, previous_hash=before["sha256"])
            else:
                data = patch_bytes(arguments, previous)
            if data is None:
                path.unlink()
            else:
                after_info = atomic_write(path, data)
        else:
            try:
                descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError:
                previous = None
            else:
                with os.fdopen(descriptor, "rb") as source:
                    info = os.fstat(source.fileno())
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "PERMISSION_DENIED", "Patch requires an unlinked regular file")
                    before_state = metadata(info,descriptor=source.fileno()) if collect else None
                    previous = source.read(PATCH_MAX_BYTES + 1)
                    if collect:
                        require(before_state == metadata(os.fstat(source.fileno()),descriptor=source.fileno()),"SOURCE_VERSION_CHANGED","File changed while its patch baseline was read")
                    require(len(previous) <= PATCH_MAX_BYTES, "PATCH_TOO_LARGE", "Use a program to edit files larger than 8 MiB")
            before = observed(previous,state=before_state) if collect else None
            if baseline is not None and not same_revision(baseline, before):
                return {"path": str(path), "baseline_changed": True, "_capture": capture(before, before, previous, previous)}
            if collect:
                data, reverse = patch_bytes(arguments, previous, inverse=True, previous_hash=before["sha256"])
            else:
                data = patch_bytes(arguments, previous)
            if data is None:
                os.unlink(path.name, dir_fd=parent)
            else:
                temporary = ".oea-patch-" + uuid.uuid4().hex
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                try:
                    with os.fdopen(descriptor, "wb") as output:
                        if previous is not None:
                            os.fchmod(output.fileno(), stat.S_IMODE(info.st_mode))
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                        after_info = os.fstat(output.fileno())
                    os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=parent)
                    except FileNotFoundError:
                        pass
    result = {"path": str(path), "deleted": True} if data is None else {
        "path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "artifact_candidate": True}
    if collect:
        written = observed(data,after_info,fingerprint=result.get("sha256"))
        try:
            current = digest_file(paths,str(path))["after"]
        except (OSError, RuntimeFault) as error:
            current = {"exists":None,"identity":None,"sha256":None,"bytes":None,"modified_ns":None,"change_stamp":None,
                       "observation_error":error.code if isinstance(error,RuntimeFault) else "FILE_UNAVAILABLE"}
        changed = not same_revision(written,current)
        after = written if changed else current
        result["_capture"] = capture(before,after,previous,data,include_content=data is None or changed)
        result["_capture"]["detail"] = {"reverse":reverse}
        if changed:
            result["_capture"]["observed_after"] = current
    return result
