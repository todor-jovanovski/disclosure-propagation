"""The app's API (spec 15-17, ADR-0016, ADR-0020, ADR-0021).

FastAPI over a DuckDB file published from the results, with the user's holdings in a separate
SQLite file. Every endpoint answers as of a moment and filters on Knowledge time, and every request
carries the device token.
"""
