-- Preserve existing external-file records. New manual uploads live in SQLite.
BEGIN IMMEDIATE;
CREATE TABLE attachments_v3 (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    file_key TEXT NOT NULL,
    filename TEXT NOT NULL,
    local_path TEXT,
    state TEXT NOT NULL CHECK(state IN ('missing','ready','failed')),
    content BLOB,
    CHECK(state <> 'ready' OR local_path IS NOT NULL OR content IS NOT NULL),
    CHECK(content IS NULL OR (state='ready' AND local_path IS NULL
        AND typeof(content)='blob' AND length(content) BETWEEN 1 AND 20971520)),
    FOREIGN KEY(user_id, message_id) REFERENCES messages(user_id, id) ON DELETE CASCADE,
    UNIQUE(user_id, message_id, file_key)
);
INSERT INTO attachments_v3(id,user_id,message_id,file_key,filename,local_path,state)
SELECT id,user_id,message_id,file_key,filename,local_path,state FROM attachments;
DROP TABLE attachments;
ALTER TABLE attachments_v3 RENAME TO attachments;
PRAGMA user_version = 3;
COMMIT;
