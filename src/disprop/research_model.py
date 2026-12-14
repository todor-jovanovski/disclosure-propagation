"""The language models as pipeline steps use them: their servers, clients and fingerprints.

Every language-model step calls an OpenAI-compatible server through one cached client, and puts
the model, its weights, the runtime and its task's version into its partitions' fingerprints, so
changing any of them makes the partitions stale. The Research model serves the pipeline; the
Gold set's pre-fill model (spec 8, ADR-0012), which may never be a Research model, has a server
of its own in the settings, so the two never share partitions.
"""

from collections.abc import Callable
from typing import Literal

from disprop.http import HttpClient
from disprop.llm import LlmCache, LlmClient, ModelConfig, Task
from disprop.pipeline import Context

# A call generates at most its task's budget, minutes on a GPU even behind a queue of concurrent
# calls; few retries, because a server that stays unreachable stops the run (see LlmClient).
TIMEOUT_SECONDS = 900.0
RETRIES = 2

type Role = Literal["research", "prefill"]
# The settings' prefix of each role's server.
_PREFIX: dict[Role, str] = {"research": "llm", "prefill": "prefill"}


def model_config(context: Context, role: Role = "research") -> ModelConfig:
    settings = context.settings
    prefix = _PREFIX[role]
    base_url, model, revision, runtime = (
        getattr(settings, f"{prefix}_{name}")
        for name in ("base_url", "model", "revision", "runtime")
    )
    if not (base_url and model and revision and runtime):
        upper = f"DISPROP_{prefix.upper()}"
        raise RuntimeError(
            f"set {upper}_BASE_URL, {upper}_MODEL, {upper}_REVISION and {upper}_RUNTIME in .env"
        )
    return ModelConfig(
        base_url=base_url,
        model=model,
        revision=revision,
        runtime=runtime,
        extra=getattr(settings, f"{prefix}_extra"),
    )


def client(context: Context, role: Role = "research") -> LlmClient:
    """The client every step of a run shares, so an unreachable server stops all of them."""

    def build() -> LlmClient:
        http = HttpClient(
            user_agent="disprop", limits={}, timeout=TIMEOUT_SECONDS, max_retries=RETRIES
        )
        return LlmClient(http, model_config(context, role), LlmCache(context.settings.llm_cache))

    return context.shared(f"llm_client/{role}", [], build)


def step_parameters(
    *tasks: Task, role: Role = "research"
) -> Callable[[Context], dict[str, object]]:
    """A step's `parameters`: the model, weights, runtime and request fields, and its tasks."""

    def parameters(context: Context) -> dict[str, object]:
        config = model_config(context, role)
        return {
            "tasks": [f"{task.name}/{task.version}" for task in tasks],
            "model": config.model,
            "revision": config.revision,
            "runtime": config.runtime,
            "extra": dict(config.extra),
        }

    return parameters
