"""Clients and parsers for each external data source."""

from disprop.sources import edgar

# Request rate limits per host, shared by every step that downloads.
RATE_LIMITS = {**edgar.SEC_RATE_LIMITS}
