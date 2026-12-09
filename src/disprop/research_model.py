"""The Research model as pipeline steps use it: its server, its client and its fingerprint.

Every language-model step calls the same OpenAI-compatible server through one cached client, and
puts the model, its weights, the runtime and its task's version into its partitions' fingerprints,
so changing any of them makes the partitions stale.
"""

from collections.abc import Callable

from disprop.http import HttpClient
from disprop.llm import LlmCache, LlmClient, ModelConfig, Task
from disprop.pipeline import Context

# A call generates at most its task's budget, minutes on a GPU even behind a queue of concurrent
# calls; few retries, because a server that stays unreachable stops the run (see LlmClient).
TIMEOUT_SECONDS = 900.0
RETRIES = 2


def model_config(context: Context) -> ModelConfig:
    settings = context.settings
    if not (
        settings.llm_base_url
        and settings.llm_model
        and settings.llm_revision
        and settings.llm_runtime
    ):
        raise RuntimeError(
            "set DISPROP_LLM_BASE_URL, DISPROP_LLM_MODEL, DISPROP_LLM_REVISION and "
            "DISPROP_LLM_RUNTIME in .env"
        )
    return ModelConfig(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        revision=settings.llm_revision,
        runtime=settings.llm_runtime,
        extra=settings.llm_extra,
    )


def client(context: Context) -> LlmClient:
    """The client every step of a run shares, so an unreachable server stops all of them."""

    def build() -> LlmClient:
        http = HttpClient(
            user_agent="disprop", limits={}, timeout=TIMEOUT_SECONDS, max_retries=RETRIES
        )
        return LlmClient(http, model_config(context), LlmCache(context.settings.llm_cache))

    return context.shared("llm_client", [], build)


def step_parameters(*tasks: Task) -> Callable[[Context], dict[str, object]]:
    """A step's `parameters`: the model, weights, runtime and request fields, and its tasks."""

    def parameters(context: Context) -> dict[str, object]:
        config = model_config(context)
        return {
            "tasks": [f"{task.name}/{task.version}" for task in tasks],
            "model": config.model,
            "revision": config.revision,
            "runtime": config.runtime,
            "extra": dict(config.extra),
        }

    return parameters
