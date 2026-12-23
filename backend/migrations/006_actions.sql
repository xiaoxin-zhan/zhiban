BEGIN IMMEDIATE;
ALTER TABLE notices ADD COLUMN manual_category INTEGER NOT NULL DEFAULT 0 CHECK(manual_category IN (0,1));
CREATE TABLE removed_sources(
    user_id INTEGER NOT NULL,
    subscription_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    PRIMARY KEY(user_id,subscription_id,source_key),
    FOREIGN KEY(user_id,subscription_id) REFERENCES subscriptions(user_id,id) ON DELETE CASCADE
);
PRAGMA user_version = 6;
COMMIT;
