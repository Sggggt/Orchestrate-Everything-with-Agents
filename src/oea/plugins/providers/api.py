"""Python interface for a separately installed Agent Provider v2 process."""

from abc import ABC, abstractmethod

from oea.contracts.errors import RuntimeFault


class AgentProvider(ABC):
    """Implement the core methods and any optional operations declared in plugin.json.

    Return the exact native ID under the field named by agent_provider.native_id on
    new, resolve, resume, prepare and history. Input arguments use thread_id.
    """

    def __init__(self, *, project, provider, directory, emit, executable):
        self.project, self.provider, self.directory = project, provider, directory
        self.emit, self.executable, self.commands = emit, executable, False

    @abstractmethod
    async def new(self, context_window=None, *, launch_mode=None):
        """Create a native conversation. Only declared isolated modes receive launch_mode."""

    @abstractmethod
    async def resolve(self, thread_id):
        """Verify the requested identity and project directory, then return its summary."""

    async def resume(self, thread_id):
        """Reopen an exact conversation previously created through this provider."""
        return await self.resolve(thread_id)

    async def prepare(self, thread_id):
        """Acquire an exact writer if needed. The Host checks the login again afterwards."""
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

    async def handle(self, method, params):
        if method in {"new", "resolve", "resume", "prepare", "history", "send", "wake", "controls",
                      "configure", "approve", "stop"}:
            operation = getattr(self, method, None)
            if operation:
                return await operation(**params)
        raise RuntimeFault("PROVIDER_UNSUPPORTED", "会话插件不支持此操作。")
