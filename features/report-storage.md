# Report persistence

The report service supports persistent SQLite by default, an in-memory store with optional JSON persistence, and an optional PostgreSQL/PostGIS backend. Store implementations support report retrieval and updates used by submission and review flows.

SQLite defaults to `data/reports.db`. Backend selection and external database availability depend on deployment configuration. Implementation: `src/storage/sqlite_report_store.py`, `report_store.py`, `postgres_store.py`. Tests include `tests/test_report_store.py` and `test_postgres_store.py`.
