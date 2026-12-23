BEGIN IMMEDIATE;
ALTER TABLE notices ADD COLUMN legacy_group INTEGER NOT NULL DEFAULT 0 CHECK(legacy_group IN (0,1));
UPDATE notices SET legacy_group=1 WHERE EXISTS (
 SELECT 1 FROM messages m WHERE m.user_id=notices.user_id
 AND m.notice_id=notices.id AND m.subscription_id IS NOT NULL);
CREATE TABLE monitor_state(
 user_id INTEGER NOT NULL, subscription_id INTEGER NOT NULL,
 started_at INTEGER NOT NULL, folder TEXT, active INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(user_id,subscription_id),
 FOREIGN KEY(user_id,subscription_id) REFERENCES subscriptions(user_id,id) ON DELETE CASCADE
);
CREATE TABLE monitor_excluded(
 user_id INTEGER NOT NULL, subscription_id INTEGER NOT NULL, source_key TEXT NOT NULL,
 PRIMARY KEY(user_id,subscription_id,source_key),
 FOREIGN KEY(user_id,subscription_id) REFERENCES monitor_state(user_id,subscription_id) ON DELETE CASCADE
);
PRAGMA user_version=8;
COMMIT;
