# 知办 · 给下一位开发者和 AI 的交接书

更新于 2026-12-23，应用 v0.12.0，SQLite 版本 8。仓库根目录就是正式项目。拿到压缩包时，先进入含 start.ps1 的 zhiban 目录。本文可单独转发，运行和改动仍需要源码。

## 1. 可以直接发给接手 AI 的话

> 请继续开发我的 Windows 校园通知助手「知办」。先读 AI_HANDOFF.md 和 README.md，检查当前分支、提交和未提交改动，运行基线测试。保留现有界面、前后端接口和用户数据。优先复现指定群只接收新增消息的行为，确认上游是否有持续更新的授权来源，给出能验证的结果。不要把旧快照重读描述成企微实时接入。每轮实现一个可验收的小功能，补测试、更新交接记录，用中文解释我需要学的内容。交回分支、提交号、测试结果、未验证项和下一步。不要上传密钥、聊天数据、真实附件或本机数据库。

### 用户最看重的结果

- 这是个人软件工程课程项目，目标是能长期使用、能向老师演示并解释原理的完整软件。保留知办的视觉设计和 logo，避免另起演示工程。继续用中文沟通。
- 用户希望点选群后就能收到通知，目前仍需选授权归档目录。目标体验是用户能区分“服务在检查”“数据源有更新”“真正收到新消息”。
- 最终规则以**各群第一次成功开启监听**为起点。下载或安装时尚未选群，程序无法确定订阅范围。不要在安装、登录或首次扫描时批量整理历史。
- 用户可能暂时无暇学习。优先完成软件，每阶段把原理、真实代码入口、例子、练习及答案留在 docs。已有第 01–28 课，第 28 课与监听相关。早期文档记录当时设计，当前行为以代码和测试为准。

## 2. 开发机启动与验证

在 Windows PowerShell 中从根目录执行。准备 Python 3.11，确保 python 指向该解释器，首次安装依赖需要访问包源。后台选目录需要带 tkinter 的 Python 和交互式桌面。

~~~powershell
python --version
.\start.ps1
~~~

打开 http://127.0.0.1:8766/ 注册一个测试账号。接口页面在 /docs，机器可读契约在 /openapi.json。终端保持运行，Ctrl+C 关闭。端口被占用可用 .\start.ps1 -Port 8770，先确认旧进程没有使用同一个库。脚本创建 backend/.venv，优先用 uv，否则用系统 pip 的 --python 参数。它检查模块是否存在，依赖版本变更时应主动按 backend/requirements.txt 同步环境。

前后端按 JSON 接口分离。默认同一进程提供静态资源和 API，便于本地使用。分开调试时，先停掉合并模式，再在根目录开两个终端各执行一行，浏览器访问 5173。

~~~powershell
.\start.ps1 -ApiOnly -Port 8766
node .\frontend\dev.mjs 5173 8766
~~~

保持服务在 127.0.0.1 单进程运行。会话相关内存、后台轮询和托盘依赖本机进程。新增静态文件时同步核对 backend/app/main.py 和 frontend/dev.mjs 的放行列表，勿开放整个工作目录。

### 回归命令

先运行一次启动脚本装好依赖。以下命令在根目录开始。浏览器测试额外使用 Node.js、Playwright 和本机 Google Chrome，后端测试无此要求。

~~~powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q tests ../design/test_design.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_monitor.py tests/test_archive.py
Pop-Location

npm install --no-save --package-lock=false playwright
Push-Location backend
.\.venv\Scripts\python.exe -m tests.browser_check
Pop-Location
~~~

browser_check.py 自建临时库、随机端口和模拟模型，依次跑合并与分离部署。不要单独把 browser.cjs 指向日常使用的服务。若提示找不到 playwright，检查 Node 模块路径。若提示找不到 chrome，检查浏览器安装。模拟响应通过只说明调用流程可用。

## 3. 按业务定位源码

后端路径均相对 backend/app，前端路径相对 frontend。先从 main.py 对应路由进入，核对 schemas.py、具体业务模块和 tests 下同主题测试。

|要做的事|前端与接口|后端与观察点|
|---|---|---|
|注册、登录、个人资料|app.js、api.js，/api/register、/api/login、/api/me、/api/logout|auth.py、models.py。Bearer 令牌，前端 sessionStorage，服务端保存摘要，8 小时有效。所有对象按当前用户限定查询|
|通知列表与详情|app.js，/api/notices、/api/notices/{id}|services.py、analysis.py。搜索、关注、相关性、原文、补录与本地规则。测试 test_notices.py|
|群选择与同步|archive.js，/api/monitor、/api/subscriptions|monitor.py 管授权和轮询，archive.py 管解析、订阅、去重、写入，grouping.py 管分段。看 test_monitor、test_archive、test_grouping|
|附件|详情下载、/api/attachments/{id}、对应 content 入口|media.py、attachments.py。检查归属和文件合法性，缺件可补录。看 test_attachments、test_sources|
|办理与简报|actions.js，/api/overview、/api/tasks、/api/notices/{id}/task|tasks.py。核对截止时间再生成待办，处理完成、改期和删除影响。看 test_actions|
|提醒与托盘|reminders.js，/api/reminders、/api/tray|reminders.py、tray.py、tray.ps1。检查领取、投递回执、失败重试与站内兜底。看 test_reminders|
|可选 DeepSeek|ai.js，/api/ai/settings、preview、generate|assistant.py、deepseek.py。先预览再确认，结果可核对来源。看 test_ai|
|反馈、诊断和拆分|support.js，/api/feedback、/api/diagnostics、通知 split|support.py，test_support。维护者由启动参数 -MaintainerId 指向已存在的本机用户，默认关闭|

每日简报用于集中查看近期需要处理的通知和任务，演示时先展示列表与待办，再展示汇总。区分本地 overview 和用户确认后发送所选文本生成的 AI 简报。模型设置按会话保存在后端内存，退出或重启后重新填写。测试连接也可能收费。问答和简报一次最多选六条，引用校验不能保证结论正确。勿让 AI 自动向外发送新收到的消息。

## 4. 监听链路与关键约束

**当前上游输入是用户授权的本地导出文件。仓库不包含能从企微客户端自动取得新消息的采集端。** 如果导出停在上周，后台今天仍能正常检查，结果依然是零条。对接新来源应先确认可用的官方接口或获授权的持续导出方式、可读群范围和稳定消息编号。

1. 进入“群聊同步”选择“选择后台归档目录”。POST /api/monitor/pick 由本机程序打开目录框，支持单群目录、根下子目录以及 conversations 下子目录。目录阶段读群元数据，返回当前会话可用的临时 token。不要将请求改成让网页提交任意本机路径。
2. 对选中项 POST /api/monitor，提交 token、dataset、mode。首次需要非空有效快照来确认群身份。status.json 的 group 与 conversation 一致，群 conv_id 以 R: 开头。账号、数据集、会话 ID 共同区分来源，群名仅供展示。保持 dataset 稳定。
3. archive.boundary 保存 monitor_state 的起点和路径，用 monitor_excluded 登记首次快照的已有来源键。首次旧消息不进入通知业务表。之后跳过已排除编号和发送秒数小于起点的行。同秒出现的新编号可以进入。晚到的旧消息仍被过滤。
4. 后台线程约每 3 秒检查一次，签名不变时约 30 秒复核。按完整快照解析，last_cursor 是内容摘要，不能拿来做数字偏移。已有编号重复出现不会重复建通知。相同编号正文变更要检查 changed，不能假设内容已自动覆盖。通知模式与混合群过滤、连续消息合并会影响最终条数。
5. GET /api/monitor 对照检查时间、文件更新时间、接收统计。关闭网页后后端和有效会话仍需存在。退出或过期后停止处理。重启后登录并走 GET /api/me 恢复活动订阅，可补收仍在快照内且符合起点的离线消息。手动停止再开启会建立新起点，上游已丢弃的数据无法补回。
6. “仅本页监听”依赖浏览器目录权限及页面生命周期。单独选 JSONL 属于主动历史导入。验证新增边界时用后台入口，避免把三种行为混在一起。

## 5. 十分钟离线验收，不需要真实聊天或 API Key

使用全新测试账号。启动服务后，在另一个 PowerShell 7 窗口复制整段。它只向全新临时目录写入虚构数据。先等脚本打印路径，在页面选择该路径，选通知群模式并开启“学院群”，看到起点后才回到终端按回车。

~~~powershell
$root = Join-Path ([IO.Path]::GetTempPath()) ("zhiban-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root | Out-Null
'{"group":"学院群"}' | Set-Content (Join-Path $root 'status.json') -Encoding utf8NoBOM
function New-ZhibanSample($id, $body, $seconds) {
    @{local_id="$id";conv_id="R:example";conversation="学院群";sender="示例老师";
      send_time=$seconds;content=$body;files=@()} | ConvertTo-Json -Compress
}
$file = Join-Path $root 'messages.jsonl'
$old = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - 3600
New-ZhibanSample 1 '旧通知，周一交表' $old | Set-Content $file -Encoding utf8NoBOM
Write-Host $root
Read-Host '开启后台监听并确认零条后，按回车'
$now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
New-ZhibanSample 2 '请全班周五前提交报告' $now | Add-Content $file -Encoding utf8NoBOM
New-ZhibanSample 3 '迟到的旧公告' $old | Add-Content $file -Encoding utf8NoBOM
~~~

|操作|应观察到的结果|异常时先看|
|---|---|---|
|首次开启|旧通知不出现|是否点了单文件导入，是否为全新测试来源|
|按回车并等两个周期，刷新列表|只有提交报告，迟到旧公告被排除|目录更新时间、选中群、系统时间、状态错误|
|不改内容再次等待|无重复通知|来源编号、dataset 是否稳定|
|退出服务，在同一窗口追加编号 4、用当前秒数，重新启动登录|活动订阅补收 4，旧行不重建。检查详情，连续消息可能合并|是否曾手动停止，文件是否仍含这行|
|手动停止，追加编号 5 再开启|5 被当作新起点前的历史。再追加 6 应能接收|检查 started_at 和 monitor_excluded|
|换账号，检查通知、待办和附件|无法看到原账号数据|按 user_id 审查所有查询与更新|

追加示例，重复操作时更改编号和内容。完成后在界面停掉测试群。

~~~powershell
New-ZhibanSample 4 '请参加实验室安全培训' ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) | Add-Content $file -Encoding utf8NoBOM
~~~

故障定位顺序为先确认 /openapi.json 中版本和 /api/monitor 存在，再看登录状态、选中群、检查时间、文件更新时间，最后检查 JSONL 每行是否合法、是否重复、是否属于起点之前。当前后台读取的 messages.jsonl 文件上限为 16 MiB。目录移动、快照为空、半行写入或超限均应单独排查。上游建议先写临时文件再原子替换，保留稳定编号和足够的离线窗口。向别人反馈只给脱敏时间、计数和错误类型。

## 6. 数据、迁移和回退

- 默认库 backend/zhiban.db 不在仓库中。首次启动自动建库。design/schema.sql 是 v1 起点，backend/app/database.py 的 MIGRATIONS 顺序执行 002–008，依次增加会话、附件、来源、分组、办理、提醒和监听。用 PRAGMA user_version 核对版本。不要单独执行基础 SQL 后当作最终库。
- 008 会让旧群通知从列表和简报中隐藏，保留旧记录、普通手动通知和已有待办。监听起点只控制对应群的增量范围。不要为实现清空首页而删除整库。
- 升级前停服务，把数据库及同名 WAL、SHM 等伴随文件一并备份至仓库外的私有目录。新变更追加迁移，登记顺序，同步 ORM、请求响应模型、前端和测试。至少测空库、从上一版升级、重复启动及失败后恢复。回滚时停服务，使用匹配旧代码的成套备份，先保留当前库副本。
- 归档和办理涉及并发写入，要保留事务、来源去重、删除后的防重逻辑。避免在写事务内等网络请求。不要仅靠前端隐藏实现权限隔离。
- 版本控制只交接源码、测试、设计和学习资料。不要提交 .env、密钥、登录令牌、实际归档、附件、日志、数据库、虚拟环境、个人报告和运行截图。真实 AI 调用必须先由用户核对外发内容。

## 7. 下一轮任务建议与完成标准

1. **先把消息来源说清并测通。** 对照第 5 节保留可重复的假数据测试。让界面明确显示来源类型、最近检查、最近文件变化、最近成功接收及失败原因。当文件一直未变化，应提示检查上游。真机验收要看到选中群新消息到达、未选群没有入库、重启不重复，记录各环节时间。只有合成文件通过时，只报告文件监听成功。
2. **验证可授权的上游。** 先确认组织能提供哪些数据、是否有群级权限、如何取得稳定群 ID 与消息 ID、能否恢复断点。若有合适接口，增加独立适配层并复用归档规则。若缺少来源，清晰告知用户依赖，继续完善现有目录模式。不能承诺一定能枚举所有企微群。
3. **完成整理到提醒的流程。** 当前有本地规则、人工确认和按需模型调用。若增加自动整理，先用本地规则，设计持久化任务、幂等重试和可撤销确认。补测改期后旧提醒取消、跨账号隔离、重复导入、休眠唤醒和托盘点击。跨群合并仍待实现，先保留来源及人工撤销能力。
4. **最后再做正式桌面交付。** 当前启动方式依赖 Python 和浏览器。安装包、普通用户可写数据目录、升级回退、非管理员启动、中文路径、端口冲突及白屏提示都需在干净 Windows 环境实测。旧演示包不作为发布基础。

## 8. 两个 AI 怎么接力

- 以 main 为共同基线。开始前运行 git status -sb、git log -1 --oneline、git remote -v。已连接远程时先 git fetch origin，在干净工作树上从最新 origin/main 建独立分支，例如 git switch -c feat/source-status origin/main。ZIP 不含 Git 历史，拿到仓库权限后应从仓库克隆再移植改动。
- 每次只让一位开发者负责同一个迁移号和同一条业务链。若另一方也改了 main.py、archive.py 或 migrations，合并时逐项核对接口、版本顺序和测试。不要强推或覆盖用户本地更改。
- 提交前用 git diff --cached --stat 和 git diff --cached 核对范围。推送功能分支并发起合并请求，附上测试输出摘要、未测项目和数据影响。没有远程权限可交回基于共同提交的 git format-patch 补丁或逐文件变更清单。
- 下一阶段的学习讲义建议从第 29 课开始，结合实际修复解释一次请求从页面到数据库的路径，用一组输入输出解释为什么这样设计，并留带参考答案的练习。

### 每轮结束时追加的记录模板

~~~text
日期 / 负责人 / 分支 / 基线与提交号
本轮用户目标与可观察结果
改动文件、接口兼容性、数据库版本与回退方式
实际执行的测试、通过数、失败和未验证项
尚需的外部条件、下一步第一条操作、学习讲义位置
~~~

### 2026-12-23 交接基线

从暂存区导出独立源码，复用现有 Python 虚拟环境执行 backend/tests 与 design/test_design.py，75 项通过。Starlette 引用 AnyIO 旧别名产生 1 条弃用警告。本次浏览器回归受遥测访问审批限制，未取得完整结果。没有验证全新机器依赖安装、实际企微新消息、真实 DeepSeek 请求或实机休眠提醒。此次整理未修改业务逻辑。

