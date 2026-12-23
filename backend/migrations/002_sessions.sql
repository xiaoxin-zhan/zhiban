BEGIN IMMEDIATE;
ALTER TABLE profiles ADD COLUMN nickname TEXT NOT NULL DEFAULT '';
CREATE TABLE sessions (
    digest TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE INDEX session_expiration ON sessions(expires_at);
PRAGMA user_version = 2;
COMMIT;
