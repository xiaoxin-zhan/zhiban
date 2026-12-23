"""独立的数据库设计实验。每个测试都新建内存库，不读写 practice.db。"""
import sqlite3
from pathlib import Path
from unittest import TestCase, main


class DesignTests(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf8"))
        self.sql = self.db.execute
        with self.db:
            self.sql("INSERT INTO users(id,username,password_hash) VALUES (1,'甲','fixture'),(2,'乙','fixture')")
            self.sql("INSERT INTO subscriptions(id,user_id,group_key,group_name,mode) VALUES (1,1,'A','班群','notice')")
            self.sql("INSERT INTO notices(id,user_id,title) VALUES (1,1,'课程报告')")
            self.sql("INSERT INTO tasks(id,user_id,notice_id,title) VALUES (1,1,1,'课程报告')")

    def test_three_messages_one_notice(self):
        for i, text in enumerate(["提交报告和原型", "用学号命名", "今晚八点前上传"]):
            self.sql("""INSERT INTO messages(user_id,notice_id,subscription_id,source_key,sent_at,body)
                        VALUES (1,1,1,?,?,?)""", (str(i), i, text))
        row = self.sql("""SELECT n.title, count(m.id), count(DISTINCT t.id)
                          FROM notices n JOIN messages m ON n.id=m.notice_id
                          JOIN tasks t ON n.id=t.notice_id
                          WHERE n.user_id=1 GROUP BY n.id""").fetchone()
        self.assertEqual(row, ("课程报告", 3, 1))

    def test_block_cross_account_link(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("INSERT INTO tasks(user_id,notice_id,title) VALUES (2,1,'越权关联')")

    def test_task_unique(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.sql("INSERT INTO tasks(user_id,notice_id,title) VALUES (1,1,'重复任务')")

    def test_duplicate_source(self):
        for group in (1, None):
            stmt = """INSERT INTO messages(user_id,subscription_id,source_key,sent_at,body)
                      VALUES (1,?,'A1',1,'原文')"""
            self.sql(stmt, (group,))
            with self.assertRaises(sqlite3.IntegrityError):
                self.sql(stmt, (group,))

    def test_read_is_not_done(self):
        self.sql("UPDATE notices SET read_at=100 WHERE user_id=1 AND id=1")
        self.assertIsNone(self.sql("SELECT completed_at FROM tasks WHERE id=1").fetchone()[0])

    def test_detach_then_delete(self):
        with self.db:
            self.sql("INSERT INTO messages(user_id,notice_id,source_key,sent_at,body) VALUES (1,1,'X',1,'原文')")
            self.sql("UPDATE tasks SET notice_id=NULL WHERE user_id=1 AND notice_id=1")
            self.sql("DELETE FROM notices WHERE user_id=1 AND id=1")
        self.assertEqual(self.sql("SELECT user_id,notice_id,title FROM tasks").fetchone(), (1,None,"课程报告"))
        self.assertEqual(self.sql("SELECT count(*) FROM messages").fetchone()[0], 0)

    def test_reschedule(self):
        # 用相对秒数模拟延期两天，旧计划的提前一天与新计划的提前三天重合。
        day = 86400
        for due in [10*day, 12*day]:
            with self.db:
                self.sql("UPDATE notices SET deadline=? WHERE id=1", (due,))
                self.sql("UPDATE tasks SET deadline=? WHERE notice_id=1", (due,))
                self.sql("UPDATE reminders SET state='cancelled' WHERE task_id=1 AND state='pending'")
                for offset in (3*day, day, 7200):
                    self.sql("""INSERT INTO reminders(user_id,task_id,fire_at) VALUES (1,1,?)
                                ON CONFLICT(user_id,task_id,fire_at) DO UPDATE SET state='pending'
                                WHERE reminders.state='cancelled'""", (due-offset,))
        actual = self.sql("SELECT fire_at FROM reminders WHERE state='pending' ORDER BY fire_at").fetchall()
        self.assertEqual(actual, [(9*day,), (11*day,), (12*day-7200,)])
        self.assertEqual(self.sql("PRAGMA foreign_key_check").fetchall(), [])

    def test_rollback(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.sql("UPDATE notices SET deadline=100 WHERE id=1")
                self.sql("INSERT INTO reminders(user_id,task_id,fire_at) VALUES (1,999,10)")
        self.assertIsNone(self.sql("SELECT deadline FROM notices WHERE id=1").fetchone()[0])


if __name__ == "__main__":
    main(verbosity=2)
