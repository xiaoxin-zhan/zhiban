BEGIN IMMEDIATE;
ALTER TABLE messages ADD COLUMN source_url TEXT;
CREATE TABLE supplements (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 20000),
    created_at INTEGER NOT NULL,
    FOREIGN KEY(user_id, message_id) REFERENCES messages(user_id, id) ON DELETE CASCADE
);
CREATE INDEX supplement_source ON supplements(user_id, message_id, id);
PRAGMA user_version = 4;
COMMIT;
