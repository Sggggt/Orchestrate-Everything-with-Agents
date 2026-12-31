"""Identify the CLI's private transcript pointer without rewriting conversation text."""

import hashlib
from pathlib import Path

from oea.contracts.errors import require
from oea.security.files import atomic_write


INTRO = "This session is being continued from a previous conversation that ran out of context."
POINTER = ("\n\nIf you need specific details from before compaction (like exact code snippets, "
           "error messages, or content you generated), read the full transcript at: ")


class NativeSummary:
    """Only an SDK compaction event can attest to the generated summary block.

    The Messages API represents that block as ordinary user text. Keep just
    its session-bound fingerprint across restarts, never a second transcript.
    """

    def __init__(self, directory, session):
        self.session = session
        self.projects = directory / "profile" / ".claude" / "projects"
        self.receipt = directory / "compact.sha256"
        self.digest = self.receipt.read_bytes() if self.receipt.exists() else None
        self.anchor = None

    def boundary(self, packet):
        segment = packet["compact_metadata"].get("preserved_segment") or {}
        self.anchor = segment.get("anchor_uuid")

    def fingerprint(self, text):
        return hashlib.sha256((self.session + "\0" + text).encode()).digest()

    def capture(self, packet):
        if not self.anchor or packet.get("uuid") != self.anchor:
            return
        self.anchor = None
        message = packet["message"]
        blocks = message["content"]
        require(packet.get("isSynthetic") is True and message["role"] == "user" and isinstance(blocks, list)
                and len(blocks) == 1 and blocks[0].get("type") == "text",
                "PROVIDER_UNSUPPORTED", "Unrecognized Claude compaction event")
        text = blocks[0]["text"]
        self.without_pointer(text)
        self.digest = self.fingerprint(text)
        atomic_write(self.receipt, self.digest)

    def without_pointer(self, text):
        before, separator, rest = text.rpartition(POINTER)
        target, _, continuation = rest.partition("\n")
        path = Path(target)
        require(separator and before.startswith(INTRO) and path.parent.parent == self.projects
                and path.name == self.session + ".jsonl"
                and continuation.startswith("Continue the conversation from where it left off"),
                "PROVIDER_UNSUPPORTED", "Unverified Claude transcript reference")
        return before + "\n\n" + continuation

    def verified_text(self, payload):
        # The SDK prepends a date reminder before the generated text. A
        # matching string later in a prompt or tool result is not evidence.
        first = payload["messages"][0]
        blocks = first["content"]
        require(self.digest and first["role"] == "user" and isinstance(blocks, list)
                and len(blocks) >= 2 and blocks[0].get("text", "").startswith("<system-reminder>")
                and blocks[1].get("type") == "text" and self.fingerprint(blocks[1]["text"]) == self.digest,
                "PROVIDER_UNSUPPORTED", "Unverified Claude summary")
        return blocks[1]["text"]
