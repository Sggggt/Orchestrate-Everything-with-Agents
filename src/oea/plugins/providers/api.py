"""Python interface for a separately installed Agent Provider v2 process."""

from abc import ABC, abstractmethod
from itertools import groupby, islice

from oea.contracts.errors import RuntimeFault

HISTORY_ROWS = 100
HISTORY_CHARACTERS = 128 * 1024
MESSAGE_CHUNK = 32768


def history_window(entries, tail=()):
    """Page newest-first (cursor, item) pairs without splitting a chunked group request."""
    def turn(entry):
        cursor, item = entry
        if item["role"] == "user":
            key, _, offset = item["id"].rpartition("-")
            if key and len(offset) <= 12 and offset.isdecimal() and int(offset) % MESSAGE_CHUNK == 0:
                return key
        return cursor

    selected = []
    size = sum(len(item["text"]) for item in tail)
    for _, group in groupby(islice(entries, HISTORY_ROWS + 1), turn):
        batch = list(group)
        length = sum(len(item["text"]) for _, item in batch)
        if len(selected) + len(tail) + len(batch) > HISTORY_ROWS or size + length > HISTORY_CHARACTERS:
            if selected or tail:
                return selected[::-1], batch[0][0]
            # Escaping a single group request can expand its 64 KiB body sixfold.
            # Keep that envelope intact for projection. Ordinary long text stays pageable.
            first = batch[-1][1]
            if not (first["role"] == "user" and len(batch) <= HISTORY_ROWS and length <= 512 * 1024 and
                    first["text"].startswith(("OEA group mention. ", "{"))):
                for cursor, item in batch:
                    if selected and (len(selected) >= HISTORY_ROWS or size + len(item["text"]) > HISTORY_CHARACTERS):
                        return selected[::-1], cursor
                    selected.append(item)
                    size += len(item["text"])
                continue
        selected.extend(item for _, item in batch)
        size += length
    return selected[::-1], None


class AgentProvider(ABC):
    """Implement the core methods and any optional operations declared in plugin.json.

    Return the exact native ID under the field named by agent_provider.native_id on
    new, resolve, resume, prepare and history. Input arguments use thread_id.
    """

    def __init__(self, *, project, provider, directory, emit, executable):
        self.project, self.provider, self.directory = project, provider, directory
        self.emit, self.executable, self.commands = emit, executable, False
        self.projected = self.projected_commands = self.managed_write = False

    @abstractmethod
    async def new(self, context_window=None, *, launch_mode=None):
        """Create a native conversation. Only declared isolated modes receive launch_mode."""

    @abstractmethod
    async def resolve(self, thread_id):
        """Verify the requested identity and project directory, then return its summary."""

    async def resume(self, thread_id, *, launch_mode=None):
        """Reopen an exact conversation previously created through this provider."""
        if launch_mode is not None:
            raise RuntimeFault("PROVIDER_UNSUPPORTED", "当前插件无法按原启动模式恢复对话。")
        return await self.resolve(thread_id)

    async def prepare(self, thread_id):
        """Acquire the exact writer before receiving the message body.

        PROVIDER_BUSY means this managed turn can signal idle. Report
        PROVIDER_EXTERNAL_CONTROL only for confirmed writer exclusion before
        submission. Never classify a timeout or a dispatched turn as either.
        """
        return await self.resolve(thread_id)

    @abstractmethod
    async def history(self, thread_id, cursor=None):
        """Return the requested page of public conversation items and state."""

    @abstractmethod
    async def send(self, thread_id, text, images=()):
        """Start or steer a private turn on the already prepared conversation."""

    @abstractmethod
    async def wake(self, thread_id, message, images=()):
        """Process one directed group request, keeping private output private."""

    async def close(self):
        """Release provider-owned resources on EOF."""

    async def verify_workspace(self, environment):
        """Verify the native build and work routes. Report an opaque identity only when available."""
        raise RuntimeFault("PROVIDER_UNSUPPORTED", "This provider has no verified workspace adapter")

    async def bind_workspace(self, environment):
        """Adapters may attach native callbacks after verifying their execution boundary."""
        return await self.verify_workspace(environment)

    async def handle(self, method, params):
        if method in {"new", "resolve", "resume", "prepare", "history", "send", "wake", "controls",
                      "configure", "approve", "stop", "children", "child_history", "bind_workspace",
                      "workspace_reload", "workspace_controls", "workspace_configure"}:
            operation = getattr(self, method, None)
            if operation:
                return await operation(**params)
        raise RuntimeFault("PROVIDER_UNSUPPORTED", "会话插件不支持此操作。")
