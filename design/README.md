# 知办 · 第二步 系统架构与数据库设计

schema.sql 作为第 1 版数据库迁移，由后端在空库执行。后续变更见 backend/migrations。设计测试仍在独立内存库运行。请勿将建表脚本直接套在练习库上。

## 用三句话理解表关系

老师发“提交报告和原型”“用学号命名”“今晚八点前上传”。三条原文各有独立来源编号，分别保留。确认同一主题后，让它们的 notice_id 指向同一条通知。学生只需交一次作业，因此只创建一个任务。

```mermaid
erDiagram
    USERS ||--o| PROFILES : configures
    USERS ||--o{ SUBSCRIPTIONS : selects
    USERS ||--o{ NOTICES : owns
    USERS ||--o{ FEEDBACK : submits
    SUBSCRIPTIONS ||--o{ SYNC_RUNS : records
    SUBSCRIPTIONS o|--o{ MESSAGES : receives
    NOTICES o|--o{ MESSAGES : groups
    MESSAGES ||--o{ ATTACHMENTS : includes
    NOTICES ||--o{ REVISIONS : records
    NOTICES o|--o| TASKS : creates
    USERS ||--o{ TASKS : tracks
    TASKS ||--o{ REMINDERS : schedules
```

## 系统分层与职责

Windows 客户端由 Electron 管理本地服务与系统通知，Vue 负责交互。第一版用练习网页代替客户端。后端先在一个 Python 服务中按职责分模块。

| 层次 | 位置与职责 | 接口边界 |
| --- | --- | --- |
| HTTP 接口 | main.py 与 schemas.py 校验参数和输出 | 后续从登录会话解析当前用户，客户端不得指定记录归属 |
| 业务处理 | services.py，按功能拆分通知、任务、同步和问答服务 | 一次业务操作由同一事务协调，失败回滚 |
| 数据访问 | models.py 与 SQLAlchemy 会话 | 读、写、检索与引用都限定当前账号，SQLite 每个连接都开启外键 |
| 外部能力 | 后续接入授权归档、模型、桌面提醒 | 模型只提出候选结论，业务层核对证据后才能更新状态 |

## 11 张表的阅读顺序

| 表 | 保存什么 | 对应需求 |
| --- | --- | --- |
| users | 账号、密码哈希和角色 | US01–02 |
| profiles | 年级班级、兴趣、默认提醒提前量 | US03、16、23 |
| subscriptions | 群标识、类型、监听开关与同步位置 | US07–09 |
| messages | 原始内容、时间、来源编号和关联事项 | US04、06、08、10 |
| attachments | 文件位置、来源文件编号与可用状态 | US04、11 |
| notices | 事项摘要、适用性、办理类型、关注和阅读时间 | US05、14–19 |
| revisions | 更新前后的期限、更正时间和原因 | US13 |
| tasks | 任务归属、来源和完成时间 | US12、21–22 |
| reminders | 触发时间和发送状态 | US23–24 |
| sync_runs | 同步成败计数与脱敏错误码 | US25 |
| feedback | 反馈描述、状态和处理意见 | US26 |

US20 的草稿先按需生成，不保存草稿历史。US27、US28 为候选需求。时间统一按 UTC 秒存储，显示时换算成本地时间。没有明确期限时保留 NULL。仅给出日期时保留原文并等待确认，不补造时刻。

## 从已有代码过渡

第一步 Notice.body 保存整段文字。新设计用 messages.body 保留每条原文，用 notices.summary 保存整理结果。手动导入时在同一事务创建一条通知和一条消息，任一步失败都不保留半成品。读取详情时按 sent_at 和 id 排序显示原文。

- 身份和办理类型分开判断。只有 applies 为 1 且 category 为 required 时自动建任务。关注、阅读或兴趣匹配不会触发完成。
- 同一账号、同一通知最多一条任务。删除手动通知并保留任务时，先把任务的 notice_id 设为空，再删除通知及原文。附件文件和检索缓存还需应用层清理。
- 任务保留标题与期限副本，方便删除来源后独立查看。改期时一次事务写入更正记录、更新通知和任务、取消旧节点、插入或恢复新节点。相同时间只允许一条提醒。
- 复合外键防止账号甲的任务关联账号乙的通知。它不能拦截未限定账号的查询。下一步需要用两个真实登录会话验证列表、详情和搜索隔离。

## 动手验证

在 zhiban 目录中执行以下命令，无须启动接口或安装第三方库。

```powershell
python .\design\test_design.py
```

先读 test_three_messages_one_notice 中的 JOIN。三行消息连接同一任务后，任务编号也会出现三次，所以用 COUNT(DISTINCT t.id) 得到一项任务。接着看 test_task_unique 和 test_rollback，分别验证重复写入被拒绝和事务失败后恢复原值。

## 下一次开发

先建立独立应用库和数据库迁移，加入账号注册、登录、退出和个人资料。会话方案需要在接入正式库前确定。第一步练习数据没有归属，不自动分配给第一个注册用户。首轮验收要求甲导入、乙查不到、甲重新登录后仍能查看。

