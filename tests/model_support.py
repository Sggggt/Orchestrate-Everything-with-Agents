"""Register a model connection for an isolated test Host."""

from uuid import uuid4


async def register_model(host, model):
    saved = await host.model_profiles.save(f"{model.model or 'model'}-{uuid4().hex}", model)
    return saved["id"]


async def resume_as_controller(host, run_id, idempotency_key, **params):
    """A nonhuman control identity answers its designated persistent request."""
    return await host.registry.call("runs.resume", {"run_id": run_id, "idempotency_key": idempotency_key, **params}, consumer_id="test-controller")
