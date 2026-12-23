-- 在新库中执行一次。每个新连接都要开启外键校验。
PRAGMA foreign_keys = ON;
BEGIN;

-- 1. 身份与偏好
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE CHECK(length(trim(username)) > 0),
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student' CHECK(role IN ('student','maintainer'))
);
CREATE TABLE profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    grade TEXT, college TEXT, major TEXT, class_name TEXT,
    interests_json TEXT NOT NULL DEFAULT '[]',
    reminder_minutes_json TEXT NOT NULL DEFAULT '[4320,1440,120]'
);

-- 2. 来源群及增量同步位置
CREATE TABLE subscriptions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    group_key TEXT NOT NULL, group_name TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('notice','mixed')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    last_cursor TEXT, last_success_at INTEGER,
    UNIQUE(user_id, group_key),
    UNIQUE(user_id, id)
);

-- 3. 一条通知是一个事项，可以关联多条原文
CREATE TABLE notices (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 90),
    summary TEXT,
    category TEXT NOT NULL DEFAULT 'pending'
        CHECK(category IN ('pending','required','optional','info')),
    applies INTEGER CHECK(applies IN (0,1)), -- NULL 表示尚未确认
    manually_classified INTEGER NOT NULL DEFAULT 0 CHECK(manually_classified IN (0,1)),
    starred INTEGER NOT NULL DEFAULT 0 CHECK(starred IN (0,1)),
    read_at INTEGER, deadline INTEGER, event_at INTEGER,
    UNIQUE(user_id, id)
);
CREATE INDEX notice_list ON notices(user_id, category, id DESC);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    notice_id INTEGER, subscription_id INTEGER,
    source_key TEXT NOT NULL, -- 群消息编号或手动导入请求的唯一标识
    sender TEXT, sent_at INTEGER NOT NULL, body TEXT NOT NULL,
    FOREIGN KEY(user_id, notice_id) REFERENCES notices(user_id, id) ON DELETE CASCADE,
    FOREIGN KEY(user_id, subscription_id) REFERENCES subscriptions(user_id, id),
    UNIQUE(user_id, id),
    UNIQUE(user_id, subscription_id, source_key)
);
-- SQLite 允许唯一约束内有多个 NULL，手动来源需要独立索引。
CREATE UNIQUE INDEX manual_once ON messages(user_id, source_key) WHERE subscription_id IS NULL;
CREATE INDEX evidence ON messages(user_id, notice_id, sent_at);

CREATE TABLE attachments (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
    file_key TEXT NOT NULL, filename TEXT NOT NULL, local_path TEXT,
    state TEXT NOT NULL CHECK(state IN ('missing','ready','failed')),
    CHECK(state <> 'ready' OR local_path IS NOT NULL),
    FOREIGN KEY(user_id, message_id) REFERENCES messages(user_id, id) ON DELETE CASCADE,
    UNIQUE(user_id, message_id, file_key)
);
CREATE TABLE revisions (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL, notice_id INTEGER NOT NULL,
    old_deadline INTEGER, new_deadline INTEGER, changed_at INTEGER NOT NULL,
    reason TEXT NOT NULL,
    FOREIGN KEY(user_id, notice_id) REFERENCES notices(user_id, id) ON DELETE CASCADE
);

-- 4. 一个事项在当前账号下至多对应一项任务。
-- 保留任务并删除来源时，先显式将 notice_id 置空，保留标题及截止时间。
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    notice_id INTEGER,
    title TEXT NOT NULL, deadline INTEGER, completed_at INTEGER,
    FOREIGN KEY(user_id, notice_id) REFERENCES notices(user_id, id),
    UNIQUE(user_id, notice_id),
    UNIQUE(user_id, id)
);
CREATE INDEX pending_tasks ON tasks(user_id, deadline) WHERE completed_at IS NULL;

CREATE TABLE reminders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL, task_id INTEGER NOT NULL,
    fire_at INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','sent','cancelled')),
    FOREIGN KEY(user_id, task_id) REFERENCES tasks(user_id, id) ON DELETE CASCADE,
    UNIQUE(user_id, task_id, fire_at)
);
CREATE INDEX due_reminders ON reminders(user_id, fire_at) WHERE state='pending';

-- 5. 维护与反馈
CREATE TABLE sync_runs (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, subscription_id INTEGER NOT NULL,
    started_at INTEGER NOT NULL, succeeded INTEGER NOT NULL CHECK(succeeded>=0),
    failed INTEGER NOT NULL CHECK(failed>=0), error_code TEXT,
    FOREIGN KEY(user_id, subscription_id) REFERENCES subscriptions(user_id, id)
);
CREATE TABLE feedback (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL, description TEXT NOT NULL, created_at INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','processing','resolved')),
    response TEXT
);
PRAGMA user_version = 1;
COMMIT;
