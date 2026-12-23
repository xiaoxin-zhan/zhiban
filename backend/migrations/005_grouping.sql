BEGIN IMMEDIATE;
ALTER TABLE messages ADD COLUMN sender_key TEXT;
ALTER TABLE messages ADD COLUMN merge_reason TEXT;
PRAGMA user_version = 5;
COMMIT;
