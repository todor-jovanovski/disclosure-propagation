"""Settings read from the environment and the `.env` file."""

from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DISPROP_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    # The filings that document steps cover: the development sample's (spec 14) or every Listed
    # firm's. Each filing is its own partition, so the full corpus reuses the sample's work.
    corpus: Literal["development", "full"] = "development"
    # SEC fair access requires a User-Agent naming the requester and a contact email.
    sec_user_agent: str = ""
    # Alpaca's free market data plan.
    alpaca_key_id: SecretStr | None = None
    alpaca_secret_key: SecretStr | None = None
    # The Research model's OpenAI-compatible server (spec 8): the served model, the identity of its
    # weights, the runtime and its version, and extra request fields such as reasoning_effort.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_revision: str = ""
    llm_runtime: str = ""
    llm_extra: dict[str, Any] = {}
    # Calls sent at once: a GPU server batches concurrent requests, a laptop wants one at a time.
    llm_concurrency: int = 1

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def tables_dir(self) -> Path:
        return self.data_dir / "tables"

    @property
    def llm_cache(self) -> Path:
        return self.data_dir / "llm" / "cache.sqlite"
