"""The app's API (spec 15-17, ADR-0016, ADR-0020, ADR-0021).

FastAPI over a DuckDB file published from the results, with the state the server writes (the
user's holdings, the devices that receive pushes and the live loop's record) in a separate SQLite
file. Every endpoint answers as of a moment and filters on Knowledge time, and every request
carries the device token.
"""
