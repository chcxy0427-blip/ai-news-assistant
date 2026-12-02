PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL, logs TEXT NOT NULL DEFAULT '[]', error TEXT);
CREATE TABLE IF NOT EXISTS digests (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, created_at TEXT NOT NULL, mode TEXT NOT NULL, payload TEXT NOT NULL, delivery TEXT NOT NULL DEFAULT 'not_sent');
CREATE TABLE IF NOT EXISTS schedule_days (day TEXT PRIMARY KEY, run_id TEXT NOT NULL);
-- v0.4: seven-day candidate pool and per-source health, created again by pool.py for older databases.
CREATE TABLE IF NOT EXISTS candidates (url TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', source_name TEXT NOT NULL DEFAULT '', source_rank INTEGER NOT NULL DEFAULT 3, published_at TEXT NOT NULL DEFAULT '', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, excerpt TEXT NOT NULL DEFAULT '', evidence_level TEXT NOT NULL DEFAULT 'rss_summary');
CREATE INDEX IF NOT EXISTS idx_candidates_published ON candidates(published_at);
CREATE TABLE IF NOT EXISTS source_health (name TEXT PRIMARY KEY, ok INTEGER NOT NULL DEFAULT 0, items INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', elapsed_ms INTEGER NOT NULL DEFAULT 0, checked_at TEXT NOT NULL DEFAULT '');
-- v0.5: quiet case log for runs and silent source checks.
CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL, run_id TEXT NOT NULL DEFAULT '', outcome TEXT NOT NULL DEFAULT '', payload TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS idx_cases_created ON cases(created_at);
CREATE TABLE IF NOT EXISTS monitor_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
