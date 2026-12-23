"""按版本升级本地库，绝不修改无版本号的旧练习库。"""
from pathlib import Path

from sqlalchemy import URL, create_engine, event

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = (
    ROOT / "design/schema.sql",
    ROOT / "backend/migrations/002_sessions.sql",
    ROOT / "backend/migrations/003_attachments.sql",
    ROOT / "backend/migrations/004_sources.sql",
    ROOT / "backend/migrations/005_grouping.sql",
    ROOT / "backend/migrations/006_actions.sql",
    ROOT / "backend/migrations/007_reminders.sql",
    ROOT / "backend/migrations/008_monitor.sql",
)


def build_engine(path: Path):
    engine = create_engine(URL.create("sqlite", database=str(path)))

    @event.listens_for(engine, "connect")
    def enable_constraints(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def migrate(engine):
    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        version = raw.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and raw.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            raise RuntimeError("已有未标记版本的数据库，已停止启动以保护原数据")
        if not 0 <= version <= len(MIGRATIONS):
            raise RuntimeError("数据库版本不兼容")
        for script in MIGRATIONS[version:]:
            try:
                raw.executescript(script.read_text(encoding="utf-8-sig"))
            except Exception:
                raw.rollback()
                raise
