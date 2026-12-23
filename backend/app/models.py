"""SQL 脚本负责建表和约束。这里只映射业务层实际使用的列。"""
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]
    password_hash: Mapped[str]


class LoginSession(Base):
    __tablename__ = "sessions"
    digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    expires_at: Mapped[int]


class Profile(Base):
    __tablename__ = "profiles"
    user_id: Mapped[int] = mapped_column(primary_key=True)
    interests_json: Mapped[str] = mapped_column(default="[]")
    nickname: Mapped[str]
    grade: Mapped[str | None]
    college: Mapped[str | None]
    major: Mapped[str | None]
    class_name: Mapped[str | None]


class Notice(Base):
    legacy_group: Mapped[bool] = mapped_column(default=False)
    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    title: Mapped[str]
    category: Mapped[str] = mapped_column(default="pending")
    applies: Mapped[bool | None]
    manually_classified: Mapped[bool] = mapped_column(default=False)
    starred: Mapped[bool] = mapped_column(default=False)
    manual_category: Mapped[bool] = mapped_column(default=False)
    deadline: Mapped[int | None]


class Task(Base):
    offsets: Mapped[str] = mapped_column(default="[4320,1440,120]")
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    notice_id: Mapped[int | None]
    title: Mapped[str]
    deadline: Mapped[int | None]
    completed_at: Mapped[int | None]


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    notice_id: Mapped[int | None]
    subscription_id: Mapped[int | None]
    source_key: Mapped[str]
    source_url: Mapped[str | None]
    sender: Mapped[str | None]
    sender_key: Mapped[str | None]
    merge_reason: Mapped[str | None]
    sent_at: Mapped[int]
    body: Mapped[str]


class Supplement(Base):
    __tablename__ = "supplements"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    message_id: Mapped[int]
    body: Mapped[str]
    created_at: Mapped[int]


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    group_name: Mapped[str]
    group_key: Mapped[str]
    mode: Mapped[str]
    enabled: Mapped[bool]
    last_cursor: Mapped[str | None]
    last_success_at: Mapped[int | None]


class SyncRun(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    subscription_id: Mapped[int]
    started_at: Mapped[int]
    succeeded: Mapped[int]
    failed: Mapped[int]
    error_code: Mapped[str | None]


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int]
    message_id: Mapped[int]
    file_key: Mapped[str]
    filename: Mapped[str]
    state: Mapped[str]
    content: Mapped[bytes | None] = mapped_column(deferred=True)
