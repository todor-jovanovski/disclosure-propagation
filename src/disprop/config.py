"""Settings read from the environment and the `.env` file."""

from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DISPROP_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    # The drawn Gold set sample and the author's labels, kept in git (ADR-0023).
    gold_dir: Path = Path("gold")
    # The filings that document steps cover: the development sample's (spec 14), the Gold set's
    # (spec 9.1), every Listed firm's, or its recent ones, live filings included, which the live
    # forecasts' loop reads (`disprop.live.forecasts`). Each filing is its own partition, so the
    # full corpus reuses the other two corpora's work.
    corpus: Literal["development", "gold", "full", "live"] = "development"
    # SEC fair access requires a User-Agent naming the requester and a contact email.
    sec_user_agent: str = ""
    # Alpaca's free market data plan.
    alpaca_key_id: SecretStr | None = None
    alpaca_secret_key: SecretStr | None = None
    # The free calendar feeds (ADR-0003): either one gives earnings dates with consensus, and
    # without both the app shows dates estimated from each company's history.
    finnhub_key: SecretStr | None = None
    alpha_vantage_key: SecretStr | None = None
    # The Research model's OpenAI-compatible server (spec 8): the served model, the identity of its
    # weights, the runtime and its version, and extra request fields such as reasoning_effort.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_revision: str = ""
    llm_runtime: str = ""
    llm_extra: dict[str, Any] = {}
    # Calls sent at once, across the partitions a model step computes at the same time: a GPU
    # server batches concurrent requests, a laptop wants one at a time.
    llm_concurrency: int = 1
    # The Gold set's pre-fill model (spec 8, ADR-0012), Qwen3, on a server of the same kind.
    prefill_base_url: str = ""
    prefill_model: str = ""
    prefill_revision: str = ""
    prefill_runtime: str = ""
    prefill_extra: dict[str, Any] = {}

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def tables_dir(self) -> Path:
        return self.data_dir / "tables"

    @property
    def forecast_log_dir(self) -> Path:
        """The Prospective forecast log, a file for each day (`disprop.forecast.prospective`)."""
        return self.data_dir / "forecast-log"

    @property
    def rate_limits_dir(self) -> Path:
        """When each host's next request is due, for every process on this machine."""
        return self.data_dir / "rate-limits"

    @property
    def llm_cache(self) -> Path:
        return self.data_dir / "llm" / "cache.sqlite"
