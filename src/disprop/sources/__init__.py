"""Clients and parsers for each external data source."""

from disprop.sources import alpaca, calendars, edgar, wayback

# Request rate limits per host, shared by every step and process that downloads.
RATE_LIMITS = {
    **edgar.SEC_RATE_LIMITS,
    **alpaca.RATE_LIMITS,
    **calendars.RATE_LIMITS,
    **wayback.RATE_LIMITS,
}
