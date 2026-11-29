"""Wire protocols share transport, receipts and execution policy."""

from oea.models.protocols import anthropic, openai


def protocol_for(model):
    return anthropic if model.protocol == "anthropic" else openai
