"""The API's settings: the device token and where its files live."""

from pathlib import Path

from pydantic import SecretStr

from disprop.config import Settings


class ApiSettings(Settings):
    # The device token every request must carry (ADR-0021).
    api_token: SecretStr | None = None

    @property
    def serving_path(self) -> Path:
        """The DuckDB file published from the results, which the API only reads."""
        return self.data_dir / "serving" / "disprop.duckdb"

    @property
    def state_path(self) -> Path:
        """The user's holdings and watchlist, the only state the API writes."""
        return self.data_dir / "app" / "state.sqlite"
