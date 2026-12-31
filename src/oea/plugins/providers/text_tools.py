"""Map line-oriented client operations to versioned project reads and edit drafts."""

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode


class ProjectText:
    def __init__(self, call, name, identity):
        self.call, self.name, self.identity = call, name, identity

    async def edit(self, operation, **fields):
        key = encode([self.name, self.identity, operation, fields.get("offset", 0)])
        result = await self.call("edit_file", {"operation": operation, **fields}, key)
        if result.get("isError") or result.get("error"):
            error = result.get("error") or {}
            raise RuntimeFault(error.get("code", "WORK_FAILED"), error.get("safe_message") or "File unavailable")
        return result

    async def _text(self, page, target, through=None):
        chunks = [page["text"]]
        baseline = page["baseline"]
        lines = page["text"].count("\n")
        offset = 0
        while page["next_offset"] is not None and (through is None or lines < through):
            require(page["next_offset"] > offset, "PROVIDER_ERROR", "Invalid project text cursor")
            offset = page["next_offset"]
            page = await self.edit("read", **target, offset=offset, limit=65536)
            # Draft pages already identify the snapshot. Live reads must each
            # confirm the same file version before their text can be combined.
            if "path" in target:
                require(page["baseline"] == baseline, "SOURCE_VERSION_CHANGED", "File changed while reading")
            chunks.append(page["text"])
            lines += page["text"].count("\n")
        return "".join(chunks)

    async def read(self, path, *, start=1, limit=None):
        require(type(start) is int and start > 0 and (limit is None or type(limit) is int and limit >= 0),
                "INVALID_REQUEST", "Invalid line range")
        end = start - 1 + limit if limit is not None else None
        first = await self.edit("read", path=path, offset=0, limit=65536)
        text = await self._text(first, {"path": path}, end)
        return "".join(text.splitlines(keepends=True)[start - 1:end])

    async def write(self, path, content, *, append=False):
        require(isinstance(content, str), "INVALID_REQUEST", "Supply UTF-8 text")
        draft = await self.edit("open", path=path)
        if append:
            content = await self._text(draft, {"draft_id": draft["draft_id"]}) + content
        return await self._commit(draft, content)

    async def replace(self, path, changes):
        """Locate each requested replacement in the original draft, then commit once."""
        require(changes and all(isinstance(old, str) and old and isinstance(new, str) and old != new
                                for old, new in changes), "INVALID_REQUEST", "Invalid replacement")
        draft = await self.edit("open", path=path)
        original = await self._text(draft, {"draft_id": draft["draft_id"]})
        if len(changes) == 1:
            old, new = changes[0]
            require(old in original, "PATCH_CONFLICT", "No exact match in the file")
            return await self._commit(draft, original.replace(old, new))
        edits = []
        for old, new in changes:
            index = original.find(old)
            require(index >= 0, "PATCH_CONFLICT", "No exact match in the file")
            while index >= 0:
                edits.append((index, index + len(old), new))
                index = original.find(old, index + len(old))
        result, cursor = [], 0
        for start, end, replacement in sorted(edits):
            require(start >= cursor, "PATCH_CONFLICT", "Overlapping edits")
            result.extend((original[cursor:start], replacement))
            cursor = end
        result.append(original[cursor:])
        return await self._commit(draft, "".join(result))

    async def _commit(self, draft, content):
        await self.edit("write", draft_id=draft["draft_id"], content=content)
        return await self.edit("commit", draft_id=draft["draft_id"])
